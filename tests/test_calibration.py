"""Station terms, P-limit break diagnosis and the model search, with known answers."""

import pytest

from test_pipeline import _ring
from workbench import calibration as CA
from workbench import synthetic as SY
from workbench.associate import AssocSettings, coords_from
from workbench.derive import resolve

K = 1.73
BASE = {"depth": [0.0, 4.0, 20.0, 35.0], "vp": [3.4, 5.5, 6.5, 8.0], "vs": [3.4 / K, 5.5 / K, 6.5 / K, 8.0 / K]}


def _manual_from(model, co, delay=None, days=0.5, seed=21, e_p=0.05, e_sp=0.08):
    """Located 'manual' events made in a known model: truth picks with small errors, plus any station delays."""
    picks, truth = SY.generate(co, model, SY.SyntheticSpec(days=days, events_per_day=60, noise_per_station_day=0,
                                                           detect_p=1, detect_s=1, e_p=e_p, e_sp=e_sp, seed=seed))
    delay = delay or {}
    out = []
    for r in truth.itertuples(index=False):
        g = picks[picks.truth == r.event_id]
        out.append({"event": f"E{r.event_id}", "origin": r.origin, "lat": r.lat, "lon": r.lon, "depth": r.depth_km,
                    "picks": [(a, b, float(c) + delay.get(a, 0.0)) for a, b, c in zip(g.station, g.phase, g.epoch)]})
    return out


def test_a_station_delay_becomes_its_term():
    co = coords_from(_ring(20.0, 8))
    late = sorted(co)[2]
    manual = _manual_from(BASE, co, delay={late: 0.3})
    terms = CA.station_terms(CA.residuals(manual, co, BASE)).set_index(["station", "phase"])
    assert terms.loc[(late, "P"), "term_s"] == pytest.approx(0.3, abs=0.05) and terms.loc[(late, "P"), "significant"]
    others = terms.drop(index=[(late, "P"), (late, "S")])
    assert (others["term_s"].abs() < 0.1).all()


def test_one_late_station_dominates_the_breaks():
    co = coords_from(_ring(20.0, 8))
    s, _ = resolve(AssocSettings(window_mode="array"), BASE, "base", co)
    late = sorted(co)[5]
    events = [{"_picks": [(a, b, c + (2.0 if a == late and b == "P" else 0.0), 0.9) for a, b, c in m["picks"]]}
              for m in _manual_from(BASE, co, days=0.3)]
    table, counts = CA.p_limit_breaks(events, co, s)
    assert counts["events_breaking"] > 0 and table.iloc[0]["station"] == late
    assert table.iloc[0]["share_of_breaking_pairs"] > 0.4


def test_the_search_recovers_a_slower_top_layer():
    co = coords_from(_ring(20.0, 8))
    true = CA._variant(BASE, top=0.8)
    manual = _manual_from(true, co, days=0.3)
    s, _ = resolve(AssocSettings(window_mode="array"), BASE, "base", co)
    ranges = CA.SearchRanges(top_factor=(0.6, 1.2, 0.05), vpvs=(1.65, 1.81, 0.04), all_factor=(0.96, 1.04, 0.04), rounds=1)
    best_model, table, best = CA.model_search(manual, co, BASE, s, ranges)
    assert best["top"] == pytest.approx(0.8, abs=0.06), best
    assert table.iloc[0]["misfit_per_pick"] < table[table.top_layer_factor == 1.0]["misfit_per_pick"].min()


def test_a_distant_event_is_left_out_and_counted():
    co = coords_from(_ring(20.0, 8))
    manual = _manual_from(BASE, co, days=0.1)
    far = dict(manual[0], event="TELE", lat=manual[0]["lat"] - 60.0)
    kept, out = CA.usable(manual + [far], co, max_km=100.0)
    assert len(kept) == len(manual) and out and out[0][0] == "TELE" and out[0][1] > 5000


def _write_located_csv(path, manual):
    import pandas as pd
    rows = []
    for e in manual:
        for sta, ph, t in e["picks"]:
            rows.append({"event_id": e["event"], "station": sta, "phase": ph,
                         "time_UTC": pd.Timestamp(t, unit="s", tz="UTC").isoformat(),
                         "origin_time": pd.Timestamp(e["origin"], unit="s", tz="UTC").isoformat(),
                         "latitude": e["lat"], "longitude": e["lon"], "depth_km": e["depth"]})
    pd.DataFrame(rows).to_csv(path, index=False)


def test_a_located_csv_and_a_whole_run_with_an_edge_warning(tmp_path):
    from workbench import benchmark as B
    co = coords_from(_ring(20.0, 8))
    manual = _manual_from(CA._variant(BASE, top=0.8), co, days=0.3)
    _write_located_csv(tmp_path / "located.csv", manual)
    ev, _ = B.read_manual(str(tmp_path / "located.csv"))
    assert len(ev) == len(manual) and all(e["lat"] is not None and e["depth"] is not None for e in ev)
    s, _ = resolve(AssocSettings(window_mode="array"), BASE, "base", co)
    narrow = CA.SearchRanges(top_factor=(0.9, 1.1, 0.05), vpvs=(1.69, 1.77, 0.04), all_factor=(1.0, 1.0, 0.02), rounds=1)
    r = CA.run_calibration(tmp_path / "cal", [str(tmp_path / "located.csv")], co, s, BASE, "base", ranges=narrow)
    for f in ("residuals.csv", "station_terms.csv", "model_search.csv", "suggested_model.txt", "README.md"):
        assert (tmp_path / "cal" / f).exists(), f
    readme = (tmp_path / "cal" / "README.md").read_text(encoding="utf-8")
    assert "## Inputs" in readme and "SHA-256" in readme
    assert "- Station terms:" in readme and ("the largest of those is" in readme or "none is significant" in readme)
    assert r["best"]["top"] == pytest.approx(0.9) and r["edges"] and "edge of the searched range" in readme
    from workbench.locate import read_model_file
    assert read_model_file(str(tmp_path / "cal" / "suggested_model.txt"))["vp"][0] == pytest.approx(0.9 * BASE["vp"][0])


def test_the_dialog_applies_the_model_only_when_chosen(tmp_path, monkeypatch):
    import os
    import time
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    from workbench.calibration import SearchRanges
    st = _ring(20.0, 8)
    co = coords_from(st)
    _write_located_csv(tmp_path / "located.csv", _manual_from(BASE, co, days=0.1))
    data = tmp_path / "data"
    data.mkdir()
    st.to_csv(tmp_path / "stations.csv", index=False)
    win = MainWindow()
    win.open_folder(str(data), out=str(tmp_path / "results"), station_file=str(tmp_path / "stations.csv"))
    while win.busy():
        app.processEvents()
        time.sleep(0.02)
    monkeypatch.setattr(CA, "SearchRanges", lambda: SearchRanges(top_factor=(0.95, 1.05, 0.05), vpvs=(1.69, 1.77, 0.04),
                                                                 all_factor=(1.0, 1.0, 0.02), rounds=1))
    dlg = win.open_calibration()
    dlg.paths.setText(str(tmp_path / "located.csv"))
    dlg.start()
    while win.busy():
        app.processEvents()
        time.sleep(0.02)
    for _ in range(10):
        app.processEvents()
    assert "Station terms and velocity model" in dlg.report.toPlainText() and dlg.use_btn.isEnabled()
    before = win.events_page.current_model()[1]
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", staticmethod(lambda *a, **k: QtWidgets.QMessageBox.No))
    dlg.use_model()
    assert win.events_page.current_model()[1] == before, "No leaves the model alone"
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", staticmethod(lambda *a, **k: QtWidgets.QMessageBox.Yes))
    dlg.use_model()
    assert "calibrated" in win.events_page.current_model()[1]
    win.close()
