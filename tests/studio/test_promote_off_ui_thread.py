"""Promote prepares the Scan Master on a worker thread and commits it on the UI thread; a
verified Scan Master is not parsed again while its files are unchanged (synthetic jar scene;
nothing here is a physical measurement)."""

from __future__ import annotations

import threading

import pytest

pytest.importorskip("open3d")
pytest.importorskip("cv2")

from tests.studio.test_measure_design import window  # noqa: E402,F401
from tests.studio.test_measure_steps_off_ui_thread import (  # noqa: E402,F401
    _measured,
    _pump,
    page,
)

from packlab_studio import measure_design as md  # noqa: E402
from packlab_studio.project import ProjectError  # noqa: E402


@pytest.fixture
def measured(page, monkeypatch):  # noqa: F811
    """A measured jar; ``gate`` now also holds the promotion's slow call."""
    view, path, gate, threads = page
    _measured(view, path, gate)
    threads.clear()
    real = md.promotion_request

    def gated(**options):
        threads.append(threading.current_thread())
        assert gate.wait(60), "the test never released the promotion"
        return real(**options)

    monkeypatch.setattr(md, "promotion_request", gated)
    return view, gate, threads


def test_promote_returns_at_once_and_commits_on_the_ui_thread(window, measured) -> None:  # noqa: F811
    view, gate, threads = measured
    manager = window.project_manager
    view.promote_button.click()
    assert view._step is not None and view.scan_master is None  # the click came back
    assert "stays usable" in view.status.text() and not view.promote_button.isEnabled()
    assert manager.selected_scan_master_revision_id() is None  # nothing written yet
    _pump(lambda: threads)
    assert threads[0] is not threading.main_thread()
    view.promote()  # a second press while it works starts nothing
    assert "still working" in view.status.text()
    gate.set()
    _pump(lambda: view._step is None)
    # the surface mesh is read and the request built there, and only once
    assert all(thread is not threading.main_thread() for thread in threads)
    assert 1 <= len(threads) <= 2 and view.scan_master is not None, view.status.text()
    assert view.status.text().startswith("Promote: Scan Master ")
    assert manager.selected_scan_master_revision_id() == view.scan_master.revision_id
    view.promote()
    assert "already the Scan Master" in view.status.text()


def test_a_promotion_prepared_for_another_measurement_is_not_committed(window, measured) -> None:  # noqa: F811
    view, gate, threads = measured
    view.promote_button.click()
    _pump(lambda: threads)
    view.frame = md.build_frame(  # the object was scaled again meanwhile
        view.model, view.isolation, view.frame.scale, project_id=view._project_id()
    )
    gate.set()
    _pump(lambda: view._step is None)
    assert "Promote failed" in view.status.text() and "measurement changed" in view.status.text()
    assert view.scan_master is None
    assert window.project_manager.selected_scan_master_revision_id() is None


def test_a_promotion_that_fails_on_the_worker_is_reported(measured, monkeypatch) -> None:
    view, gate, _threads = measured
    gate.set()

    def broken(**_options):
        raise md.MeasureDesignError("no surface to promote")

    monkeypatch.setattr(md, "promotion_request", broken)
    view.promote_button.click()
    _pump(lambda: view._step is None)
    assert view.status.text() == "Promote failed: no surface to promote"
    assert view.scan_master is None and view.promote_button.isEnabled()


def test_a_verified_scan_master_is_not_parsed_again_but_its_files_are_still_checked(
    window,  # noqa: F811
    measured,
    tmp_path,
) -> None:
    view, gate, _threads = measured
    gate.set()
    view.promote_button.click()
    _pump(lambda: view._step is None)
    manager = window.project_manager
    revision_id = manager.selected_scan_master_revision_id()
    first = manager.load_scan_master_revision(revision_id)
    assert manager.load_scan_master_revision(revision_id) is first  # same verified object
    assert manager.selected_scan_master_revision() is first
    # The files are read and their digests checked on every load: a changed file is refused.
    mesh = next((tmp_path / "project").rglob("scan_master/*/mesh.json"))
    original = mesh.read_bytes()
    mesh.write_bytes(original + b" ")
    with pytest.raises(ProjectError, match="mesh file digest mismatch"):
        manager.load_scan_master_revision(revision_id)
    mesh.write_bytes(original)
    assert manager.load_scan_master_revision(revision_id) is first


def test_a_remembered_scan_master_is_still_refused_when_its_files_or_record_change(
    window,  # noqa: F811
    measured,
    tmp_path,
) -> None:
    """The memory skips parsing, never a check: bytes changed without changing the size,
    and every authority field of the record, are refused for a revision already loaded."""
    import json

    view, gate, _threads = measured
    gate.set()
    view.promote_button.click()
    _pump(lambda: view._step is None)
    manager = window.project_manager
    revision_id = manager.selected_scan_master_revision_id()
    first = manager.load_scan_master_revision(revision_id)
    folder = next((tmp_path / "project").rglob("scan_master/*/mesh.json")).parent
    for name in ("mesh.json", "manifest.json"):
        target = folder / name
        original = target.read_bytes()
        digit = next(i for i, byte in enumerate(original) if chr(byte) in "123456789")
        flipped = bytearray(original)
        flipped[digit] = ord("0")  # same size, other content
        target.write_bytes(bytes(flipped))
        with pytest.raises(ProjectError, match="digest mismatch"):
            manager.load_scan_master_revision(revision_id)
        target.write_bytes(original)
    authority = tmp_path / "project" / "working" / "authority.json"
    stored = authority.read_text(encoding="utf-8")
    for field, value in (
        ("mesh_sha256", "0" * 64),
        ("mesh_file_sha256", "0" * 64),
        ("manifest_file_sha256", "0" * 64),
        ("mold_use_authorized", True),
        ("physical_accuracy_validation_status", "VALIDATED"),
        ("scale_state", "metric_verified"),
        ("scale_provenance_id", "another-provenance"),
    ):
        changed = json.loads(stored)
        (record,) = changed["state"]["scan_master_revisions"]
        assert record[field] != value, field
        record[field] = value
        authority.write_text(json.dumps(changed), encoding="utf-8")
        with pytest.raises(ProjectError):
            manager.load_scan_master_revision(revision_id)
    authority.write_text(stored, encoding="utf-8")
    assert manager.load_scan_master_revision(revision_id) is first
    # the remembered revision cannot be altered by a caller
    with pytest.raises(TypeError):
        first.manifest["scale_state"] = "metric_verified"  # type: ignore[index]


def test_an_autosaved_draft_is_restored_on_a_worker_and_adopted_on_the_ui_thread(
    window,  # noqa: F811
    measured,
    monkeypatch,
) -> None:
    """The re-fit of a recovered draft does not freeze the window either."""
    view, gate, threads = measured
    gate.set()
    view.promote_button.click()
    _pump(lambda: view._step is None)
    view.background_fit = False
    view.fit_button.click()
    assert view.design is not None, view.status.text()
    view.height_mm.setValue(view.height_mm.value() + 2.0)
    draft = view.draft()
    assert draft is not None
    view.design = None
    gate.clear()
    threads.clear()
    real = md.fit_design_automatically

    def gated(scan_master, *, actor_id):
        threads.append(threading.current_thread())
        assert gate.wait(60), "the test never released the fit"
        return real(scan_master, actor_id=actor_id)

    edits = []
    real_edit = md.edit_dimensions

    def recorded(*args, **options):
        edits.append(threading.current_thread())
        return real_edit(*args, **options)

    monkeypatch.setattr(md, "fit_design_automatically", gated)
    monkeypatch.setattr(md, "edit_dimensions", recorded)
    assert view.restore_draft(draft)  # True: started
    assert view.design is None and view._step is not None and "stays usable" in view.status.text()
    assert not view.fit_button.isEnabled()
    _pump(lambda: threads)
    assert threads[0] is not threading.main_thread()
    gate.set()
    _pump(lambda: view._step is None)
    assert view.design is not None and "restored autosaved draft" in view.status.text()
    assert view.height_mm.value() == pytest.approx(draft["height_mm"])
    assert edits and all(thread is not threading.main_thread() for thread in edits)

    assert not view.restore_draft({"contract": "something else"})
    assert view.status.text() == "Recover draft failed: autosaved draft has an unknown format"
    stale = dict(draft, scan_master_revision_id="scan-master:" + "0" * 64)
    assert not view.restore_draft(stale)
    assert "no longer selected" in view.status.text()
