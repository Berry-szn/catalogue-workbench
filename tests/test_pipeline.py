"""Stages 4 to 6 on synthetic picks with known answers."""

import os

import numpy as np
import pandas as pd
import pytest

from workbench import catalogue as C
from workbench.associate import (array_window, AssocSettings, assign_ids, associate, load_picks, read_catalogue,
                                 run_all, write_tier)
from workbench.coords import load_stations

FIVE_25 = [["local", 5.0], ["regional", 25.0], ["far", None]]     # the classes these tests were written for
SLOW = dict(vp_min=2.71, vs_min=1.75, vp_max=8.1)   # stated: the synthetic picks travel at 2.78 and 1.80 km/s
GORELY = "Gorely shallow plus standard crust and mantle (approximate)"


def synthetic(tmp_path, n_sta=10, n_ev=8, far_every=4, seed=1, model="PhaseNet", jitter=0.05):
    rng = np.random.default_rng(seed)
    lat0, lon0 = 52.6, 158.3
    st = pd.DataFrame({"station": [f"S{i:02d}" for i in range(n_sta)], "lat": lat0 + rng.uniform(-.15, .15, n_sta),
                       "lon": lon0 + rng.uniform(-.25, .25, n_sta), "elev": rng.uniform(0, 1000, n_sta)})
    rows, truth = [], []
    for k in range(n_ev):
        t0 = 1786300000.0 + 900 * k
        far = far_every and k % far_every == 0
        la = lat0 + (rng.uniform(0.8, 1.2) if far else rng.uniform(-.1, .1))
        lo, z = lon0 + rng.uniform(-.15, .15), rng.uniform(1, 8)
        truth.append((t0, la, lo, z, far))
        for s in st.itertuples():
            d = np.sqrt(((s.lon - lo) * 111.2 * np.cos(np.radians(lat0))) ** 2 + ((s.lat - la) * 111.2) ** 2 + z * z)
            vp, vs = (2.78, 1.80) if not far else (5.5, 3.2)
            for ph, v in (("P", vp), ("S", vs)):
                t = t0 + d / v + rng.normal(0, jitter)
                rows.append((model, s.station, ph, pd.Timestamp(t, unit="s").isoformat(), 0.8))
                if ph == "P" and rng.random() < 0.3:
                    rows.append((model, s.station, ph, pd.Timestamp(t + 0.4, unit="s").isoformat(), 0.5))
    path = tmp_path / f"picks_{model}.csv"
    pd.DataFrame(rows, columns=["model", "station", "phase", "time_UTC", "confidence"]).to_csv(path, index=False)
    return path, st, truth


def test_associator_finds_each_event_once_and_merges_duplicates(tmp_path):
    path, st, truth = synthetic(tmp_path, far_every=0)
    ev = assign_ids(associate(load_picks(path), AssocSettings(classes=FIVE_25)))
    assert len(ev) == len(truth)
    for e in ev:
        stations_p = [p[0] for p in e["_picks"] if p[1] == "P"]
        assert len(stations_p) == len(set(stations_p)) == 10, "one P per station after the 1 s merge"
        assert e["type"] == "local"


def test_types_follow_the_sp_limits(tmp_path):
    path, st, truth = synthetic(tmp_path)
    ev = assign_ids(associate(load_picks(path), AssocSettings(classes=FIVE_25)))
    far = sum(1 for t in truth if t[4])
    assert sum(1 for e in ev if e["type"] == "regional") == far
    three = AssocSettings(classes=[["local", 2.5], ["intermediate", 10.0], ["regional", None]])
    ev3 = associate(load_picks(path), three)
    assert {e["type"] for e in ev3} <= {"local", "intermediate", "regional"}


def test_files_match_the_notebook_formats(tmp_path):
    path, st, truth = synthetic(tmp_path, far_every=0)
    s = AssocSettings()
    write_tier(assign_ids(associate(load_picks(path), s)), "PhaseNet_RAW", str(tmp_path), s)
    cat = pd.read_csv(tmp_path / "catalogue_PhaseNet_RAW.csv")
    assert list(cat.columns) == ["event_id", "origin_UTC", "station", "phase", "phase_index", "arrival_UTC",
                                 "confidence", "type"]
    blocks = pd.read_csv(tmp_path / "catalogue_PhaseNet_RAW_blocks.csv")
    assert blocks["event_id"].isna().sum() == len(truth), "one blank row after each event"


def test_consensus_keeps_agreed_picks(tmp_path):
    p_pn, st, truth = synthetic(tmp_path, far_every=0, model="PhaseNet", seed=1)
    p_eq, _, _ = synthetic(tmp_path, far_every=0, model="EQT", seed=1)
    both = pd.concat([pd.read_csv(p_pn), pd.read_csv(p_eq)])
    both.to_csv(tmp_path / "all.csv", index=False)
    tiers = run_all(tmp_path / "all.csv", str(tmp_path / "events"), AssocSettings())
    names = {t["name"]: t["events"] for t in tiers}
    assert names["CONSENSUS_ALL"] == len(truth) and names["EQT_RAW"] == names["PhaseNet_RAW"] == len(truth)


@pytest.fixture(scope="module")
def located(tmp_path_factory):
    pytest.importorskip("pyocto")
    pytest.importorskip("pyrocko")
    from workbench.locate import LocateSettings, locate, preset_table
    from workbench.project import Project
    root = tmp_path_factory.mktemp("loc")
    (root / "raw").mkdir()
    path, st, truth = synthetic(root, n_ev=12)
    p = Project.open(root / "raw")
    s = LocateSettings(source=f"picks:{path}|PhaseNet", model_name=GORELY, model=preset_table(GORELY))
    return p, st, truth, s, locate(p, st, s)


def test_locates_and_applies_the_depth_rule(located):
    p, st, truth, s, r = located
    ev = r["events"]
    assert len(ev) == len(truth)
    assert (ev.loc[~ev["is_local"], "depth_final"] == 10.0).all()
    assert r["regional"] == sum(1 for t in truth if t[4])
    for f in ("events_PYOCTO_PhaseNet_located.csv", "assignments_PYOCTO_PhaseNet.csv", "catalogue_PYOCTO_PhaseNet.csv"):
        assert os.path.exists(p.dir / "04_located" / f)


def test_locations_are_close_for_local_events(located):
    p, st, truth, s, r = located
    ev = r["events"]
    errs = []
    for t0, la, lo, z, far in truth:
        if far:
            continue
        e = ev.iloc[int(np.argmin(np.abs(ev["time"].values - t0)))]
        errs.append(np.hypot((e.latitude - la) * 111.2, (e.longitude - lo) * 111.2 * np.cos(np.radians(la))))
    assert np.median(errs) < 2.0


def test_scale_choice_finds_the_true_speeds(located):
    from workbench.locate import choose_scale
    p, st, truth, s, r = located
    table, best, months = choose_scale(p, st, s)
    lowest = table.sort_values("mean_residual").iloc[0]["scale"]
    assert best == pytest.approx(lowest) and 0.96 <= best <= 1.04, "the lowest residual, near the true speeds"


def test_catalogue_checks_and_exports(located, tmp_path):
    p, st, truth, s, r = located
    cats = C.available(p)
    cat = C.load(*cats[0])
    g = C.geometric_check(cat, st, 2.71, 1.75, 8.10)
    assert g["consistent"].all()
    bad = cat.picks.copy()
    e0 = bad["event_id"].iloc[0]
    m = (bad["event_id"] == e0) & bad["station"].isin(["S00", "S01", "S02", "S03", "S04"])
    bad.loc[m, "epoch"] += 6.0
    g2 = C.geometric_check(C.Catalogue("x", cat.events, bad, True, ""), st, 2.71, 1.75, 8.10)
    assert not g2.set_index("event_id").loc[e0, "consistent"], "two earthquakes read as one are caught"
    assert C.compare(cat, cat)["n_matched"] == len(cat.events)
    C.export_csv(cat, cat.events, str(tmp_path), "t")
    C.export_quakeml(cat, cat.events, str(tmp_path / "t.xml"))
    from obspy import read_events
    assert len(read_events(str(tmp_path / "t.xml"))) == len(cat.events)


def test_external_catalogue_in_pick_format(tmp_path):
    path, st, truth = synthetic(tmp_path, far_every=0)
    s = AssocSettings()
    write_tier(assign_ids(associate(load_picks(path), s)), "X", str(tmp_path), s)
    ext = C.load_external(str(tmp_path / "catalogue_X_blocks.csv"))
    assert len(ext.events) == len(truth) and len(read_catalogue(str(tmp_path / "catalogue_X.csv")))


@pytest.mark.parametrize("text,expect", [
    ("157.900\t52.383\t922.0\tASA\n158.073\t52.554\t1402.0\tGRL\n158.193\t52.484\t13.0\tMTV\n", (52.383, 157.9)),
    ("158.261708\t52.605674\t100.0\tA1\n158.265203\t52.608015\t100.0\tA2\n158.27\t52.61\t100.0\tA3\n", (52.605674, 158.261708)),
    ("ASA 52.383 157.900 12\nGRL 52.554 158.073 140\nMTV 52.484 158.193 95\n", (52.383, 157.9)),
])
def test_headerless_station_files(tmp_path, text, expect):
    f = tmp_path / "stations.dat"
    f.write_text(text)
    st = load_stations(str(f))[0]
    assert st is not None and (st.iloc[0]["lat"], st.iloc[0]["lon"]) == pytest.approx(expect)


def _coords(st):
    return {r.station: (r.lat, r.lon, r.elev / 1000.0) for r in st.itertuples(index=False)}


def test_array_window_from_the_furthest_pair(tmp_path):
    from workbench.associate import array_window
    path, st, truth = synthetic(tmp_path, far_every=0)
    co = _coords(st)
    aw = array_window(co, AssocSettings(vp_min=2.5, e_p=0.3))
    names = sorted(co)
    import itertools
    dmax = max(np.hypot((co[a][0] - co[b][0]) * 111.195,
                        (co[a][1] - co[b][1]) * 111.195 * np.cos(np.radians((co[a][0] + co[b][0]) / 2)))
               for a, b in itertools.combinations(names, 2))
    assert aw["d_max_km"] == pytest.approx(dmax, rel=0.02)
    assert aw["window_s"] == pytest.approx(aw["d_max_km"] / 2.5 + 0.3)


def test_two_earthquakes_in_one_window_are_split(tmp_path):
    path, st, truth = synthetic(tmp_path, n_ev=1, far_every=0, jitter=0.0)
    co = _coords(st)
    df = pd.read_csv(path)
    west = st.sort_values("lon")["station"].tolist()[:5]
    east = st.sort_values("lon")["station"].tolist()[5:]
    a = df[df["station"].isin(west)]
    b = df[df["station"].isin(east)].copy()
    t = pd.to_datetime(b["time_UTC"], format="mixed") + pd.Timedelta(seconds=4)
    b["time_UTC"] = t.dt.strftime("%Y-%m-%dT%H:%M:%S.%f")
    pd.concat([a, b]).to_csv(tmp_path / "two.csv", index=False)
    picks = load_picks(tmp_path / "two.csv")
    assert len(associate(picks, AssocSettings())) == 1, "a fixed 15 s window merges them"
    split = associate(picks, AssocSettings(window_mode="array", pairwise=True, **SLOW), coords=co)
    assert sorted(e["n_stations"] for e in split) == [5, 5]


def test_chance_test_needs_three_days_and_finds_real_events(tmp_path):
    from workbench.associate import chance_test
    path, st, truth = synthetic(tmp_path, n_ev=30, far_every=0)
    assert "at least 3" in chance_test(load_picks(path), AssocSettings())["note"]
    d = pd.read_csv(path)
    t = pd.to_datetime(d["time_UTC"], format="mixed")
    base = pd.Timestamp(truth[0][0], unit="s")
    k = ((t - base) / pd.Timedelta(seconds=900)).round().astype(int)   # which event each pick belongs to
    d["time_UTC"] = (t + pd.to_timedelta(k * 25000, unit="s")).dt.strftime("%Y-%m-%dT%H:%M:%S.%f")
    d.to_csv(tmp_path / "ten_days.csv", index=False)
    r = chance_test(load_picks(tmp_path / "ten_days.csv"), AssocSettings(window_mode="array", **SLOW), coords=_coords(st),
                    n_shuffle=3)
    assert r["observed"] == 30 and r["null_mean"] < 5 and r["ratio"] > 5


def test_catalogue_files_follow_the_fixed_format(tmp_path):
    import re
    from workbench.associate import coords_from
    path, st, truth = synthetic(tmp_path, n_ev=6, far_every=3)
    run_all(path, str(tmp_path / "ev"), AssocSettings(window_mode="array", **SLOW), coords=coords_from(st),
            catalogue_dir=str(tmp_path / "cat"), stations_df=st)
    folder = tmp_path / "cat" / "catalogues" / "PhaseNet"
    raw = open(folder / "picks_PhaseNet_ALL.dat", "rb").read()
    assert raw.count(b"\r\n") == raw.count(b"\n") and raw.startswith(
        b"event_id,origin_UTC,station,phase,phase_index,arrival_UTC,confidence,type\r\n")
    rows = [ln.split(",") for ln in raw.decode().splitlines()[1:]]
    assert all(re.fullmatch(r"\d{14}", r[0]) for r in rows)
    assert all(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d\d", r[5]) for r in rows)
    assert all(not r[6].endswith("0") or r[6] == "0" for r in rows), "trailing zeros stripped"
    for eid in {r[0] for r in rows}:
        ev = [(r[2], r[3]) for r in rows if r[0] == eid]
        assert ev == sorted(ev, key=lambda x: (x[0], 0 if x[1] == "P" else 1)), "station, then P before S"
    keys = [(r[2], r[3], r[5]) for r in rows]
    assert len(keys) == len(set(keys)), "no pick in two events"
    for cls in ("local", "intermediate", "regional", "unclassified"):
        assert (folder / f"picks_PhaseNet_{cls}.dat").exists() and (folder / "HQ" / f"picks_PhaseNet_HQ_{cls}.dat").exists()
    summary = pd.read_csv(tmp_path / "cat" / "summary.csv")
    assert summary["accounted"].all() and summary["input_picks"].iloc[0] == len(pd.read_csv(path))
    ev = pd.read_csv(folder / "events_PhaseNet.csv")
    assert {"SP_min_s", "SP_median_s", "SP_max_s", "violates_P_limit", "violates_SP_limit", "n_pairs"} <= set(ev.columns)
    assert not ev["violates_P_limit"].any(), "real single-source events pass the generous limits"
    readme = open(tmp_path / "cat" / "README.md", encoding="utf-8").read()
    assert "not a located origin" in readme and "carried over" in readme and "median" in readme
    assert (tmp_path / "cat" / "catalogues" / "stations.csv").exists()


def test_median_not_the_nearest_station_decides_the_class(tmp_path):
    path, st, truth = synthetic(tmp_path, n_ev=1, far_every=1, jitter=0.0)    # one regional event
    d = pd.read_csv(path)
    near = d[d["phase"] == "P"].sort_values("time_UTC").iloc[0]["station"]
    t = pd.to_datetime(d.loc[(d.station == near) & (d.phase == "P"), "time_UTC"].iloc[0]) + pd.Timedelta(seconds=1.0)
    d.loc[(d.station == near) & (d.phase == "S"), "time_UTC"] = t.strftime("%Y-%m-%dT%H:%M:%S.%f")   # one bad S
    d.to_csv(tmp_path / "bad.csv", index=False)
    ev = associate(load_picks(tmp_path / "bad.csv"), AssocSettings(classes=FIVE_25))
    assert len(ev) == 1 and ev[0]["sp_min"] < 2.5 and ev[0]["type"] == "regional", \
        "one bad S at the nearest station does not make a regional event local"


def test_a_wild_s_pick_is_dropped_and_the_event_kept(tmp_path):
    from workbench.associate import coords_from
    path, st, truth = synthetic(tmp_path, n_ev=1, far_every=0, jitter=0.0)
    co = coords_from(st)
    d = pd.read_csv(path)
    victim = sorted(d["station"].unique())[3]
    m = (d.station == victim) & (d.phase == "S")
    d.loc[m, "time_UTC"] = (pd.to_datetime(d.loc[m, "time_UTC"]) + pd.Timedelta(seconds=100)).dt.strftime(
        "%Y-%m-%dT%H:%M:%S.%f")                                   # an S of another, far earthquake
    d.to_csv(tmp_path / "wild.csv", index=False)
    picks = load_picks(tmp_path / "wild.csv")
    off = associate(picks, AssocSettings(s_window_s=120.0, sp_pair_test=False, **SLOW), coords=co)
    assert len(off) == 1 and any(sta == victim and ph == "S" for sta, ph, _, _ in off[0]["_picks"])
    acc = {}
    on = associate(picks, AssocSettings(s_window_s=120.0, **SLOW), coords=co, account=acc)
    assert len(on) == 1 and on[0]["n_stations"] == 10, "the event is kept"
    assert not any(sta == victim and ph == "S" for sta, ph, _, _ in on[0]["_picks"]), "the wild S is dropped"
    assert on[0]["sp_max"] < 20 and any("rejected" in why for why in acc.values())
    assert sum(len(e["_picks"]) for e in on) + len(acc) == len(picks), "still every pick accounted for"


def test_old_saved_settings_derive_instead_of_keeping_fixed_numbers():
    old = AssocSettings.from_json({"s_window_s": 120.0, "vp_min": 2.71, "km_per_s": 8.0, "pick_error_s": 0.3})
    assert old.s_window_s == 0 and old.vp_min == 0 and old.km_per_s == 0, "values fixed by old versions are derived"
    kept = AssocSettings.from_json({"s_window_s": 40.0, "derive_version": 1})
    assert kept.s_window_s == 40.0, "a value stated in this version is kept"
    assert AssocSettings().s_window_s == 0 and AssocSettings().min_s == 1 and AssocSettings().sp_pair_test


def _ring(diameter_km, n=8, lat0=45.0, lon0=10.0):
    ang = np.linspace(0, 2 * np.pi, n, endpoint=False)
    r = diameter_km / 2.0
    lat = lat0 + r * np.sin(ang) / 111.2
    lon = lon0 + r * np.cos(ang) / (111.2 * np.cos(np.radians(lat0)))
    return pd.DataFrame({"station": [f"R{i:02d}" for i in range(n)], "lat": lat, "lon": lon, "elev": 0.0})


@pytest.mark.parametrize("classes", [FIVE_25, [["local", 5.0], ["regional", 25.0], ["far", 120.0]]])
def test_every_limit_follows_the_aperture(tmp_path, classes):
    """Nothing hard-coded: a 2 km array and a 300 km network give different windows, pair limits and S searches,
    each from the geometry and the model, and both still group one earthquake into one event."""
    from workbench.associate import coords_from, ensure_resolved
    from workbench.derive import REFERENCE, REFERENCE_NAME, resolve
    found = {}
    for aperture in (2.0, 300.0):
        st = _ring(aperture)
        co = coords_from(st)
        r, lines = resolve(AssocSettings(window_mode="array", classes=classes), REFERENCE, REFERENCE_NAME, co)
        aw = array_window(co, r)
        k_sp = 1 / r.vs_min - 1 / r.vp_max
        found[aperture] = (aw["window_s"], aw["d_max_km"] * k_sp + r.e_sp, r.s_window_s, r.km_per_s)
        assert aw["d_max_km"] == pytest.approx(aperture, rel=0.02)
        assert aw["window_s"] == pytest.approx(aw["d_max_km"] / 5.8 + r.e_p, rel=1e-6), "window from the geometry"
        top = max(lim for _, lim in classes if lim is not None)
        k_rep = 1 / r.vs_rep - 1 / r.vp_rep
        assert r.s_window_s == pytest.approx(top + aw["d_max_km"] * k_rep + r.e_sp, rel=1e-6)
        assert any("Event window" in ln for ln in lines) and any("S search" in ln for ln in lines)
        rows = []                                       # one earthquake under the network at 10 km depth
        for s_ in st.itertuples():
            d = np.hypot(np.hypot((s_.lon - 10.0) * 111.2 * np.cos(np.radians(45)), (s_.lat - 45.02) * 111.2), 10.0)
            t0 = 1786300000.0
            rows += [("M", s_.station, "P", pd.Timestamp(t0 + d / 5.8, unit="s").isoformat(), 0.9),
                     ("M", s_.station, "S", pd.Timestamp(t0 + d / 3.46, unit="s").isoformat(), 0.9)]
        f = tmp_path / f"ring{aperture:g}.csv"
        pd.DataFrame(rows, columns=["model", "station", "phase", "time_UTC", "confidence"]).to_csv(f, index=False)
        ev = associate(load_picks(f), r, coords=co)
        assert len(ev) == 1 and ev[0]["n_stations"] == 8 and ev[0]["n_pairs"] == 8, f"{aperture} km network"
        assert ensure_resolved(r) is r
    small, big = found[2.0], found[300.0]
    assert big[0] > 50 * small[0] and big[1] > 10 * small[1], "window and S minus P limit scale with the aperture"
    assert big[2] > small[2], "the S search widens with the aperture"
    assert small[3] == big[3], "distance per second depends on the model, not the geometry"
    if classes[-1][1] == 120.0:
        assert small[2] > 120.0, "a 120 s far class gives an S search beyond 120 s by itself"


def test_the_reference_model_warns_and_depth_limits_the_average(tmp_path):
    from workbench.associate import coords_from
    from workbench.derive import REFERENCE, REFERENCE_NAME, resolve
    from workbench.locate import preset_table
    co = coords_from(_ring(41.9))
    r, lines = resolve(AssocSettings(window_mode="array"), REFERENCE, REFERENCE_NAME, co)
    assert "Is ak135 right for this network?" in r.reference_warning and lines[0].startswith("WARNING")
    assert "7.7 s window on a 41.9 km array" in r.reference_warning
    g, _ = resolve(AssocSettings(), preset_table(GORELY), GORELY, co)
    assert not g.reference_warning
    shallow, lines = resolve(AssocSettings(rep_depth_km=4.0), preset_table(GORELY), GORELY, co)
    assert shallow.vp_rep == pytest.approx(2.71) and shallow.vs_rep == pytest.approx(1.75)
    assert any("to 4 km" in ln for ln in lines)
    assert any("whole crust" in ln for ln in resolve(AssocSettings(), preset_table(GORELY), GORELY, co)[1])
