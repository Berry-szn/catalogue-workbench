"""The catalogue in the fixed format LOTOS and READ_autopick read, plus the event table,
the high-quality subset, the pick accounting and a README run card.

Layout, inside the results folder:

    05_catalogue/
      catalogues/<PICKER>/picks_<PICKER>_{ALL,local,intermediate,regional,unclassified}.dat
      catalogues/<PICKER>/events_<PICKER>.csv
      catalogues/<PICKER>/picks_<PICKER>_unused.csv
      catalogues/<PICKER>/HQ/picks_<PICKER>_HQ_{ALL,...}.dat
      catalogues/stations.csv
      summary.csv
      README.md

origin_UTC is the first arrival in the group, not a located origin time.
"""

import os
from datetime import datetime, timezone

import numpy as np
import pandas as pd

HEADER = "event_id,origin_UTC,station,phase,phase_index,arrival_UTC,confidence,type"
CLASSES = ("local", "intermediate", "regional", "unclassified")
EVENT_COLUMNS = ["event_id", "origin_UTC", "n_stations", "n_P", "n_S", "n_pairs", "P_spread_s", "SP_min_s",
                 "SP_median_s", "SP_max_s", "P_limit_excess_s", "SP_limit_excess_s", "violates_P_limit",
                 "violates_SP_limit", "type", "distance_km", "conf_mean", "conf_max", "P_conf_mean", "picker",
                 "apparent_velocity_km_s", "apparent_velocity_95", "backazimuth_deg", "plane_rms_s", "curvature_s",
                 "worst_station", "worst_residual_s", "array_check",
                 "wadati_k", "wadati_k_95", "wadati_t0_UTC", "wadati_rms_s", "wadati_stations", "wadati_check",
                 "hypo_lat", "hypo_lon", "hypo_depth_km", "hypo_origin_UTC", "hypo_rms_s", "hypo_picks_removed",
                 "hypo_check", "distance_km_min", "distance_km_max"]


def t2(epoch):
    """Time to two decimals, rounded (not truncated)."""
    t = round(float(epoch) * 100.0) / 100.0
    whole = int(np.floor(t))
    hund = int(round((t - whole) * 100.0))
    if hund == 100:
        whole, hund = whole + 1, 0
    return datetime.fromtimestamp(whole, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S") + f".{hund:02d}"


def conf_text(c):
    """0.20 -> 0.2, 0.35 -> 0.35, 1.00 -> 1."""
    s = f"{round(float(c), 2):.2f}".rstrip("0").rstrip(".")
    return s if s else "0"


def event_ids(events):
    """YYYYMMDDHHMMSS from the first arrival, fourteen digits. Two events starting in the same second
    take the next free second, so ids stay unique and stay fourteen digits."""
    taken = set()
    for e in sorted(events, key=lambda e: e["origin"]):
        t = int(np.floor(e["origin"]))
        while t in taken:
            t += 1
        taken.add(t)
        e["event_id"] = datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y%m%d%H%M%S")
    return events


def geometric(e, dist, g):
    """Worst excess over the P move-out and S minus P limits (negative: inside) for one event."""
    P = {sta: t for sta, ph, t, _ in e["_picks"] if ph == "P"}
    S = {sta: t for sta, ph, t, _ in e["_picks"] if ph == "S"}
    stas = sorted(P)
    from .derive import sp_slowness
    k_sp = sp_slowness(g["vs_min"], g["vp_min"], g["vp_max"], g.get("sp_limit", "ratio"))
    worst_p = worst_sp = None
    for i in range(len(stas)):
        for j in range(i + 1, len(stas)):
            d = dist.get((stas[i], stas[j]))
            if d is None:
                continue
            ex = abs(P[stas[i]] - P[stas[j]]) - (d / g["vp_min"] + g["e_p"])
            worst_p = ex if worst_p is None else max(worst_p, ex)
            if stas[i] in S and stas[j] in S:
                spi, spj = S[stas[i]] - P[stas[i]], S[stas[j]] - P[stas[j]]
                ex = abs(spi - spj) - (d * k_sp + g["e_sp"])
                worst_sp = ex if worst_sp is None else max(worst_sp, ex)
    return worst_p, worst_sp


def _r2(v):
    return None if v is None else round(float(v), 2)


def hq_fields(e, dist, g):
    """The fields the high-quality rule reads (is_hq), worked out once, so the event tables, the HQ catalogue files
    and the results table all judge an event the same way."""
    picks = e["_picks"]
    Pt = [t for _, ph, t, _ in picks if ph == "P"]
    Pc = [c for _, ph, _, c in picks if ph == "P"]
    wp, wsp = geometric(e, dist, g) if dist else (None, None)
    return {"n_stations": e["n_stations"], "n_P": len(Pt), "n_S": len(picks) - len(Pt), "n_pairs": e.get("n_pairs", 0),
            "P_limit_excess_s": _r2(wp), "SP_limit_excess_s": _r2(wsp),
            "violates_P_limit": None if wp is None else bool(wp > 0),
            "violates_SP_limit": None if wsp is None else bool(wsp > 0),
            "P_conf_mean": _r2(np.mean(Pc)) if Pc else None}


def hq_rule(s):
    """The five high-quality settings, as is_hq reads them."""
    return {"min_stations": s.hq_min_stations, "min_phases": s.hq_min_phases, "min_pairs": s.hq_min_pairs,
            "min_p_conf": s.hq_min_p_conf, "geometric": s.hq_geometric}


def hq_ok(e, dist, g, h):
    """Whether an event is high quality, by the one rule (is_hq)."""
    return is_hq(hq_fields(e, dist, g), h)


def event_row(e, picker, dist, g, km_per_s):
    picks = e["_picks"]
    Pt = [t for _, ph, t, _ in picks if ph == "P"]
    conf = [c for *_, c in picks]
    f = hq_fields(e, dist, g)
    med = e.get("sp_median")
    r2 = _r2
    return {"event_id": e["event_id"], "origin_UTC": t2(e["origin"]), "n_stations": f["n_stations"],
            "n_P": f["n_P"], "n_S": f["n_S"], "n_pairs": f["n_pairs"],
            "P_spread_s": r2(max(Pt) - min(Pt)) if Pt else None, "SP_min_s": r2(e.get("sp_min")),
            "SP_median_s": r2(med), "SP_max_s": r2(e.get("sp_max")),
            "P_limit_excess_s": f["P_limit_excess_s"], "SP_limit_excess_s": f["SP_limit_excess_s"],
            "violates_P_limit": f["violates_P_limit"], "violates_SP_limit": f["violates_SP_limit"],
            "type": e["type"], "distance_km": None if med is None else round(med * km_per_s, 1),
            "conf_mean": r2(np.mean(conf)), "conf_max": r2(max(conf)), "P_conf_mean": f["P_conf_mean"],
            "picker": picker, **array_columns(e, g), **wadati_columns(e, g), **(e.get("_hypo") or {}),
            **distance_columns(e, g)}


def distance_columns(e, g):
    """The distance range the model allows for this event's median S minus P, over source depths in the crust."""
    if not g or g.get("sp_distance") is None:
        return {}
    # The median S minus P carries pick error too: 1.96 x 1.2533 x sigma_SP / sqrt(n), the standard error of a
    # median over n stations, with sigma_SP from the S minus P margin.
    s = g.get("settings")
    n = max(int(e.get("n_pairs") or 0), 1)
    delta = 1.96 * 1.2533 * (s.e_sp / (1.96 * 2 ** 0.5)) / n ** 0.5 if s is not None else 0.0
    lo, hi = g["sp_distance"].range_km(e.get("sp_median"), delta)
    return {"distance_km_min": lo, "distance_km_max": hi}


def wadati_columns(e, g):
    """The Wadati check, when the model's Vp/Vs range is known."""
    if not g or not g.get("wadati_k") or g.get("settings") is None:
        return {}
    from .wadati import check_event
    return check_event(e, g["settings"], *g["wadati_k"])


def array_columns(e, g):
    """The array's verdict on the event, when the model and coordinates are known."""
    if not g or g.get("model") is None or not g.get("xy"):
        return {}
    from .array_check import check_event
    return check_event(e, g["xy"], g["aperture"], g["model"], g["settings"])


def pick_lines(e):
    """Rows of one event: station alphabetically, then P before S."""
    rows = sorted(e["_picks"], key=lambda p: (p[0], 0 if p[1] == "P" else 1))
    o = t2(e["origin"])
    return [f"{e['event_id']},{o},{sta},{ph},{1 if ph == 'P' else 2},{t2(t)},{conf_text(c)},{e['type']}"
            for sta, ph, t, c in rows]


def write_dat(path, events, blocks=False):
    lines = [HEADER]
    for e in events:
        lines += pick_lines(e)
        if blocks:
            lines.append("")
    from .safeio import write_text
    write_text(path, "\r\n".join(lines) + "\r\n", encoding="ascii", newline="")


def write_set(folder, stem, events, blocks):
    os.makedirs(folder, exist_ok=True)
    written = {}
    for cls in ("ALL",) + CLASSES:
        sel = events if cls == "ALL" else [e for e in events if e["type"] == cls]
        path = os.path.join(folder, f"{stem}_{cls}.dat")
        write_dat(path, sel)
        if blocks:
            write_dat(os.path.join(folder, f"{stem}_{cls}_blocks.dat"), sel, blocks=True)
        written[cls] = len(sel)
    return written


def is_hq(row, h):
    return (row["n_stations"] >= h["min_stations"] and row["n_P"] + row["n_S"] >= h["min_phases"]
            and row["n_pairs"] >= h["min_pairs"] and (row["P_conf_mean"] or 0) >= h["min_p_conf"]
            and (not h["geometric"] or (row["violates_P_limit"] is not True and row["violates_SP_limit"] is not True)))


def write_picker(root, picker, events, picks_in, unused, dist, g, h, km_per_s, blocks=False):
    """Everything for one picker. picks_in: that picker's input picks (with _row); unused: {row: reason}."""
    folder = os.path.join(root, "catalogues", picker)
    events = event_ids(events)
    rows = [event_row(e, picker, dist, g, km_per_s) for e in events]
    counts = write_set(folder, f"picks_{picker}", events, blocks)
    from .safeio import to_csv
    to_csv(pd.DataFrame(rows, columns=EVENT_COLUMNS), os.path.join(folder, f"events_{picker}.csv"), index=False,
           lineterminator="\r\n")
    if getattr((g or {}).get("settings"), "write_hq", True):
        hq_ids = {r["event_id"] for r in rows if is_hq(r, h)}
        hq_events = [e for e in events if e["event_id"] in hq_ids]
        hq_counts = write_set(os.path.join(folder, "HQ"), f"picks_{picker}_HQ", hq_events, blocks)
    else:
        hq_counts = {"ALL": None}                      # switched off: no HQ folder
    un = picks_in[picks_in["_row"].isin(list(unused))].copy()
    un["reason"] = un["_row"].map(unused)
    un[["station", "phase", "time_UTC", "confidence", "reason"]].to_csv(
        os.path.join(folder, f"picks_{picker}_unused.csv"), index=False, lineterminator="\r\n")
    in_events = sum(len(e["_picks"]) for e in events)
    rdf = pd.DataFrame(rows)
    days = max((picks_in["epoch"].max() - picks_in["epoch"].min()) / 86400.0, 1e-9) if len(picks_in) else 1.0
    n_sta = picks_in["station"].nunique() if len(picks_in) else 0
    P, S = picks_in[picks_in["phase"] == "P"], picks_in[picks_in["phase"] == "S"]
    q = (lambda x: (round(float(x.quantile(.25)), 2), round(float(x.median()), 2), round(float(x.quantile(.75)), 2))
         if len(x) else (None, None, None))
    summary = {"picker": picker, "input_picks": len(picks_in), "picks_in_events": in_events,
               "picks_unused": len(un), "accounted": in_events + len(un) == len(picks_in),
               "events": len(events), "events_per_day": round(len(events) / days, 1),
               **{f"events_{c}": counts[c] for c in CLASSES},
               "hq_events": hq_counts["ALL"],
               "S_picks_dropped_by_SP_test": int(un["reason"].astype(str).str.startswith("rejected: its S minus P").sum())
               if len(un) else 0,
               "picks_per_station_per_day_mean": round(len(picks_in) / max(n_sta, 1) / days, 1),
               "P_picks": len(P), "S_picks": len(S),
               "P_to_S_ratio": round(len(P) / len(S), 2) if len(S) else None,
               "P_conf_q25_median_q75": q(P["confidence"]), "S_conf_q25_median_q75": q(S["confidence"])}
    if len(rdf) and "array_check" in rdf:
        for cls in ("local", "intermediate", "regional", "far", "ALL"):
            sub = rdf if cls == "ALL" else rdf[rdf["type"] == cls]
            judged = sub[sub["array_check"].fillna("").map(lambda t: t == "consistent" or (
                t and not t.startswith(("not applicable", "too few"))))]
            summary[f"array_judged_{cls}"] = len(judged)
            summary[f"share_array_inconsistent_{cls}"] = (round(float((judged["array_check"] != "consistent").mean()), 3)
                                                          if len(judged) else None)
    if len(rdf) and "hypo_check" in rdf:
        hcol = rdf["hypo_check"].fillna("")
        tested = hcol.map(lambda t: bool(t) and not t.startswith("too few") and not t.startswith("not run"))
        summary["hypo_tested_ALL"] = int(tested.sum())
        summary["hypo_off_ALL"] = bool(len(hcol) and hcol.str.startswith("not run").all())
        summary["hypo_too_few_ALL"] = int(hcol.str.startswith("too few").sum())
        summary["share_hypo_no_single_source_ALL"] = (round(float(hcol[tested].str.startswith("no single").mean()), 3)
                                                      if tested.any() else None)
        summary["share_hypo_after_removing_picks_ALL"] = (round(float(hcol[tested].str.startswith("consistent after").mean()), 3)
                                                          if tested.any() else None)
    if len(rdf) and "wadati_check" in rdf:
        w = rdf["wadati_check"].fillna("")
        judged = w.map(lambda t: t == "consistent" or (t and not t.startswith(("not judged", "too few"))))
        summary["wadati_judged_ALL"] = int(judged.sum())
        summary["share_wadati_inconsistent_ALL"] = (round(float((w[judged] != "consistent").mean()), 3)
                                                    if judged.any() else None)
    for cls in ("local", "regional", "ALL"):
        sub = rdf if cls == "ALL" or not len(rdf) else rdf[rdf["type"] == cls]
        for lim in ("P", "SP"):
            col = f"violates_{lim}_limit"
            v = sub[col].dropna() if len(sub) and col in sub else pd.Series(dtype=bool)
            summary[f"share_violating_{lim}_{cls}"] = round(float(v.astype(bool).mean()), 3) if len(v) else None
    return summary


def write_stations(root, stations_df):
    os.makedirs(os.path.join(root, "catalogues"), exist_ok=True)
    if stations_df is None:
        return
    st = stations_df.rename(columns={"station": "code", "lat": "latitude", "lon": "longitude", "elev": "elevation"})
    st[["code", "latitude", "longitude", "elevation"]].to_csv(os.path.join(root, "catalogues", "stations.csv"),
                                                              index=False, lineterminator="\r\n")


def md_table(df):
    cols = [c for c in df.columns if not c.startswith(("P_conf_q", "S_conf_q"))]
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        out.append("| " + " | ".join("" if pd.isna(r[c]) else str(r[c]) for c in cols) + " |")
    return "\r\n".join(out)


def _sha_note(path):
    """The pick file's SHA-256, so a reader can tell whether they hold exactly the same input."""
    import hashlib
    try:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
        return f", SHA-256 `{h.hexdigest()}`"
    except (OSError, TypeError):
        return ""


def _ksp(g, s):
    from .derive import sp_slowness
    return sp_slowness(g["vs_min"], g["vp_min"], g["vp_max"], getattr(s, "sp_limit", "ratio"))


def write_readme(root, inputs, s, g, h, summaries, versions):
    rows = pd.DataFrame(summaries)
    lines = ["# Catalogue run card", "",
             f"Written {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} by Catalogue Workbench "
             f"{versions.get('workbench', '')}.", "",
             "## Inputs", "", f"- Picks: `{inputs['picks']}`" + _sha_note(inputs.get("picks")), f"- Data folder: `{inputs.get('data', '')}`",
             f"- Station file: `{inputs.get('stations', '')}`", "",
             "## Association (coincidence)", "",
             "Seeded on P picks in time order. From each unused P, a fixed window (it does not chain); one P per "
             "station, the first; each station's first unused S between 0.3 s and the S window after its P. A pick "
             "is never used in two events.", "",
             f"- Duplicates merged per station and phase within {s.dedup_s:g} s, highest confidence kept",
             f"- Window: {inputs.get('window', '')}", f"- Minimum distinct stations {s.min_sta}, picks {s.min_phases}, "
             f"S picks {s.min_s}", f"- S window {s.s_window_s:g} s",
             f"- Geometric limits {'enforced while grouping (P limit)' if s.pairwise else 'flagged only, nothing removed'}",
             "", "## Classification", "",
             "On the **median** S minus P over the stations with both P and S; minimum and maximum are in the event "
             "table. No such station: unclassified.", "",
             "- Classes: " + ", ".join(f"{n} < {lim:g} s" if lim is not None else f"{n} beyond" for n, lim in s.classes),
             f"- Distance: median S minus P x {s.km_per_s:.2f} km/s, from the representative velocities below", "",
             "## Derived at run time from the station geometry and the velocity model", "",
             *[f"- {line}" for line in inputs.get("derived", [])], "",
             "## Geometric consistency", "",
             "For any pair of stations i, j at distance d (3D, with elevation): |tP_i - tP_j| <= d / Vp_min + e_P and "
             + ("|SP_i - SP_j| <= d (1/Vs_min + 1/Vp_min) + e_SP (any velocity structure)."
                if getattr(s, "sp_limit", "ratio") == "strict" else
                "|SP_i - SP_j| <= d (1/Vs_min - 1/Vp_max) + e_SP (exact for constant Vp/Vs)."), "",
             f"- Vp_min {g['vp_min']:g} km/s, Vs_min {g['vs_min']:g} km/s, Vp_max {g['vp_max']:g} km/s: {g['source']}",
             f"- e_P {g['e_p']:g} s and e_SP {g['e_sp']:g} s: {g['margin_source']}",
             "- Caveat: the normal assumption underestimates the tail. A mispick is not a small error but one of "
             "seconds, so the margins cover ordinary timing scatter, not wrong picks."
             + (f" Across this array ({g['aperture']:.1f} km) the physical S minus P limit is "
                f"{g['aperture'] * _ksp(g, s):.2f} s before the margin." if g.get("aperture") else ""),
             *(["", "## Margins per picker", "",
                "These pickers ran with their own margins; every limit that depends on them was derived again.", ""]
               + [f"- {m}: e_P {ep:g} s, e_SP {esp:g} s ({src}). "
                  + "; ".join(ln for ln in pl if ln.startswith(("Event window", "S search"))) for m, ep, esp, src, pl in
                  inputs.get("per_picker", [])] if inputs.get("per_picker") else []),
             f"- S minus P limit while grouping: {'an S pick that breaks it is dropped, the event kept' if s.sp_pair_test else 'not applied'}",
             "", "## What the checks assume", "",
             "- P pair limit: holds for first arrivals, along paths inside the rock. It uses the model's slowest P; "
             "if the real rock near the surface is slower, real events break it.",
             "- S minus P pair limit: " + ("holds for any velocity structure (the strict bound)."
                                         if getattr(s, "sp_limit", "ratio") == "strict" else
                                         "exact when Vp/Vs is constant, so P and S follow the same rays; a "
                                         "consistency test otherwise. The strict bound d x (1/Vs_min + 1/Vp_min) "
                                         "is an option on the Events page."),
             *(["- The S minus P column cannot fail in this run: the same test was applied while grouping and removed "
                f"{sum(int(x.get('S_picks_dropped_by_SP_test', 0) or 0) for x in summaries)} S picks, listed in "
                "picks_PICKER_unused.csv. It is not an independent check."] if s.sp_pair_test else []),
             *(["- The P column cannot fail in this run: with Enforce the P limit on, a P that breaks it starts the "
                "next event. It is not an independent check."] if s.pairwise else []),
             "- Wadati check: S minus P against P time should fall on one line for one source, exactly when Vp/Vs is "
             "constant. Judged only when the P times spread enough to show S minus P growing; Vp/Vs is compared with "
             "the model's layers.",
             "- Hypocentre check: one source in the 1D model must fit all of an event's picks within pick error "
             "(grid search, chi-squared); pairwise limits can all pass while no single source fits. "
             + ("Events no single source fits were removed, and picks that did not fit were taken out of their events, "
                "each with its reason in picks_PICKER_unused.csv." if s.hypo_filter == "remove" else
                "Flag only: no event was removed."),
             "- distance_km is S minus P x one factor from the representative speeds, as before. distance_km_min and "
             "distance_km_max invert S minus P with the model's own P and S first arrivals for every source depth "
             "through the crust, widened by the standard error of the median S minus P (1.96 x 1.2533 x sigma_SP / sqrt n, "
             "sigma_SP from the S minus P margin): the range the model allows when the depth is not known. It does not "
             "include the model's own error.",
             "- The chance test is an estimate: it undercounts false events from noise coherent across stations "
             "(wind, tremor) and overcounts a little because real picks are shifted too.",
             "", "## The array as a second witness", "",
             "Each event's P picks (four or more stations with coordinates) are fitted with a plane wave: apparent "
             "velocity, back azimuth and scatter, with 95 per cent ranges, using a single-pick timing scatter of "
             f"e_P / (1.96 x sqrt 2) = {s.e_p / (1.96 * 2 ** 0.5):.3f} s. The test applies only beyond the distance "
             "where a curved wavefront still looks flat within e_P: array width squared / (8 x representative Vp x "
             f"e_P), {g.get('near_km', float('nan')):.0f} km here. Beyond it, an event is flagged if its wavefront "
             "crosses the array slower than any P wave in the model, if its apparent velocity falls outside what the "
             "model's first P from the distance its S minus P implies would give (source depths from the surface to "
             "the Moho), or if its picks scatter about the plane more than pick error allows (chi-squared, 99 per cent, "
             "a stated choice). Travel times: a flat layered model, direct and head waves.",
             f"- S picks looked for up to {s.s_window_s:g} s after their P", "",
             "## High-quality subset", "",
             f"- At least {h['min_stations']} stations, {h['min_phases']} phases, {h['min_pairs']} stations with both P "
             f"and S, mean P confidence {h['min_p_conf']:g}, geometric limits {'passed' if h['geometric'] else 'not used'}",
             "", "## Format", "",
             "One row per pick: event_id (YYYYMMDDHHMMSS), origin_UTC, station, phase, phase_index (1 P, 2 S), "
             "arrival_UTC, confidence, type. **origin_UTC is the first arrival in the group, not a located origin "
             "time.** Times to 0.01 s; confidence to two places with trailing zeros removed; rows by station, then P "
             "before S; CRLF line endings.", "",
             "## Results", "", md_table(rows) if len(rows) else "No events.", ""]
    with open(os.path.join(root, "README.md"), "w", encoding="utf-8", newline="") as f:
        f.write("\r\n".join(lines))
    rows.to_csv(os.path.join(root, "summary.csv"), index=False, lineterminator="\r\n")
