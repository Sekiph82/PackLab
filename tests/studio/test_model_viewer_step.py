from __future__ import annotations

from pathlib import Path

from tests.core.test_cad_step_import import _cylinder_step

from packlab_studio.app import create_application
from packlab_studio.model_viewer import MODEL_FILTER, ModelViewerView
from packlab_studio.viewport import MeshGeometry, ViewportLoadError, load_geometry


def test_step_files_open_in_the_model_viewer_as_external_reference(tmp_path: Path) -> None:
    create_application(["packlab-step-viewer-test"])
    assert "*.step" in MODEL_FILTER and "*.stp" in MODEL_FILTER
    path = _cylinder_step(tmp_path / "supplier bottle.step")
    geometry = load_geometry(path)
    assert isinstance(geometry, MeshGeometry) and geometry.triangles
    viewer = ModelViewerView(file_chooser=lambda _parent: str(path))
    viewer.open_model()
    text = viewer.status.text()
    assert "external CAD reference" in text and "not measured" in text
    assert viewer.last_paths == (path,)


def test_a_broken_step_file_is_reported_not_raised(tmp_path: Path) -> None:
    create_application(["packlab-step-viewer-test"])
    path = tmp_path / "broken.step"
    path.write_bytes(b"not a step file")
    try:
        load_geometry(path)
    except ViewportLoadError as error:
        assert "not_a_step_file" in str(error)
    else:  # pragma: no cover
        raise AssertionError("a broken STEP file must be refused")
    viewer = ModelViewerView(file_chooser=lambda _parent: str(path))
    viewer.open_model()
    assert "Cannot open broken.step" in viewer.status.text()
