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


def test_the_onset_snaps_to_the_true_arrival():
    import numpy as np
    rng = np.random.default_rng(1)
    t = np.arange(0, 20, 0.01)
    x = rng.normal(0, 0.1, len(t))
    on = t >= 12.34
    x[on] += np.sin(2 * np.pi * 6 * (t[on] - 12.34)) * np.exp(-(t[on] - 12.34) / 3)
    assert abs(R.aic_onset(t, x, 12.9, half=1.0) - 12.34) < 0.05, "a click 0.56 s late snaps back"
    assert abs(R.aic_onset(t, x, 11.8, half=1.0) - 12.34) < 0.05, "and a click early snaps forward"
    assert R.aic_onset(t[:10], x[:10], 0.05) == 0.05, "too short a window: the guess is kept"


def test_reviewing_an_event_on_the_waveforms_page(tmp_path, monkeypatch):
    import os
    from types import SimpleNamespace
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.catalogue import Catalogue
    from workbench.gui.main_window import MainWindow
    eid = "20260922024949"
    picks = _event(_clean() + [("RUS", "P", 10.2), ("RUS", "S", 15.6), ("MTV2", "P", -1.0)], eid=eid)
    d = tmp_path / "03_events"
    d.mkdir()
    picks.assign(arrival_UTC=[R._utc(t) for t in picks["epoch"]], origin_UTC=R._utc(T0 + 12), phase_index=1,
                 confidence=0.5, type="local")[["event_id", "origin_UTC", "station", "phase", "phase_index",
                                                "arrival_UTC", "confidence", "type"]].to_csv(d / "catalogue_PhaseNet.csv",
                                                                                              index=False)
    pd.DataFrame([{"event_id": eid, "origin_UTC": R._utc(T0 + 12), "n_stations": 8, "n_phases": 15,
                   "nearest_station": "MTV", "nearest_SP_s": 3.1, "approx_dist_km": 25.0, "type": "local"}]).to_csv(
        d / "events_PhaseNet.csv", index=False)
    win = MainWindow()
    wp = win.waveforms_page
    monkeypatch.setattr(wp, "load", lambda: None)
    wp.project = SimpleNamespace(dir=tmp_path, settings={}, save=lambda: None)
    ev = pd.DataFrame([{"event_id": eid, "time": T0 + 12, "type": "local", "n_stations": 8}])
    wp.show_event(Catalogue("test", ev, picks, False, str(d / "events_PhaseNet.csv")), eid, [eid])
    wp.click_at("MTV2", T0 - 1.0)
    assert wp.review_action("delete") is None and "Give your name" in wp.review_status.text()
    wp.reviewer.setText("J. Oseni")
    wp._save_reviewer()
    assert wp.project.settings["review"]["reviewer"] == "J. Oseni"
    assert wp.click_at("MTV2", T0 - 0.9) == ("MTV2", "P", T0 - 1.0)
    assert "nearest other P pick" in wp.reason.text(), "the flag's reason is filled in"
    assert wp.review_action("delete") == "delete"
    assert "MTV2" not in set(wp._event_picks()["station"]) and "MTV2" in set(wp._faded["station"])
    wp.click_at("RUS", T0 + 10.3)
    wp.review_action("move")
    wp.click_at("RUS", T0 + 13.0)
    rus = wp._event_picks()
    assert abs(rus[(rus.station == "RUS") & (rus.phase == "P")]["epoch"].iloc[0] - (T0 + 13.0)) < 0.01
    wp.review_action("add_S")
    wp.click_at("ASA", T0 + 19.8)
    assert ((wp._event_picks().station == "ASA") & (wp._event_picks().phase == "S")).sum() == 2
    wp.click_at("GRL", T0 + 20.8)
    wp.review_action("phase")
    edits = R.load_edits(tmp_path, "PhaseNet")
    assert list(edits["action"]) == ["delete", "move", "add", "phase"] and set(edits["reviewer"]) == {"J. Oseni"}
    assert edits.iloc[0]["reason"].startswith("P is") and edits.iloc[1]["method"] == "by hand"
    wp._undo()
    assert list(R.load_edits(tmp_path, "PhaseNet")["action"]) == ["delete", "move", "add"]
    s = wp._write()
    assert s["applied"] == 3 and (d / "events_REVIEWED_PhaseNet.csv").exists()
    labels = [wp.ev_cat.itemText(i) for i in range(wp.ev_cat.count())]
    assert any("REVIEWED_PhaseNet" in x for x in labels)
    wp.project = None
    win.close()
    app.processEvents()


def test_a_click_on_the_plot_reaches_the_right_trace(monkeypatch):
    import os
    from types import SimpleNamespace
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    win = MainWindow()
    wp = win.waveforms_page
    wp._ax = wp.fig.figure.add_subplot(111)
    wp._row_y, wp._t0 = {"MGF22": 2, "MGF24": 1, "MTV": 0}, T0
    got = []
    monkeypatch.setattr(wp, "click_at", lambda sta, t: got.append((sta, round(t - T0, 2))))
    wp._clicked(SimpleNamespace(inaxes=wp._ax, xdata=26.4, ydata=1.2))
    wp._clicked(SimpleNamespace(inaxes=wp._ax, xdata=26.4, ydata=3.9))      # above every trace: ignored
    assert got == [("MGF24", 26.4)]
    tb = getattr(wp.fig, "toolbar", None)
    if tb is not None:
        tb.zoom()                                                            # the zoom tool keeps its clicks
        wp._clicked(SimpleNamespace(inaxes=wp._ax, xdata=10.0, ydata=0.0))
        tb.zoom()
        assert got == [("MGF24", 26.4)]
    win.close()
    app.processEvents()


def test_the_recheck_gives_build_events_verdicts():
    from test_pipeline import _ring
    from workbench import synthetic as SY
    from workbench.associate import AssocSettings, coords_from
    from workbench.derive import REFERENCE, REFERENCE_NAME, resolve
    co = coords_from(_ring(30.0, 8))
    tp, _ = SY.generate(co, REFERENCE, SY.SyntheticSpec(days=1, e_p=0, e_sp=0, detect_p=1, detect_s=1,
                                                        noise_per_station_day=0, seed=3))
    ev = tp[tp.truth == tp[tp.truth >= 0].truth.iloc[0]].copy()
    s, _ = resolve(AssocSettings(window_mode="array"), REFERENCE, REFERENCE_NAME, co, set(ev.station))
    good = R.recheck_event(ev, s, REFERENCE, co)
    assert good["wadati"] == "consistent" and good["hypocentre"] == "consistent"
    bad = ev.copy()
    i = bad.index[bad.phase == "P"][0]
    bad.loc[i, "epoch"] += 4.0
    b = R.recheck_event(bad, s, REFERENCE, co, good["ctx"])
    assert b["wadati"] != "consistent" and bad.loc[i, "station"] in b["hypocentre"], "the damaged pick is named"
    n = R.recheck_event(ev, s, REFERENCE, None)
    assert n["hypocentre"].startswith("not checked: 0 of the event's stations have coordinates")


def test_reviewed_catalogues_are_compared_beside_their_originals(tmp_path):
    import os
    from types import SimpleNamespace
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.benchmark import catalogue_candidate
    from workbench.gui.main_window import MainWindow
    d = tmp_path / "03_events"
    d.mkdir()
    picks = _event(_clean())
    rows = picks.assign(arrival_UTC=[R._utc(t) for t in picks["epoch"]], confidence=0.5)[
        ["event_id", "station", "phase", "arrival_UTC", "confidence"]]
    rows.to_csv(d / "catalogue_MERGED_EQT+PhaseNet_HQ.csv", index=False)
    rows.iloc[:-1].to_csv(d / "catalogue_REVIEWED_MERGED_EQT+PhaseNet_HQ.csv", index=False)
    win = MainWindow()
    win.project = SimpleNamespace(dir=tmp_path, settings={}, save=lambda: None)
    panel = win.agreement_page.compare
    panel.refresh()
    assert "MERGED_EQT+PhaseNet_HQ (before review)" in panel.cat_boxes and "REVIEWED_MERGED_EQT+PhaseNet_HQ" in panel.cat_boxes
    p, events = catalogue_candidate(panel.cat_boxes["REVIEWED_MERGED_EQT+PhaseNet_HQ"][1], "REVIEWED")
    assert len(p) == len(rows) - 1 and len(events) == 1
    win.project = None
    win.close()
    app.processEvents()
