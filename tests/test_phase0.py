"""Phase 0: no number sized for one network. Every rule is tested on networks of very different sizes."""

import numpy as np
import pandas as pd
import pytest

from test_pipeline import _ring
from workbench.coords import load_stations

DAY = 86400.0


def _station_file(tmp_path, st, elev=None, name="st.csv"):
    df = st[["station", "lat", "lon"]].copy()
    df["elev"] = elev if elev is not None else 100.0
    df.to_csv(tmp_path / name, index=False)
    return tmp_path / name


def test_far_station_rule_follows_the_network(tmp_path):
    from workbench.checks import check_coordinates
    small = _ring(2.0, 8)
    bad = small.copy()
    bad.loc[len(bad)] = {"station": "OOPS", "lat": small["lat"].iloc[0] / 10, "lon": small["lon"].iloc[0]}
    st = load_stations(str(_station_file(tmp_path, bad, name="small.csv")))[0]
    flags = check_coordinates(st, set(st["station"]))
    assert any("OOPS" in f.summary and "from the rest of the network" in f.summary for f in flags), \
        "a decimal-point error on a 2 km array is caught"
    big = _ring(2000.0, 8)
    st = load_stations(str(_station_file(tmp_path, big, name="big.csv")))[0]
    assert not [f for f in check_coordinates(st, set(st["station"])) if "from the rest" in f.summary], \
        "a 2,000 km network is not flagged (the old 500 km rule flagged every station)"


def _inv(blocks):
    rows = []
    for sta, d0, d1 in blocks:
        for d in range(d0, d1 + 1):
            rows.append({"station": sta, "start_ts": d * DAY, "end_ts": (d + 1) * DAY - 1, "path": f"{sta}{d}",
                         "clock_flags": np.nan})
    return pd.DataFrame(rows)


def test_deployment_gap_and_clock_margin_follow_the_span():
    from workbench.checks import check_clock, find_main_span
    inv = _inv([("A", 0, 19), ("B", 0, 19), ("C", 0, 19), ("D", 45, 49)])
    span = find_main_span(inv)
    assert span == (0, 20 * DAY), "a 25-day gap splits a 50-day dataset"
    inv = _inv([("A", 0, 179), ("B", 0, 179), ("A", 220, 399), ("B", 220, 399)])
    span = find_main_span(inv)
    assert span == (0, 400 * DAY), "a 40-day gap inside a 400-day deployment keeps one deployment"
    short = _inv([("A", 0, 2), ("B", 0, 2), ("C", 8, 8)])
    flags, mask = check_clock(short, (0, 3 * DAY))
    assert mask.any(), "on a 3-day span, a trace 5 days later is outside one deployment length"
    long = _inv([("A", 0, 99), ("B", 0, 99), ("C", 120, 120)])
    flags, mask = check_clock(long, (0, 100 * DAY))
    assert not mask.any(), "on a 100-day span, 20 days later is within one deployment length"


def test_phaseno_links_widen_only_for_isolated_stations():
    from workbench.multistation import PHASENO_DIS_RANGE_KM, phaseno_link_km, phaseno_notes
    from workbench.associate import coords_from
    co = coords_from(_ring(10.0, 8))
    assert phaseno_link_km(co) == PHASENO_DIS_RANGE_KM and not phaseno_notes(co)
    lat0, lon0 = np.mean([v[0] for v in co.values()]), np.mean([v[1] for v in co.values()])
    co["FAR"] = (lat0 + 60 / 111.195, lon0, 0.0)
    r = phaseno_link_km(co)
    assert r > 55 and any("no neighbour" in n for n in phaseno_notes(co))


def test_locate_limits_follow_the_array_and_the_classes():
    from workbench.locate import LocateSettings, effective
    from workbench.derive import REFERENCE

    class P:
        settings = {"events": {}}

    out = {}
    for a in (2.0, 300.0):
        s, lines = effective(P(), _ring(a, 8), LocateSettings(model=REFERENCE))
        out[a] = s
        assert lines and all(v > 0 for v in (s.lat_half, s.lon_half, s.local_radius_km, s.regional_max_km))
    assert out[300.0].lat_half > out[2.0].lat_half, "the search area grows with the array"
    assert out[300.0].local_radius_km == out[2.0].local_radius_km, "the local radius is the class boundary, not the array"
    typed, lines = effective(P(), _ring(2.0, 8), LocateSettings(model=REFERENCE, lat_half=1, lon_half=1,
                                                                local_radius_km=5, regional_max_km=50))
    assert not lines and typed.lat_half == 1, "typed values are kept"
    old = LocateSettings.from_json({"lat_half": 4.0, "lon_half": 5.0, "local_radius_km": 30.0, "regional_max_km": 200.0})
    assert old.lat_half == 0 and old.local_radius_km == 0, "a project saved with the old fixed defaults is derived"
    kept = LocateSettings.from_json({"lat_half": 4.0, "derived_version": 1})
    assert kept.lat_half == 4.0, "a value typed after 0.6.5 is kept"


def test_elevation_units(tmp_path):
    st = _ring(10.0, 4)
    km = load_stations(str(_station_file(tmp_path, st, elev=[-0.352, -0.391, -0.434, -0.528], name="km.csv")))
    assert km[0]["elev"].iloc[0] == pytest.approx(-352.0) and any("kilometres" in n for n in km[4])
    m = load_stations(str(_station_file(tmp_path, st, elev=[352.0, 391.0, 434.0, 528.0], name="m.csv")))
    assert m[0]["elev"].iloc[0] == pytest.approx(352.0) and not any("kilometres" in n for n in m[4])
    forced = load_stations(str(tmp_path / "km.csv"), None, "metres")
    assert forced[0]["elev"].iloc[0] == pytest.approx(-0.352), "the setting overrides the guess"


def test_the_chance_test_records_its_seed(tmp_path):
    from test_pipeline import SLOW, synthetic
    from workbench.associate import AssocSettings, chance_test, load_picks
    path, st, truth = synthetic(tmp_path, n_ev=6, far_every=0)
    r = chance_test(load_picks(path), AssocSettings(min_s=1, **SLOW))
    assert r["seed"] == 42 and r["n_shuffle"] == 10
