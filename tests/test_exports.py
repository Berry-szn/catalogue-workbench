"""Exports for NonLinLoc and HypoDD, from a synthetic catalogue."""

import os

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
    assert [a.text() for a in win.tools_menu.actions()] == ["Export as..."]
    win.close()
    app.processEvents()


def test_dimas_files_read_back_identically(tmp_path):
    from workbench.benchmark import read_manual
    from workbench.exports import export_pks
    co, cat = _catalogue(tmp_path)
    co = {k: (v[0], v[1], 0.385) for k, v in co.items()}
    r = export_pks(str(cat), "Synthetic", co, ["SY." + k + ".00." for k in co])
    pk = pd.read_csv(cat / "catalogues" / "Synthetic" / "picks_Synthetic_ALL.dat", dtype={"event_id": str})
    events, _ = read_manual(r["folder"])
    assert len(events) == pk["event_id"].nunique() == r["events_pks"]
    got = sorted((s_, ph, round(t, 3)) for e in events for s_, ph, t in e["picks"])
    t = (pd.to_datetime(pk["arrival_UTC"], utc=True, format="mixed") - pd.Timestamp("1970-01-01", tz="UTC")) / pd.Timedelta(seconds=1)
    want = sorted((s_, ph, round(x, 3)) for s_, ph, x in zip(pk["station"], pk["phase"], t))
    assert got == want, "every pick comes back, at the same time"
    one = open(os.path.join(r["folder"], sorted(f for f in os.listdir(r["folder"]) if f.endswith(".pks"))[0]), "rb").read()
    assert b"\r\n" in one and b" 00-HHZ SY P ? e " in one and b" 385!" in one


def test_export_as_asks_and_writes_only_what_was_chosen(tmp_path):
    import shutil
    from types import SimpleNamespace
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    co, cat = _catalogue(tmp_path)
    proj = tmp_path / "proj"
    proj.mkdir()
    shutil.move(str(cat), str(proj / "05_catalogue"))
    win = MainWindow()
    win.project = SimpleNamespace(dir=proj, settings={})
    win.events_page.project = win.project
    win.events_page.coords = co
    dlg = win.export_locators()
    assert list(dlg.pickers) == ["Synthetic"] and not dlg.export_btn.isEnabled(), "nothing is written until asked"
    dlg.formats["nonlinloc"].setChecked(True)
    assert dlg.export_btn.isEnabled()
    dlg.run()
    out = proj / "05_catalogue" / "exports" / "Synthetic"
    assert (out / "nlloc_obs.txt").exists() and not (out / "hypodd_phase.dat").exists() and not (out / "pks").exists()
    dlg.formats["nonlinloc"].setChecked(False)
    dlg.formats["pks"].setChecked(True)
    dlg.run()
    assert any(f.suffix == ".pks" for f in (out / "pks").iterdir()) and ".pks pick files" in dlg.report.text()
    win.events_page.project = None
    win.project = None
    win.close()
    app.processEvents()
