"""Station terms: grouping and checks use corrected times, the catalogue keeps the observed times."""

import pandas as pd

from test_pipeline import _ring
from workbench import synthetic as SY
from workbench.associate import AssocSettings, coords_from, load_station_terms, run_all
from workbench.derive import REFERENCE, REFERENCE_NAME, resolve


def _data(tmp_path):
    st = _ring(25.0, 8)
    co = coords_from(st)
    picks, _ = SY.generate(co, REFERENCE, SY.SyntheticSpec(days=0.5, noise_per_station_day=0, detect_p=1, detect_s=1,
                                                           e_p=0.05, e_sp=0.08, seed=41))
    late = sorted(co)[3]
    picks.loc[picks.station == late, "epoch"] += 0.6                      # a real station delay
    picks["time_UTC"] = pd.to_datetime(picks["epoch"], unit="s", utc=True).dt.strftime("%Y-%m-%dT%H:%M:%S.%f")
    path = tmp_path / "all_picks.csv"
    picks[["model", "station", "trace_id", "phase", "time_UTC", "confidence"]].to_csv(path, index=False)
    terms = tmp_path / "station_terms.csv"
    pd.DataFrame([{"station": late, "phase": "P", "term_s": 0.6, "significant": True},
                  {"station": late, "phase": "S", "term_s": 0.6, "significant": True},
                  {"station": sorted(co)[0], "phase": "P", "term_s": 0.5, "significant": False}]).to_csv(terms, index=False)
    return st, co, path, terms, late, picks


def _run(tmp_path, name, st, co, path, terms_file=""):
    s, lines = resolve(AssocSettings(window_mode="array", e_p=0.2, e_sp=0.3, station_terms_file=terms_file),
                       REFERENCE, REFERENCE_NAME, co)
    out = tmp_path / name
    run_all(str(path), str(out / "ev"), s, coords=co, catalogue_dir=str(out / "cat"), stations_df=st,
            inputs={"derived": lines}, vmodel=REFERENCE)
    cat = out / "cat" / "catalogues" / "Synthetic"
    return (pd.read_csv(cat / "events_Synthetic.csv"), pd.read_csv(cat / "picks_Synthetic_ALL.dat"),
            (out / "cat" / "README.md").read_text(encoding="utf-8"))


def test_only_significant_terms_are_read(tmp_path):
    st, co, path, terms, late, _ = _data(tmp_path)
    t = load_station_terms(terms)
    assert t == {(late, "P"): 0.6, (late, "S"): 0.6}


def test_terms_correct_the_checks_and_leave_the_catalogue_observed(tmp_path):
    st, co, path, terms, late, picks = _data(tmp_path)
    ev0, pk0, _ = _run(tmp_path, "plain", st, co, path)
    ev1, pk1, readme = _run(tmp_path, "terms", st, co, path, str(terms))
    named0 = ev0["hypo_picks_removed"].fillna("").str.contains(late).mean()
    named1 = ev1["hypo_picks_removed"].fillna("").str.contains(late).mean()
    assert named0 > 0.3 and named1 < named0 / 3, (named0, named1)
    obs = set(picks[(picks.station == late) & (picks.phase == "P")]["epoch"].round(2))
    got = pd.to_datetime(pk1[(pk1.station == late) & (pk1.phase == "P")]["arrival_UTC"], utc=True, format="mixed")
    got = set(((got - pd.Timestamp("1970-01-01", tz="UTC")) / pd.Timedelta(seconds=1)).round(2))
    assert got and got <= obs, "the catalogue holds the observed times, not the corrected ones"
    assert "Station terms applied from" in readme and "observed times" in readme


def test_hidden_and_never_applied_when_switched_off(tmp_path, monkeypatch):
    import os
    import pytest
    monkeypatch.setenv("CATALOGUE_WORKBENCH_HOME", str(tmp_path / "home"))
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench import features as FT
    from workbench.gui.main_window import MainWindow
    st, co, path, terms, late, _ = _data(tmp_path)
    win = MainWindow()
    ev = win.events_page
    ev.settings.station_terms_file = str(terms)                      # chosen earlier, then the feature switched off
    assert ev.terms_box.isHidden() and ev.resolved()[0].station_terms_file == ""
    FT.save({"station_terms": True})
    win.apply_features()
    assert not ev.terms_box.isHidden() and ev.resolved()[0].station_terms_file == str(terms)
    win.close()
    app.processEvents()
