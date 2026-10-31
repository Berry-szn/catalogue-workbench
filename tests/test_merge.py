"""The merge: every arrival once; between two pickers' picks of one arrival, measured accuracy first."""

import pandas as pd

from workbench.merge import measured_errors, merge_picks, report_text


def _picks():
    return pd.DataFrame([
        # one arrival seen by both: PhaseNet more confident, EQT more accurate
        {"model": "PhaseNet", "station": "A", "phase": "P", "epoch": 100.4, "confidence": 0.9},
        {"model": "EQT", "station": "A", "phase": "P", "epoch": 100.0, "confidence": 0.6},
        # seen by one picker only
        {"model": "PhaseNet", "station": "B", "phase": "P", "epoch": 101.0, "confidence": 0.5},
        {"model": "EQT", "station": "C", "phase": "P", "epoch": 101.5, "confidence": 0.4},
        # an S both saw
        {"model": "PhaseNet", "station": "A", "phase": "S", "epoch": 103.0, "confidence": 0.7},
        {"model": "EQT", "station": "A", "phase": "S", "epoch": 103.3, "confidence": 0.5},
    ])


ERR = {"EQT": {"P": 0.14, "S": 0.34}, "PhaseNet": {"P": 0.74, "S": 0.30}}


def test_measured_accuracy_decides_before_confidence():
    p = _picks()
    keep, src, rep = merge_picks(p, 2.0, "accuracy", ERR)
    kept = p.loc[keep].set_index(["station", "phase"])
    assert kept.loc[("A", "P"), "model"] == "EQT", "the more accurate P picker, though less confident"
    assert kept.loc[("A", "S"), "model"] == "PhaseNet", "for S, the smaller S minus P error"
    assert len(keep) == 4 and set(kept.index) == {("A", "P"), ("B", "P"), ("C", "P"), ("A", "S")}
    row = src[(src.station == "A") & (src.phase == "P")].iloc[0]
    assert row.chosen_because.startswith("measured more accurate") and "PhaseNet +0.40 s (0.90)" in row.chosen_over
    assert rep["arrivals_seen_by"] == {"EQT+PhaseNet": 2, "PhaseNet": 1, "EQT": 1}
    assert "measured more accurate" in report_text(rep)


def test_known_accuracy_first_then_confidence():
    p = _picks()
    keep, src, _ = merge_picks(p, 2.0, "accuracy", {"EQT": ERR["EQT"]})
    assert p.loc[keep].set_index(["station", "phase"]).loc[("A", "P"), "model"] == "EQT"
    why = src[(src.station == "A") & (src.phase == "P")].iloc[0].chosen_because
    assert why == "measured more accurate (EQT 0.14 s, PhaseNet not measured)", "known accuracy comes first"
    keep, src, _ = merge_picks(p, 2.0, "accuracy", {})
    assert p.loc[keep].set_index(["station", "phase"]).loc[("A", "P"), "model"] == "PhaseNet", "nothing measured"
    assert src[(src.station == "A") & (src.phase == "P")].iloc[0].chosen_because == \
        "higher confidence (accuracy not measured for EQT, PhaseNet)"
    keep, _, _ = merge_picks(p, 2.0, "confidence", ERR)
    assert p.loc[keep].set_index(["station", "phase"]).loc[("A", "P"), "model"] == "PhaseNet"


def test_picks_further_apart_than_the_tolerance_are_two_arrivals():
    p = _picks()
    keep, _, _ = merge_picks(p, 0.2, "accuracy", ERR)
    assert len(keep) == 6


def test_only_measured_margins_count():
    from workbench.associate import AssocSettings
    s = AssocSettings(picker_margins={"EQT": [0.14, 0.34, "measured from 43 manual events"],
                                      "PhaseNet": [0.47, 1.51, "borrowed"]})
    assert measured_errors(s, ["EQT", "PhaseNet"]) == {"EQT": {"P": 0.14, "S": 0.34}}


def test_an_old_merge_setting_becomes_a_merge():
    from workbench.associate import AssocSettings
    s = AssocSettings.from_json({"write_consensus": True, "consensus_min": 1, "consensus_pickers": ["EQT", "PhaseNet"]})
    assert s.write_merged and s.merged_pickers == ["EQT", "PhaseNet"]
    assert not s.write_consensus and s.consensus_min == 2, "the consensus is never a merge"


def test_an_early_noise_pick_cannot_split_an_arrival():
    """A pick just under the tolerance before an arrival must not split that arrival's picks in two."""
    p = pd.DataFrame([
        {"model": "PhaseNet", "station": "A", "phase": "P", "epoch": 98.05, "confidence": 0.31},
        {"model": "EQT", "station": "A", "phase": "P", "epoch": 100.00, "confidence": 0.8},
        {"model": "PhaseNet", "station": "A", "phase": "P", "epoch": 100.05, "confidence": 0.9},
        {"model": "VolPick", "station": "A", "phase": "P", "epoch": 100.08, "confidence": 0.7}])
    keep, _, _ = merge_picks(p, 2.0, "accuracy", ERR)
    kept = sorted(p.loc[keep, "epoch"])
    assert all(b - a > 2.0 for a, b in zip(kept, kept[1:])), kept
    assert 100.0 in kept and len([x for x in kept if 99.9 <= x <= 100.1]) == 1


def test_a_merged_catalogue_has_the_same_margins_wherever_it_is_used():
    """Build events, the exports and the chance test all ask settings_for, so all get the same pick errors."""
    from workbench.associate import AssocSettings, settings_for
    from workbench.derive import REFERENCE, REFERENCE_NAME, resolve
    s, _ = resolve(AssocSettings(window_mode="fixed", picker_margins={
        "PhaseNet": [0.743, 0.339, "measured from 43 manual events"],
        "VolPick": [0.40, 0.52, "measured from 43 manual events"]}), REFERENCE, REFERENCE_NAME)
    sp, lines = settings_for(s, "MERGED_PhaseNet+VolPick")
    assert (sp.e_p, sp.e_sp) == (0.743, 0.52) and lines is not None, "the largest of the merged pickers' margins"
    assert "largest margins" in sp.margin_source
    same, none = settings_for(s, "MERGED_EQT+PhaseNet")
    assert (same.e_p, same.e_sp) == (0.743, 0.339), "only the measured pickers count"
    s2, _ = resolve(AssocSettings(window_mode="fixed"), REFERENCE, REFERENCE_NAME)
    assert settings_for(s2, "MERGED_EQT+PhaseNet")[1] is None, "nothing measured: the shared margins"


def test_the_chance_test_judges_the_merge_that_was_built(tmp_path):
    import os
    import pytest
    from test_consensus import _picks, _run
    from workbench.associate import load_picks
    from workbench.merge import picks_for
    st, co, path = _picks(tmp_path)
    s, out = _run(tmp_path, "m", st, co, path, write_merged=True, merged_pickers=["PhaseNet", "VolPick"])
    df = load_picks(str(path))
    mine = picks_for(df, "MERGED_PhaseNet+VolPick", s)
    built = pd.read_csv(out / "cat" / "catalogues" / "MERGED_PhaseNet+VolPick" / "merge_sources.csv")
    assert len(mine) == len(built), "the same arrivals as Build events"
    assert len(picks_for(df, "EQT", s)) == (df["model"] == "EQT").sum()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    win = MainWindow()
    ev = win.events_page
    ev.source.addItem("run", str(path))
    ev.source.setCurrentIndex(ev.source.count() - 1)
    ev._source_changed()
    ev.project = type("P", (), {"settings": {}, "save": lambda self: None})()
    ev.write_merged.setChecked(True)
    ev.merge_boxes["EQT"].setChecked(False)
    ev._edited()
    items = [ev.chance_model.itemData(i) for i in range(ev.chance_model.count())]
    assert "MERGED_PhaseNet+VolPick" in items and items.count("MERGED_PhaseNet+VolPick") == 1
    ev.write_merged.setChecked(False)
    ev._edited()
    assert not any(str(ev.chance_model.itemData(i)).startswith("MERGED_") for i in range(ev.chance_model.count()))
    ev.project = None
    win.close()
    app.processEvents()


def test_choosing_the_merge_for_the_chance_test_survives_saving(tmp_path):
    """1.0.6: Run saved the settings first, which rebuilt the list and fell back to the first picker."""
    import os
    import pytest
    from test_consensus import _picks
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
    ev.project = type("P", (), {"settings": {}, "save": lambda self: None})()
    ev.write_merged.setChecked(True)
    ev._edited()
    i = ev.chance_model.findData("MERGED_EQT+PhaseNet+VolPick")
    assert i >= 0
    ev.chance_model.setCurrentIndex(i)
    ev._edited()                                   # what Run does first
    assert ev.chance_model.currentData() == "MERGED_EQT+PhaseNet+VolPick"
    ev.project = None
    win.close()
    app.processEvents()


def test_the_merge_is_fast_and_the_same_as_the_simple_rule():
    """1.0.7: only the neighbours in time are compared (kept picks are more than tol apart), giving exactly the
    result of comparing with every kept pick, in n log n instead of n squared."""
    import time
    import numpy as np
    from workbench.merge import merge_picks
    rng = np.random.default_rng(3)

    def picks(n, stations, span):
        t = rng.uniform(0, span, n)
        t[: n // 20] = np.round(t[: n // 20])                     # exact ties of time and of distance
        t[n // 20: n // 10] = t[: n // 20] + 0.5
        return pd.DataFrame({"model": rng.choice(["PhaseNet", "EQT"], n),
                             "station": rng.choice([f"S{i}" for i in range(stations)], n),
                             "phase": rng.choice(["P", "S"], n), "epoch": t,
                             "confidence": np.round(rng.uniform(0.3, 0.99, n), 2)})

    def simple(d, tol):                                            # the definition, written plainly
        keep = []
        for _, g in d.groupby(["station", "phase"]):
            order = g.sort_values(["confidence", "epoch"], ascending=[False, True])
            kept = []
            for i, t in zip(order.index, order["epoch"]):
                if not any(abs(t - u) <= tol for u in kept):
                    kept.append(t)
                    keep.append(i)
        return sorted(keep)
    d = picks(3000, 4, 86400)
    keep, _, _ = merge_picks(d, 1.0, "confidence", {})
    assert sorted(keep) == simple(d, 1.0)
    big = picks(300000, 30, 86400 * 67)
    t0 = time.monotonic()
    merge_picks(big, 1.0, "confidence", {})
    assert time.monotonic() - t0 < 15, "300,000 picks merge in seconds, not minutes"


def test_pyocto_can_locate_the_merged_picks(tmp_path):
    """1.0.9: the Locate page offers the merged picks, merged exactly as Build events merges them."""
    from types import SimpleNamespace
    from test_consensus import _picks
    from workbench.associate import AssocSettings, load_picks
    from workbench.locate import load_source_picks, source_label
    from workbench.merge import picks_for
    st, co, path = _picks(tmp_path)
    ev = AssocSettings(dedup_s=1.0, merge_rule="confidence")
    project = SimpleNamespace(dir=tmp_path, settings={"events": ev.to_json()})
    src = f"merged:{path}|EQT+PhaseNet+VolPick"
    got = load_source_picks(project, src)
    want = picks_for(load_picks(str(path)), "MERGED_EQT+PhaseNet+VolPick", ev)
    assert len(got) == len(want) and set(got.columns) == {"station", "phase", "time", "probability"}
    assert source_label(src) == "MERGED_EQT+PhaseNet+VolPick"
    from workbench.gui.locate_page import sources
    proj = SimpleNamespace(dir=tmp_path / "proj")
    (proj.dir / "02_picks" / "run").mkdir(parents=True)
    import shutil
    shutil.copy(path, proj.dir / "02_picks" / "run" / "all_picks.csv")
    labels = [lab for lab, _ in sources(proj)]
    assert any(lab.startswith("Merged picks, EQT+PhaseNet+VolPick") for lab in labels), labels
