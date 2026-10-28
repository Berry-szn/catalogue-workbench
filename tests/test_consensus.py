"""Consensus between any pickers, N of M, and HQ and consensus catalogues that can be switched off."""

import json
import os

import numpy as np
import pandas as pd

from test_pipeline import _ring
from workbench import synthetic as SY
from workbench.associate import (AssocSettings, consensus, consensus_n, coords_from, events_from_catalogue,
                                 read_catalogue, run_all)
from workbench.derive import REFERENCE, REFERENCE_NAME, resolve


def _picks(tmp_path):
    st = _ring(25.0, 8)
    co = coords_from(st)
    true, _ = SY.generate(co, REFERENCE, SY.SyntheticSpec(days=0.5, e_p=0, e_sp=0, noise_per_station_day=0, seed=61))
    rng = np.random.default_rng(5)
    parts = []
    for name, sigma, keep in (("EQT", 0.05, 0.6), ("PhaseNet", 0.08, 0.9), ("VolPick", 0.08, 0.85)):
        p = true.copy()
        p = p[rng.random(len(p)) < keep]
        p["epoch"] = p["epoch"] + rng.normal(0, sigma, len(p))
        noise = pd.DataFrame({"station": rng.choice(sorted(co), 60), "phase": "P",
                              "epoch": rng.uniform(true.epoch.min(), true.epoch.max(), 60), "confidence": 0.4})
        p = pd.concat([p, noise], ignore_index=True).assign(model=name)
        parts.append(p)
    allp = pd.concat(parts, ignore_index=True)
    allp["trace_id"] = "SY." + allp["station"] + "."
    allp["time_UTC"] = pd.to_datetime(allp["epoch"], unit="s", utc=True).dt.strftime("%Y-%m-%dT%H:%M:%S.%f")
    path = tmp_path / "all_picks.csv"
    allp[["model", "station", "trace_id", "phase", "time_UTC", "confidence"]].to_csv(path, index=False)
    return st, co, path


def _run(tmp_path, name, st, co, path, **kw):
    s, lines = resolve(AssocSettings(window_mode="array", **kw), REFERENCE, REFERENCE_NAME, co)
    out = tmp_path / name
    run_all(str(path), str(out / "ev"), s, coords=co, catalogue_dir=str(out / "cat"), stations_df=st,
            inputs={"derived": lines}, vmodel=REFERENCE)
    return s, out


def _key(events):
    return sorted((round(e["origin"], 3), len(e["_picks"])) for e in events)


def test_two_pickers_reproduce_the_original_consensus_exactly(tmp_path):
    st, co, path = _picks(tmp_path)
    s, out = _run(tmp_path, "default", st, co, path)
    eqt, pnt = (read_catalogue(str(out / "ev" / f"catalogue_{m}_RAW.csv")) for m in ("EQT", "PhaseNet"))
    old, n_old, k_old = consensus(eqt, pnt, s)
    kept, n_new, k_new = consensus_n({"EQT": eqt, "PhaseNet": pnt}, 2, s.match_s)
    assert k_new == k_old and _key(events_from_catalogue(kept, s)) == _key(old)
    tiers = pd.read_csv(out / "ev" / "tiers_summary.csv")
    assert "CONSENSUS_ALL" in set(tiers["name"]), "the default still writes the consensus as before"


def test_n_of_m_between_three_pickers(tmp_path):
    st, co, path = _picks(tmp_path)
    s, out = _run(tmp_path, "three", st, co, path)
    cats = {m: read_catalogue(str(out / "ev" / f"catalogue_{m}_RAW.csv")) for m in ("EQT", "PhaseNet", "VolPick")}
    two, _, k2 = consensus_n(cats, 2, s.match_s)
    three, _, k3 = consensus_n(cats, 3, s.match_s)
    assert 0 < k3 < k2
    for kept, n in ((two, 2), (three, 3)):
        for r in kept.itertuples(index=False):
            votes = sum(((c.station == r.station) & (c.phase == r.phase) & ((c.epoch - r.epoch).abs() <= s.match_s)).any()
                        for c in cats.values())
            assert votes >= n
        for (sta, ph), g in kept.groupby(["station", "phase"]):
            assert (np.diff(np.sort(g["epoch"].values)) > s.match_s).all(), "no arrival kept twice"


def test_choices_reach_the_run_and_hq_and_consensus_switch_off(tmp_path):
    st, co, path = _picks(tmp_path)
    s, out = _run(tmp_path, "chosen", st, co, path, consensus_pickers=["PhaseNet", "VolPick", "EQT"], consensus_min=3)
    tiers = pd.read_csv(out / "ev" / "tiers_summary.csv")
    assert tiers["agreement"].dropna().str.contains("at least 3 of PhaseNet, VolPick, EQT").any()
    s, out = _run(tmp_path, "off", st, co, path, write_hq=False, write_consensus=False)
    names = set(pd.read_csv(out / "ev" / "tiers_summary.csv")["name"])
    assert not any(n.endswith("_HQ") for n in names) and not any(n.startswith("CONSENSUS") for n in names)
    assert not os.path.exists(out / "cat" / "catalogues" / "EQT" / "HQ")


def test_the_events_page_controls(tmp_path):
    import pytest
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    st, co, path = _picks(tmp_path)
    win = MainWindow()
    ev = win.events_page
    ev.source.addItem("run", str(path))
    ev.source.setCurrentIndex(ev.source.count() - 1)
    ev._source_changed()
    assert list(ev.cons_boxes) == ["EQT", "PhaseNet", "VolPick"]
    assert [m for m, b in ev.cons_boxes.items() if b.isChecked()] == ["EQT", "PhaseNet"], "as before by default"
    ev.project = type("P", (), {"settings": {}, "save": lambda self: None})()
    ev.cons_boxes["VolPick"].setChecked(True)
    ev.cons_min.setValue(3)
    ev.write_hq.setChecked(False)
    ev._edited()
    s = ev.settings
    assert s.consensus_pickers == ["EQT", "PhaseNet", "VolPick"] and s.consensus_min == 3 and not s.write_hq
    ev.project = None
    win.close()
    app.processEvents()


def _stations_per_event(folder, name):
    p = pd.read_csv(folder / name / f"picks_{name}_ALL.dat", dtype={"event_id": str})
    return p.groupby("event_id")["station"].nunique()


def test_the_merge_is_its_own_catalogue(tmp_path):
    st, co, path = _picks(tmp_path)
    names = ["EQT", "PhaseNet", "VolPick"]
    s, out = _run(tmp_path, "merge", st, co, path, write_merged=True, merged_pickers=names)
    label = "MERGED_EQT+PhaseNet+VolPick"
    cats = out / "cat" / "catalogues"
    for f in (f"events_{label}.csv", "merge_sources.csv", "merge_report.json"):
        assert (cats / label / f).exists(), f
    src = pd.read_csv(cats / label / "merge_sources.csv")
    tt = pd.to_datetime(src["time_UTC"], utc=True, format="mixed")
    t = (tt - tt.min()).dt.total_seconds()                  # true seconds, whatever the storage unit
    for _, g in src.assign(t=t).groupby(["station", "phase"]):
        assert (np.diff(np.sort(g["t"].values)) > s.dedup_s).all(), "each arrival once"
    merged = _stations_per_event(cats, label).median()
    assert all(merged >= _stations_per_event(cats, m).median() for m in names)
    rep = json.loads((cats / label / "merge_report.json").read_text())
    assert rep["arrivals"] == len(src) and set(rep["picks_per_picker"]) == set(names)


def test_by_default_nothing_is_merged(tmp_path):
    st, co, path = _picks(tmp_path)
    s, out = _run(tmp_path, "plain", st, co, path)
    assert not any("MERGED" in p.name for p in (out / "cat" / "catalogues").iterdir())
    assert list((out / "ev").glob("catalogue_CONSENSUS_*")), "the consensus as before"


def test_a_consensus_of_one_is_a_merge_never_a_consensus(tmp_path):
    st, co, path = _picks(tmp_path)
    s, out = _run(tmp_path, "one", st, co, path, consensus_pickers=["EQT", "PhaseNet"], consensus_min=1)
    assert (out / "cat" / "catalogues" / "MERGED_EQT+PhaseNet").is_dir(), "the old setting becomes a merge"
    assert not list((out / "ev").glob("catalogue_CONSENSUS_*")), "a consensus needs at least 2 pickers to agree"



def test_merge_controls_and_the_agreement_report(tmp_path):
    import pytest
    from types import SimpleNamespace
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    st, co, path = _picks(tmp_path)
    win = MainWindow()
    ev = win.events_page
    ev.source.addItem("run", str(path))
    ev.source.setCurrentIndex(ev.source.count() - 1)
    ev._source_changed()
    assert list(ev.merge_boxes) == ["EQT", "PhaseNet", "VolPick"] and ev.cons_min.minimum() == 2
    ev.project = type("P", (), {"settings": {}, "save": lambda self: None})()
    ev.write_merged.setChecked(True)
    ev.merge_boxes["EQT"].setChecked(False)
    ev.merge_rule.setCurrentIndex(ev.merge_rule.findData("confidence"))
    ev._edited()
    s = ev.settings
    assert s.write_merged and s.merged_pickers == ["PhaseNet", "VolPick"] and s.merge_rule == "confidence"
    ev.project = None
    _, out = _run(tmp_path, "proj", st, co, path, write_merged=True, merged_pickers=["PhaseNet", "VolPick"])
    (out / "05_catalogue").mkdir()
    (out / "cat" / "catalogues").rename(out / "05_catalogue" / "catalogues")
    ag = win.agreement_page
    ag.project = SimpleNamespace(dir=out)
    ag.show_merge()
    t = ag.merge_note.text()
    assert "MERGED_PhaseNet+VolPick" in t and "arrivals" in t and "Median stations per event" in t and "<b>merged</b>" in t
    ag.project = None
    win.close()
    app.processEvents()
