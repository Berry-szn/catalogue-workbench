"""Picker history: complete runs only by default, rates per run, networks apart."""

import json
import os

import pytest

from test_pipeline import _ring
from workbench import history as HI
from workbench import synthetic as SY
from workbench.associate import AssocSettings, coords_from, run_all
from workbench.derive import REFERENCE, REFERENCE_NAME, resolve
from workbench.picking import PickSettings


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CATALOGUE_WORKBENCH_HOME", str(tmp_path / "home"))
    return tmp_path


def _snapshot(project, ps, stopped, done, planned, stamp):
    (project / "logs").mkdir(parents=True, exist_ok=True)
    (project / "logs" / f"run_{stamp}_pick.json").write_text(json.dumps(
        {"pick_settings": ps.to_json(), "result": {"hours_run": done, "hours_already_done": 0, "hours_planned": planned,
                                                   "stopped": stopped}}))


def test_status_complete_partial_unknown(home):
    project = home / "proj"
    ps = PickSettings(models=[{"model": "PhaseNet", "weights": "original", "p": 0.3, "s": 0.3}])
    assert HI.pick_status(project, ps.tag) == "unknown"
    _snapshot(project, ps, True, 27, 1608, "20261027T070000Z")
    assert HI.pick_status(project, ps.tag) == "partial"
    _snapshot(project, ps, False, 1608, 1608, "20261027T080000Z")
    assert HI.pick_status(project, ps.tag) == "complete", "the latest snapshot decides, so a resumed run completes"


def _build(home, name, days, seed, status_done):
    st = _ring(25.0, 8)
    co = coords_from(st)
    project = home / name
    ps = PickSettings(models=[{"model": "PhaseNet", "weights": "original", "p": 0.3, "s": 0.3}])
    run = project / "02_picks" / ps.tag
    run.mkdir(parents=True)
    picks, _ = SY.generate(co, REFERENCE, SY.SyntheticSpec(days=days, noise_per_station_day=10, seed=seed))
    picks[["model", "station", "trace_id", "phase", "time_UTC", "confidence"]].to_csv(run / "all_picks.csv", index=False)
    _snapshot(project, ps, not status_done, 24 if status_done else 3, 24, "20261027T090000Z")
    s, lines = resolve(AssocSettings(window_mode="array"), REFERENCE, REFERENCE_NAME, co)
    run_all(str(run / "all_picks.csv"), str(project / "03_events"), s, coords=co, catalogue_dir=str(project / "05_catalogue"),
            stations_df=st, inputs={"derived": lines}, vmodel=REFERENCE)
    return HI.record(project, str(project / "05_catalogue"), str(run / "all_picks.csv"))


def test_record_and_load(home):
    a = _build(home, "first", 1, 71, True)
    b = _build(home, "second", 2, 72, False)
    assert a[0]["pick_run_status"] == "complete" and b[0]["pick_run_status"] == "partial"
    assert a[0]["days"] == 1 and b[0]["days"] == 2 and a[0]["picks_per_station_per_day"] > 0
    assert len(HI.load()) == 1 and len(HI.load(include_partial=True)) == 2, "partial runs hidden by default"
    assert a[0]["network"] == b[0]["network"] == HI.network_id(sorted(coords_from(_ring(25.0, 8))))
    png = HI.figure(HI.load(include_partial=True), "events_per_day", str(home / "h.png"))
    assert os.path.exists(png)


def test_the_history_window(home):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    _build(home, "first", 1, 73, True)
    win = MainWindow()
    dlg = win.open_history()
    assert dlg.table.rowCount() == 1 and dlg.network.count() == 2
    dlg.partial.setChecked(True)
    assert dlg.table.rowCount() == 1
    win.close()
    app.processEvents()
