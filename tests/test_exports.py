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
    from workbench.gui.locate_page import METHODS
    win = MainWindow()
    FT.save({k: True for k in FT.FEATURES})
    win.apply_features()
    assert not any("Export" in a.text() for a in win.tools_menu.actions()), "export lives on the Locate page"
    lp = win.locate_page
    assert [lp.method.itemData(i) for i in range(lp.method.count())] == [k for k, _ in METHODS] == \
        ["pyocto", "positions", "lotos", "export"]
    win.close()
    app.processEvents()


def _locate_page(tmp_path):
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
    win.project = SimpleNamespace(dir=proj, settings={}, save=lambda *a, **k: None)
    win.events_page.project = win.project
    win.events_page.coords = co
    lp = win.locate_page
    lp.project, lp.stations = win.project, None
    lp._fill_catalogues()
    return app, win, lp, proj


def _choose(lp, key):
    lp.method.setCurrentIndex(lp.method.findData(key))


def test_export_on_the_locate_page_asks_and_writes_only_what_was_chosen(tmp_path):
    app, win, lp, proj = _locate_page(tmp_path)
    _choose(lp, "export")
    dlg = lp.export_widget
    assert lp.export_box.isVisibleTo(lp) and not lp.pyocto_panel.isVisibleTo(lp)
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
    assert set(win.project.settings["locate"]) == {"method"}, "choosing a method saves the method, nothing else"
    lp.project = win.events_page.project = win.project = None
    win.close()
    app.processEvents()


def test_positions_and_files_read_the_catalogue_and_never_change_it(tmp_path):
    import hashlib
    app, win, lp, proj = _locate_page(tmp_path)
    cat = proj / "05_catalogue" / "catalogues" / "Synthetic"
    before = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in cat.iterdir() if f.is_file()}
    _choose(lp, "positions")
    assert lp.pos_cat.currentText() == "Synthetic"
    assert "have a position" in lp.summary.text() and "fit one source" in lp.summary.text()
    _choose(lp, "lotos")
    assert "picks_Synthetic_ALL.dat" in lp.files_text.text() and lp.files_panel.isVisibleTo(lp)
    after = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in cat.iterdir() if f.is_file()}
    assert before == after, "the catalogue is only read"
    lp.project = win.events_page.project = win.project = None
    win.close()
    app.processEvents()


def test_pyocto_is_given_raw_picks_only(tmp_path):
    """PyOcto groups the picks itself, so it is offered the raw picks of each picker, never our event catalogue."""
    from types import SimpleNamespace
    from workbench.gui.locate_page import sources
    proj = tmp_path / "proj"
    run = proj / "02_picks" / "PhaseNet0.3+EQT0.3"
    run.mkdir(parents=True)
    pd.DataFrame({"model": ["PhaseNet", "EQT"], "station": ["A", "B"], "phase": ["P", "P"],
                  "time_UTC": ["2024-07-27T00:00:00", "2024-07-27T00:00:01"]}).to_csv(run / "all_picks.csv", index=False)
    (proj / "03_events").mkdir()
    (proj / "03_events" / "catalogue_PhaseNet.csv").write_text("event_id\n")
    found = sources(SimpleNamespace(dir=proj))
    assert found and all(v.startswith(("picks:", "merged:")) for _, v in found), found
    assert sorted(label.split()[0] for label, _ in found) == ["EQT", "Merged", "PhaseNet"]


def test_the_nonlinloc_files_locate_synthetic_events_correctly(tmp_path):
    """1.0.9: the control files (model, stations, grids) run with the real NonLinLoc and find the true positions.

    NonLinLoc is found on the PATH, or in the folder named by the environment variable NONLINLOC_BIN
    (the folder holding Vel2Grid, Grid2Time and NLLoc). Without it, or without sh, the test is skipped."""
    import glob
    import os
    import re
    import shutil
    import subprocess
    import pytest
    nll = os.environ.get("NONLINLOC_BIN", "").strip()
    if nll:
        if not any(os.path.exists(os.path.join(nll, n)) for n in ("NLLoc", "NLLoc.exe")):
            pytest.skip(f"NONLINLOC_BIN is set, but NLLoc is not in {nll}")
    elif not shutil.which("NLLoc"):
        pytest.skip("NonLinLoc is not installed: put NLLoc on the PATH or set NONLINLOC_BIN to its folder")
    if not shutil.which("sh"):
        pytest.skip("the NonLinLoc run script needs sh, which is not available here")
    import numpy as np
    import pandas as pd
    from test_pipeline import _ring
    from workbench import synthetic as SY
    from workbench.associate import coords_from
    from workbench.derive import REFERENCE
    from workbench.exports import nonlinloc_control
    co = coords_from(_ring(30.0, 8))
    picks, truth = SY.generate(co, REFERENCE, SY.SyntheticSpec(days=0.3, events_per_day=20, e_p=0, e_sp=0, detect_p=1,
                                                               detect_s=1, noise_per_station_day=0, seed=5,
                                                               depth_max_km=20))
    lines = []
    for k in sorted(picks[picks.truth >= 0].truth.unique())[:5]:
        for r in picks[picks.truth == k].itertuples():
            t = pd.Timestamp(r.epoch, unit="s", tz="UTC")
            lines.append(f"{r.station:<6} ?    ?    ? {r.phase:<6} ? {t:%Y%m%d} {t:%H%M} "
                         f"{t.second + t.microsecond / 1e6:7.4f} GAU {0.05:9.2e} -1.00e+00 -1.00e+00 -1.00e+00 1")
        lines.append("")
    (tmp_path / "nlloc_obs.txt").write_text("\n".join(lines))
    nonlinloc_control(str(tmp_path), co, REFERENCE, 1.0, zmax=40.0, half_km=60.0)
    for f in ("nlloc_control_P.in", "nlloc_control_S.in", "run_nonlinloc.sh", "run_nonlinloc.bat"):
        assert (tmp_path / f).exists(), f
    text = (tmp_path / "nlloc_control_P.in").read_text()
    assert text.count("GTSRCE") == 8 and "LAYER" in text and "GTFILES ./model/layer ./time/layer P" in text
    env = dict(os.environ, PATH=(nll + os.pathsep if nll else "") + os.environ.get("PATH", ""))
    r = subprocess.run(["sh", str(tmp_path / "run_nonlinloc.sh")], env=env, capture_output=True, text=True, timeout=200)
    assert r.returncode == 0, r.stderr[-500:]
    found = []
    for h in glob.glob(str(tmp_path / "loc" / "located.*.grid0.loc.hyp")):
        if ".sum." in h:
            continue
        m = re.search(r"GEOGRAPHIC\s+OT(?:\s+\S+){6}\s+Lat\s+(\S+)\s+Long\s+(\S+)\s+Depth\s+(\S+)", open(h).read())
        found.append(tuple(float(x) for x in m.groups()))
    assert len(found) == 5
    for lat, lon, z in found:                                  # each location beside a true event
        d = np.hypot((truth["lat"] - lat) * 111.195, (truth["lon"] - lon) * 111.195 * np.cos(np.radians(lat)))
        i = int(d.values.argmin())
        assert d.iloc[i] < 1.0 and abs(truth["depth_km"].iloc[i] - z) < 1.5, (lat, lon, z)
