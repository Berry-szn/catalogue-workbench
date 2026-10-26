"""The synthetic generator: reproducible, physically consistent, and scored exactly."""

import pandas as pd

from test_pipeline import _ring
from workbench import synthetic as SY
from workbench.associate import AssocSettings, associate, chance_test, coords_from
from workbench.derive import REFERENCE, REFERENCE_NAME, resolve


def _setup(spec, d_km=30.0, n=10):
    co = coords_from(_ring(d_km, n))
    picks, events = SY.generate(co, REFERENCE, spec)
    s, _ = resolve(AssocSettings(window_mode="array"), REFERENCE, REFERENCE_NAME, co, set(picks.station))
    return co, picks, events, s


def test_same_seed_same_picks():
    co = coords_from(_ring(30.0, 8))
    a, ea = SY.generate(co, REFERENCE, SY.SyntheticSpec(days=1, seed=7))
    b, eb = SY.generate(co, REFERENCE, SY.SyntheticSpec(days=1, seed=7))
    c, _ = SY.generate(co, REFERENCE, SY.SyntheticSpec(days=1, seed=8))
    pd.testing.assert_frame_equal(a, b)
    pd.testing.assert_frame_equal(ea, eb)
    assert not a.equals(c)


def test_true_picks_obey_the_p_pair_bound():
    """With no pick error, every pair of true P picks satisfies |dtP| <= d / slowest P."""
    from workbench.associate import station_distances
    spec = SY.SyntheticSpec(days=0.5, e_p=0.0, e_sp=0.0, detect_p=1.0, detect_s=1.0, noise_per_station_day=0,
                            outside_share=0.3)
    co, picks, events, s = _setup(spec)
    names, d = station_distances(co)
    idx = {n: i for i, n in enumerate(names)}
    vp_min = min(REFERENCE["vp"])
    worst = 0.0
    for k, g in picks[(picks.truth >= 0) & (picks.phase == "P")].groupby("truth"):
        t = dict(zip(g.station, g.epoch))
        for a in t:
            for b in t:
                if a < b:
                    worst = max(worst, abs(t[a] - t[b]) - d[idx[a], idx[b]] / vp_min)
    assert worst <= 1e-6, f"a true pair exceeds the bound by {worst} s"


def test_clean_data_is_found_and_noise_makes_false_events():
    clean = SY.SyntheticSpec(days=1, noise_per_station_day=0, detect_p=1.0, detect_s=1.0)
    co, picks, events, s = _setup(clean)
    ev = associate(picks, s, coords=co)
    r = SY.evaluate(ev, picks)
    assert r["recall"] == 1.0 and r["false"] == 0 and r["pick_purity"] > 0.99, r
    noisy = SY.SyntheticSpec(days=1, noise_per_station_day=1500)
    co, picks, events, s = _setup(noisy)
    r2 = SY.evaluate(associate(picks, s, coords=co), picks)
    assert r2["false"] > 0 and r2["precision"] < 1.0, r2


def test_coherent_noise_measures_the_chance_test():
    """The reviewer's point A4, measured: day shifts break coherent bursts, so the chance test sees few of the false
    events they cause."""
    spec = SY.SyntheticSpec(days=4, events_per_day=5, noise_per_station_day=20, bursts_per_day=15)
    co, picks, events, s = _setup(spec)
    ev = associate(picks, s, coords=co)
    r = SY.evaluate(ev, picks)
    c = chance_test(picks, s, coords=co, n_shuffle=10)
    assert r["false"] > 0
    assert c["null_mean"] < r["false"], (c["null_mean"], r["false"])
