"""Exports for NonLinLoc and HypoDD, from a synthetic catalogue."""

import pandas as pd
import pytest

from test_pipeline import _ring
from workbench import synthetic as SY
from workbench.associate import AssocSettings, coords_from, run_all
from workbench.derive import REFERENCE, REFERENCE_NAME, resolve
from workbench.exports import _removed, export


def _catalogue(tmp_path):
    st = _ring(25.0, 8)
    co = coords_from(st)
    picks, _ = SY.generate(co, REFERENCE, SY.SyntheticSpec(days=0.5, noise_per_station_day=10, seed=51))
    path = tmp_path / "all_picks.csv"
    picks[["model", "station", "trace_id", "phase", "time_UTC", "confidence"]].to_csv(path, index=False)
    s, lines = resolve(AssocSettings(window_mode="array"), REFERENCE, REFERENCE_NAME, co)
    run_all(str(path), str(tmp_path / "ev"), s, coords=co, catalogue_dir=str(tmp_path / "cat"), stations_df=st,
            inputs={"derived": lines}, vmodel=REFERENCE)
    return co, tmp_path / "cat"


def test_nonlinloc_and_hypodd(tmp_path):
    co, cat = _catalogue(tmp_path)
    r = export(str(cat), "Synthetic", co, 0.17, 0.52)
    folder = cat / "exports" / "Synthetic"
    pk = pd.read_csv(cat / "catalogues" / "Synthetic" / "picks_Synthetic_ALL.dat")
    nll = [ln for ln in (folder / "nlloc_obs.txt").read_text().splitlines() if ln.strip()]
    assert len(nll) == len(pk) == r["picks_nonlinloc"]
    f = nll[0].split()
    t = pd.Timestamp(f"{f[6]} {f[7][:2]}:{f[7][2:]}", tz="UTC") + pd.Timedelta(seconds=float(f[8]))
    first = pk.sort_values("event_id").iloc[0]
    assert abs((t - pd.Timestamp(first["arrival_UTC"], tz="UTC")).total_seconds()) < 1e-3 and f[9] == "GAU"
    ev = pd.read_csv(cat / "catalogues" / "Synthetic" / "events_Synthetic.csv")
    one = ev["hypo_check"].fillna("").str.startswith("consistent").sum()
    phase = (folder / "hypodd_phase.dat").read_text().splitlines()
    heads = [ln for ln in phase if ln.startswith("#")]
    assert len(heads) == one == r["events_hypodd"] > 0
    tts = [float(ln.split()[1]) for ln in phase if not ln.startswith("#")]
    assert min(tts) > 0 and max(tts) < 120
    assert len(pd.read_csv(folder / "hypodd_ids.csv")) == one
    assert len((folder / "hypodd_station.dat").read_text().splitlines()) == pk["station"].nunique()


def test_removed_picks_are_recognised():
    assert _removed("BSP27 P (+1.68 s); BBB01 S (-0.80 s)") == {("BSP27", "P"), ("BBB01", "S")}
    assert _removed("") == set() and _removed(None) == set()


def test_the_export_tool_appears_only_when_switched_on(tmp_path, monkeypatch):
    import os
    monkeypatch.setenv("CATALOGUE_WORKBENCH_HOME", str(tmp_path / "home"))
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench import features as FT
    from workbench.gui.main_window import MainWindow
    win = MainWindow()
    assert not any("Export" in a.text() for a in win.tools_menu.actions())
    FT.save({"exports": True})
    win.apply_features()
    assert [a.text() for a in win.tools_menu.actions()] == ["Export for NonLinLoc and HypoDD..."]
    win.close()
    app.processEvents()
