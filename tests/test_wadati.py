"""The Wadati check against synthetic events in a model where Vp/Vs is constant, so the relation is exact."""

import numpy as np
import pandas as pd
import pytest

from test_pipeline import _ring
from workbench import synthetic as SY
from workbench import wadati as W
from workbench.associate import AssocSettings, associate, coords_from, run_all
from workbench.derive import resolve

K = 1.73
MODEL = {"depth": [0.0, 20.0, 35.0], "vp": [5.5, 6.5, 8.0], "vs": [5.5 / K, 6.5 / K, 8.0 / K]}


def _setup(spec):
    co = coords_from(_ring(40.0, 10))
    picks, truth = SY.generate(co, MODEL, spec)
    s, lines = resolve(AssocSettings(window_mode="array"), MODEL, "three layers", co, set(picks.station))
    return co, picks, truth, s, lines


def _truth(e, picks):
    key = {(r.station, r.phase, round(r.epoch, 3)): r.truth for r in picks.itertuples(index=False)}
    labels = [key.get((sta, ph, round(t, 3)), -1) for sta, ph, t, _ in e["_picks"]]
    return max(set(labels), key=labels.count)


def test_noise_free_events_give_vp_vs_and_origin_time():
    spec = SY.SyntheticSpec(days=1, e_p=0, e_sp=0, detect_p=1, detect_s=1, noise_per_station_day=0, outside_share=0.5)
    co, picks, truth, s, _ = _setup(spec)
    lo, hi = W.k_range(MODEL)
    judged = 0
    for e in associate(picks, s, coords=co):
        r = W.check_event(e, s, lo, hi)
        if r["wadati_check"] != "consistent":
            assert r["wadati_check"].startswith(("not judged", "too few")), r["wadati_check"]
            continue
        judged += 1
        t0 = truth.set_index("event_id").loc[_truth(e, picks), "origin"]
        assert r["wadati_k"] == pytest.approx(K, abs=1e-3)
        assert pd.Timestamp(r["wadati_t0_UTC"]).timestamp() == pytest.approx(t0, abs=0.01)
    assert judged >= 10


def test_real_events_with_pick_errors_mostly_pass():
    co, picks, truth, s, _ = _setup(SY.SyntheticSpec(days=2, noise_per_station_day=0, outside_share=0.5))
    lo, hi = W.k_range(MODEL)
    checks = [W.check_event(e, s, lo, hi)["wadati_check"] for e in associate(picks, s, coords=co)]
    judged = [c for c in checks if not c.startswith(("not judged", "too few"))]
    assert len(judged) >= 10 and sum(c == "consistent" for c in judged) / len(judged) >= 0.9


def _line_event(k, n=8, t0=1e9, spread=6.0):
    tp = t0 + np.linspace(1.0, 1.0 + spread, n)
    picks = []
    for i, t in enumerate(tp):
        picks += [(f"S{i}", "P", float(t), 0.9), (f"S{i}", "S", float(t + (k - 1) * (t - t0)), 0.8)]
    return {"_picks": picks}


def test_a_mixed_event_is_flagged_and_the_station_named():
    s = AssocSettings()
    e = _line_event(K)
    assert W.check_event(e, s, K, K)["wadati_check"] == "consistent"
    e["_picks"] = [(sta, ph, t + (6.0 if (ph == "S" and sta in ("S2", "S5")) else 0.0), c) for sta, ph, t, c in e["_picks"]]
    r = W.check_event(e, s, K, K)["wadati_check"]
    assert "more than pick error allows" in r and ("S2" in r or "S5" in r)


def test_too_few_and_not_judged():
    s = AssocSettings()
    few = {"_picks": [("A", "P", 0.0, 1), ("A", "S", 2.0, 1), ("B", "P", 1.0, 1), ("B", "S", 3.0, 1)]}
    assert W.check_event(few, s, K, K)["wadati_check"].startswith("too few")
    flat = {"_picks": [(c, ph, 0.0 if ph == "P" else 2.0, 1) for c in "ABCD" for ph in "PS"]}
    assert W.check_event(flat, s, K, K)["wadati_check"].startswith("not judged")


def test_the_vp_vs_range_comes_from_the_model():
    assert W.k_range(MODEL) == pytest.approx((K, K))
    e = _line_event(1.90, n=12, spread=10.0)
    assert "outside the model" in W.check_event(e, AssocSettings(), K, K)["wadati_check"]
    assert W.check_event(e, AssocSettings(wadati_k_margin=0.2), K, K)["wadati_check"] == "consistent"
    _, _, _, _, lines = _setup(SY.SyntheticSpec(days=0.1))
    assert any(ln.startswith("Wadati check: Vp/Vs 1.73 to 1.73 from the model's layers") for ln in lines)


def test_end_to_end_columns_summary_and_run_card(tmp_path):
    co, picks, truth, s, lines = _setup(SY.SyntheticSpec(days=1, noise_per_station_day=10))
    folder = SY.write(tmp_path / "syn", picks, truth, SY.SyntheticSpec(days=1), co, MODEL)
    st = pd.DataFrame([{"station": k, "lat": v[0], "lon": v[1], "elev": v[2]} for k, v in co.items()])
    run_all(str(folder / "all_picks.csv"), str(tmp_path / "ev"), s, coords=co, catalogue_dir=str(tmp_path / "cat"),
            stations_df=st, inputs={"derived": lines}, vmodel=MODEL)
    ev = pd.read_csv(tmp_path / "cat" / "catalogues" / "Synthetic" / "events_Synthetic.csv")
    assert set(W.COLUMNS) <= set(ev.columns) and (ev["wadati_check"] == "consistent").any()
    summ = pd.read_csv(tmp_path / "cat" / "summary.csv").iloc[0]
    assert summ["wadati_judged_ALL"] > 0
    assert "Wadati check" in (tmp_path / "cat" / "README.md").read_text(encoding="utf-8")


def test_a_high_leverage_pick_is_named_not_hidden():
    """A real Bolshe-Bannye event (2024-07-31 16:24): BSP27's P is 1.2 s before the other stations but its S
    arrives with theirs. The ordinary fit is pulled towards it and named BSP09; the deleted residual names BSP27."""
    p = {"BSP27": 0.00, "BSP31": 1.16, "BBB06": 1.21, "BSP23": 1.28, "BBB05": 1.32, "BSP13": 1.36, "BSP32": 1.36,
         "BSP26": 1.52, "BSP09": 1.60}
    s_ = {"BSP27": 6.67, "BSP31": 6.54, "BBB06": 6.56, "BSP23": 6.63, "BBB05": 6.78, "BSP13": 6.86, "BSP32": 6.74,
          "BSP26": 6.50, "BSP09": 7.42}
    e = {"_picks": [(k, "P", 1e9 + v, 0.7) for k, v in p.items()] + [(k, "S", 1e9 + v, 0.7) for k, v in s_.items()]}
    r = W.check_event(e, AssocSettings(), 1.73, 1.73)["wadati_check"]
    assert "most out of line: BSP27" in r, r
