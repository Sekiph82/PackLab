"""PL-0485 on the PL-0486 SYNTHETIC fixture set: six scans -> combined parts -> placed closure.

The same jar the core tests check against its known transforms, now through the Studio Scene
dock: every part lists both views, body and closure combine, the closure lands on the body at
the known seat. Synthetic geometry only; no physical accuracy claim.
"""

from __future__ import annotations

import pytest

pytest.importorskip("open3d")

from tests.studio.test_project_parts import _build, _entry, _panel, _pump  # noqa: E402

from packlab_core.synthetic_part_scans import ENGAGED_DEPTH, synthetic_part_scans  # noqa: E402
from packlab_studio.app import create_application  # noqa: E402
from packlab_studio.jobs import JobManager  # noqa: E402
from packlab_studio.project import ProjectManager  # noqa: E402


@pytest.fixture
def app():
    return create_application(["packlab-synthetic-parts-test"])


def test_six_fixture_scans_combine_and_place_in_the_scene_dock(app, tmp_path) -> None:
    project = ProjectManager(job_manager=JobManager())
    project.new_project(tmp_path / "jar", "Synthetic jar")
    root = project.layout.root
    # the panel's test scale is 1 mm per unit: hand it the clouds in mm, still in camera pose
    entries = [
        _entry(_build(root, name, scan.points * scan.mm_per_unit), name)
        for name, scan in synthetic_part_scans(seed=0).items()
    ]
    panel = _panel(project, entries)
    assert {part: panel.states[part].status for part in ("body", "closure", "assembled")} == {
        "body": "ready",
        "closure": "ready",
        "assembled": "ready",
    }

    combined: list[tuple[str, str]] = []
    panel.combine_finished.connect(lambda part, outcome: combined.append((part, outcome)))
    for part in ("body", "closure"):
        panel.combine(part)
        _pump(app, lambda part=part: any(p == part for p, _ in combined), timeout=180)
    assert combined == [("body", "combined"), ("closure", "combined")], project.part_merges()

    placed: list[str] = []
    panel.placement_finished.connect(placed.append)
    panel.tree.setCurrentItem(panel.items["assembled"])
    assert panel.place_button.isEnabled()
    panel.place()
    _pump(app, lambda: placed, timeout=180)
    assert placed == ["placed"], project.part_placement()
    record = project.part_placement()
    assert record["metric_status"] == "METRIC_UNVERIFIED"
    relation = record["graph"]["relationships"][0]
    assert relation["engaged_depth_mm"] == pytest.approx(ENGAGED_DEPTH, abs=1.0)
    assert record["sources"]["body"]["status"] == "combined"
    assert record["sources"]["closure"]["status"] == "combined"
    project.close()
