"""Drive the window offscreen: the gate must hold until criticals are fixed. Synthetic data."""

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from make_synthetic import make  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def wait(app, cond, timeout=60):
    t0 = time.monotonic()
    while not cond():
        app.processEvents()
        time.sleep(0.02)
        assert time.monotonic() - t0 < timeout


def test_gate(app, tmp_path):
    from workbench.gui.main_window import MainWindow
    data, station_file = make(tmp_path, days=5)
    win = MainWindow()
    win.open_folder(str(data))
    wait(app, lambda: not win.busy() and win.inventory is not None)
    win.project.set_station_file(str(station_file), None)
    win.load_station_file(ask=False)
    win.evaluate()
    p = win.project

    def raised(check):
        return [i for i in win.items if i.check == check and i.raised]

    for it in [i for i in win.items if i.needs_decision]:
        p.decide(it.flag, "acknowledged")
    win.evaluate()
    assert not win.flags.continue_btn.isEnabled(), "criticals must not pass on acknowledgement"

    for it in raised(2):
        row = win._station_row(it.scope)
        s = it.flag.suggestion
        p.correct_coordinate(it.flag, it.scope, s["lat"], s["lon"], row.lat_raw, row.lon_raw, "test")
    (clock,) = raised(4)
    p.exclude_files(clock.flag, clock.flag.files, "test")
    win.evaluate()
    assert win.flags.continue_btn.isEnabled()
    assert (p.dir / "inventory_flags.csv").exists() and (p.dir / "stations.csv").exists()

    p.reopen(clock.key)
    win.evaluate()
    assert not win.flags.continue_btn.isEnabled()
    assert not any(p.dir.parent.joinpath("raw").glob("*.json")), "nothing written in the data"
    win.close()
