"""Station terms and the velocity model, measured from located manual events.

Residuals   for every manual pick of a located event: observed time - origin time - the model's first-arrival time
            from that hypocentre (flat layered model, direct and head waves, stations at the surface). Only events
            inside the hypocentre search region (the reach of the largest class boundary plus the array's extent)
            are used: beyond it a flat model's travel times do not hold; the events left out are counted.
Station     each event's own median residual per phase is removed first, so an error in its origin time is not
terms       taken for a station delay; then per station and phase: the median, a robust sigma (1.4826 x MAD), the
            count, the standard error of the median (1.2533 sigma / sqrt n), and whether it differs from zero by more
            than 1.96 standard errors.
P-limit     for each event that breaks the P pair limit, the station pairs that break it; each station's share of
breaks      those breaks shows whether a few stations cause most of them.
Model       variants of the chosen model, varied one way at a time from the best so far: the top layer's speeds,
search      Vp/Vs, and all speeds together, over stated ranges. Every variant relocates every event with the manual
            picks (the hypocentre grid search) and is scored by the weighted misfit per pick. The best variant is
            offered as a model file; nothing is applied unless the user chooses it. With few events this is a
            calibration of the chosen model, not a tomography.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .hypocentre import TravelTimes, first_arrival_table, grid_fit


@dataclass
class SearchRanges:
    top_factor: tuple = (0.6, 1.2, 0.05)      # the top layer's Vp and Vs times this
    vpvs: tuple = (1.60, 2.00, 0.05)          # Vp/Vs, applied to every layer (Vs = Vp / k)
    all_factor: tuple = (0.90, 1.10, 0.02)    # every speed times this
    rounds: int = 2                           # passes over the three, each from the best so far


def _xy(lat, lon, lat0, lon0):
    return (lon - lon0) * 111.195 * np.cos(np.radians(lat0)), (lat - lat0) * 111.195


def usable(manual, coords, max_km):
    """Located events whose epicentre lies within max_km of the array's centre, where a flat layered model's travel
    times hold. Returns (kept, left out with their distances). A teleseism recorded by the analyst is real data, but
    not something this model can predict."""
    lat0 = float(np.mean([v[0] for v in coords.values()]))
    lon0 = float(np.mean([v[1] for v in coords.values()]))
    kept, out = [], []
    for ev in manual:
        if ev.get("lat") is None or ev.get("origin") is None or ev.get("depth") is None:
            continue
        x, y = _xy(ev["lat"], ev["lon"], lat0, lon0)
        d = float(np.hypot(x, y))
        (kept if d <= max_km else out).append(ev if d <= max_km else (ev["event"], round(d, 1)))
    return kept, out


def residuals(manual, coords, model):
    """Observed minus predicted for every manual pick of a located event, at stations with coordinates."""
    ms = {"depth": model["depth"], "vp": model["vs"]}
    rows = []
    for ev in manual:
        if ev.get("lat") is None or ev.get("origin") is None or ev.get("depth") is None:
            continue
        for sta, ph, t in ev["picks"]:
            if sta not in coords:
                continue
            x, y = _xy(coords[sta][0], coords[sta][1], ev["lat"], ev["lon"])
            D = float(np.hypot(x, y))
            T = first_arrival_table(model if ph == "P" else ms, np.array([D]), max(ev["depth"], 0.0))[0]
            rows.append({"event": ev["event"], "station": sta, "phase": ph, "distance_km": round(D, 2),
                         "residual_s": float(t - ev["origin"] - T)})
    return pd.DataFrame(rows)


def station_terms(res):
    """Per station and phase, after removing each event's own median residual."""
    if not len(res):
        return pd.DataFrame()
    r = res.copy()
    r["demeaned_s"] = r["residual_s"] - r.groupby(["event", "phase"])["residual_s"].transform("median")
    out = []
    for (sta, ph), g in r.groupby(["station", "phase"]):
        v = g["demeaned_s"].values
        med = float(np.median(v))
        sig = 1.4826 * float(np.median(np.abs(v - med)))
        se = 1.2533 * sig / np.sqrt(len(v)) if len(v) > 1 else np.nan
        out.append({"station": sta, "phase": ph, "events": len(v), "term_s": round(med, 3),
                    "robust_sigma_s": round(sig, 3), "standard_error_s": round(float(se), 3) if se == se else None,
                    "significant": bool(len(v) >= 3 and se > 0 and abs(med) > 1.96 * se)})
    return pd.DataFrame(out).sort_values(["phase", "term_s"])


def p_limit_breaks(events, coords, s):
    """Each station's share of the station pairs that break the P limit, over all events of one picker."""
    from .associate import station_distances
    names, d = station_distances(coords)
    idx = {n: i for i, n in enumerate(names)}
    count, seen, broken_events = {}, {}, 0
    for e in events:
        P = {sta: t for sta, ph, t, _ in e["_picks"] if ph == "P" and sta in idx}
        stas = sorted(P)
        hit = False
        for i, a in enumerate(stas):
            for b in stas[i + 1:]:
                for c in (a, b):
                    seen[c] = seen.get(c, 0) + 1
                if abs(P[a] - P[b]) > d[idx[a], idx[b]] / s.vp_min + s.e_p:
                    count[a] = count.get(a, 0) + 1
                    count[b] = count.get(b, 0) + 1
                    hit = True
        broken_events += hit
    total = sum(count.values()) / 2 or 1
    rows = [{"station": k, "pairs_breaking": v, "pairs_in_events": seen.get(k, 0),
             "share_of_breaking_pairs": round(v / total, 3), "breaking_rate": round(v / max(seen.get(k, 1), 1), 3)}
            for k, v in count.items()]
    out = pd.DataFrame(rows).sort_values("pairs_breaking", ascending=False) if rows else pd.DataFrame(
        columns=["station", "pairs_breaking", "pairs_in_events", "share_of_breaking_pairs", "breaking_rate"])
    return out, {"events": len(events), "events_breaking": broken_events}


def _variant(model, top=1.0, k=None, scale=1.0):
    vp = np.asarray(model["vp"], float) * scale
    vs = np.asarray(model["vs"], float) * scale if k is None else vp / k
    vp[0] *= top
    vs[0] *= top
    return {"depth": list(model["depth"]), "vp": [round(float(v), 4) for v in vp], "vs": [round(float(v), 4) for v in vs]}


def misfit(manual, coords, model, s, half, z_max, step):
    """Relocate every located manual event with its manual picks in this model; the weighted misfit per pick."""
    from .array_check import local_xy
    xy = local_xy(coords)
    tt = TravelTimes(model, d_max=2 * half + 2 * max(np.hypot(*v) for v in xy.values()), z_max=z_max, step=step)
    from .hypocentre import pick_sigmas
    sig_p, sig_s = pick_sigmas(s.e_p, s.e_sp)
    chi, n = 0.0, 0
    for ev in manual:
        picks = [(sta, ph, t) for sta, ph, t in ev["picks"] if sta in xy]
        if len(picks) < 5:
            continue
        sx = np.array([xy[p[0]][0] for p in picks])
        sy = np.array([xy[p[0]][1] for p in picks])
        t = np.array([p[2] for p in picks])
        is_s = np.array([p[1] == "S" for p in picks])
        w = np.where(is_s, 1 / sig_s, 1 / sig_p)
        *_, c, _ = grid_fit(sx, sy, t - t.min(), is_s, w, tt, half, z_max)
        chi += c
        n += len(picks)
    return chi / max(n, 1), n


def model_search(manual, coords, model, s, ranges=None, progress=None):
    """One way at a time from the best so far: the top layer, Vp/Vs, all speeds. Returns (best model, table)."""
    from .hypocentre import setup
    ranges = ranges or SearchRanges()
    say = progress or (lambda _t: None)
    ctx = setup(coords, s, model)
    half, z_max, step = ctx["half"], ctx["z_max"], ctx["step"]
    manual, _ = usable(manual, coords, half)
    best = {"top": 1.0, "k": None, "scale": 1.0}
    k0 = float(np.median(np.asarray(model["vp"], float) / np.asarray(model["vs"], float)))
    rows = []

    def score(p):
        m = _variant(model, p["top"], p["k"], p["scale"])
        val, n = misfit(manual, coords, m, s, half, z_max, step)
        rows.append({"top_layer_factor": p["top"], "vp_vs": p["k"] if p["k"] else round(k0, 3),
                     "all_speeds_factor": p["scale"], "misfit_per_pick": round(val, 4), "picks": n})
        return val

    current = score(best)
    for rnd in range(ranges.rounds):
        for key, (lo, hi, st) in (("top", ranges.top_factor), ("k", ranges.vpvs), ("scale", ranges.all_factor)):
            say(f"Round {rnd + 1}: varying {'the top layer' if key == 'top' else 'Vp/Vs' if key == 'k' else 'all speeds'}")
            for v in np.round(np.arange(lo, hi + st / 2, st), 4):
                trial = dict(best, **{key: float(v)})
                if trial == best:
                    continue
                val = score(trial)
                if val < current:
                    current, best = val, trial
    table = pd.DataFrame(rows).drop_duplicates(["top_layer_factor", "vp_vs", "all_speeds_factor"]).sort_values("misfit_per_pick")
    return _variant(model, best["top"], best["k"], best["scale"]), table, best


def write_model(path, model, note=""):
    """A model file the Events page can load: depth, Vp, Vs per line."""
    lines = [f"# {note}"] if note else []
    lines += [f"{z:g} {vp:.4f} {vs:.4f}" for z, vp, vs in zip(model["depth"], model["vp"], model["vs"])]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def breaks_against_manual(events, manual, coords, s, tol=0.5):
    """For events matched to manual events: of the station pairs that break the P limit, how many have both picks
    agreeing with the analyst (within tol), and how far the others are from the analyst's pick."""
    from .agreement import pair_matches
    from .associate import station_distances
    names, d = station_distances(coords)
    idx = {n: i for i, n in enumerate(names)}
    m_ev = [{"_picks": [(a, b, c, 1.0) for a, b, c in e["picks"]], "origin": min(c for _, _, c in e["picks"])}
            for e in manual]
    agree, disagree, offsets = 0, 0, []
    for i, j, _ in pair_matches(m_ev, events, s.dedup_s):
        man_p = {a: c for a, b, c in manual[i]["picks"] if b == "P"}
        P = {a: t for a, b, t, _ in events[j]["_picks"] if b == "P" and a in idx}
        stas = sorted(P)
        for x in range(len(stas)):
            for y in range(x + 1, len(stas)):
                a, b = stas[x], stas[y]
                if abs(P[a] - P[b]) > d[idx[a], idx[b]] / s.vp_min + s.e_p:
                    ok = [c in man_p and abs(P[c] - man_p[c]) <= tol for c in (a, b)]
                    if all(ok):
                        agree += 1
                    else:
                        disagree += 1
                        offsets += [P[c] - man_p[c] for c in (a, b) if c in man_p and abs(P[c] - man_p[c]) > tol]
    return {"breaking_pairs": agree + disagree, "both_agree_with_analyst": agree,
            "a_pick_the_analyst_did_not_make": disagree,
            "median_offset_s": round(float(np.median(offsets)), 2) if offsets else None,
            "share_late": round(float(np.mean(np.array(offsets) > 0)), 2) if offsets else None}


def at_edges(best, ranges):
    """Which searched values ended at the edge of their range: the best may lie beyond it."""
    edges = []
    for key, (lo, hi, st), label in (("top", ranges.top_factor, "top-layer factor"), ("k", ranges.vpvs, "Vp/Vs"),
                                     ("scale", ranges.all_factor, "all-speeds factor")):
        v = best.get(key)
        if v is not None and (abs(v - lo) < st / 2 or abs(v - hi) < st / 2):
            edges.append(f"{label} {v:g} (range {lo:g} to {hi:g})")
    return edges


def _terms_text(terms, sig):
    """The largest significant term, and the largest of all when that one is not significant."""
    if not len(terms):
        return ""
    if len(sig):
        top = sig.loc[sig["term_s"].abs().idxmax()]
        text = f"; the largest of those is {top.term_s:+.3f} s ({top.station} {top.phase}, {int(top.events)} events)"
    else:
        text = "; none is significant"
    big = terms.loc[terms["term_s"].abs().idxmax()]
    if not bool(big["significant"]):
        text += (f"; the largest of all, {big.term_s:+.3f} s ({big.station} {big.phase}, {int(big.events)} events), is "
                 f"not significant")
    return text


def run_calibration(out_dir, manual_paths, coords, s, model, model_name="", picks=None, picker=None, ranges=None,
                    progress=None):
    """Everything, written to out_dir: residuals, station terms, the P-limit diagnosis, the model search, a model
    file and a README with the inputs. Returns a dict of the results."""
    import glob
    import hashlib
    import os
    from datetime import datetime, timezone
    from pathlib import Path
    from . import __version__
    from .associate import associate
    from .benchmark import read_manual
    from .hypocentre import setup
    say = progress or (lambda _t: None)
    ranges = ranges or SearchRanges()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    manual_all, notes = read_manual(manual_paths)
    half = setup(coords, s, model)["half"]
    manual, left_out = usable(manual_all, coords, half)
    if len(manual) < 5:
        raise ValueError(f"Only {len(manual)} located manual events lie within {half:.0f} km of the array; at least 5 "
                         "are needed.")
    say("Station terms")
    res = residuals(manual, coords, model)
    terms = station_terms(res)
    res.to_csv(out / "residuals.csv", index=False)
    terms.to_csv(out / "station_terms.csv", index=False)
    result = {"used": len(manual), "left_out": left_out, "terms": terms}
    if picks is not None and picker:
        say(f"Where {picker}'s events break the P limit")
        ev = associate(picks[picks["model"] == picker], s, coords=coords)
        br, cnt = p_limit_breaks(ev, coords, s)
        br.to_csv(out / "p_limit_breaks.csv", index=False)
        result.update({"breaks": br, "break_counts": cnt, "against_manual": breaks_against_manual(ev, manual, coords, s)})
    say("Searching variants of the model")
    best_model, table, best = model_search(manual, coords, model, s, ranges, progress)
    table.to_csv(out / "model_search.csv", index=False)
    edges = at_edges(best, ranges)
    base = table[(table.top_layer_factor == 1.0) & (table.all_speeds_factor == 1.0)]["misfit_per_pick"].min()
    write_model(out / "suggested_model.txt", best_model,
                f"variant of {model_name or 'the chosen model'}: top layer x{best['top']:g}, Vp/Vs "
                f"{best['k'] if best['k'] else 'as before'}, all speeds x{best['scale']:g}")
    result.update({"best": best, "best_model": best_model, "edges": edges, "misfit_model": float(base),
                   "misfit_best": float(table["misfit_per_pick"].min())})
    files = []
    for p in ([manual_paths] if isinstance(manual_paths, str) else manual_paths):
        files += [f for f in glob.glob(os.path.join(p, "**", "*"), recursive=True) if os.path.isfile(f)] \
            if os.path.isdir(p) else [p]
    h = hashlib.sha256()
    for f in sorted(files):
        h.update(open(f, "rb").read())
    sig = terms[terms["significant"]] if len(terms) else terms
    lines = ["# Station terms and velocity model", "", "## Inputs", "",
             f"- Catalogue Workbench {__version__}, {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC",
             f"- Manual picks: {len(files)} files, SHA-256 of them all `{h.hexdigest()}`",
             f"- Velocity model: {model_name or 'as given'}; margins P {s.e_p:g} s, S minus P {s.e_sp:g} s "
             f"({getattr(s, 'margin_source', '')})",
             f"- Search ranges: top layer {ranges.top_factor}, Vp/Vs {ranges.vpvs}, all speeds {ranges.all_factor}, "
             f"{ranges.rounds} rounds", "",
             "## Results", "",
             f"- Located manual events used: {len(manual)}; left out beyond {half:.0f} km, where a flat model's travel "
             f"times do not hold: {', '.join(f'{e} ({d:g} km)' for e, d in left_out) or 'none'}.",
             f"- Station terms: {len(sig)} of {len(terms)} differ from zero by more than 1.96 standard errors"
             + _terms_text(terms, sig) + "."]
    if "break_counts" in result:
        c, am = result["break_counts"], result["against_manual"]
        lines += [f"- {picker}: {c['events_breaking']} of {c['events']} events break the P limit. In events matched to "
                  f"manual events, {am['breaking_pairs']} breaking pairs: both picks agree with the analyst in "
                  f"{am['both_agree_with_analyst']}, one pick the analyst did not make in "
                  f"{am['a_pick_the_analyst_did_not_make']}"
                  + (f" (median {am['median_offset_s']:+.2f} s from the analyst's pick, {am['share_late']:.0%} late)."
                     if am["median_offset_s"] is not None else ".")]
    lines += [f"- Model search: misfit per pick {base:.4f} for the chosen model, {result['misfit_best']:.4f} for the best "
              f"variant (top layer x{best['top']:g}, Vp/Vs {best['k'] if best['k'] else 'as before'}, all speeds "
              f"x{best['scale']:g}), written to suggested_model.txt."]
    if edges:
        lines += [f"- The best variant is at the edge of the searched range for: {'; '.join(edges)}. The best may lie "
                  "beyond it: widen the range before using this model."]
    (out / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return result
