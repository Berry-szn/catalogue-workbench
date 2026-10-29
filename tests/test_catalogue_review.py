"""1.1: rule-based flags per pick, and edits kept apart from the catalogue (the cases of the Mutnovsky screenshots)."""

import pandas as pd
import pytest

from workbench import catalogue_review as R

T0 = 1790000000.0


def _event(rows, eid="E1"):
    return pd.DataFrame([{"event_id": eid, "station": s, "phase": ph, "epoch": T0 + t} for s, ph, t in rows])


def _clean():
    # P times and S minus P growing together: one source, no flag
    return [(s, "P", p) for s, p, _ in BASE] + [(s, "S", p + sp) for s, p, sp in BASE]


BASE = [("MTV", 14.5, 3.1), ("MGF07", 15.1, 3.2), ("MGF15", 15.2, 3.3), ("MGF18", 15.6, 3.4), ("GRL", 16.9, 3.9),
        ("ASA", 16.0, 3.6)]


def test_a_clean_event_has_no_flags():
    assert R.flags_for_event(_event(_clean())) == []


def test_an_early_p_with_a_large_s_minus_p_is_flagged():
    rows = _clean() + [("RUS", "P", 10.2), ("RUS", "S", 15.6)]          # image 1: earliest P, S minus P 5.4 s
    f = [x for x in R.flags_for_event(_event(rows)) if x["station"] == "RUS"]
    assert any(x["rule"] == "order" and x["phase"] == "P" and "earlier" in x["text"] for x in f)


def test_a_glitch_far_before_the_event_is_flagged_sure():
    rows = _clean() + [("MTV2", "P", -1.0)]                              # image 2: 15 s before the rest
    f = [x for x in R.flags_for_event(_event(rows)) if x["station"] == "MTV2"]
    assert f and f[0]["rule"] == "far" and f[0]["severity"] == "sure"


def test_an_s_far_too_early_for_a_regional_event_is_flagged():
    reg = [(s, "P", p) for s, p, _ in BASE] + [(s, "S", p + 12.8 + 0.2 * i) for i, (s, p, _) in enumerate(BASE)]
    rows = reg + [("GRLX", "P", 16.5), ("GRLX", "S", 19.6)]              # image 3: S minus P 3 s in a 12.8 s event
    f = [x for x in R.flags_for_event(_event(rows)) if x["station"] == "GRLX"]
    assert any(x["phase"] == "S" and x["rule"] in ("line", "sp") for x in f)


def test_edits_are_kept_apart_and_survive_new_event_ids(tmp_path):
    proj = tmp_path
    ev = _event(_clean() + [("RUS", "P", 10.2), ("RUS", "S", 15.6), ("MTV2", "P", -1.0)])
    with pytest.raises(ValueError):
        R.record_edit(proj, "PhaseNet", "delete", "", "glitch", "E1", "MTV2", "P", old=T0 - 1.0)
    R.record_edit(proj, "PhaseNet", "delete", "J. Oseni", "glitch before the event", "E1", "MTV2", "P", old=T0 - 1.0)
    R.record_edit(proj, "PhaseNet", "move", "J. Oseni", "P on noise", "E1", "RUS", "P", old=T0 + 10.2, new=T0 + 13.0,
                  method="onset refinement, 2 s window")
    R.record_edit(proj, "PhaseNet", "add", "J. Oseni", "weak S missed", "E1", "ASA2", "S", new=T0 + 20.0)
    R.record_edit(proj, "PhaseNet", "phase", "J. Oseni", "really a later P", "E1", "GRL", "S", old=T0 + 20.8,
                  new_phase="P")
    R.record_edit(proj, "PhaseNet", "delete", "J. Oseni", "a mistake", "E1", "MGF07", "P", old=T0 + 15.1)
    assert R.undo_last(proj, "PhaseNet")["station"] == "MGF07"
    edits = R.load_edits(proj, "PhaseNet")
    assert len(edits) == 4 and set(edits["reviewer"]) == {"J. Oseni"}
    rebuilt = ev.assign(event_id="20260922001507")                      # the events built again: a new id
    out, applied, unmatched = R.apply_edits(rebuilt, edits)
    assert applied == 4 and not unmatched
    assert "MTV2" not in set(out["station"]) and "MGF07" in set(out["station"])
    assert abs(out[(out.station == "RUS") & (out.phase == "P")]["epoch"].iloc[0] - (T0 + 13.0)) < 0.01
    assert ((out.station == "ASA2") & (out.phase == "S")).any()
    assert (out[(out.station == "GRL")]["phase"] == "P").all()
    gone = R.record_edit(proj, "PhaseNet", "move", "J. Oseni", "x", "E1", "NOPE", "P", old=T0, new=T0 + 1)
    _, _, unmatched = R.apply_edits(rebuilt, R.load_edits(proj, "PhaseNet"))
    assert len(unmatched) == 1 and unmatched[0]["station"] == gone["station"], "listed, never dropped silently"


def test_the_reviewed_catalogue_loads_like_any_other(tmp_path):
    from types import SimpleNamespace
    from workbench import catalogue as C
    d = tmp_path / "03_events"
    d.mkdir()
    ev = _event(_clean() + [("MTV2", "P", -1.0)])
    ev["arrival_UTC"] = [R._utc(t) for t in ev["epoch"]]
    ev.assign(origin_UTC=R._utc(T0 + 12), phase_index=1, confidence=0.5, type="local")[
        ["event_id", "origin_UTC", "station", "phase", "phase_index", "arrival_UTC", "confidence", "type"]].to_csv(
        d / "catalogue_PhaseNet.csv", index=False)
    pd.DataFrame([{"event_id": "E1", "origin_UTC": R._utc(T0 + 12), "n_stations": 7, "n_phases": 13,
                   "nearest_station": "MTV", "nearest_SP_s": 3.1, "approx_dist_km": 25.0, "type": "local"}]).to_csv(
        d / "events_PhaseNet.csv", index=False)
    R.record_edit(tmp_path, "PhaseNet", "delete", "J. Oseni", "glitch", "E1", "MTV2", "P", old=T0 - 1.0)
    s = R.write_reviewed(tmp_path, "PhaseNet")
    assert s["applied"] == 1 and s["events_kept"] == 1
    labels = [a for a in C.available(SimpleNamespace(dir=tmp_path))]
    rev = [a for a in labels if "REVIEWED_PhaseNet" in a[0]]
    assert rev, labels
    cat = C.load(*rev[0])
    assert "MTV2" not in set(cat.picks["station"]) and int(cat.events.iloc[0]["n_stations"]) == 6
    assert (tmp_path / "06_review" / "PhaseNet" / "README.md").exists()


def test_the_waveforms_page_shows_the_flags(monkeypatch):
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.catalogue import Catalogue
    from workbench.gui.main_window import MainWindow
    win = MainWindow()
    wp = win.waveforms_page
    monkeypatch.setattr(wp, "load", lambda: None)
    picks = _event(_clean() + [("MTV2", "P", -1.0)], eid="20260922024949")
    ev = pd.DataFrame([{"event_id": "20260922024949", "time": T0 + 12, "type": "local", "n_stations": 7}])
    wp.show_event(Catalogue("test", ev, picks, False, ""), "20260922024949", ["20260922024949"])
    text = wp.flag_note.text()
    assert "MTV2 P" in text and "nearest other P pick" in text and "sure" in text
    assert "P limit is not checked" in text, "no coordinates: said plainly"
    assert wp._flag_of("MTV2", "P", T0 - 1.0) is not None and wp._flag_of("MTV", "P", T0 + 14.5) is None
    win.close()
    app.processEvents()
