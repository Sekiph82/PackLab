from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from PySide6.QtWidgets import QAbstractButton, QApplication, QComboBox, QLabel

from packlab_core.sleeve_label import SleeveLabelError, SleeveSource
from packlab_studio import i18n
from packlab_studio.sleeve_view import REFUSALS, SleeveDialog, mesh_stations

SOURCE = SleeveSource("design-model:abc", "d" * 64, "cad-preview:def")


@pytest.fixture()
def app() -> QApplication:
    from packlab_studio.app import create_application

    return create_application(["packlab-test"])


def _bottle_mesh(
    n: int = 48, base: float = 0.0
) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Round body r=31 up to 120 mm, cone to a r=14 neck at 150 mm, neck to 170 mm."""
    rings = [(0.0, 31.0), (120.0, 31.0), (150.0, 14.0), (170.0, 14.0)]
    vertices = [
        (r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n), z + base)
        for z, r in rings
        for i in range(n)
    ]
    triangles = []
    for k in range(len(rings) - 1):
        for i in range(n):
            j = (i + 1) % n
            a, b, c, d = k * n + i, k * n + j, (k + 1) * n + i, (k + 1) * n + j
            triangles += [(a, b, c), (b, d, c)]
    return vertices, triangles


def _dialog(tmp_path: Path) -> SleeveDialog:
    return SleeveDialog(mesh_stations(*_bottle_mesh()), SOURCE, "bottle", lambda _t: str(tmp_path))


def test_sleeve_dialog_designs_and_exports_svg_and_json(app: QApplication, tmp_path: Path) -> None:
    dialog = _dialog(tmp_path)
    assert dialog.design is not None and dialog.design.feasible
    assert "Largest shrink needed" in dialog.summary.text()
    assert "Artwork distorts strongly" in dialog.summary.text()
    dialog.film.setValue(40.0)
    assert dialog.design is not None and not dialog.design.feasible
    assert "NOT feasible" in dialog.summary.text()
    dialog.export_button.click()
    svg = list(tmp_path.glob("sleeve-*.svg"))
    record = list(tmp_path.glob("sleeve-*.json"))
    assert len(svg) == 1 and len(record) == 1
    assert dialog.design.revision_id in svg[0].read_text("utf-8")
    data = json.loads(record[0].read_text("utf-8"))
    assert data["spec"]["source"]["design_model_revision_id"] == "design-model:abc"
    assert "Dieline saved" in dialog.status.text()
    dialog.seam.setValue(9.0)
    assert dialog.status.text() == ""  # a changed design drops the old message


def test_range_ends_are_usable_and_an_empty_range_is_refused(
    app: QApplication, tmp_path: Path
) -> None:
    dialog = _dialog(tmp_path)
    dialog.top.setValue(dialog.top.maximum())
    dialog.bottom.setValue(dialog.bottom.minimum())
    assert dialog.design is not None, dialog.summary.text()
    dialog.top.setValue(dialog.bottom.value())
    assert dialog.design is None and not dialog.export_button.isEnabled()
    assert "must be above its bottom" in dialog.summary.text()


def test_stretch_mode_and_mesh_base_and_units(app: QApplication, tmp_path: Path) -> None:
    dialog = _dialog(tmp_path)
    dialog.kind.setCurrentIndex(dialog.kind.findData("stretch"))
    assert (dialog.film.value(), dialog.clearance.value()) == (20.0, 5.0)  # stretch defaults
    dialog.top.setValue(110.0)  # straight body: a stretch sleeve fits
    assert dialog.design is not None and dialog.design.spec.kind == "stretch"
    assert "Largest stretch needed" in dialog.summary.text()
    # a mesh centred on z=0 gives the same stations as one standing on z=0
    lifted = mesh_stations(*_bottle_mesh(base=-85.0))
    flat = mesh_stations(*_bottle_mesh())
    assert [s.height_mm for s in lifted] == pytest.approx([s.height_mm for s in flat])
    assert [s.perimeter_mm for s in lifted] == pytest.approx([s.perimeter_mm for s in flat])
    metres = [(x / 1000, y / 1000, z / 1000) for x, y, z in _bottle_mesh()[0]]
    with pytest.raises(SleeveLabelError, match="not_in_millimetres"):
        mesh_stations(metres, _bottle_mesh()[1])


def test_sleeve_texts_are_translated(app: QApplication, tmp_path: Path) -> None:
    dialog = _dialog(tmp_path)
    texts = {b.text() for b in dialog.findChildren(QAbstractButton) if b.text()}
    texts |= {
        label.text()
        for label in dialog.findChildren(QLabel)
        if label.text() and label not in (dialog.summary, dialog.status)
    }
    for combo in dialog.findChildren(QComboBox):
        texts |= {combo.itemText(i) for i in range(combo.count())}
    dialog.kind.setCurrentIndex(1)
    texts |= {dialog.film_label.text(), dialog.clearance_label.text()}
    texts |= set(REFUSALS.values()) | {
        "Sleeve label",
        "Sleeve label…",
        "Open a Design Model first.",
        "Cannot design a sleeve for this model: ",
        "Cannot design this sleeve: ",
        "Sleeve height: ",
        "Circumference: ",
        "lay-flat width: ",
        "Print width incl. seam: ",
        "Largest {word} needed: ",
        "film with reserve: ",
        "shrink",
        "stretch",
        "The film can do it.",
        "NOT feasible: the film cannot cover the largest change.",
        "NOT usable: the tube cannot pass the wider part above the sleeve at ",
        "Artwork distorts strongly (over 30 %) at: ",
        "Export sleeve dieline to folder",
    }
    assert texts - set(i18n.TURKISH) == set()


def test_labels_page_sizes_the_sleeve_from_the_exact_preview_not_the_snapped_host(
    app: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from packlab_studio import labels_view

    exact = SimpleNamespace(
        mesh=SimpleNamespace(**dict(zip(("vertices", "triangles"), _bottle_mesh(), strict=True))),
        revision_id="cad-preview:exact",
    )
    snapped = SimpleNamespace(mesh=None, revision_id="cad-preview:snapped")
    session = SimpleNamespace(
        preview=exact,
        label_preview=snapped,
        model=SimpleNamespace(revision_id="design-model:abc"),
        document_sha256="d" * 64,
        part_name="bottle",
    )
    opened: list[tuple[object, ...]] = []

    class Recorder:
        def __init__(self, stations, source, part_name, choose, parent) -> None:  # noqa: ANN001
            opened.append((stations, source))

        def setAttribute(self, *_args: object) -> None:  # noqa: N802
            pass

        def open(self) -> None:
            pass

    monkeypatch.setattr(labels_view, "SleeveDialog", Recorder)
    page = SimpleNamespace(
        workbench=SimpleNamespace(session=session),
        status=SimpleNamespace(setText=lambda _t: None),
        choose_directory=lambda _t: "",
        sleeve_dialog=None,
    )
    labels_view.LabelsView.open_sleeve(page)  # type: ignore[arg-type]
    assert opened and opened[0][1].geometry_revision_id == "cad-preview:exact"


def test_no_svg_is_left_without_its_json(
    app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from packlab_studio import sleeve_view

    def broken(_design: object) -> bytes:
        raise OSError("disk full")

    monkeypatch.setattr(sleeve_view, "sleeve_record_json", broken)
    dialog = _dialog(tmp_path)
    dialog.export_button.click()
    assert "Export failed" in dialog.status.text()
    assert list(tmp_path.glob("sleeve-*")) == []
