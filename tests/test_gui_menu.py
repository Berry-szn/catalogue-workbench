"""Menu items, the reference comparison button, and worker callbacks landing on the UI thread."""

import os
import threading
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from prepare_data import build_events  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def wait(app, cond, timeout=300):
    t0 = time.monotonic()
    while not cond():
        app.processEvents()
        time.sleep(0.02)
        assert time.monotonic() - t0 < timeout


def test_on_main_runs_on_the_ui_thread(app):
    from workbench.gui import workers
    owner = QtWidgets.QWidget()
    main = threading.get_ident()
    seen = []
    w = workers.TaskWorker(lambda progress, stop: 1)
    w.finished.connect(workers.on_main(lambda v: seen.append(threading.get_ident() == main), owner))
    workers.start(w, owner)
    wait(app, lambda: seen)
    assert seen == [True]


def test_menu_reports_and_compare(app, tmp_path, monkeypatch):
    from workbench.gui import main_window, prepare_page
    reports = []
    monkeypatch.setattr(prepare_page.ReportDialog, "exec", lambda self: reports.append(
        (self.windowTitle(), self.findChild(QtWidgets.QPlainTextEdit).toPlainText())) or 0)
    data = build_events(tmp_path, stations=("EVA",), hours=1)
    win = main_window.MainWindow()
    win.show()
    win.open_folder(str(data))
    wait(app, lambda: not win.busy() and win.inventory is not None)

    win.act_bench.trigger()
    wait(app, lambda: not win.busy())
    assert reports[-1][0] == "Fast reader check" and "agreed with the full read" in reports[-1][1]

    for it in [i for i in win.items if i.needs_decision]:
        win.project.decide(it.flag, "acknowledged")
    win.evaluate()
    pp = win.prepare_page
    pp.network.setText("ZZ")
    pp._network_edited("ZZ")
    pp.write_files.setChecked(True)            # comparing needs written files
    pp.chunk.setCurrentIndex(pp.chunk.findData("hour"))
    pp.start()
    wait(app, lambda: not win.busy())
    pp.units.selectRow(6)
    ours = win.project.dir / "01_prepared" / "hour" / pp.units.item(6, 1).text()
    monkeypatch.setattr(prepare_page.QFileDialog, "getOpenFileName",
                        staticmethod(lambda *a, **k: (str(ours), "")))
    pp.compare()
    wait(app, lambda: not win.busy())
    assert reports[-1][0] == "Comparison with the reference" and "100.0%" in reports[-1][1]

    win.act_selftest.trigger()
    wait(app, lambda: not win.busy())
    assert reports[-1][0] == "Self-test" and "PASS  ObsPy MiniSEED reader" in reports[-1][1]
    win.close()
