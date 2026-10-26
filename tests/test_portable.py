"""A project carried to another computer: copied data is recognised, and a greyed-out Pick says why."""

import os
import shutil
import time

import numpy as np
import pytest
from obspy import Stream, Trace, UTCDateTime

from workbench.scan import build_inventory


def _write(folder, n=4, t0="2024-07-30T00:00:00", seed=0):
    rng = np.random.default_rng(seed)
    folder.mkdir(parents=True, exist_ok=True)
    for i in range(n):
        tr = Trace(rng.integers(-500, 500, 6000).astype(np.int32),
                   header={"network": "XX", "station": f"S{i:02d}", "channel": "HHZ", "sampling_rate": 100.0,
                           "starttime": UTCDateTime(t0)})
        Stream([tr]).write(str(folder / f"S{i:02d}.mseed"), format="MSEED", reclen=512, encoding="STEIM2")


def test_copied_data_is_taken_from_the_cache(tmp_path):
    data, results = tmp_path / "data", tmp_path / "results"
    _write(data)
    results.mkdir()
    first = build_inventory(str(data), str(results))
    assert first["files_reused"] == 0
    copy = tmp_path / "elsewhere" / "data"
    shutil.copytree(data, copy, copy_function=shutil.copy)          # new modification times, as on another laptop
    time.sleep(0.01)
    for f in copy.iterdir():
        os.utime(f, ns=(time.time_ns(), time.time_ns()))
    again = build_inventory(str(copy), str(results))
    assert again["files_reused"] == 4, again
    third = build_inventory(str(copy), str(results))
    assert third["files_reused"] == 4, "the new dates were recorded, so the next opening matches exactly"


def test_a_really_changed_file_is_read_again(tmp_path):
    data, results = tmp_path / "data", tmp_path / "results"
    _write(data)
    results.mkdir()
    build_inventory(str(data), str(results))
    size = os.path.getsize(data / "S01.mseed")
    _write(tmp_path / "other", t0="2024-07-31T00:00:00", seed=1)    # different data, same size
    shutil.copy(tmp_path / "other" / "S01.mseed", data / "S01.mseed")
    assert os.path.getsize(data / "S01.mseed") == size
    again = build_inventory(str(data), str(results))
    assert again["files_reused"] == 3


def test_a_greyed_out_pick_says_why():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    win = win_ = MainWindow()
    pk = win.pick_page
    pk.settings.models = []
    pk._buttons()
    assert not pk.run_btn.isEnabled() and "Tick at least one picker" in pk.why.text()
    win.job_thread = object()                                        # as if a scan were running
    pk.settings.models = [{"model": "PhaseNet", "weights": "original", "p": 0.3, "s": 0.3}]
    pk._buttons()
    assert "Another job is running" in pk.why.text()
    win.job_thread = None
    win_.close()
    app.processEvents()
