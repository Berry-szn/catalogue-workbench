"""Every limit the association uses, derived at run time from the station geometry and the
velocity model, never stored as a number that suited one network.

    velocities     slowest P and S, fastest P: from the model's layers
    representative crustal Vp and Vs: thickness-weighted slowness mean down to the first layer
                   with Vp >= 7.6 km/s (the Moho), unless the user states them
    event window   furthest station pair / slowest P + e_P
    P pair limit   d_ij / slowest P + e_P, for every pair
    S-P pair limit d_ij x (1/slowest S - 1/fastest P) + e_SP, for every pair
    S search       largest finite class boundary + furthest pair x (1/Vs_rep - 1/Vp_rep) + e_SP
    distance       S minus P x Vp_rep Vs_rep / (Vp_rep - Vs_rep)

The margins e_P and e_SP describe pick timing, not geometry, so they cannot be derived here;
their source is stated with them.
"""

import numpy as np

REFERENCE_NAME = "ak135 crust and upper mantle (global reference, Kennett et al. 1995)"
REFERENCE = {"depth": [0.0, 20.0, 35.0, 77.5, 120.0],
             "vp": [5.80, 6.50, 8.04, 8.045, 8.05],
             "vs": [3.46, 3.85, 4.48, 4.49, 4.50]}
MOHO_VP = 7.6


def _slowness_mean(depth, vp, vs, top_k, bottom):
    """Thickness-weighted slowness mean from the surface to `bottom` km."""
    hs, ks = [], []
    for k in range(top_k):
        lo = depth[k]
        hi = depth[k + 1] if k + 1 < len(depth) else bottom
        hi = min(hi, bottom)
        if hi > lo:
            hs.append(hi - lo)
            ks.append(k)
    if not hs:
        return vp[0], vs[0], 0.0
    H = sum(hs)
    return (H / sum(h / vp[k] for h, k in zip(hs, ks)), H / sum(h / vs[k] for h, k in zip(hs, ks)), H)


def sp_slowness(vs_min, vp_min, vp_max, mode="ratio"):
    """Seconds of S minus P difference allowed per km between two stations.
    ratio:  1/Vs_min - 1/Vp_max. Exact when Vp/Vs is constant, so P and S follow the same rays (the tightest
            bound then is 1/Vs_min - 1/Vp_min; this one is looser, so it holds); a consistency test otherwise.
    strict: 1/Vs_min + 1/Vp_min. Holds for any velocity structure, since |d(T_S - T_P)| <= |dT_S| + |dT_P|."""
    if mode == "strict":
        return 1.0 / vs_min + 1.0 / vp_min
    return 1.0 / vs_min - 1.0 / vp_max


SP_TEXT = {"ratio": "d x (1/{vs:g} - 1/{vpx:g})", "strict": "d x (1/{vs:g} + 1/{vpn:g})"}


def model_summary(model, name="", depth_limit=0.0, moho_vp=MOHO_VP):
    depth = [float(x) for x in model["depth"]]
    vp = [float(x) for x in model["vp"]]
    vs = [float(x) for x in model["vs"]]
    i_p, i_s, i_max = int(np.argmin(vp)), int(np.argmin(vs)), int(np.argmax(vp))
    crust = [k for k in range(len(depth)) if vp[k] < moho_vp]
    crust = crust[:next((n for n, k in enumerate(crust) if k != n), len(crust))]      # contiguous from the top
    closed = [k for k in crust if k + 1 < len(depth)]
    if depth_limit and depth_limit > 0:
        vp_rep, vs_rep, H = _slowness_mean(depth, vp, vs, len(depth), float(depth_limit))
        rep_text = (f"slowness mean from the surface to {depth_limit:g} km, the depth range set for the events")
    elif closed:
        h = [depth[k + 1] - depth[k] for k in closed]
        H = sum(h)
        vp_rep = H / sum(hh / vp[k] for hh, k in zip(h, closed))
        vs_rep = H / sum(hh / vs[k] for hh, k in zip(h, closed))
        rep_text = (f"slowness mean over the whole crust, {H:g} km, from the surface to the layer at "
                    f"{depth[closed[-1] + 1]:g} km (Vp {vp[closed[-1] + 1]:g}). For shallow local events this may "
                    f"be too fast: set the depth range the events occupy, or state the velocities")
    else:
        vp_rep, vs_rep = vp[0], vs[0]
        rep_text = "the top layer (the model has no crust above a Moho to average over)"
    return {"name": name, "vp_min": vp[i_p], "vs_min": vs[i_s], "vp_max": vp[i_max],
            "vp_min_at": depth[i_p], "vs_min_at": depth[i_s], "vp_max_at": depth[i_max],
            "vp_rep": vp_rep, "vs_rep": vs_rep, "rep_text": rep_text}


def pair_extremes(coords, stations=None):
    from .associate import station_distances
    use = {k: v for k, v in coords.items() if stations is None or k in stations}
    if len(use) < 2:
        return None
    names, d = station_distances(use)
    iu = np.triu_indices(len(names), 1)
    vals = d[iu]
    far, near = int(np.argmax(vals)), int(np.argmin(vals))
    return {"n": len(names),
            "far": (names[iu[0][far]], names[iu[1][far]], float(vals[far])),
            "near": (names[iu[0][near]], names[iu[1][near]], float(vals[near]))}


def resolve(s, model=None, name="", coords=None, stations=None):
    """A copy of AssocSettings s with every derived value filled in, and the lines that explain
    each one. Stated values (s.vp_rep, s.vs_rep, s.s_window_s above zero) are kept and said to be stated."""
    from .associate import AssocSettings
    model, name = (model, name) if model else (REFERENCE, REFERENCE_NAME)
    ms = model_summary(model, name, getattr(s, "rep_depth_km", 0.0), getattr(s, "moho_vp", MOHO_VP))
    r = AssocSettings.from_json(s.to_json())
    stated_v = [k for k in ("vp_min", "vs_min", "vp_max") if getattr(s, k, 0)]
    r.vp_min = s.vp_min or ms["vp_min"]
    r.vs_min = s.vs_min or ms["vs_min"]
    r.vp_max = s.vp_max or ms["vp_max"]
    stated_rep = bool(s.vp_rep and s.vs_rep)
    vp_rep, vs_rep = (s.vp_rep, s.vs_rep) if stated_rep else (ms["vp_rep"], ms["vs_rep"])
    r.vp_rep, r.vs_rep = vp_rep, vs_rep
    r.km_per_s = vp_rep * vs_rep / (vp_rep - vs_rep)
    k_sp = sp_slowness(r.vs_min, r.vp_min, r.vp_max, getattr(s, "sp_limit", "ratio"))
    k_rep = 1.0 / vs_rep - 1.0 / vp_rep
    r.velocity_source = (f"{name}: slowest P {r.vp_min:g} km/s (layer at {ms['vp_min_at']:g} km), slowest S "
                         f"{r.vs_min:g} km/s (at {ms['vs_min_at']:g} km), fastest P {r.vp_max:g} km/s "
                         f"(at {ms['vp_max_at']:g} km)")
    if stated_v:
        r.velocity_source += "; stated instead: " + ", ".join(f"{k} {getattr(s, k):g}" for k in stated_v)
    lines = [f"Velocities from {r.velocity_source}."]
    r.reference_warning = ""
    r.s_window_warning = ""
    if name == REFERENCE_NAME and coords:
        px0 = pair_extremes(coords, stations)
        if px0:
            dmax0 = px0["far"][2]
            r.reference_warning = (f"ak135's slowest P of {r.vp_min:g} km/s gives a {dmax0 / r.vp_min + r.e_p:.1f} s "
                                   f"window on a {dmax0:.1f} km array. A local model with slower near-surface "
                                   f"velocities usually gives a longer one. Is ak135 right for this network?")
            lines.insert(0, "WARNING: " + r.reference_warning)
    lines.append(f"Representative crust, for distance and the S search: Vp {vp_rep:.2f} and Vs {vs_rep:.2f} km/s, "
                 + ("as stated." if stated_rep else f"{ms['rep_text']}."))
    lines.append(f"Distance = S minus P x {vp_rep:.2f} x {vs_rep:.2f} / ({vp_rep:.2f} - {vs_rep:.2f}) = S minus P x "
                 f"{r.km_per_s:.2f} km/s.")
    left_out = sorted(getattr(s, "exclude_stations", None) or [])
    if left_out:
        lines.append(f"Stations left out of the events: {', '.join(left_out)}. Their picks stay in the pick files; "
                     f"tick them again in section 1 to use them.")
        if stations is not None:
            stations = set(stations) - set(left_out)
    if coords and stations is not None:
        missing = sorted(set(stations) - set(coords))
        if missing:
            n_all, n_with = len(set(stations)), len(set(stations) & set(coords))
            lines.insert(0, f"WARNING: only {n_with} of the {n_all} stations with picks have coordinates in the station "
                            f"file (without: {', '.join(missing[:8])}{', ...' if len(missing) > 8 else ''}). The event "
                            f"window, the pair limits, the array and hypocentre checks and locating use those {n_with} "
                            f"only. Add the others to the station file.")
    px = pair_extremes(coords, stations) if coords else None
    if px:
        a, b, dmax = px["far"]
        c, e, dmin = px["near"]
        among = ("stations with picks in this run" if stations is not None else
                 "stations in the station file (no picks yet, so every station counts)")
        lines.append(f"Event window: {a} and {b} are the furthest apart of the {px['n']} {among}, {dmax:.1f} km; "
                     f"{dmax:.1f} / {r.vp_min:g} + {r.e_p:g} = {dmax / r.vp_min + r.e_p:.1f} s"
                     + ("." if s.window_mode == "array" else f" (not in use: the window is fixed at {s.coinc_s:g} s)."))
        lines.append(f"P pair limit, d / {r.vp_min:g} + {r.e_p:g}: from {dmin / r.vp_min + r.e_p:.2f} s for {c} and "
                     f"{e} ({dmin:.1f} km) to {dmax / r.vp_min + r.e_p:.2f} s for {a} and {b}.")
        mode = getattr(s, "sp_limit", "ratio")
        form = SP_TEXT.get(mode, SP_TEXT["ratio"]).format(vs=r.vs_min, vpx=r.vp_max, vpn=r.vp_min)
        why = ("exact when Vp/Vs is constant, a consistency test otherwise" if mode != "strict"
               else "holds for any velocity structure")
        lines.append(f"S minus P pair limit, {form} + {r.e_sp:g} ({why}): from "
                     f"{dmin * k_sp + r.e_sp:.2f} s for {c} and {e} to {dmax * k_sp + r.e_sp:.2f} s for {a} and {b}.")
        spread = dmax * k_rep
    else:
        if not coords:
            why = "No station coordinates (choose a station file on the Open page)"
        elif stations is not None and not set(stations) & set(coords):
            why = "None of the stations with picks is in the station file"
        else:
            why = "Fewer than two stations with picks have coordinates"
        lines.append(f"{why}: the window is the fixed one and the pair limits cannot be applied.")
        spread, dmax = 0.0, 0.0
    finite = [lim for _, lim in s.classes if lim is not None]
    if s.s_window_s and s.s_window_s > 0:
        r.s_window_s = float(s.s_window_s)
        lines.append(f"S search: {r.s_window_s:g} s after each P, as stated.")
        finite = [(n, lim) for n, lim in s.classes if lim is not None]
        blocked = [n for i, (n, lim) in enumerate(s.classes) if i > 0 and s.classes[i - 1][1] is not None
                   and s.classes[i - 1][1] >= r.s_window_s]
        if finite and r.s_window_s < max(lim for _, lim in finite):
            r.s_window_warning = (f"S picks are looked for only {r.s_window_s:g} s after each P, so no S minus P can "
                                  f"exceed {r.s_window_s:g} s and no event can be classed "
                                  f"{', '.join(blocked) if blocked else 'beyond the first class'}. Set Look for S up to "
                                  f"back to derived unless that is intended.")
            lines.insert(0, "WARNING: " + r.s_window_warning)
    elif finite:
        top = max(finite)
        r.s_window_s = top + spread + r.e_sp
        lines.append(f"S search: the largest class boundary {top:g} s + the most S minus P can vary across "
                     f"{dmax:.1f} km at the representative speeds, {spread:.1f} s, + {r.e_sp:g} = "
                     f"{r.s_window_s:.1f} s after each P.")
    else:
        r.s_window_s = dmax * k_sp + r.e_sp if dmax else r.e_sp
        lines.append(f"S search: no class has an upper boundary to derive from, so the S minus P pair limit across "
                     f"the furthest pair is used: {r.s_window_s:.1f} s. Give the classes a boundary or state a "
                     f"value.")
    if getattr(s, "min_phases", 0) <= getattr(s, "min_sta", 0):
        lines.append(f"Minimum picks ({s.min_phases}) is not above Minimum stations ({s.min_sta}): every event already "
                     f"has a P at each of its stations, so this setting decides nothing.")
    sigma = r.e_p / (1.96 * 2 ** 0.5)
    cut = float(getattr(s, "array_curvature_ratio", 0.125))
    from .array_check import crust_depths
    zs = crust_depths(model, getattr(s, "moho_vp", MOHO_VP))
    if px:
        a = px["far"][2]
        c100, c200 = a * a / (8 * 100 * r.vp_rep), a * a / (8 * 200 * r.vp_rep)
        lines.append(f"Array check: single-pick scatter e_P / (1.96 x sqrt 2) = {sigma:.3f} s. Curvature across the "
                     f"stations that recorded an event, a^2 / (8 D x {r.vp_rep:.2f}): for the whole array ({a:.1f} km) "
                     f"{c100:.2f} s at 100 km and {c200:.2f} s at 200 km, added to the scatter allowed. Not applied "
                     f"when a / (8 D) > {cut:g}: nearer than {a / (8 * cut):.0f} km for the whole array.")
    from .wadati import k_range
    k_lo, k_hi = k_range(model)
    km = float(getattr(s, "wadati_k_margin", 0.0))
    lines.append(f"Wadati check: Vp/Vs {k_lo:.2f} to {k_hi:.2f} from the model's layers"
                 + (f", widened by {km:g} either side" if km else "") +
                 f"; S minus P scatter e_SP / (1.96 x sqrt 2) = {r.e_sp / (1.96 * 2 ** 0.5):.3f} s and P scatter "
                 f"{sigma:.3f} s; at least {max(int(getattr(s, 'wadati_min_stations', 3)), 3)} stations with P and S; "
                 f"scatter test at {100 * float(getattr(s, 'wadati_confidence', 0.99)):.0f} per cent.")
    lines.append(f"Distance ranges: S minus P inverted with the model's own P and S first arrivals for source depths "
                 f"from {zs[0]:.1f} to {zs[-1]:.1f} km (the crust's layers), reported as the smallest and largest "
                 f"hypocentral distance, widened by the standard error of the median S minus P from the S minus P margin; "
                 f"distance_km keeps the single factor above.")
    lines.append(f"Array check: at least {int(getattr(s, 'array_min_stations', 4))} stations with P; scatter test at "
                 f"{100 * float(getattr(s, 'array_confidence', 0.99)):.0f} per cent; source depths scanned from the "
                 f"model's crust, {zs[0]:.1f} to {zs[-1]:.1f} km, down to the first layer at "
                 f"{getattr(s, 'moho_vp', MOHO_VP):g} km/s or faster.")
    if coords and len(coords) >= 2:
        from .array_check import local_xy
        xy_ = local_xy(coords)
        rad = max(float((x * x + y * y) ** 0.5) for x, y in xy_.values())
        fin = [lim for _, lim in r.classes if lim is not None]
        reach = max(fin) * r.km_per_s if fin else rad
        zmax = max(crust_depths(model, getattr(s, "moho_vp", MOHO_VP))[-1], 1.0)
        step = max(sigma * r.vp_min, (reach + 2 * rad) / 2000.0)
        mode = getattr(s, "hypo_filter", "flag")
        lines.append(f"Hypocentre check: grid search {reach + rad:.0f} km either side of the array's centre (the largest "
                     f"class boundary at the representative speeds, {reach:.0f} km, plus the array's {rad:.1f} km), "
                     f"depths to {zmax:.0f} km, cells down to {step:.2f} km (one P pick error at the slowest P); "
                     f"chi-squared at {100 * float(getattr(s, 'hypo_confidence', 0.99)):.0f} per cent; "
                     + ("events no single source fits are removed." if mode == "remove" else "flag only."))
    r._model_table = model
    r._model_name = name
    r._unresolved = s
    r.resolved = True
    return r, lines
