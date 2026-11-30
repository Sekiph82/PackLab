from __future__ import annotations

import math
from pathlib import Path

import pytest
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel

from packlab_studio import i18n
from packlab_studio.sleeve_view import SleeveDialog, mesh_stations


@pytest.fixture()
def app() -> QApplication:
    from packlab_studio.app import create_application

    return create_application(["packlab-test"])


def _bottle_mesh(
    n: int = 48,
) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Round body r=31 up to 120 mm, cone to a r=14 neck at 150 mm, neck to 170 mm."""
    rings = [(0.0, 31.0), (120.0, 31.0), (150.0, 14.0), (170.0, 14.0)]
    vertices = [
        (r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n), z)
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


def test_sleeve_dialog_designs_and_exports(app: QApplication, tmp_path: Path) -> None:
    vertices, triangles = _bottle_mesh()
    stations = mesh_stations(vertices, triangles)
    assert 160 <= len(stations) <= 172
    dialog = SleeveDialog(stations, "bottle", lambda _title: str(tmp_path))
    design = dialog.design
    assert design is not None and design.feasible
    assert "Largest shrink needed" in dialog.summary.text()
    assert "Artwork distorts strongly" in dialog.summary.text()
    dialog.film.setValue(40.0)
    assert dialog.design is not None and not dialog.design.feasible
    assert "NOT feasible" in dialog.summary.text()
    dialog.export_button.click()
    files = list(tmp_path.glob("sleeve-*.svg"))
    assert len(files) == 1 and dialog.design.revision_id in files[0].read_text("utf-8")
    dialog.top.setValue(dialog.bottom.value())  # empty range: refused, export off
    assert dialog.design is None and not dialog.export_button.isEnabled()


def test_sleeve_dialog_texts_are_translated(app: QApplication) -> None:
    vertices, triangles = _bottle_mesh()
    dialog = SleeveDialog(mesh_stations(vertices, triangles), "bottle", lambda _t: "")
    texts = {b.text() for b in dialog.findChildren(QAbstractButton) if b.text()}
    texts |= {
        label.text()
        for label in dialog.findChildren(QLabel)
        if label.text() and label is not dialog.summary
    }
    texts |= {
        "Shrink sleeve",
        "Shrink sleeve…",
        "Open a Design Model first.",
        "Cannot design a sleeve for this model: ",
        "Cannot design this sleeve: ",
        "Sleeve height: ",
        "Circumference: ",
        "lay-flat width: ",
        "Print width incl. seam: ",
        "Largest shrink needed: ",
        "Film can do it (with 5 % margin).",
        "NOT feasible: the film does not shrink enough for the narrowest part.",
        "Artwork distorts strongly (over 30 % shrink) at: ",
        "Export sleeve dieline SVG to folder",
    }
    assert texts - set(i18n.TURKISH) == set()
