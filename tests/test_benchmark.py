"""Automatic against manual picks: readers, pick scores, measured margins and event matching, with known answers."""

import numpy as np
import pandas as pd
import pytest

from workbench import benchmark as B

SSD = """#SSDREPORT=20240730000908.ssd\r
#EARTHQUAKE [Origin Time] 2024.07.30 00:09:8.1410\r
#EARTHQUAKE [Latitude]\t52.8806N\r
#EARTHQUAKE [Longitude]\t157.8477E\r
#EARTHQUAKE [Delta Error] 3.93675\r
#EARTHQUAKE [Depth]\t  1.417\r
#EARTHQUAKE [Depth Error] 0.974571\r
#CHANNEL BSP14 XX 00-HHE -9999 8 " [x]##02 52.8615,157.818,385,0"\r
#ARRIVAL [Phase]\tS\r
#ARRIVAL [Time]\t2024.07.30 00:09:9.7654\r
#CHANNEL BSP14 XX 00-HHZ -9999 8 " [x]##02 52.8615,157.818,385,0"\r
#ARRIVAL [Phase]\tP\r
#ARRIVAL [Time]\t2024.07.30 00:09:8.7925\r
#CHANNEL BSP18 XX 00-HHZ -9999 8 " [x]##02 52.8642,157.833,429,0"\r
#ARRIVAL [Phase]\tq\r
#ARRIVAL [Time]\t2024.07.30 00:09:8.8465\r
"""
PKS = """#TBSP14 00-HHZ XX P ? e 202407300009087924 28.124 1! [x]\r
#GBSP14 00-HHZ XX P ? e 202407300009087924 28.124 1 52.8615 157.818 385! [x]\r
#TBSP22 00-HHZ XX P ? e 202407300009088945 43.7148 1! [x]\r
"""


def test_readers_merge_and_set_aside(tmp_path):
    (tmp_path / "20240730000908.ssd").write_text(SSD, encoding="utf-8")
    (tmp_path / "20240730000908.pks").write_text(PKS, encoding="utf-8")
    ev, notes = B.read_manual(str(tmp_path))
    assert len(ev) == 1
    e = ev[0]
    assert e["lat"] == pytest.approx(52.8806) and e["lon"] == pytest.approx(157.8477) and e["depth"] == pytest.approx(1.417)
    assert e["epicentre_error_km"] == pytest.approx(3.93675) and e["depth_error_km"] == pytest.approx(0.974571)
    assert e["origin"] == pytest.approx(pd.Timestamp("2024-07-30T00:09:08.141", tz="UTC").timestamp())
    got = sorted((s, p, round(t - e["origin"], 3)) for s, p, t in e["picks"])
    assert got == [("BSP14", "P", 0.651), ("BSP14", "S", 1.624), ("BSP22", "P", 0.753)], "merged, no duplicates"
    assert any("set aside" in n for n in notes)


def _manual(n_ev=60, n_sta=8, t0=1.7e9):
    rng = np.random.default_rng(0)
    ev = []
    for k in range(n_ev):
        base = t0 + 600 * k
        picks = []
        for i in range(n_sta):
            tp = base + rng.uniform(0, 2)
            picks += [(f"S{i}", "P", tp), (f"S{i}", "S", tp + rng.uniform(1, 3))]
        ev.append({"event": f"E{k}", "origin": base, "lat": None, "lon": None, "depth": None, "picks": picks})
    return ev


def _auto(manual, sigma=0.0, offsets=None, extra=0):
    rng = np.random.default_rng(1)
    rows = []
    for e in manual:
        for j, (s, ph, t) in enumerate(e["picks"]):
            off = offsets[j % len(offsets)] if offsets else rng.normal(0, sigma)
            rows.append(("X", s, ph, t + off, 0.8))
        for _ in range(extra):
            rows.append(("X", e["picks"][0][0], "P", e["picks"][0][2] + 1.5, 0.4))
    return pd.DataFrame(rows, columns=["model", "station", "phase", "epoch", "confidence"])


def test_pick_scores_are_exact():
    man = _manual(n_ev=10, n_sta=4)
    auto = _auto(man, offsets=[0.05, 0.3, 2.0, 0.05], extra=1)
    table, scores = B.compare_picks(man, auto, window_s=3.0)
    sc = scores.set_index("tolerance_s")
    n = 10 * 8
    assert sc.loc[0.1, "matched"] == n // 2 and sc.loc[0.5, "matched"] == 3 * n // 4 and sc.loc[1.0, "matched"] == 3 * n // 4
    assert sc.loc[0.5, "recall"] == pytest.approx(0.75)
    assert sc.loc[0.5, "precision"] == pytest.approx(60 / sc.loc[0.5, "automatic_picks_in_windows"], abs=1e-3)


def test_margins_recover_a_known_pick_error():
    man = _manual()
    table, _ = B.compare_picks(man, _auto(man, sigma=0.1), window_s=3.0)
    mg = B.measured_margins(table, 1.0)
    want = 1.96 * np.sqrt(2) * 0.1
    assert mg["e_p_empirical"] == pytest.approx(want, rel=0.15) and mg["e_p_gaussian"] == pytest.approx(want, rel=0.15)
    assert mg["e_sp_empirical"] == pytest.approx(1.96 * np.sqrt(2) * 0.1 * np.sqrt(2), rel=0.15), "S minus P adds two errors"


def test_events_match_by_shared_picks():
    man = _manual(n_ev=5, n_sta=6)
    auto = [{"_picks": [(s, p, t + 0.02, 0.8) for s, p, t in e["picks"]], "origin": e["origin"], "event_id": f"A{k}"}
            for k, e in enumerate(man)]
    table, counts = B.compare_events(man, auto, tol=1.0)
    assert counts["found"] == 5
    far = [{"_picks": [(s, p, t + 30, 0.8) for s, p, t in e["picks"]], "origin": e["origin"] + 30} for e in man]
    assert B.compare_events(man, far, tol=1.0)[1]["found"] == 0


def test_a_whole_run_writes_its_files(tmp_path):
    from test_pipeline import _ring
    from workbench import synthetic as SY
    from workbench.associate import AssocSettings, coords_from
    from workbench.derive import REFERENCE, REFERENCE_NAME, resolve
    co = coords_from(_ring(30.0, 8))
    truth_spec = SY.SyntheticSpec(days=1, e_p=0, e_sp=0, detect_p=1, detect_s=1, noise_per_station_day=0, seed=9)
    true_picks, ev = SY.generate(co, REFERENCE, truth_spec)
    manual_csv = tmp_path / "manual.csv"
    t = true_picks.rename(columns={"truth": "event_id"})
    t[t.event_id >= 0][["event_id", "station", "phase", "time_UTC"]].to_csv(manual_csv, index=False)
    # The automatic picks are the same true picks with known errors, some missed, plus noise.
    rng = np.random.default_rng(2)
    sig_p, sig_s = SY.SyntheticSpec().sigmas()
    auto = true_picks.copy()
    auto["epoch"] = auto["epoch"] + np.where(auto["phase"] == "P", rng.normal(0, sig_p, len(auto)),
                                             rng.normal(0, sig_s, len(auto)))
    auto = auto[rng.random(len(auto)) < 0.9]
    noise = pd.DataFrame({"model": "Synthetic", "station": rng.choice(sorted(co), 300), "phase": "P",
                          "epoch": rng.uniform(auto.epoch.min(), auto.epoch.max(), 300), "confidence": 0.4})
    auto = pd.concat([auto, noise], ignore_index=True)
    auto["trace_id"] = "SY." + auto["station"] + "."
    auto["time_UTC"] = pd.to_datetime(auto["epoch"], unit="s", utc=True).dt.strftime("%Y-%m-%dT%H:%M:%S.%f")
    s, _ = resolve(AssocSettings(window_mode="array"), REFERENCE, REFERENCE_NAME, co, set(auto.station))
    pick_file = tmp_path / "auto.csv"
    auto[["model", "station", "trace_id", "phase", "time_UTC", "confidence"]].to_csv(pick_file, index=False)
    res, manual, notes = B.run_benchmark(tmp_path / "bench", [str(manual_csv)], auto, s, co, REFERENCE,
                                         pick_path=str(pick_file), model_name="ak135")
    readme = (tmp_path / "bench" / "README.md").read_text(encoding="utf-8")
    assert "## Inputs" in readme and "SHA-256" in readme and f"Catalogue Workbench {__import__('workbench').__version__}" in readme and "ak135" in readme
    for f in ("pick_scores.csv", "pick_residuals.csv", "residual_summary.csv", "measured_margins.csv", "events.csv", "README.md"):
        assert (tmp_path / "bench" / f).exists(), f
    r = res["Synthetic"]
    assert r["events"]["found"] >= 0.8 * r["events"]["manual_events"]
    assert r["margins"]["e_p_empirical"] == pytest.approx(SY.SyntheticSpec().e_p, rel=0.35), "the known margin comes back"


def test_the_dialog_measures_and_applies_margins_only_when_chosen(tmp_path, monkeypatch):
    import os
    import time
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from test_pipeline import _ring
    from workbench import synthetic as SY
    from workbench.associate import coords_from
    from workbench.derive import REFERENCE
    from workbench.gui.main_window import MainWindow
    st = _ring(30.0, 8)
    co = coords_from(st)
    true_picks, _ = SY.generate(co, REFERENCE, SY.SyntheticSpec(days=1, e_p=0, e_sp=0, detect_p=1, detect_s=1,
                                                                 noise_per_station_day=0, seed=11))
    t = true_picks.rename(columns={"truth": "event_id"})
    t[t.event_id >= 0][["event_id", "station", "phase", "time_UTC"]].to_csv(tmp_path / "manual.csv", index=False)
    rng = np.random.default_rng(3)
    auto = true_picks.copy()
    auto["epoch"] += rng.normal(0, 0.1, len(auto))
    auto["time_UTC"] = pd.to_datetime(auto["epoch"], unit="s", utc=True).dt.strftime("%Y-%m-%dT%H:%M:%S.%f")
    data = tmp_path / "data"
    data.mkdir()
    st.to_csv(tmp_path / "stations.csv", index=False)
    win = MainWindow()
    win.open_folder(str(data), out=str(tmp_path / "results"), station_file=str(tmp_path / "stations.csv"))
    while win.busy():
        app.processEvents()
        time.sleep(0.02)
    run = win.project.dir / "02_picks" / "Synthetic0.3"
    run.mkdir(parents=True)
    auto[["model", "station", "trace_id", "phase", "time_UTC", "confidence"]].to_csv(run / "all_picks.csv", index=False)
    win.events_page.refresh()
    ev = win.events_page
    ev.e_p.setValue(0.5)
    app.processEvents()
    assert ev.settings.margin_source == "typed on the Events page"
    dlg = win.open_benchmark()
    dlg.paths.setText(str(tmp_path / "manual.csv"))
    dlg.start()
    while win.busy():
        app.processEvents()
        time.sleep(0.02)
    for _ in range(10):
        app.processEvents()
    assert "Comparison with manual picks" in dlg.report.toPlainText() and dlg.use_btn.isEnabled()
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", staticmethod(lambda *a, **k: QtWidgets.QMessageBox.Yes))
    mg = dlg.results["Synthetic"]["margins"]
    shared = ev.e_p.value()
    dlg.apply_to.setCurrentIndex(dlg.apply_to.findData("picker"))
    dlg.use_margins()
    assert ev.e_p.value() == shared, "for this picker only: the shared margin is left alone"
    assert ev.settings.picker_margins["Synthetic"][0] == pytest.approx(mg["e_p_empirical"])
    dlg.apply_to.setCurrentIndex(dlg.apply_to.findData("all"))
    dlg.use_margins()
    assert ev.e_p.value() == pytest.approx(mg["e_p_empirical"], abs=0.01)
    assert ev.settings.margin_source.startswith("measured from") and "Synthetic" in ev.settings.margin_source
    assert win.project.settings["events"]["margin_source"].startswith("measured from")
    win.close()


def test_stations_without_automatic_picks_are_not_misses():
    man = _manual(n_ev=6, n_sta=4)
    auto = _auto(man, offsets=[0.02])
    auto = auto[auto.station != "S3"]
    table, scores = B.compare_picks(man, auto, window_s=3.0)
    sc = scores.set_index("tolerance_s")
    assert sc.loc[0.5, "recall"] == pytest.approx(1.0), "the picker had nothing at S3, so S3 is not its miss"
    assert sc.loc[0.5, "manual_picks_at_stations_without_automatic_picks"] == 6 * 2


def test_mismatched_station_codes_stop_with_a_reason(tmp_path):
    from workbench.associate import AssocSettings
    man = _manual(n_ev=2, n_sta=3)
    pd.DataFrame([{"event_id": e["event"], "station": s, "phase": p,
                   "time_UTC": pd.Timestamp(t, unit="s", tz="UTC").isoformat()}
                  for e in man for s, p, t in e["picks"]]).to_csv(tmp_path / "m.csv", index=False)
    auto = _auto(man, offsets=[0.0])
    auto["station"] = "XX." + auto["station"]
    with pytest.raises(ValueError, match="written the same way"):
        B.run_benchmark(tmp_path / "b", [str(tmp_path / "m.csv")], auto, AssocSettings(), {}, {"depth": [0.0], "vp": [6.0], "vs": [3.5]})


def test_catalogues_are_judged_on_their_own_events_and_pickers_do_not_change(tmp_path):
    from test_pipeline import _ring
    from workbench import synthetic as SY
    from workbench.associate import AssocSettings, coords_from, run_all
    from workbench.derive import REFERENCE, REFERENCE_NAME, resolve
    co = coords_from(_ring(30.0, 8))
    true_picks, _ = SY.generate(co, REFERENCE, SY.SyntheticSpec(days=1, e_p=0, e_sp=0, detect_p=1, detect_s=1,
                                                                noise_per_station_day=0, seed=9))
    manual_csv = tmp_path / "manual.csv"
    t = true_picks.rename(columns={"truth": "event_id"})
    t[t.event_id >= 0][["event_id", "station", "phase", "time_UTC"]].to_csv(manual_csv, index=False)
    rng = np.random.default_rng(2)
    auto = true_picks.copy()
    auto["epoch"] = auto["epoch"] + rng.normal(0, 0.05, len(auto))
    auto = auto[rng.random(len(auto)) < 0.9]
    auto["trace_id"] = "SY." + auto["station"] + "."
    auto["time_UTC"] = pd.to_datetime(auto["epoch"], unit="s", utc=True).dt.strftime("%Y-%m-%dT%H:%M:%S.%f")
    s, _ = resolve(AssocSettings(window_mode="array"), REFERENCE, REFERENCE_NAME, co, set(auto.station))
    pick_file = tmp_path / "auto.csv"
    auto[["model", "station", "trace_id", "phase", "time_UTC", "confidence"]].to_csv(pick_file, index=False)
    run_all(str(pick_file), str(tmp_path / "ev"), s, coords=co, catalogue_dir=str(tmp_path / "cat"))
    plain, _, _ = B.run_benchmark(tmp_path / "b1", [str(manual_csv)], auto, s, co, REFERENCE)
    both, manual, _ = B.run_benchmark(tmp_path / "b2", [str(manual_csv)], auto, s, co, REFERENCE,
                                      catalogues={"Synthetic": str(tmp_path / "cat" / "catalogues" / "Synthetic")})
    pd.testing.assert_frame_equal(plain["Synthetic"]["scores"], both["Synthetic"]["scores"])
    assert plain["Synthetic"]["events"]["found"] == both["Synthetic"]["events"]["found"]
    c = both["Synthetic catalogue"]
    assert c["kind"] == "catalogue" and 0 < c["events"]["found"] <= len(manual)
    assert {"automatic_events_on_manual_days", "not_in_manual_list"} <= set(c["events"])
    found = c["event_table"][c["event_table"]["found"]]
    assert (found["automatic_stations"] >= 1).all() and found["first_P_UTC"].notna().all()
    for f in ("precision_recall.png", "timing_differences.png", "events_found.png", "stations_per_event.png"):
        assert (tmp_path / "b2" / f).exists(), f
    readme = (tmp_path / "b2" / "README.md").read_text(encoding="utf-8")
    assert "## Synthetic catalogue" in readme and "not in the manual list" in readme and "judged on its own events" in readme
