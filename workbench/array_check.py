"""The array as a second witness: does each event's P moveout fit one wavefront from the distance its
S minus P implies?

Per event with P picks at four or more stations with coordinates:

  plane fit      least squares t_i = t0 + s . x_i over the stations, giving apparent velocity 1/|s|, back
                 azimuth (the direction the wave came from, degrees from north) and the scatter about the
                 plane, with 95 per cent ranges from the fit's covariance. Single-pick timing scatter sigma_P
                 = e_P / (1.96 sqrt 2), from the same carried-over P margin used by every other limit.
  applicable     only when the source is far enough for a plane: the curvature delay across the array,
                 a^2 / (8 D v), must be below e_P, so D > a^2 / (8 v e_P), with a the array width, D the
                 epicentral distance from S minus P and v the representative velocity.
  physical       a single wavefront cannot cross the array slower than the slowest P in the model: the upper
                 end of the 95 per cent range must reach it.
  class          the model's first-arrival apparent velocity at distance D, over source depths from the
                 surface to the Moho, must overlap the measured 95 per cent range.
  scatter        the picks must fit one plane within pick error: a chi-squared test at 99 per cent.

Travel times use a flat layered model of constant-velocity layers: the direct up-going ray and the head
waves along each interface faster than everything above it. No number in here is tuned to one network.
"""

import numpy as np



# ---------------------------------------------------------------- geometry and the fit

def local_xy(coords):
    """{station: (x east km, y north km)} about the centroid, equirectangular."""
    lat0 = np.mean([v[0] for v in coords.values()])
    lon0 = np.mean([v[1] for v in coords.values()])
    k = 111.195
    return {s: ((v[1] - lon0) * k * np.cos(np.radians(lat0)), (v[0] - lat0) * k) for s, v in coords.items()}


def fit_plane(P, xy, sigma, min_stations=4):
    """P: {station: time}. Returns the plane-wave fit, or None with fewer than min_stations stations."""
    stas = [s for s in P if s in xy]
    if len(stas) < max(min_stations, 4):
        return None
    X = np.array([[1.0, xy[s][0], xy[s][1]] for s in stas])
    t = np.array([P[s] for s in stas])
    t = t - t.min()
    coef, *_ = np.linalg.lstsq(X, t, rcond=None)
    res = t - X @ coef
    cov = sigma ** 2 * np.linalg.inv(X.T @ X)
    sx, sy = coef[1], coef[2]
    smag = float(np.hypot(sx, sy))
    # 95 per cent range of |s| by first-order propagation, then of the apparent velocity
    if smag > 0:
        g = np.array([sx, sy]) / smag
        s_err = 1.96 * float(np.sqrt(max(g @ cov[1:, 1:] @ g, 0.0)))
    else:
        s_err = 1.96 * float(np.sqrt(max(np.trace(cov[1:, 1:]) / 2, 0.0)))
    s_lo, s_hi = max(smag - s_err, 1e-9), smag + s_err
    baz = (np.degrees(np.arctan2(-sx, -sy)) + 360.0) % 360.0          # the wave travels along s; it came from -s
    # The station most out of line is named by its deleted residual: its misfit to the plane through the other
    # stations. A station far from the rest pulls the ordinary fit towards itself and would hide its own error.
    dres = np.full(len(stas), np.nan)
    if len(stas) > 3:
        for i in range(len(stas)):
            keep = np.arange(len(stas)) != i
            ci, *_ = np.linalg.lstsq(X[keep], t[keep], rcond=None)
            dres[i] = t[i] - X[i] @ ci
    worst = int(np.nanargmax(np.abs(dres))) if np.isfinite(dres).any() else int(np.argmax(np.abs(res)))
    return {"n": len(stas), "v_app": 1.0 / smag if smag > 0 else np.inf, "v_lo": 1.0 / s_hi, "v_hi": 1.0 / s_lo,
            "baz": float(baz), "rms": float(np.sqrt(np.mean(res ** 2))), "chi2": float(np.sum(res ** 2) / sigma ** 2),
            "dof": len(stas) - 3, "worst_station": stas[worst],
            "worst_residual": float(dres[worst]) if np.isfinite(dres[worst]) else float(res[worst])}


# ---------------------------------------------------------------- the model's first arrival

def _layers(model):
    z = [float(v) for v in model["depth"]]
    v = [float(x) for x in model["vp"]]
    return np.array(z), np.array(v)


def first_arrival_p(model, D, zs):
    """Ray parameter (s/km) of the first P arrival at epicentral distance D (km) from a source at depth zs (km)."""
    return first_arrival(model, D, zs)[1]


def first_arrival(model, D, zs):
    """(travel time s, ray parameter s/km) of the first P arrival at epicentral distance D from depth zs."""
    z, v = _layers(model)
    m = int(np.searchsorted(z, zs, side="right") - 1)
    m = max(m, 0)
    up = [(k, (z[k + 1] if k < m else zs) - z[k]) for k in range(m + 1)]       # thicknesses above the source
    up = [(k, h) for k, h in up if h > 0]
    vmax_up = max(v[k] for k, _ in up) if up else v[m]
    best_t, best_p = np.inf, 0.0
    if up:                                                                       # the direct up-going ray
        lo, hi = 0.0, (1.0 / vmax_up) * (1 - 1e-9)

        def X(p):
            return sum(h * (p * v[k]) / np.sqrt(1 - (p * v[k]) ** 2) for k, h in up)
        if X(hi) >= D:
            for _ in range(80):
                mid = (lo + hi) / 2
                lo, hi = (mid, hi) if X(mid) < D else (lo, mid)
            p = (lo + hi) / 2
            t = sum(h / (v[k] * np.sqrt(1 - (p * v[k]) ** 2)) for k, h in up)
            best_t, best_p = t, p
    for j in range(m + 1, len(z)):                                               # head waves along interface j
        if v[j] <= max(v[:j]):
            continue
        p = 1.0 / v[j]
        legs = [(k, z[k + 1] - z[k]) for k in range(j)] + \
               [(k, (z[k + 1] - zs) if k == m else (z[k + 1] - z[k])) for k in range(m, j)]
        eta = [(h, np.sqrt(max(1 / v[k] ** 2 - p ** 2, 0.0)), p * v[k]) for k, h in legs]
        xc = sum(h * s_ / np.sqrt(1 - s_ ** 2) for h, _, s_ in eta)
        if D < xc:
            continue
        t = D * p + sum(h * e for h, e, _ in eta)
        if t < best_t:
            best_t, best_p = t, p
    return best_t, best_p


def crust_depths(model, moho_vp):
    """Source depths to scan, from the model itself: the top and middle of every layer above the Moho (the
    first layer at moho_vp or faster). A model with no Moho is scanned to its deepest layer top."""
    z, v = _layers(model)
    crust = [k for k in range(len(z)) if v[k] < moho_vp]
    crust = crust[:next((n for n, k in enumerate(crust) if k != n), len(crust))] or [0]
    out = set()
    for k in crust:
        top = z[k]
        bottom = z[k + 1] if k + 1 < len(z) else top
        out.add(top + min(0.1, (bottom - top) / 10 if bottom > top else 0.1))
        if bottom > top:
            out.add((top + bottom) / 2)
    return sorted(out)


def expected_v_range(model, D_hyp, moho_vp=7.6):
    """The first arrival's apparent velocity range at the distance S minus P implies, over the crust's depths."""
    vs = []
    for zs in crust_depths(model, moho_vp):
        D = np.sqrt(max(D_hyp ** 2 - zs ** 2, 0.0))
        if D <= 0:
            continue
        p = first_arrival_p(model, D, zs)
        if p > 0:
            vs.append(1.0 / p)
    return (min(vs), max(vs)) if vs else (None, None)


def recorded_aperture(stations, xy):
    pts = [xy[s] for s in stations if s in xy]
    if len(pts) < 2:
        return 0.0
    a = np.array(pts)
    d = np.sqrt(((a[:, None, :] - a[None, :, :]) ** 2).sum(-1))
    return float(d.max())


# ---------------------------------------------------------------- per event

def check_event(e, xy, aperture, model, s):
    """The array's verdict on one event, as columns for the event table.

    The scatter allowed about one plane is sqrt(sigma^2 + c^2): sigma the single-pick timing scatter,
    e_P / (1.96 sqrt 2), and c the wavefront's curvature across the stations that recorded this event,
    a^2 / (8 D v), with a their width, D the distance from S minus P and v the representative Vp. The test is
    not applied where curvature is so large against the crossing time a / v that the plane-wave picture is
    meaningless: when a / (8 D) exceeds s.array_curvature_ratio (1/8 by default: the source within one recorded
    width of the array)."""
    from scipy.stats import chi2
    P = {sta: t for sta, ph, t, _ in e["_picks"] if ph == "P"}
    sigma = s.e_p / (1.96 * np.sqrt(2.0))
    n_min = int(getattr(s, "array_min_stations", 4))
    out = {"apparent_velocity_km_s": None, "apparent_velocity_95": None, "backazimuth_deg": None,
           "plane_rms_s": None, "curvature_s": None, "worst_station": None, "worst_residual_s": None,
           "array_check": f"too few stations with coordinates ({n_min} needed)"}
    stas = [x for x in P if x in xy]
    if len(stas) < max(n_min, 4):
        return out
    sp = e.get("sp_median")
    a = recorded_aperture(stas, xy)
    if sp is None:
        f = fit_plane(P, xy, sigma, n_min)
        out.update(_fit_columns(f))
        out["array_check"] = "not applicable: no S minus P, so no distance"
        return out
    D = max(sp * s.km_per_s, 1e-6)
    curv = a * a / (8.0 * D * s.vp_rep)
    ratio = a / (8.0 * D)
    f = fit_plane(P, xy, float(np.hypot(sigma, curv)), n_min)
    out.update(_fit_columns(f))
    out["curvature_s"] = round(curv, 3)
    cutoff = float(getattr(s, "array_curvature_ratio", 0.125))
    if ratio > cutoff:
        out["array_check"] = (f"not applicable: about {D:.0f} km away, within {a / (8 * cutoff):.0f} km of an array "
                              f"{a:.1f} km wide, where the wavefront is not a plane")
        return out
    problems = []
    if f["v_hi"] < s.vp_min:
        problems.append(f"crosses the array at {f['v_app']:.2f} km/s, slower than any P wave in the model "
                        f"({s.vp_min:g} km/s): these P picks are not one wavefront")
    lo, hi = expected_v_range(model, D, getattr(s, "moho_vp", 7.6))
    if lo is not None and (f["v_hi"] < lo * 0.999 or f["v_lo"] > hi * 1.001):        # 0.1 per cent: rounding only
        problems.append(f"apparent velocity {f['v_lo']:.2f} to {f['v_hi']:.2f} km/s, but a first P from {D:.0f} km "
                        f"away travels across the array at {lo:.2f} to {hi:.2f} km/s in this model")
    conf = float(getattr(s, "array_confidence", 0.99))
    if f["dof"] > 0 and f["chi2"] > chi2.ppf(conf, f["dof"]):
        problems.append(f"the picks scatter {f['rms']:.2f} s about one plane, more than pick error and "
                        f"{curv:.2f} s of curvature allow ({100 * conf:.0f} per cent test)")
    if problems:
        problems.append(f"most out of line: {f['worst_station']}, {f['worst_residual']:+.2f} s from the plane "
                        f"through the other stations")
    out["array_check"] = "consistent" if not problems else "; ".join(problems)
    return out


def _fit_columns(f):
    if f is None:
        return {}
    return {"apparent_velocity_km_s": round(f["v_app"], 2) if np.isfinite(f["v_app"]) else None,
            "apparent_velocity_95": f"{f['v_lo']:.2f} to {f['v_hi']:.2f}" if np.isfinite(f["v_hi"]) else
            f"{f['v_lo']:.2f} or faster",
            "backazimuth_deg": round(f["baz"], 0), "plane_rms_s": round(f["rms"], 3),
            "worst_station": f["worst_station"], "worst_residual_s": round(f["worst_residual"], 2)}


# ---------------------------------------------------------------- validation against located events

ALIASES = {"time": ("origin_time", "origin", "time", "datetime", "date_time", "otime", "origin_utc"),
           "lat": ("latitude", "lat"), "lon": ("longitude", "lon", "long"), "depth": ("depth_km", "depth", "dep", "z")}


def read_reference(path):
    """A located catalogue: origin time, latitude, longitude and depth (km), column names matched loosely."""
    import pandas as pd
    df = pd.read_csv(path)
    low = {c.lower().strip(): c for c in df.columns}
    cols = {}
    for role, names in ALIASES.items():
        hit = next((low[n] for n in names if n in low), None)
        if hit is None:
            raise ValueError(f"The reference catalogue has no {role} column (looked for {', '.join(names)}).")
        cols[role] = hit
    t = pd.to_datetime(df[cols["time"]], utc=True, format="mixed")
    return pd.DataFrame({"epoch": (t - pd.Timestamp("1970-01-01", tz="UTC")) / pd.Timedelta(seconds=1),
                         "lat": df[cols["lat"]].astype(float), "lon": df[cols["lon"]].astype(float),
                         "depth": df[cols["depth"]].astype(float)})


def validate(events, ref, coords, s, model):
    """Each located reference event matched to one of ours by its predicted first arrival, within the array's
    own window; then the direction and apparent velocity it should have had against the plane fit."""
    import pandas as pd
    from .associate import station_distances
    xy = local_xy(coords)
    lat0 = np.mean([v[0] for v in coords.values()])
    lon0 = np.mean([v[1] for v in coords.values()])
    names, d = station_distances(coords)
    window = float(d.max()) / s.vp_min + s.e_p
    firsts = np.array([min(t for _, ph, t, _ in e["_picks"] if ph == "P") for e in events]) if events else np.array([])
    rows = []
    for r in ref.itertuples(index=False):
        dx = (r.lon - lon0) * 111.195 * np.cos(np.radians(lat0))
        dy = (r.lat - lat0) * 111.195
        D = float(np.hypot(dx, dy))
        baz_true = (np.degrees(np.arctan2(dx, dy)) + 360.0) % 360.0
        near = min(float(np.hypot(dx - x, dy - y)) for x, y in xy.values())
        t_pred = r.epoch + first_arrival(model, near, max(r.depth, 0.0))[0]
        if not len(firsts):
            continue
        k = int(np.argmin(np.abs(firsts - t_pred)))
        if abs(firsts[k] - t_pred) > window:
            continue
        e = events[k]
        chk = check_event(e, xy, 0.0, model, s)
        p_true = first_arrival_p(model, D, max(r.depth, 0.0))
        v_true = 1.0 / p_true if p_true > 0 else None
        rng = chk.get("apparent_velocity_95") or ""
        lo_hi = [float(x) for x in rng.replace(" or faster", " to inf").split(" to ")] if " to " in rng or "faster" in rng else None
        diff = None
        if chk.get("backazimuth_deg") is not None:
            diff = abs((chk["backazimuth_deg"] - baz_true + 180.0) % 360.0 - 180.0)
        rows.append({"reference_time": pd.Timestamp(r.epoch, unit="s", tz="UTC").isoformat(), "event_id": e.get("event_id"),
                     "distance_km": round(D, 1), "depth_km": r.depth, "backazimuth_expected": round(baz_true, 1),
                     "backazimuth_measured": chk.get("backazimuth_deg"), "angular_difference_deg": None if diff is None else round(diff, 1),
                     "v_expected_km_s": None if v_true is None else round(v_true, 2), "v_measured_95": rng,
                     "v_in_range": None if (lo_hi is None or v_true is None) else bool(lo_hi[0] <= v_true <= lo_hi[1]),
                     "arrival_offset_s": round(float(firsts[k] - t_pred), 2), "array_check": chk["array_check"]})
    out = pd.DataFrame(rows)
    aperture = float(d.max())
    if len(out):
        # A source under the array has no direction to measure: report events beyond the array's width separately.
        out["outside_array"] = out["distance_km"] > aperture
    judged = out[out["array_check"].map(lambda t: t == "consistent" or not str(t).startswith(("not applicable", "too few")))] if len(out) else out

    def group(sub):
        j = sub[sub["array_check"].map(lambda t: t == "consistent" or not str(t).startswith(("not applicable", "too few")))]
        return {"matched": len(sub),
                "median_angular_difference_deg": round(float(sub["angular_difference_deg"].dropna().median()), 1)
                if sub["angular_difference_deg"].notna().any() else None,
                "judged": len(j), "share_passing": round(float((j["array_check"] == "consistent").mean()), 3) if len(j) else None}
    summary = {"array_width_km": round(aperture, 1),
               "outside_array": group(out[out["outside_array"]]) if len(out) else None,
               "under_array": group(out[~out["outside_array"]]) if len(out) else None,
               "reference_events": len(ref), "matched": len(out),
               "median_angular_difference_deg": round(float(out["angular_difference_deg"].dropna().median()), 1)
               if len(out) and out["angular_difference_deg"].notna().any() else None,
               "share_v_in_range": round(float(out["v_in_range"].dropna().mean()), 3) if len(out) and out["v_in_range"].notna().any() else None,
               "judged_by_the_array_check": len(judged),
               "share_passing": round(float((judged["array_check"] == "consistent").mean()), 3) if len(judged) else None}
    return out, summary
