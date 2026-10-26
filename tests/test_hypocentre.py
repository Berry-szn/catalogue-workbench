"""One hypocentre for all of an event's picks: travel times, the search and the test, with known answers."""

import time

import numpy as np
import pytest

from test_pipeline import _ring
from workbench import hypocentre as H
from workbench import synthetic as SY
from workbench.array_check import first_arrival
from workbench.associate import AssocSettings, associate, coords_from
from workbench.derive import REFERENCE, resolve

K = 1.73
THREE = {"depth": [0.0, 4.0, 20.0, 35.0], "vp": [3.4, 5.5, 6.5, 8.0], "vs": [3.4 / K, 5.5 / K, 6.5 / K, 8.0 / K]}


@pytest.mark.parametrize("model", [REFERENCE, THREE])
def test_tables_match_the_direct_and_head_wave_calculation(model):
    D = np.array([0.5, 3.0, 12.0, 40.0, 90.0, 180.0, 300.0])
    for z in (0.5, 3.0, 10.0, 25.0):
        fast = H.first_arrival_table(model, D, z)
        slow = np.array([first_arrival(model, d, z)[0] for d in D])
        assert np.max(np.abs(fast - slow)) < 1e-3, (z, fast - slow)


def _setup(spec, model=THREE, d_km=30.0):
    co = coords_from(_ring(d_km, 10))
    picks, truth = SY.generate(co, model, spec)
    s, _ = resolve(AssocSettings(window_mode="array"), model, "test model", co, set(picks.station))
    return co, picks, truth, s, H.setup(co, s, model)


def test_noise_free_sources_are_found():
    spec = SY.SyntheticSpec(days=0.5, e_p=0, e_sp=0, detect_p=1, detect_s=1, noise_per_station_day=0, seed=3)
    co, picks, truth, s, ctx = _setup(spec)
    t = time.time()
    ev = H.fit_events(associate(picks, s, coords=co), ctx, s)
    per_event = (time.time() - t) / max(len(ev), 1)
    tr = truth.set_index("event_id")
    key = {(r.station, r.phase, round(r.epoch, 3)): r.truth for r in picks.itertuples(index=False)}
    for e in ev:
        h = e["_hypo"]
        assert h["hypo_check"] == "consistent", h
        k = max(set(lab := [key[(a, b, round(c, 3))] for a, b, c, _ in e["_picks"]]), key=lab.count)
        dx = (h["hypo_lon"] - tr.loc[k, "lon"]) * 111.195 * np.cos(np.radians(tr.loc[k, "lat"]))
        dy = (h["hypo_lat"] - tr.loc[k, "lat"]) * 111.195
        assert np.hypot(dx, dy) < 4 * ctx["step"] + 1.0, (np.hypot(dx, dy), ctx["step"])
    assert per_event < 2.0, f"{per_event:.2f} s per event"


def test_real_events_with_pick_errors_mostly_pass():
    co, picks, truth, s, ctx = _setup(SY.SyntheticSpec(days=1, noise_per_station_day=0, seed=4))
    ev = H.fit_events(associate(picks, s, coords=co), ctx, s)
    verdicts = [e["_hypo"]["hypo_check"] for e in ev]
    assert len(ev) >= 10 and sum(v == "consistent" for v in verdicts) / len(ev) >= 0.9, verdicts


def test_pairwise_consistent_but_no_single_source():
    """Stations in a line, the middle one late: every pair passes, no source fits; the late pick is named."""
    co = {f"L{i}": (52.5, 158.0 + i * 0.05, 0.0) for i in range(7)}
    s, _ = resolve(AssocSettings(window_mode="array"), THREE, "test model", co)
    ctx = H.setup(co, s, THREE)
    xy = ctx["xy"]
    t0 = 1e9
    picks = []
    for c in sorted(xy):
        d = abs(xy[c][0] - xy["L0"][0])
        picks.append((c, "P", t0 + H.first_arrival_table(THREE, np.array([d + 0.01]), 5.0)[0], 0.9))
    picks = [(c, ph, t + (2.5 if c == "L3" else 0.0), w) for c, ph, t, w in picks]
    h = H.fit_event({"_picks": picks}, xy, ctx["tt"], s, ctx["half"], ctx["z_max"], ctx["lat0"], ctx["lon0"])
    assert "L3 P" in h["hypo_picks_removed"], h


def _noisy(tmp_path, days=3, seed=5):
    spec = SY.SyntheticSpec(days=days, events_per_day=6, noise_per_station_day=400, bursts_per_day=4, seed=seed)
    co, picks, truth, s, ctx = _setup(spec)
    folder = SY.write(tmp_path / f"syn{seed}", picks, truth, spec, co, THREE)
    import pandas as pd
    st = pd.DataFrame([{"station": k, "lat": v[0], "lon": v[1], "elev": v[2]} for k, v in co.items()])
    return co, picks, truth, s, ctx, folder, st


def test_flag_mode_changes_nothing_and_remove_mode_is_cleaner(tmp_path):
    import pandas as pd
    from dataclasses import replace
    from workbench.associate import run_all
    co, picks, truth, s, ctx, folder, st = _noisy(tmp_path)
    flag = H.fit_events(associate(picks, s, coords=co), ctx, s)
    r1 = SY.evaluate(flag, picks)
    removed = H.apply_filter(H.fit_events(associate(picks, s, coords=co), ctx, s), s)
    r2 = SY.evaluate(removed, picks)
    assert r1["false"] > 0, r1
    assert r2["precision"] >= r1["precision"] and r2["recall"] >= r1["recall"] - 0.1, (r1, r2)
    for mode in ("flag", "remove"):
        sm = replace(s, hypo_filter=mode)
        sm._model_table = THREE
        out = tmp_path / mode
        run_all(str(folder / "all_picks.csv"), str(out / "ev"), sm, coords=co, catalogue_dir=str(out / "cat"),
                stations_df=st, vmodel=THREE)
        summ = pd.read_csv(out / "cat" / "summary.csv").iloc[0]
        assert bool(summ["accounted"]), "every pick is in an event or listed as unused"
        ev = pd.read_csv(out / "cat" / "catalogues" / "Synthetic" / "events_Synthetic.csv")
        assert set(H.COLUMNS) <= set(ev.columns)
        readme = (out / "cat" / "README.md").read_text(encoding="utf-8")
        if mode == "flag":
            assert len(ev) == len(flag) and "Flag only: no event was removed." in readme
        else:
            assert len(ev) <= len(flag) and "were removed" in readme
            un = pd.read_csv(out / "cat" / "catalogues" / "Synthetic" / "picks_Synthetic_unused.csv")
            assert un["reason"].astype(str).str.startswith("removed:").any()


def test_the_chance_test_with_the_filter(tmp_path):
    from dataclasses import replace
    from workbench.associate import chance_test
    co, picks, truth, s, ctx, folder, st = _noisy(tmp_path, seed=6)
    plain = chance_test(picks, s, coords=co, n_shuffle=5)
    sr = replace(s, hypo_filter="remove")
    sr._model_table = THREE
    filtered = chance_test(picks, sr, coords=co, n_shuffle=5)
    assert filtered["null_mean"] <= plain["null_mean"], (filtered["null_mean"], plain["null_mean"])


def test_distance_ranges_contain_the_true_distance():
    sd = H.SPDistance(THREE)
    ms = {"depth": THREE["depth"], "vp": THREE["vs"]}
    for D, z in ((3.0, 2.0), (15.0, 6.0), (60.0, 10.0), (150.0, 25.0)):
        sp = float(H.first_arrival_table(ms, np.array([D]), z)[0] - H.first_arrival_table(THREE, np.array([D]), z)[0])
        lo, hi = sd.range_km(sp)
        true = float(np.hypot(D, z))
        assert lo - 0.5 <= true <= hi + 0.5, (D, z, sp, lo, hi)
    lo, hi = sd.range_km(40.0)
    assert lo is not None and hi >= lo, "a distant event extends the table"
    assert sd.range_km(None) == (None, None) and sd.range_km(-1) == (None, None)


def test_distance_columns_end_to_end(tmp_path):
    import pandas as pd
    from workbench.associate import run_all
    spec = SY.SyntheticSpec(days=1, noise_per_station_day=0, outside_share=0.4, seed=12)
    co, picks, truth, s, ctx = _setup(spec)
    folder = SY.write(tmp_path / "syn", picks, truth, spec, co, THREE)
    st = pd.DataFrame([{"station": k, "lat": v[0], "lon": v[1], "elev": v[2]} for k, v in co.items()])
    s2, lines = resolve(AssocSettings(window_mode="array"), THREE, "test model", co, set(picks.station))
    assert any(ln.startswith("Distance ranges: S minus P inverted") for ln in lines)
    run_all(str(folder / "all_picks.csv"), str(tmp_path / "ev"), s2, coords=co, catalogue_dir=str(tmp_path / "cat"),
            stations_df=st, vmodel=THREE, inputs={"derived": lines})
    ev = pd.read_csv(tmp_path / "cat" / "catalogues" / "Synthetic" / "events_Synthetic.csv")
    ok = ev.dropna(subset=["distance_km_min", "distance_km_max"])
    assert len(ok) > 0 and (ok["distance_km_min"] <= ok["distance_km_max"]).all()
    assert "distance_km_min and distance_km_max" in (tmp_path / "cat" / "README.md").read_text(encoding="utf-8")


def test_pick_sigmas_never_make_s_more_precise_than_p():
    p, s = H.pick_sigmas(0.47, 1.51)
    assert s == pytest.approx(np.sqrt((1.51 / (1.96 * np.sqrt(2))) ** 2 - p ** 2))
    p, s = H.pick_sigmas(0.743, 0.339)          # measured on Bolshe-Bannye: heavy-tailed P, tight S minus P
    assert s == pytest.approx(p) and s > 0.1, "no near-zero S error, so no absurd S weights"
