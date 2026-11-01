"""1.0.13: the Agreement page's comparison is refreshed again after catalogues exist (it crashed from 1.0.4 to
1.0.12, because the catalogue tick boxes are stored with their folders)."""

import os
from types import SimpleNamespace

import pytest


def test_the_comparison_refreshes_again_with_catalogues(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    for name in ("EQT_RAW", "PhaseNet_RAW", "MERGED_EQT+PhaseNet"):
        (tmp_path / "05_catalogue" / "catalogues" / name).mkdir(parents=True)
    win = MainWindow()
    win.project = SimpleNamespace(dir=tmp_path, settings={}, save=lambda: None)
    p = win.agreement_page.compare
    p.project = win.project
    for _ in range(3):                               # the second refresh is the one that crashed
        p.refresh()
    assert sorted(p.cat_boxes) == ["EQT_RAW", "MERGED_EQT+PhaseNet", "PhaseNet_RAW"]
    assert all(isinstance(cb, QtWidgets.QCheckBox) for cb, _ in p.cat_boxes.values())
    win.project = None
    win.close()
    app.processEvents()
