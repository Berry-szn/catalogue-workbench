"""A results folder opened without its data folder (another computer, a drive not connected): results only."""

import json
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from make_synthetic import make  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def wait(app, cond, timeout=90):
    t0 = time.monotonic()
    while not cond():
        app.processEvents()
        time.sleep(0.02)
        assert time.monotonic() - t0 < timeout


def test_results_only_opens_without_the_data_folder(app, tmp_path, monkeypatch):
    import make_synthetic
    from workbench.gui.main_window import MainWindow
    whole = make_synthetic.trace                           # every station, channel and day, 10 minutes each: what
    monkeypatch.setattr(make_synthetic, "trace",           # matters here is the files and their saved inventory
                        lambda net, sta, loc, cha, rate, start, seconds: whole(net, sta, loc, cha, rate, start, min(seconds, 600)))
    data, station_file = make(tmp_path, days=5)
    win = MainWindow()
    win.open_folder(str(data))
    wait(app, lambda: not win.busy() and win.inventory is not None)
    rows, out, original = len(win.inventory), win.project.dir, str(win.project.data_dir)
    assert rows > 0
    win.close()
    data.rename(tmp_path / "data_elsewhere")                       # the data is not on this computer
    win = MainWindow()
    win.open_folder(original, out=str(out), results_only=True)
    wait(app, lambda: not win.busy() and win.inventory is not None)
    assert len(win.inventory) == rows, "the station list from the inventory saved in the results folder"
    off = {win.tabs.tabText(i).split()[-1]: win.tabs.isTabEnabled(i) for i in range(win.tabs.count())}
    assert not off["Prepare"] and not off["Pick"] and not off["Waveforms"]
    assert off["Events"] and off["Agreement"] and off["Catalogue"] and off["Location"]
    i = win.tabs.indexOf(win.waveforms_page)
    assert "reads the waveforms" in win.tabs.tabToolTip(i) and win.banner.text().startswith("Results only")
    assert not win.act_rebuild.isEnabled()
    assert json.loads((out / "project.json").read_text(encoding="utf-8"))["data_folder"] == original, "kept for later"
    win.close()


def test_results_only_needs_a_saved_inventory(tmp_path):
    from workbench.scan import saved_inventory_result
    with pytest.raises(ValueError, match="data folder is needed once"):
        saved_inventory_result(tmp_path)
