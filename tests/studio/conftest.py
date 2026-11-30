"""Studio tests never touch the owner's real settings (HKCU registry on Windows)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QSettings


@pytest.fixture(autouse=True, scope="session")
def _isolated_qsettings(tmp_path_factory):
    folder = str(tmp_path_factory.mktemp("qsettings"))
    QSettings.setDefaultFormat(QSettings.Format.IniFormat)
    for scope in (QSettings.Scope.UserScope, QSettings.Scope.SystemScope):
        QSettings.setPath(QSettings.Format.IniFormat, scope, folder)
    yield


@pytest.fixture(autouse=True)
def _fit_in_place(monkeypatch):
    """Studio tests press Fit and read the result in one go: run the fit in place. The
    worker-thread path has its own tests, which switch it back on."""
    from packlab_studio.measure_view import MeasureDesignView

    monkeypatch.setattr(MeasureDesignView, "background_fit", False)
    monkeypatch.setattr(MeasureDesignView, "background", False)  # open, isolate, scale


@pytest.fixture(autouse=True)
def _label_steps_in_place(monkeypatch):
    """Studio tests open a Design Model, press Suggest/Add label zone or place artwork and
    read the result in one go: run those in place. The worker-thread path has its own tests,
    which switch it back on."""
    from packlab_studio.labels_view import LabelsView

    monkeypatch.setattr(LabelsView, "background", False)
