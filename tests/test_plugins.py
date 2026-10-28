"""Add-ons: a file in the plugins folder adds to the Tools menu; a broken one is reported, never fatal."""

import os

import pytest


def test_an_add_on_adds_to_the_tools_menu_and_a_broken_one_is_skipped(tmp_path, monkeypatch):
    monkeypatch.setenv("CATALOGUE_WORKBENCH_HOME", str(tmp_path / "home"))
    folder = tmp_path / "home" / "plugins"
    folder.mkdir(parents=True)
    (folder / "hello.py").write_text(
        "from PySide6.QtGui import QAction\nTITLE = 'Hello'\n"
        "def add_to(window, menu):\n    menu.addAction(QAction('Hello add-on...', window))\n")
    (folder / "broken.py").write_text("raise RuntimeError('not today')\n")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    win = MainWindow()
    assert "Hello add-on..." in [a.text() for a in win.tools_menu.actions()]
    assert win.tools_menu.menuAction().isVisible()
    assert len(win.plugin_errors) == 1 and "broken.py" in win.plugin_errors[0] and "not today" in win.plugin_errors[0]
    win.close()
    app.processEvents()
