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
