"""Agreement across pickers.

Two events from different pickers are the same earthquake when they share P picks at two or more
different stations, each pair within the merge-duplicates tolerance (the tool's one definition of
"the same arrival at the same station"). Matching is one-to-one between any two pickers, and an
earthquake is a group holding at most one event per picker.

Two consensus modes, named so the difference is visible:
  events  "earthquakes confirmed by N pickers": each picker's own grouping is kept; an earthquake
          qualifies when at least N of the ticked pickers found it (optionally one must be among
          them); the version kept is the member seen on the most stations, its picks only.
  picks   "picks confirmed by N pickers, then re-associated": the Mendeleev rule generalised.

Rate matching: raise each picker's threshold until all produce the same picks per station per day,
then measure agreement again. The target rate is a choice, shown, never derived.
"""

from collections import defaultdict

import numpy as np
import pandas as pd

MIN_SHARED_STATIONS = 2


# ---------------------------------------------------------------- events per picker

def events_by_picker(picks_df, s, coords=None, pickers=None):
    """{picker: [event dict]} from a master pick table, grouped with the current settings."""
    from .associate import assign_ids, associate
    out = {}
    for m in sorted(picks_df["model"].unique()):
        if pickers is not None and m not in pickers:
            continue
        ev = assign_ids(associate(picks_df[picks_df["model"] == m], s, coords=coords))
        for e in ev:
            e["picker"] = m
        out[m] = ev
    return out


def _p_index(events):
    """{station: (sorted P times, event indices)} for one picker."""
    by = defaultdict(list)
    for i, e in enumerate(events):
        for sta, ph, t, _ in e["_picks"]:
            if ph == "P":
                by[sta].append((t, i))
    out = {}
    for sta, rows in by.items():
        rows.sort()
        out[sta] = (np.array([r[0] for r in rows]), np.array([r[1] for r in rows]))
    return out


def pair_matches(ev_a, ev_b, tol):
    """One-to-one matches between two pickers' events: [(i, j, shared stations)]."""
    idx_b = _p_index(ev_b)
    shared = defaultdict(set)
    for i, e in enumerate(ev_a):
        for sta, ph, t, _ in e["_picks"]:
            if ph != "P" or sta not in idx_b:
                continue
            times, owners = idx_b[sta]
            lo, hi = np.searchsorted(times, t - tol, "left"), np.searchsorted(times, t + tol, "right")
            for j in owners[lo:hi]:
                shared[(i, int(j))].add(sta)
    cands = sorted(((len(v), -abs(ev_a[i]["origin"] - ev_b[j]["origin"]), i, j) for (i, j), v in shared.items()
                    if len(v) >= MIN_SHARED_STATIONS), reverse=True)
    used_a, used_b, out = set(), set(), []
    for n, _, i, j in cands:
        if i not in used_a and j not in used_b:
            used_a.add(i)
            used_b.add(j)
            out.append((i, j, n))
    return out


def group_earthquakes(events, tol):
    """Groups across pickers, at most one event per picker each: [{picker: event index}]."""
    pickers = sorted(events)
    parent, members = {}, {}
    for p in pickers:
        for i in range(len(events[p])):
            parent[(p, i)] = (p, i)
            members[(p, i)] = {p: i}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    edges = []
    for a in range(len(pickers)):
        for b in range(a + 1, len(pickers)):
            pa, pb = pickers[a], pickers[b]
            for i, j, n in pair_matches(events[pa], events[pb], tol):
                edges.append((n, (pa, i), (pb, j)))
    for n, x, y in sorted(edges, key=lambda e: -e[0]):
        rx, ry = find(x), find(y)
        if rx == ry or set(members[rx]) & set(members[ry]):
            continue                                   # never two events of one picker in one earthquake
        parent[ry] = rx
        members[rx].update(members.pop(ry))
    return [m for k, m in members.items() if find(k) == k]


# ---------------------------------------------------------------- consensus

def _mean_p_conf(e):
    c = [conf for _, ph, _, conf in e["_picks"] if ph == "P"]
    return float(np.mean(c)) if c else 0.0


def consensus_events(events, groups, ticked, n_min, must=None):
    """Earthquakes found by at least n_min of the ticked pickers (and by `must`, if given). Each keeps the
    version seen on the most stations, ties to the higher mean P confidence, with its own picks only."""
    out = []
    for g in groups:
        agree = sorted(p for p in g if p in ticked)
        if len(agree) < n_min or (must and must not in agree):
            continue
        best = max(agree, key=lambda p: (events[p][g[p]]["n_stations"], _mean_p_conf(events[p][g[p]])))
        e = dict(events[best][g[best]])
        e["agreeing_pickers"] = "+".join(agree)
        e["kept_from"] = best
        e["n_agreeing"] = len(agree)
        out.append(e)
    return sorted(out, key=lambda e: e["origin"])


def reclassify(events, s):
    """The class from the kept picks with the median rule, so it can never drift from the picks."""
    from .associate import classify
    for e in events:
        P = {sta: t for sta, ph, t, _ in e["_picks"] if ph == "P"}
        sp = [t - P[sta] for sta, ph, t, _ in e["_picks"] if ph == "S" and sta in P]
        med = float(np.median(sp)) if sp else None
        e["sp_median"] = e["nearest_SP_s"] = med
        e["sp_min"], e["sp_max"], e["n_pairs"] = (min(sp) if sp else None), (max(sp) if sp else None), len(sp)
        e["type"] = classify(med, s.classes)
    return events


def pick_level_consensus(picks_df, ticked, n_min, tol, must=None):
    """Picks confirmed by at least n_min of the ticked pickers (same station and phase within tol). The pick
    kept is `must`'s when given, otherwise the most confident of those agreeing."""
    df = picks_df[picks_df["model"].isin(ticked)].sort_values("epoch").reset_index(drop=True)
    keep = []
    for (sta, ph), g in df.groupby(["station", "phase"]):
        t, m, c, idx = g["epoch"].values, g["model"].values, g["confidence"].values, g.index.values
        used = np.zeros(len(g), bool)
        for k in range(len(g)):
            if used[k]:
                continue
            lo, hi = np.searchsorted(t, t[k] - tol, "left"), np.searchsorted(t, t[k] + tol, "right")
            cluster = [x for x in range(lo, hi) if not used[x]]
            models = set(m[cluster])
            if len(models) >= n_min and (not must or must in models):
                pool = [x for x in cluster if (m[x] == must)] if must else cluster
                best = max(pool, key=lambda x: c[x])
                keep.append(idx[best])
            for x in cluster:
                used[x] = True
    out = df.loc[sorted(keep)].copy()
    out["model"] = "CONFIRMED"
    return out


# ---------------------------------------------------------------- analysis

def counts_by_k(groups, ticked):
    out = defaultdict(int)
    for g in groups:
        k = sum(1 for p in g if p in ticked)
        if k:
            out[k] += 1
    return {k: out.get(k, 0) for k in range(len(ticked), 0, -1)}


def overlap_matrix(events, groups, ticked, cls=None):
    """Row A, column B: the share of A's events (of class cls, if given) that B also found."""
    where = {}
    for g in groups:
        for p, i in g.items():
            where[(p, i)] = g
    mat = pd.DataFrame(index=ticked, columns=ticked, dtype=float)
    for a in ticked:
        mine = [i for i, e in enumerate(events[a]) if cls is None or e["type"] == cls]
        for b in ticked:
            if a == b:
                mat.loc[a, b] = 1.0 if mine else np.nan
                continue
            mat.loc[a, b] = (sum(1 for i in mine if b in where[(a, i)]) / len(mine)) if mine else np.nan
    return mat


def unique_events(events, groups, ticked):
    """{picker: [event]} found by that picker alone among the ticked."""
    out = {p: [] for p in ticked}
    for g in groups:
        agree = [p for p in g if p in ticked]
        if len(agree) == 1:
            p = agree[0]
            out[p].append(events[p][g[p]])
    return out


def rate_per_station_day(picks_df):
    if not len(picks_df):
        return 0.0
    days = max((picks_df["epoch"].max() - picks_df["epoch"].min()) / 86400.0, 1.0 / 24)
    return len(picks_df) / max(picks_df["station"].nunique(), 1) / days


def rate_match(picks_df, ticked, target=None):
    """Each picker's threshold raised (never lowered: lower picks were not kept) until it makes no more than
    `target` picks per station per day. target None: the lowest native rate among the ticked, which is a choice.
    Returns (matched picks, {picker: (native rate, threshold, matched rate)}, target)."""
    native = {p: rate_per_station_day(picks_df[picks_df["model"] == p]) for p in ticked}
    chosen = min(native.values()) if target is None else float(target)
    parts, info = [], {}
    for p in ticked:
        g = picks_df[picks_df["model"] == p]
        if not len(g):
            continue
        conf = np.sort(g["confidence"].values)                       # ascending
        days = max((g["epoch"].max() - g["epoch"].min()) / 86400.0, 1.0 / 24)
        n_keep = chosen * max(g["station"].nunique(), 1) * days
        levels = np.unique(conf)
        n_ge = len(conf) - np.searchsorted(conf, levels, "left")      # picks kept at each threshold
        # never lower than the native threshold; ties in confidence make an exact count impossible, so take
        # the threshold whose count is closest to the target, preferring fewer picks to more
        best = min(range(len(levels)), key=lambda k: (abs(n_ge[k] - n_keep), n_ge[k] > n_keep))
        thr = float(levels[best])
        kept = g[g["confidence"] >= thr]
        parts.append(kept)
        info[p] = (round(native[p], 1), round(thr, 3), round(rate_per_station_day(kept), 1))
    return (pd.concat(parts) if parts else picks_df.iloc[:0]), info, chosen


def evidence(events, picks_df, ticked, utc_offset_h=0):
    """Per picker, in tick order, no score and no ranking: what a user needs to judge a picker."""
    from .picking import verdict
    rows = []
    for p in ticked:
        g = picks_df[picks_df["model"] == p]
        ev = events.get(p, [])
        rate = rate_per_station_day(g)
        P, S = int((g["phase"] == "P").sum()), int((g["phase"] == "S").sum())
        hours = np.array([((e["origin"] / 3600.0) + utc_offset_h) % 24 for e in ev])
        day = float(((hours >= 8) & (hours < 18)).mean()) if len(hours) else np.nan
        rows.append({"picker": p, "picks_per_station_per_day_mean": round(rate, 1), "verdict": verdict(rate)[0],
                     "events": len(ev), "P_to_S": round(P / S, 2) if S else None,
                     f"daytime_share_vs_flat_utc{utc_offset_h:+g}": round(day / (10 / 24), 2) if len(hours) else None})
    return pd.DataFrame(rows)


def analyse(picks_df, s, ticked, n_min, mode="events", must=None, coords=None, rate_target=None, utc_offset_h=0):
    """Everything the page, the files and the figures need, at native and at matched rates."""
    tol = s.dedup_s
    native_events = events_by_picker(picks_df, s, coords, set(ticked))
    groups = group_earthquakes(native_events, tol)
    result = {"ticked": list(ticked), "n_min": n_min, "mode": mode, "must": must, "tolerance_s": tol,
              "events": native_events, "groups": groups, "counts": counts_by_k(groups, ticked),
              "overlap_all": overlap_matrix(native_events, groups, ticked),
              "overlap_local": overlap_matrix(native_events, groups, ticked, cls="local"),
              "unique": unique_events(native_events, groups, ticked),
              "evidence": evidence(native_events, picks_df, ticked, utc_offset_h)}
    if mode == "events":
        result["consensus"] = reclassify(consensus_events(native_events, groups, ticked, n_min, must), s)
    else:
        from .associate import assign_ids, associate
        confirmed = pick_level_consensus(picks_df, ticked, n_min, tol, must)
        ev = assign_ids(associate(confirmed, s, coords=coords))
        for e in ev:
            e["agreeing_pickers"] = f"picks confirmed by {n_min} of " + "+".join(ticked)
            e["kept_from"] = must or "most confident"
            e["n_agreeing"] = n_min
        result["consensus"] = ev
    matched, info, target = rate_match(picks_df, ticked, rate_target)
    m_events = events_by_picker(matched, s, coords, set(ticked))
    m_groups = group_earthquakes(m_events, tol)
    result.update({"rate_target": target, "rate_info": info, "matched_counts": counts_by_k(m_groups, ticked),
                   "matched_overlap_all": overlap_matrix(m_events, m_groups, ticked),
                   "matched_overlap_local": overlap_matrix(m_events, m_groups, ticked, cls="local")})
    return result
