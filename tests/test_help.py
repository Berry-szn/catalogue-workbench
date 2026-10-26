"""Help, About and the walkthrough: present, reachable from every page, and the walkthrough offered once."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_help_about_and_walkthrough(app):
    from PySide6.QtCore import QSettings
    from workbench import __version__
    from workbench.gui import help_page as H
    from workbench.gui.main_window import MainWindow
    win = MainWindow()
    keys = [k for k, _, _ in H.SECTIONS]
    assert len(H.PAGE_SECTION) == win.tabs.count() and all(k in keys for k in H.PAGE_SECTION), "every page has help"
    for k in ("overview", "pickers", "models", "results", "errors"):
        assert k in keys
    dlg = win.show_help()
    assert "Starting a project" in dlg.text.toPlainText(), "F1 on the start page opens its section"
    win.stack.setCurrentIndex(1)
    win.tabs.setCurrentWidget(win.events_page)
    assert "Page 4, Events" in win.show_help().text.toPlainText(), "F1 opens the current page's section"
    text = H.about_text()
    for part in ("Akinrinsola Joshua Agbelusi", "Akinrinsola.Agbelusi@skoltech.ru", "berry-szn.github.io", "ObsPy",
                 "PyOcto", "VolPick, Zhong and Tan, 2024", f"Version {__version__}", "built "):
        assert part in text
    st = QSettings("CatalogueWorkbench", "CatalogueWorkbench")
    st.remove("walkthrough_done")
    H.first_run(win)
    assert win.walkthrough.isVisible(), "offered on the first run"
    win.walkthrough.close()
    win.walkthrough = None
    H.first_run(win)
    assert win.walkthrough is None, "and only once"
    w = win.show_walkthrough()
    for _ in range(len(H.STEPS)):
        w._step(1)
    assert w.pages.currentIndex() == len(H.STEPS) - 1
    win.close()
