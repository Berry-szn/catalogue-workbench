"""Consensus between any pickers, N of M, and HQ and consensus catalogues that can be switched off."""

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


def test_one_merges_every_arrival_once(tmp_path):
    st, co, path = _picks(tmp_path)
    s, out = _run(tmp_path, "merge", st, co, path, consensus_pickers=["EQT", "PhaseNet", "VolPick"], consensus_min=1)
    cats = {m: read_catalogue(str(out / "ev" / f"catalogue_{m}_RAW.csv")) for m in ("EQT", "PhaseNet", "VolPick")}
    merged, n_all, k1 = consensus_n(cats, 1, s.match_s)
    _, _, k2 = consensus_n(cats, 2, s.match_s)
    assert k1 > k2 and k1 >= max(len(c) for c in cats.values()) * 0.9
    for (sta, ph), g in merged.groupby(["station", "phase"]):
        assert (np.diff(np.sort(g["epoch"].values)) > s.match_s).all(), "each arrival once"
    tiers = pd.read_csv(out / "ev" / "tiers_summary.csv")
    assert tiers["agreement"].dropna().str.startswith("merged:").any()
