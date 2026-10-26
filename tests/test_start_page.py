"""The start page: nothing opens by itself; the user says what to open and where results go."""

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def wait(app, win):
    while win.busy():
        app.processEvents()
        time.sleep(0.02)
    for _ in range(10):
        app.processEvents()


def test_start_page_new_project_then_reopen(app, tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    QSettings("CatalogueWorkbench", "CatalogueWorkbench").setValue("recent_projects", "[]")
    from prepare_data import build_located
    from workbench.gui.main_window import MainWindow
    data, station_file, truth = build_located(tmp_path)          # stations.dat sits beside the data folder
    win = MainWindow()
    win.show()
    assert win.stack.currentIndex() == 0 and win.project is None, "nothing opens by itself"
    sp = win.start_page
    sp.set_data_folder(str(data))
    assert sp.out.text() == str(data.parent / f"{data.name}_analysis")
    assert sp.stations.currentData() == str(station_file), "the station file beside the data is found"
    assert "8 stations" in sp.st_note.text()
    sp.out.setText(str(data / "results"))
    sp._check()
    assert not sp.create_btn.isEnabled() and "inside the data folder" in sp.out_note.text()
    results = tmp_path / "elsewhere" / "my results"
    sp.out.setText(str(results))
    sp._check()
    assert sp.create_btn.isEnabled()
    sp.create_project()
    wait(app, win)
    assert win.project.dir == results.resolve()
    assert (results / "project.json").exists() and (results / "inventory.csv").exists()
    assert not (data.parent / "_workbench").exists(), "nothing written beside the data"
    assert sorted(p.name for p in data.iterdir()) == sorted(p.name for p in data.iterdir() if p.is_file() or p.is_dir())
    assert win.stations_effective is not None and len(win.stations_effective) == 8
    assert "Results:" in win.paths_line.text()
    win.close_project()
    assert win.stack.currentIndex() == 0 and win.project is None
    assert win.start_page.recent.count() == 1
    win.start_page.open_recent(win.start_page.recent.item(0))
    wait(app, win)
    assert win.project.dir == results.resolve() and win.project.settings["station_file"] == str(station_file)
    win.close()


def test_thresholds_are_per_picker():
    from workbench.picking import PickSettings
    s = PickSettings(models=[{"model": "PhaseNet", "weights": "volpick"}, {"model": "EdgePhase", "weights": "authors"},
                             {"model": "EQTransformer", "weights": "original", "p": 0.5, "s": 0.4}])
    assert s.threshold_of("VolPick-PhaseNet") == (0.39, 0.39)
    assert s.threshold_of("EdgePhase") == (0.05, 0.05)
    assert s.threshold_of("EQT") == (0.5, 0.4)
    assert s.tag == "VolPick-PhaseNet0.39+EdgePhase0.05+EQT0.5-0.4"
    old = PickSettings.from_json({"models": [{"model": "PhaseNet", "weights": "original"}], "p_threshold": 0.2,
                                  "s_threshold": 0.25})
    assert old.threshold_of("PhaseNet") == (0.2, 0.25), "older saved settings keep their thresholds"


def test_second_open_reads_nothing_and_says_when_headers_were_read(tmp_path):
    import os
    import time as _t
    from prepare_data import build_located
    from workbench.scan import build_inventory
    data, station_file, truth = build_located(tmp_path)
    out = tmp_path / "results"
    first = build_inventory(data, out)
    assert first["files_read"] > 0
    _t.sleep(1.1)
    second = build_inventory(data, out)
    assert second["files_read"] == 0 and second["files_reused"] == first["files_read"]
    assert second["headers_read"] == first["headers_read"], "the date the headers were really read is kept"
    f = sorted(p for p in data.rglob("*") if p.is_file())[0]
    os.utime(f, None)                                    # only the date changed (a copy): checked, not read again
    third = build_inventory(data, out)
    assert third["files_read"] == 0
    with open(f, "ab") as fh:                            # really changed: read again, and the date says so
        fh.write(open(f, "rb").read(512))
    fourth = build_inventory(data, out)
    assert fourth["files_read"] == 1 and fourth["headers_read"] != first["headers_read"]


def test_unplugged_results_drive_pauses_and_resumes(app, tmp_path):
    import shutil
    from prepare_data import build_located
    from workbench.gui.common import explain_error
    from workbench.gui.main_window import MainWindow
    data, station_file, truth = build_located(tmp_path)
    results = tmp_path / "usb" / "results"
    win = MainWindow()
    win.show()
    win.open_folder(str(data), out=str(results), station_file=str(station_file))
    wait(app, win)
    assert win.prepare_page.network.text() == "XX", "the one network code in the data is filled in"
    shutil.move(str(tmp_path / "usb"), str(tmp_path / "unplugged"))          # the drive goes away
    win.check_folders()
    assert win.banner.isVisible() and "cannot be reached" in win.banner.text() and not win.tabs.isEnabled()
    assert win.project.save() is False, "saving is skipped, not an exception"
    win.locate_page._edited()                                                # used to raise a traceback
    title, words = explain_error("OSError: [Errno 22] Invalid argument", win.folders())
    assert title == "A folder cannot be reached" and str(results) in words
    shutil.move(str(tmp_path / "unplugged"), str(tmp_path / "usb"))          # plugged back in
    win.check_folders()
    assert not win.banner.isVisible() and win.tabs.isEnabled()
    assert (results / "project.json").exists()
    assert explain_error("ValueError: something else", win.folders())[0] == "Something went wrong"
    win.close()


def test_empty_folder_does_not_unlock_prepare(app, tmp_path):
    from workbench.gui.main_window import MainWindow
    data = tmp_path / "empty_data"
    data.mkdir()
    (data / "notes.txt").write_text("not seismic data")
    win = MainWindow()
    win.show()
    win.open_folder(str(data), out=str(tmp_path / "results"))
    wait(app, win)
    assert "No MiniSEED" in win.subline.text() and "match the headers" not in win.subline.text()
    assert not win.flags.continue_btn.isEnabled() and "No MiniSEED" in win.flags.gate_label.text()
    assert win.prepare_page.banner.text().startswith("No MiniSEED")
    win.close()


def test_linked_files_are_read(tmp_path):
    import os
    from prepare_data import build_located
    from workbench.scan import build_inventory
    real, station_file, truth = build_located(tmp_path / "real")
    linked = tmp_path / "linked"
    linked.mkdir()
    for f in sorted(p for p in real.rglob("*") if p.is_file()):
        try:
            os.symlink(f, linked / f.name)
        except OSError:
            break
    if not any(p.exists() for p in linked.iterdir()):
        pytest.skip("this system cannot make file links (Windows without Developer Mode, or Wine)")
    a = build_inventory(real, tmp_path / "out_a")
    b = build_inventory(linked, tmp_path / "out_b")
    assert b["files_read"] == a["files_read"] > 0
