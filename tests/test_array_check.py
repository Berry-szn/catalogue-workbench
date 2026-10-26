"""The array as a second witness: physics with known answers."""

import numpy as np
import pytest

from workbench import array_check as AC
from workbench.associate import AssocSettings, coords_from

TWO_LAYER = {"depth": [0.0, 30.0], "vp": [6.0, 8.0], "vs": [3.46, 4.6]}


def _ring(d_km, n=8):
    from test_pipeline import _ring as ring
    return ring(d_km, n)


def _settings(model):
    from workbench.derive import resolve
    s, _ = resolve(AssocSettings(), model, "two layers")
    return s


def test_first_arrival_is_the_head_wave_far_and_the_direct_wave_near():
    p_far = AC.first_arrival_p(TWO_LAYER, 300.0, 10.0)
    assert 1 / p_far == pytest.approx(8.0), "beyond the crossover, the Moho head wave arrives first"
    p_near = AC.first_arrival_p(TWO_LAYER, 20.0, 10.0)
    assert 1 / p_near > 6.0, "near the source the direct wave comes up steeply, faster across the surface"
    lo, hi = AC.expected_v_range(TWO_LAYER, 300.0)
    assert lo == pytest.approx(8.0, abs=0.05) and hi == pytest.approx(8.0, abs=0.05)


def _plane_event(xy, v, baz, sp):
    sx, sy = -np.sin(np.radians(baz)) / v, -np.cos(np.radians(baz)) / v
    t0 = 1786300000.0
    picks = []
    for sta, (x, y) in xy.items():
        t = t0 + sx * x + sy * y
        picks += [(sta, "P", t, 0.9), (sta, "S", t + sp, 0.8)]
    return {"_picks": picks, "sp_median": sp, "n_stations": len(xy)}


def test_a_plane_wave_is_recovered_and_judged():
    st = _ring(40.0)
    xy = AC.local_xy(coords_from(st))
    s = _settings(TWO_LAYER)
    f = AC.fit_plane({k: v for k, v, in [(p[0], p[2]) for p in _plane_event(xy, 8.0, 45.0, 30.0)["_picks"] if p[1] == "P"]},
                     xy, s.e_p / (1.96 * np.sqrt(2)))
    assert f["v_app"] == pytest.approx(8.0, rel=1e-6) and f["baz"] == pytest.approx(45.0, abs=1e-6)
    good = AC.check_event(_plane_event(xy, 8.0, 45.0, 300.0 / s.km_per_s), xy, 40.0, TWO_LAYER, s)
    assert good["array_check"] == "consistent", good
    slow = AC.check_event(_plane_event(xy, 3.0, 45.0, 300.0 / s.km_per_s), xy, 40.0, TWO_LAYER, s)
    assert "slower than any P wave in the model" in slow["array_check"]
    mixed = AC.check_event(_plane_event(xy, 6.5, 45.0, 300.0 / s.km_per_s), xy, 40.0, TWO_LAYER, s)
    assert "travels across the array at" in mixed["array_check"], "regional by S minus P, but not a Moho head wave"
    near = AC.check_event(_plane_event(xy, 8.0, 45.0, 1.0), xy, 40.0, TWO_LAYER, s)
    assert near["array_check"].startswith("not applicable"), "a near source is not forced through a plane test"


def test_scatter_beyond_pick_error_is_flagged():
    st = _ring(40.0)
    xy = AC.local_xy(coords_from(st))
    s = _settings(TWO_LAYER)
    e = _plane_event(xy, 8.0, 45.0, 300.0 / s.km_per_s)
    e["_picks"] = [(sta, ph, t + (2.0 if (ph == "P" and sta == "R03") else 0.0), c) for sta, ph, t, c in e["_picks"]]
    r = AC.check_event(e, xy, 40.0, TWO_LAYER, s)
    assert "more than pick error" in r["array_check"] and "most out of line: R03" in r["array_check"], \
        "the station to fix is named"



def _true_event(xy, model, src_x, src_y, z, t0=1786300000.0):
    """Arrival times through the model itself, curvature and all, from a known source."""
    smodel = {"depth": model["depth"], "vp": model["vs"], "vs": model["vs"]}
    picks, sps = [], []
    for sta, (x, y) in xy.items():
        D = float(np.hypot(x - src_x, y - src_y))
        tp = t0 + AC.first_arrival(model, D, z)[0]
        ts = t0 + AC.first_arrival(smodel, D, z)[0]
        picks += [(sta, "P", tp, 0.9), (sta, "S", ts, 0.8)]
        sps.append(ts - tp)
    return {"_picks": picks, "sp_median": float(np.median(sps)), "n_stations": len(xy), "event_id": None}


def test_genuine_located_events_pass_and_validate():
    """If genuine located events fail, the test is wrong: true travel times from known sources must pass."""
    import pandas as pd
    from workbench.derive import REFERENCE, REFERENCE_NAME, resolve
    st = _ring(40.0)
    co = coords_from(st)
    xy = AC.local_xy(co)
    s, _ = resolve(AssocSettings(), REFERENCE, REFERENCE_NAME, co)
    lat0, lon0 = np.mean(st["lat"]), np.mean(st["lon"])
    events, ref = [], []
    for k, (D, az) in enumerate([(60, 30), (100, 120), (200, 210), (300, 300), (150, 75)]):
        x, y = D * np.sin(np.radians(az)), D * np.cos(np.radians(az))
        e = _true_event(xy, REFERENCE, x, y, 10.0, t0=1786300000.0 + 900 * k)
        e["event_id"] = f"E{k}"
        events.append(e)
        ref.append({"epoch": 1786300000.0 + 900 * k, "lat": lat0 + y / 111.195,
                    "lon": lon0 + x / (111.195 * np.cos(np.radians(lat0))), "depth": 10.0})
        verdict = AC.check_event(e, xy, 40.0, REFERENCE, s)["array_check"]
        assert verdict in ("consistent",) or verdict.startswith("not applicable"), (D, az, verdict)
    table, summary = AC.validate(events, pd.DataFrame(ref), co, s, REFERENCE)
    assert summary["matched"] == 5
    assert summary["median_angular_difference_deg"] < 5, summary
    assert summary["share_v_in_range"] == 1.0 and summary["share_passing"] == 1.0, table.to_string()


def test_array_check_follows_the_aperture():
    """2 km and 300 km networks, the same model: the curvature term, the near limit and the expected velocity
    range all change; none is a number written into the code."""
    from workbench.derive import REFERENCE, REFERENCE_NAME, resolve
    out = {}
    for a in (2.0, 300.0):
        co = coords_from(_ring(a))
        s, lines = resolve(AssocSettings(), REFERENCE, REFERENCE_NAME, co)
        D = 5 * a                                             # an event five apertures away on each network
        curv = a * a / (8 * D * s.vp_rep)
        near = a / (8 * s.array_curvature_ratio)
        out[a] = (curv, near, AC.expected_v_range(REFERENCE, D, s.moho_vp))
        assert any("Array check" in ln and f"{a:.1f} km" in ln for ln in lines)
    small, big = out[2.0], out[300.0]
    assert big[0] > 100 * small[0], "the curvature term follows the aperture"
    assert big[1] > 100 * small[1], "the near limit follows the aperture"
    assert small[2] != big[2], "the expected velocity range follows the distance"
    assert AC.crust_depths(REFERENCE, 6.0) != AC.crust_depths(REFERENCE, 7.6), "the depth scan follows the Moho setting"
