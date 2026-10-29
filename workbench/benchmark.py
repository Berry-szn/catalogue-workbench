"""Automatic picks and events against manual ones.

Readers recognise a format by its content, not its file name: event reports (.ssd), pick lists (.pks),
the catalogue format this application writes (.dat), and CSV with station, phase and time columns. Files with the
same name stem are one event.

Pick level (the usual practice in the literature): an automatic pick matches a manual one of the same station and
phase when it is within a tolerance, reported at 0.1, 0.5 and 1.0 s by default. The analyst picked selected events only, so
precision is counted inside each manual event's window and at the stations the analyst picked; an automatic pick
elsewhere is not counted as false. Residuals (automatic minus manual) are summarised per phase, station and confidence.

Event level: a manual event is found when an automatic event shares P picks with it at two or more stations within
the merge-duplicates tolerance, one to one, as on the Agreement page.

Margins: the P pair limit needs the spread of the difference between two stations' P errors in one event, and the
S minus P limit the same for S minus P. Both are measured directly, as the 95th percentile of those differences over
every pair of stations in every matched event (no Gaussian assumption), and also from a robust spread with the
Gaussian formula e = 1.96 x sqrt 2 x sigma used so far. They use picks matched within the widest tolerance: a
residual larger than that is cut off by the matching, so the tail can be underestimated; the analyst's own error is
included, which works the other way. Measured margins are offered, never applied without the user choosing them.
"""

import glob
import os
import re
from collections import defaultdict
from datetime import datetime, timezone

import numpy as np
import pandas as pd

TOLERANCES = (0.1, 0.5, 1.0)       # the usual 0.1 and 0.5 s, and 1.0 s so the margins see the tail


# ---------------------------------------------------------------- readers

def _ts(text):
    """2024.07.30 00:09:8.1410, or 2024-07-30T00:09:08.14, to epoch seconds."""
    text = text.strip()
    m = re.match(r"(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})[ T](\d{1,2}):(\d{1,2}):(\d{1,2}(?:\.\d*)?)", text)
    if not m:
        raise ValueError(f"cannot read the time {text!r}")
    y, mo, d, h, mi, sec = m.groups()
    base = datetime(int(y), int(mo), int(d), int(h), int(mi), tzinfo=timezone.utc).timestamp()
    return base + float(sec)


def _pks_ts(digits):
    """202407300009097654: date, hour, minute, second and the rest as a fraction of a second."""
    base = datetime(int(digits[0:4]), int(digits[4:6]), int(digits[6:8]), int(digits[8:10]), int(digits[10:12]),
                    tzinfo=timezone.utc).timestamp()
    return base + int(digits[12:14]) + float("0." + digits[14:]) if len(digits) > 14 else base + int(digits[12:14])


def read_ssd(text, name):
    ev = {"event": name, "origin": None, "lat": None, "lon": None, "depth": None, "picks": [], "skipped": 0,
          "epicentre_error_km": None, "depth_error_km": None}
    station = None
    phase = None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#EARTHQUAKE [Origin Time]"):
            ev["origin"] = _ts(line.split("]", 1)[1])
        elif line.startswith("#EARTHQUAKE [Latitude]"):
            v = line.split("]", 1)[1].strip()
            ev["lat"] = float(v[:-1]) * (-1 if v.endswith("S") else 1) if v[-1] in "NS" else float(v)
        elif line.startswith("#EARTHQUAKE [Longitude]"):
            v = line.split("]", 1)[1].strip()
            ev["lon"] = float(v[:-1]) * (-1 if v.endswith("W") else 1) if v[-1] in "EW" else float(v)
        elif line.startswith("#EARTHQUAKE [Depth Error]"):
            ev["depth_error_km"] = float(line.split("]", 1)[1])
        elif line.startswith("#EARTHQUAKE [Delta Error]"):
            ev["epicentre_error_km"] = float(line.split("]", 1)[1])
        elif line.startswith("#EARTHQUAKE [Depth]"):
            ev["depth"] = float(line.split("]", 1)[1])
        elif line.startswith("#CHANNEL"):
            station = line.split()[1]
        elif line.startswith("#ARRIVAL [Phase]"):
            phase = line.split("]", 1)[1].strip()
        elif line.startswith("#ARRIVAL [Time]") and station:
            if phase in ("P", "S"):
                ev["picks"].append((station, phase, _ts(line.split("]", 1)[1])))
            else:
                ev["skipped"] += 1
    return ev


def read_pks(text, name):
    ev = {"event": name, "origin": None, "lat": None, "lon": None, "depth": None, "picks": [], "skipped": 0}
    for line in text.splitlines():
        if not line.startswith("#T"):
            continue
        parts = line[2:].split()
        if len(parts) < 7:
            continue
        station, phase, digits = parts[0], parts[3], parts[6]
        if phase in ("P", "S") and digits.isdigit():
            ev["picks"].append((station, phase, _pks_ts(digits)))
        else:
            ev["skipped"] += 1
    return ev


def read_table(path):
    """Our .dat catalogue or a CSV with station, phase and time; grouped by event_id when there is one."""
    df = pd.read_csv(path)
    low = {c.lower().strip(): c for c in df.columns}
    tcol = next((low[c] for c in ("arrival_utc", "time_utc", "time", "arrival") if c in low), None)
    if tcol is None or "station" not in low or "phase" not in low:
        raise ValueError(f"{os.path.basename(path)}: needs station, phase and time columns")
    eid = low.get("event_id")
    t = pd.to_datetime(df[tcol], utc=True, format="mixed")
    epoch = (t - pd.Timestamp("1970-01-01", tz="UTC")) / pd.Timedelta(seconds=1)
    out = defaultdict(lambda: {"origin": None, "lat": None, "lon": None, "depth": None, "picks": [], "skipped": 0})
    # A located catalogue may carry the origin and hypocentre on every row of its event.
    ocol = next((low[c] for c in ("origin_time", "origin_utc_located", "origin") if c in low), None)
    loc = {k: next((low[c] for c in names if c in low), None)
           for k, names in (("lat", ("latitude", "lat")), ("lon", ("longitude", "lon")), ("depth", ("depth_km", "depth")))}
    otimes = ((pd.to_datetime(df[ocol], utc=True, format="mixed") - pd.Timestamp("1970-01-01", tz="UTC"))
              / pd.Timedelta(seconds=1)) if ocol else None
    for k, (sta, ph, e) in enumerate(zip(df[low["station"]], df[low["phase"]], epoch)):
        key = str(df[eid].iloc[k]) if eid else os.path.basename(path)
        if otimes is not None and out[key]["origin"] is None:
            out[key]["origin"] = float(otimes.iloc[k])
        for f, col in loc.items():
            if col and out[key][f] is None:
                out[key][f] = float(df[col].iloc[k])
        if ph in ("P", "S"):
            out[key]["picks"].append((str(sta), ph, float(e)))
        else:
            out[key]["skipped"] += 1
    return [dict(v, event=k) for k, v in out.items()]


def read_manual(paths):
    """Every manual event from the files or folders given; same-stem files merge, picks are not duplicated.
    Returns (events, notes)."""
    files = []
    for p in ([paths] if isinstance(paths, str) else paths):
        files += sorted(glob.glob(os.path.join(p, "**", "*"), recursive=True)) if os.path.isdir(p) else [p]
    merged, notes, skipped = {}, [], 0
    for f in files:
        if not os.path.isfile(f):
            continue
        try:
            head = open(f, encoding="utf-8", errors="replace").read(4000)
        except OSError:
            continue
        stem = os.path.splitext(os.path.basename(f))[0]
        if "#EARTHQUAKE" in head or "#SSDREPORT" in head:
            evs = [read_ssd(open(f, encoding="utf-8", errors="replace").read(), stem)]
        elif re.search(r"^#T\S+ ", head, re.M):
            evs = [read_pks(open(f, encoding="utf-8", errors="replace").read(), stem)]
        elif "," in head.splitlines()[0] if head else False:
            try:
                evs = read_table(f)
            except ValueError as exc:
                notes.append(str(exc))
                continue
        else:
            continue
        for ev in evs:
            m = merged.setdefault(ev["event"], {"event": ev["event"], "origin": None, "lat": None, "lon": None,
                                                "depth": None, "picks": [], "skipped": 0})
            for k in ("origin", "lat", "lon", "depth", "epicentre_error_km", "depth_error_km"):
                if m.get(k) is None and ev.get(k) is not None:
                    m[k] = ev[k]
            have = {(s, ph, round(t, 2)) for s, ph, t in m["picks"]}
            m["picks"] += [p for p in ev["picks"] if (p[0], p[1], round(p[2], 2)) not in have]
            skipped += ev["skipped"]
    events = [m for m in merged.values() if m["picks"]]
    if skipped:
        notes.append(f"{skipped} manual pick{'s' if skipped != 1 else ''} with a phase other than P or S set aside")
    return sorted(events, key=lambda e: min(t for _, _, t in e["picks"])), notes


# ---------------------------------------------------------------- comparisons

def event_window_s(s, coords, stations=None):
    """The array's own event window, as the grouping derives it: the furthest pair of stations / the slowest P +
    the P margin; the fixed window when there are no coordinates."""
    from .derive import pair_extremes
    px = pair_extremes(coords, stations) if coords else None
    if not px:
        return float(s.coinc_s)
    return px["far"][2] / s.vp_min + s.e_p


def _pick_index(picks):
    by = defaultdict(list)
    for r in picks.itertuples(index=False):
        by[(r.station, r.phase)].append((r.epoch, r.confidence))
    return {k: (np.array([x[0] for x in sorted(v)]), np.array([x[1] for x in sorted(v)])) for k, v in by.items()}


def compare_picks(manual, picks, window_s, tolerances=TOLERANCES, residual_window=None):
    """Pick-level scores and residuals for one picker. window_s: how far either side of a manual event's picks an
    automatic pick counts towards precision (the array's own event window)."""
    idx = _pick_index(picks)
    have = set(picks["station"])
    wide = max(residual_window or 0, max(tolerances))
    rows, scored = [], {t: {"tp": 0, "manual": 0, "auto": 0} for t in tolerances}
    no_data = 0
    for ev in manual:
        t_lo = min(t for _, _, t in ev["picks"]) - window_s
        t_hi = max(t for _, _, t in ev["picks"]) + window_s
        for sta, ph, tm in ev["picks"]:
            if sta not in have:              # the picker had nothing at this station: not a miss of its picking
                no_data += 1
                continue
            times, conf = idx.get((sta, ph), (np.array([]), np.array([])))
            k = int(np.argmin(np.abs(times - tm))) if len(times) else None
            r = float(times[k] - tm) if k is not None else None
            rows.append({"event": ev["event"], "station": sta, "phase": ph, "manual_UTC": tm,
                         "residual_s": r if (r is not None and abs(r) <= wide) else None,
                         "confidence": float(conf[k]) if (k is not None and abs(r) <= wide) else None})
            for tol in tolerances:
                scored[tol]["manual"] += 1
                scored[tol]["tp"] += int(r is not None and abs(r) <= tol)
        for (sta, ph) in {(s, p) for s, p, _ in ev["picks"] if s in have}:
            times = idx.get((sta, ph), (np.array([]), None))[0]
            n_auto = int(((times >= t_lo) & (times <= t_hi)).sum())
            for tol in tolerances:
                scored[tol]["auto"] += n_auto
    table = pd.DataFrame(rows)
    scores = []
    for tol, c in scored.items():
        p = c["tp"] / c["auto"] if c["auto"] else 0.0
        rc = c["tp"] / c["manual"] if c["manual"] else 0.0
        scores.append({"tolerance_s": tol, "manual_picks": c["manual"], "automatic_picks_in_windows": c["auto"],
                       "matched": c["tp"], "precision": round(p, 3), "recall": round(rc, 3),
                       "f1": round(2 * p * rc / (p + rc), 3) if p + rc else 0.0,
                       "manual_picks_at_stations_without_automatic_picks": no_data})
    return table, pd.DataFrame(scores)


def residual_summary(table):
    """Bias and spread of automatic minus manual, per phase: mean, median, robust sigma (1.4826 x MAD), 95th
    percentile of the absolute residual."""
    out = []
    for ph, g in table.dropna(subset=["residual_s"]).groupby("phase"):
        r = g["residual_s"].values
        mad = float(np.median(np.abs(r - np.median(r))))
        out.append({"phase": ph, "matched": len(r), "mean_s": round(float(np.mean(r)), 3),
                    "median_s": round(float(np.median(r)), 3), "robust_sigma_s": round(1.4826 * mad, 3),
                    "p95_abs_s": round(float(np.percentile(np.abs(r), 95)), 3)})
    return pd.DataFrame(out)


def measured_margins(table, tol):
    """The 95th percentile of the difference between two stations' residuals in one event, for P and for S minus P,
    over every pair in every manual event; and the Gaussian estimate from a robust spread. Uses picks matched within
    tol."""
    t = table.dropna(subset=["residual_s"])
    t = t[t["residual_s"].abs() <= tol]
    dp, dsp, rp, rsp = [], [], [], []
    for _, g in t.groupby("event"):
        P = dict(zip(g[g.phase == "P"]["station"], g[g.phase == "P"]["residual_s"]))
        S = dict(zip(g[g.phase == "S"]["station"], g[g.phase == "S"]["residual_s"]))
        sp = {c: S[c] - P[c] for c in P if c in S}
        rp += list(P.values())
        rsp += list(sp.values())
        for d, src in ((dp, P), (dsp, sp)):
            v = list(src.values())
            d += [abs(v[i] - v[j]) for i in range(len(v)) for j in range(i + 1, len(v))]

    def robust(x):
        x = np.asarray(x)
        return 1.4826 * float(np.median(np.abs(x - np.median(x)))) if len(x) else None

    sp_, ssp = robust(rp), robust(rsp)
    return {"P_pairs": len(dp), "SP_pairs": len(dsp),
            "e_p_empirical": round(float(np.percentile(dp, 95)), 3) if dp else None,
            "e_sp_empirical": round(float(np.percentile(dsp, 95)), 3) if dsp else None,
            "e_p_gaussian": round(1.96 * np.sqrt(2) * sp_, 3) if sp_ is not None else None,
            "e_sp_gaussian": round(1.96 * np.sqrt(2) * ssp, 3) if ssp is not None else None,
            "tolerance_s": tol}


def margins_curve(table, step, top):
    """The measured margins at every tolerance from step to top: where they stop growing, the matching no longer
    cuts off the tail; where they keep growing, larger residuals are wrong picks being let in."""
    rows = []
    for tol in np.round(np.arange(step, top + step / 2, step), 3):
        m = measured_margins(table, float(tol))
        rows.append({"tolerance_s": float(tol), "e_p_empirical": m["e_p_empirical"], "e_sp_empirical": m["e_sp_empirical"],
                     "P_pairs": m["P_pairs"], "SP_pairs": m["SP_pairs"]})
    return pd.DataFrame(rows)


def _day(t):
    return datetime.fromtimestamp(t, tz=timezone.utc).strftime("%Y-%m-%d")


def compare_events(manual, auto_events, tol, days=None):
    """Manual events found by the automatic catalogue: shared P picks at two or more stations within tol, one to one.
    Returns (table per manual event, counts)."""
    from .agreement import pair_matches
    m_ev = [{"_picks": [(s, ph, t, 1.0) for s, ph, t in ev["picks"]], "origin": min(t for _, _, t in ev["picks"])}
            for ev in manual]
    found = {i: (j, n) for i, j, n in pair_matches(m_ev, auto_events, tol)}
    rows = []
    for i, ev in enumerate(manual):
        j, n = found.get(i, (None, 0))
        a = auto_events[j] if j is not None else None
        row = {"event": ev["event"], "manual_stations": len({s for s, ph, _ in ev["picks"] if ph == "P"}),
               "found": a is not None, "shared_P_stations": n, "automatic_event": a.get("event_id") if a else None,
               "automatic_stations": len({x[0] for x in a["_picks"] if x[1] == "P"}) if a else None,
               "first_P_UTC": datetime.fromtimestamp(min(t for _, _, t in ev["picks"]), tz=timezone.utc).strftime(
                   "%Y-%m-%dT%H:%M:%S.%f")[:-3]}
        h = (a or {}).get("_hypo") or {}
        if a is not None and ev["lat"] is not None and h.get("hypo_lat") is not None:
            dx = (h["hypo_lon"] - ev["lon"]) * 111.195 * np.cos(np.radians(ev["lat"]))
            dy = (h["hypo_lat"] - ev["lat"]) * 111.195
            row.update({"epicentre_difference_km": round(float(np.hypot(dx, dy)), 2),
                        "depth_difference_km": round(float(h["hypo_depth_km"] - ev["depth"]), 2)
                        if ev["depth"] is not None else None})
        if a is not None and ev["origin"] is not None:
            for key, col in (("hypo_origin_UTC", "hypo_origin_minus_manual_s"), ("wadati_t0_UTC", "wadati_origin_minus_manual_s")):
                src = h.get(key) if key.startswith("hypo") else (a.get("_wadati") or {}).get(key)
                if src:
                    row[col] = round(pd.Timestamp(src, tz="UTC").timestamp() - ev["origin"], 2)
        rows.append(row)
    table = pd.DataFrame(rows)
    counts = {"manual_events": len(manual), "found": int(table["found"].sum()) if len(table) else 0}
    if days is not None:
        # Only on the days the analyst worked: an automatic event there that matches no manual event is "not in the
        # manual list", never called false, since an analyst often picks selected events.
        matched = {j for j, _ in found.values()}
        on_days = [k for k, e in enumerate(auto_events) if e["_picks"] and _day(min(x[2] for x in e["_picks"])) in days]
        counts["automatic_events_on_manual_days"] = len(on_days)
        counts["not_in_manual_list"] = len([k for k in on_days if k not in matched])
    return table, counts


def catalogue_candidate(folder, name):
    """A catalogue Build events wrote, as the comparison needs it: its picks, and its own events (not grouped
    again, so the catalogue judged is the one that was built)."""
    path = folder if os.path.isfile(str(folder)) else os.path.join(folder, f"picks_{name}_ALL.dat")
    p = pd.read_csv(path, dtype={"event_id": str, "station": str})
    t = pd.to_datetime(p["arrival_UTC"], utc=True, format="mixed")
    p = p.assign(model=name, epoch=(t - pd.Timestamp("1970-01-01", tz="UTC")).dt.total_seconds(),
                 time_UTC=p["arrival_UTC"])
    events = [{"event_id": eid, "_picks": [(r.station, r.phase, r.epoch, r.confidence) for r in g.itertuples()],
               "origin": float(g["epoch"].min())} for eid, g in p.groupby("event_id", sort=True)]
    return p, events


def write_figures(out, results, tolerances):
    """The comparison in pictures, saved beside the tables: precision and recall against tolerance, timing
    differences, manual events found, stations per found event, and the margins against tolerance."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    names = list(results)
    files = []

    def save(fig, name):
        fig.tight_layout()
        fig.savefig(out / name, dpi=110)
        plt.close(fig)
        files.append(name)
    fig, ax = plt.subplots(figsize=(6.5, 3.6))
    for m in names:
        sc = results[m]["scores"]
        line, = ax.plot(sc["tolerance_s"], sc["recall"], "o-", label=f"{m} recall")
        ax.plot(sc["tolerance_s"], sc["precision"], "s--", color=line.get_color(), label=f"{m} precision")
    ax.set_title("P and S picks")
    ax.set_xlabel("tolerance (s)")
    ax.set_ylim(0, 1.02)
    ax.legend(fontsize=6)
    save(fig, "precision_recall.png")
    fig, axes = plt.subplots(1, 2, figsize=(9, 3.4))
    for m in names:
        tab = results[m].get("table")
        if tab is None:
            continue
        for ax, ph in zip(axes, ("P", "S")):
            r = tab[(tab["phase"] == ph) & tab["residual_s"].notna()]["residual_s"]
            if len(r):
                ax.hist(r, bins=30, histtype="step", label=f"{m} ({len(r)})")
                ax.set_title(f"{ph}: automatic minus manual")
    for ax in axes:
        ax.set_xlabel("seconds")
    axes[0].legend(fontsize=6)
    save(fig, "timing_differences.png")
    fig, ax = plt.subplots(figsize=(max(4, 1 + 0.9 * len(names)), 3.4))
    found = [results[m]["events"]["found"] for m in names]
    total = results[names[0]]["events"]["manual_events"] if names else 0
    ax.bar(range(len(names)), found, color="#2B6E74")
    ax.axhline(total, color="#8A6A00", ls="--", label=f"manual events ({total})")
    ax.set_xticks(range(len(names)))
    ax.set_xticklabels(names, rotation=30, ha="right", fontsize=7)
    ax.set_ylabel("manual events found")
    ax.legend(fontsize=7)
    save(fig, "events_found.png")
    fig, ax = plt.subplots(figsize=(4.6, 4))
    top = 1
    for m in names:
        et = results[m]["event_table"]
        f = et[et["found"]] if len(et) else et
        if len(f):
            ax.scatter(f["manual_stations"], f["automatic_stations"], s=14, label=m)
            top = max(top, f["manual_stations"].max(), f["automatic_stations"].max())
    ax.plot([0, top], [0, top], color="#999", lw=0.8)
    ax.set_xlabel("P stations, manual")
    ax.set_ylabel("P stations, automatic")
    ax.legend(fontsize=6)
    save(fig, "stations_per_event.png")
    curves = [results[m]["curve"].assign(picker=m) for m in names if results[m].get("curve") is not None]
    if curves:
        fig, ax = plt.subplots(figsize=(6, 3.4))
        for c in curves:
            col = next((k for k in c.columns if "e_p" in k and "empirical" in k), None)
            if col:
                ax.plot(c.iloc[:, 1] if c.columns[0] == "picker" else c.iloc[:, 0], c[col], "o-", label=c["picker"].iloc[0])
        ax.set_xlabel("matching tolerance (s)")
        ax.set_ylabel("measured P margin (s)")
        ax.legend(fontsize=6)
        save(fig, "margins_by_tolerance.png")
    return files


# ---------------------------------------------------------------- a whole run, written to files

def _md(df):
    """A Markdown table without extra dependencies."""
    cols = [str(c) for c in df.columns]
    rows = [" | ".join(cols), " | ".join("---" for _ in cols)]
    rows += [" | ".join("" if (isinstance(v, float) and v != v) else str(v) for v in r) for r in df.itertuples(index=False)]
    return "\n".join(f"| {r} |" for r in rows)


def _sha_files(paths):
    import hashlib
    h = hashlib.sha256()
    for f in sorted(paths):
        with open(f, "rb") as fh:
            h.update(fh.read())
    return h.hexdigest()


def run_benchmark(out_dir, manual_paths, picks, s, coords, model, pickers=None, tolerances=TOLERANCES, progress=None,
                  pick_path=None, model_name="", catalogues=None):
    """Score every picker in picks against the manual events; write the tables and a README to out_dir.
    picks: a pick table as load_picks returns it. Returns {picker: results}."""
    from pathlib import Path
    from .associate import assign_ids, associate
    from . import hypocentre as H
    from . import wadati as W
    say = progress or (lambda _t: None)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    manual, notes = read_manual(manual_paths)
    if not manual:
        raise ValueError("No manual events were found in what was chosen (.ssd or .pks event files, a .dat catalogue, or a "
                         "CSV with station, phase and time).")
    common = {st for e in manual for st, _, _ in e["picks"]} & set(picks["station"])
    if not common:
        raise ValueError("None of the manual picks' stations has automatic picks. Check that the station codes are "
                         "written the same way in both (for example BSP14, not XX.BSP14).")
    window = event_window_s(s, coords, set(picks["station"]))
    t0 = min(t for e in manual for _, _, t in e["picks"]) - window
    t1 = max(t for e in manual for _, _, t in e["picks"]) + window
    picks = picks[(picks["epoch"] >= t0) & (picks["epoch"] <= t1)]
    ctx = H.setup(coords, s, model) if coords else None
    k_lo, k_hi = W.k_range(model)
    results, all_scores, all_res, all_marg, all_ev, all_curves = {}, [], [], [], [], []
    days = {_day(min(t for _, _, t in e["picks"])) for e in manual}
    candidates = [(m, "picker", None) for m in sorted(pickers or picks["model"].unique())]
    candidates += [(f"{name} catalogue", "catalogue", folder) for name, folder in sorted((catalogues or {}).items())]
    for m, kind, folder in candidates:
        say(f"Comparing {m} with {len(manual)} manual events")
        if kind == "catalogue":
            pk, cat_events = catalogue_candidate(folder, os.path.basename(str(folder).rstrip("/\\")))
            pk = pk[(pk["epoch"] >= t0) & (pk["epoch"] <= t1)]
        else:
            pk = picks[picks["model"] == m]
        table, scores = compare_picks(manual, pk, window, tolerances, residual_window=2 * max(tolerances))
        curve = margins_curve(table, min(tolerances), 2 * max(tolerances))
        curve.insert(0, "picker", m)
        all_curves.append(curve)
        table = table.assign(residual_s=table["residual_s"].where(table["residual_s"].abs() <= max(tolerances)))
        resid = residual_summary(table)
        marg = measured_margins(table, max(tolerances))
        if kind == "catalogue":
            ev = cat_events                         # the catalogue's own events, as built
        else:
            ev = assign_ids(associate(pk, s, coords=coords))
            if ctx is not None:
                H.fit_events(ev, ctx, s)
            for e in ev:
                e["_wadati"] = W.check_event(e, s, k_lo, k_hi)
        etab, counts = compare_events(manual, ev, s.dedup_s, days)
        for df in (table, scores, resid, etab):
            df.insert(0, "picker", m)
        all_scores.append(scores)
        all_res.append(table)
        all_marg.append(dict(picker=m, **marg))
        all_ev.append(etab)
        results[m] = {"scores": scores, "residuals": resid, "margins": marg, "events": counts, "event_table": etab,
                      "kind": kind, "table": table, "curve": curve.drop(columns="picker")}
    pd.concat(all_scores).to_csv(out / "pick_scores.csv", index=False)
    pd.concat(all_res).to_csv(out / "pick_residuals.csv", index=False)
    pd.concat([r["residuals"] for r in results.values()]).to_csv(out / "residual_summary.csv", index=False)
    pd.DataFrame(all_marg).to_csv(out / "measured_margins.csv", index=False)
    pd.concat(all_ev).to_csv(out / "events.csv", index=False)
    pd.concat(all_curves).to_csv(out / "margins_by_tolerance.csv", index=False)
    from . import __version__
    files = []
    for p in ([manual_paths] if isinstance(manual_paths, str) else manual_paths):
        files += [f for f in glob.glob(os.path.join(p, "**", "*"), recursive=True) if os.path.isfile(f)] \
            if os.path.isdir(p) else [p]
    pick_sha = _sha_files([pick_path]) if pick_path and os.path.exists(pick_path) else "not recorded"
    lines = ["# Comparison with manual picks", "", "## Inputs", "",
             f"- Catalogue Workbench {__version__}, {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC",
             f"- Automatic picks: `{pick_path or 'given in memory'}`, SHA-256 `{pick_sha}`",
             f"- Manual picks: {len(files)} files from {', '.join(f'`{p}`' for p in ([manual_paths] if isinstance(manual_paths, str) else manual_paths))}, "
             f"SHA-256 of them all `{_sha_files(files)}`",
             f"- Velocity model: {model_name or 'as given'}; margins P {s.e_p:g} s and S minus P {s.e_sp:g} s "
             f"({getattr(s, 'margin_source', '')}); merge duplicates {s.dedup_s:g} s; minimum stations {s.min_sta}, "
             f"picks {s.min_phases}, S picks {s.min_s}; classes {s.classes}", "",
             "## Method", "",
             f"- Manual events: {len(manual)}, {sum(e['lat'] is not None for e in manual)} of them located; "
             f"{sum(len(e['picks']) for e in manual)} P and S picks." + (" " + " ".join(notes) if notes else ""),
             f"- Tolerances: {', '.join(f'{t:g}' for t in tolerances)} s. Precision counts automatic picks inside each "
             f"manual event's window ({window:.2f} s either side, the array's event window) at the stations the analyst "
             "picked; picks elsewhere are not counted as false, because the analyst picked selected events only.",
             f"- Events match when they share P picks at two or more stations within {s.dedup_s:g} s, one to one.",
             f"- Margins: the 95th percentile of the difference between two stations' residuals in one event "
             f"(empirical), and 1.96 x sqrt 2 x the robust sigma (Gaussian), from picks matched within "
             f"{max(tolerances):g} s; the matching cuts off larger residuals, so the tail can be underestimated.", ""]
    nd = {m: int(r["scores"]["manual_picks_at_stations_without_automatic_picks"].iloc[0]) for m, r in results.items()}
    if any(nd.values()):
        lines += ["- Manual picks at stations where a picker made no picks at all are left out of its recall, not "
                  "counted as misses: " + ", ".join(f"{m} {n}" for m, n in nd.items()) + ".", ""]
    for m, r in results.items():
        mg = r["margins"]
        lines += [f"## {m}", "", _md(r["scores"].drop(columns="picker")), "",
                  _md(r["residuals"].drop(columns="picker")), "",
                  f"Manual events found: {r['events']['found']} of {r['events']['manual_events']}. On the analyst's "
                  f"days ({', '.join(sorted(days))}), {r['events'].get('automatic_events_on_manual_days', 0)} automatic "
                  f"events, of which {r['events'].get('not_in_manual_list', 0)} are not in the manual list (not "
                  f"necessarily false: an analyst often picks selected events)." + (
                      " A catalogue is judged on its own events, as built, not grouped again." if r.get("kind") ==
                      "catalogue" else ""), "",
                  f"Measured margins: P {mg['e_p_empirical']} s empirical ({mg['P_pairs']} pairs), "
                  f"{mg['e_p_gaussian']} s Gaussian; S minus P {mg['e_sp_empirical']} s empirical "
                  f"({mg['SP_pairs']} pairs), {mg['e_sp_gaussian']} s Gaussian.", "",
                  "Measured margins against the matching tolerance (margins_by_tolerance.csv): where they level off, "
                  "the tail is complete; where they keep growing, wrong picks are being let in.", "",
                  _md(pd.concat(all_curves).query("picker == @m").drop(columns="picker")), ""]
    figures = write_figures(out, results, tolerances)
    lines += ["## Figures", "", ", ".join(figures), ""]
    (out / "README.md").write_text("\n".join(lines), encoding="utf-8")
    return results, manual, notes
