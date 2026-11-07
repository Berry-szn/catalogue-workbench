"""Stage 4, Events: picks into events, the notebooks' way.

A faithful port of the associator in mendeleev_ml_picking (sections 8 and after):

1. Picks of one station and phase within DEDUP_S of each other are merged, keeping
   the most confident.
2. P picks are the anchors. A window of COINC_S slides over them; a window holding
   first P picks from at least MIN_STA stations is an event.
3. For each station in the event, its first S between 0.3 s and S_WINDOW_S after its P
   is added.
4. The event needs MIN_PHASES picks and MIN_S S picks.
5. It is typed by the S minus P time of the nearest station that has an S: the
   classes and their limits are settings (local under 5 s, regional under 25 s,
   far above, by default; the Bannie three-way split is a preset).

Consensus: EQTransformer picks that a PhaseNet pick agrees with, same station and
phase within MATCH_S, rebuilt into events. HQ: events of the chosen types with at
least HQ_MIN_STATIONS stations and HQ_MIN_PHASES picks.

Files, in 03_events/, exactly as the notebooks write them:
    events_<name>.csv             one row per event
    catalogue_<name>.csv          one row per pick, grouped by event
    catalogue_<name>_blocks.csv   the same with a blank row between events
"""

import os
from collections import defaultdict
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

CAT_COLUMNS = ["event_id", "origin_UTC", "station", "phase", "phase_index", "arrival_UTC",
               "confidence", "type"]
EVENT_COLUMNS = ["event_id", "origin_UTC", "n_stations", "n_phases", "nearest_station",
                 "nearest_SP_s", "approx_dist_km", "type"]

CLASS_PRESETS = {
    "Local < 2.5 s, intermediate < 10 s, regional": [["local", 2.5], ["intermediate", 10.0], ["regional", None]],
    "Local < 5 s, regional < 25 s, far": [["local", 5.0], ["regional", 25.0], ["far", None]],
}


def default_classes():
    return [list(x) for x in CLASS_PRESETS["Local < 2.5 s, intermediate < 10 s, regional"]]


@dataclass
class AssocSettings:
    dedup_s: float = 1.0
    coinc_s: float = 15.0
    s_window_s: float = 0.0             # 0: derived (largest class boundary + array spread + e_SP)
    min_sta: int = 3
    min_phases: int = 3
    min_s: int = 1
    classes: list = field(default_factory=default_classes)
    km_per_s: float = 0.0               # derived from the representative velocities
    match_s: float = 2.0
    hq_types: list = field(default_factory=lambda: ["local", "intermediate", "regional"])
    hq_min_stations: int = 8
    hq_min_phases: int = 10
    window_mode: str = "fixed"          # "fixed": coinc_s; "array": from the station geometry
    vp_min: float = 0.0                 # km/s, slowest P in the model (filled at run time)
    pairwise: bool = False              # True: enforce the P limit while grouping; False: flag only
    vs_min: float = 0.0                 # km/s, slowest S in the model (filled at run time)
    vp_max: float = 0.0                 # km/s, fastest P in the model (filled at run time)
    vp_rep: float = 0.0                 # representative crustal Vp; 0: from the model
    vs_rep: float = 0.0                 # representative crustal Vs; 0: from the model
    rep_depth_km: float = 0.0           # average the model down to this depth; 0: the whole crust
    velocity_source: str = ""
    resolved: bool = False              # True once derive.resolve has filled the values above
    derive_version: int = 1
    e_p: float = 0.47                   # s, margin on the P move-out limit
    e_sp: float = 1.51                  # s, margin on the S minus P limit
    margin_source: str = ("carried over from the Mutnovsky-Gorely comparison with manual picks (median absolute "
                          "differences P 0.074 to 0.113 s, S 0.276 to 0.350 s), 95th percentile of the difference "
                          "between two stations assuming normal errors; not measured on this network")
    hq_min_pairs: int = 3
    hq_min_p_conf: float = 0.5
    hq_geometric: bool = True
    blocks: bool = False                # also write the blank-row blocks variant
    sp_pair_test: bool = True           # drop an S pick whose S minus P no single source could give
    sp_limit: str = "ratio"             # ratio: 1/Vs_min - 1/Vp_max (constant Vp/Vs); strict: 1/Vs_min + 1/Vp_min
    moho_vp: float = 7.6                # km/s: the first layer this fast ends the crust (a convention, shown)
    pickers: list = field(default_factory=list)   # pickers to build events for; empty: every picker in the run
    array_min_stations: int = 4         # P picks needed for a plane fit (three unknowns plus one to test)
    array_confidence: float = 0.99      # the scatter test's confidence level, a stated choice
    array_curvature_ratio: float = 0.125   # a / (8 D) above this: too near for a plane (source within one width)
    wadati_min_stations: int = 3        # stations with both P and S needed for the Wadati fit
    wadati_confidence: float = 0.99     # the Wadati scatter test's confidence level, a stated choice
    wadati_k_margin: float = 0.0        # widens the model's Vp/Vs range either side; 0 by default
    hypo_filter: str = "flag"           # flag: report the hypocentre check; remove: drop events no single source fits
    picker_margins: dict = field(default_factory=dict)   # {picker: [e_P, e_SP, source]}: margins for one picker
    station_terms_file: str = ""        # station_terms.csv from a calibration run; empty: no correction
    write_hq: bool = True               # the HQ catalogues (each picker's and the consensus's)
    write_consensus: bool = True        # the consensus catalogue
    consensus_pickers: list = field(default_factory=list)   # in order of priority; empty: EQTransformer, PhaseNet
    exclude_stations: list = field(default_factory=list)    # left out wherever picks are grouped; picks kept
    extra_merges: list = field(default_factory=list)        # more merges: [{"pickers": [...], "rule": ...}]
    extra_consensus: list = field(default_factory=list)     # more consensus: [{"pickers": [...], "min": n, "within": s}]
    consensus_min: int = 2              # a pick needs a matching pick from at least this many of them (2 or more)
    write_merged: bool = False          # the merged catalogue: every arrival any chosen picker saw, once
    merged_pickers: list = field(default_factory=list)      # empty: every picker of the run
    merge_rule: str = "accuracy"        # accuracy: the picker measured more accurate, else confidence; confidence
    hypo_confidence: float = 0.99       # the hypocentre test's confidence level, a stated choice

    @classmethod
    def from_json(cls, d):
        d = dict(d or {})
        if "derive_version" not in d:
            # saved before 0.5.2, when these were numbers fixed in code: derive them instead
            for k in ("vp_min", "vs_min", "vp_max", "km_per_s", "s_window_s", "pick_error_s", "velocity_source",
                      "resolved"):
                d.pop(k, None)
        if int(d.get("consensus_min", 2) or 2) < 2:
            # Saved when "confirmed by at least 1" meant a merge: it is a merge now, kept apart from the consensus.
            d["write_merged"] = bool(d.get("write_consensus", True))
            d["merged_pickers"] = list(d.get("consensus_pickers") or [])
            d["write_consensus"], d["consensus_min"] = False, 2
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def to_json(self):
        return asdict(self)

    @property
    def class_names(self):
        return [c[0] for c in self.classes]

    @property
    def local_name(self):
        return self.classes[0][0]


def classify(sp, classes):
    if sp is None or sp != sp:
        return "unclassified"
    for name, limit in classes:
        if limit is None or sp < limit:
            return name
    return classes[-1][0]


def fmt(sec):
    return pd.Timestamp(sec, unit="s", tz="UTC").tz_convert(None).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-4]


def to_epoch(series):
    t = pd.to_datetime(series, utc=True, errors="coerce", format="mixed")
    return (t - pd.Timestamp("1970-01-01", tz="UTC")) / pd.Timedelta(seconds=1), t.notna()


def load_picks(path):
    df = pd.read_csv(path, dtype={"station": str, "trace_id": str})
    need = {"model", "phase", "station", "time_UTC", "confidence"}
    missing = need - set(df.columns)
    if missing:
        raise ValueError(f"{path} lacks the columns {sorted(missing)}")
    epoch, ok = to_epoch(df["time_UTC"])
    df = df.loc[ok].copy()
    df["epoch"] = epoch[ok].values
    df["phase"] = df["phase"].str.upper()
    return df


def dedup(mdf, dedup_s):
    mdf = mdf.sort_values("epoch").reset_index(drop=True)
    keep = []
    for _, g in mdf.groupby(["station", "phase"]):
        last, best_i, best_c = -1e18, None, -1
        for r in g.itertuples():
            if r.epoch - last > dedup_s:
                if best_i is not None:
                    keep.append(best_i)
                last, best_i, best_c = r.epoch, r.Index, r.confidence
            elif r.confidence > best_c:
                best_i, best_c = r.Index, r.confidence
        if best_i is not None:
            keep.append(best_i)
    return mdf.loc[sorted(keep)].reset_index(drop=True)


def station_distances(coords):
    """coords: {station: (lat, lon, elev_km)}. Returns (names, matrix of distances in km)."""
    names = sorted(coords)
    lat = np.radians([coords[n][0] for n in names])
    lon = np.radians([coords[n][1] for n in names])
    z = np.array([coords[n][2] for n in names], float)
    dlat = lat[:, None] - lat[None, :]
    dlon = lon[:, None] - lon[None, :]
    a = np.sin(dlat / 2) ** 2 + np.cos(lat[:, None]) * np.cos(lat[None, :]) * np.sin(dlon / 2) ** 2
    h = 2 * 6371.0 * np.arcsin(np.sqrt(np.clip(a, 0, 1)))
    return names, np.sqrt(h ** 2 + (z[:, None] - z[None, :]) ** 2)


def array_window(coords, s, stations=None):
    """The longest time one earthquake's P can take to cross the array.

    Two stations d km apart see the same P at most d / Vp_min apart, whatever the source,
    because the first arrival at the far station cannot travel slower than the slowest
    P speed. The worst pair sets the window; the pick error is added once.
    Returns a dict with the window and the pair that sets it."""
    use = {k: v for k, v in coords.items() if stations is None or k in stations}
    if len(use) < 2:
        return None
    names, d = station_distances(use)
    i, j = np.unravel_index(np.argmax(d), d.shape)
    dmax = float(d[i, j])
    return {"window_s": dmax / s.vp_min + s.e_p, "d_max_km": dmax,
            "pair": (names[i], names[j]), "vp_min": s.vp_min, "pick_error_s": s.e_p,
            "stations": len(use)}


def coords_from(stations_df):
    if stations_df is None or not len(stations_df):
        return {}
    out = {}
    for r in stations_df.itertuples(index=False):
        if r.lat == r.lat and r.lon == r.lon:
            elev = getattr(r, "elev", 0.0)
            out[r.station] = (float(r.lat), float(r.lon), (float(elev) if elev == elev else 0.0) / 1000.0)
    return out


def _consistent_subset(cands, Pt, Psta, dist, s):
    """Greedy: from the earliest pick, add each later pick that every pick already in agrees with."""
    keep = [cands[0]]
    for k in cands[1:]:
        ok = True
        for j in keep:
            dkj = dist.get((Psta[k], Psta[j]))
            if dkj is not None and abs(Pt[k] - Pt[j]) > dkj / s.vp_min + s.e_p:
                ok = False
                break
        if ok:
            keep.append(k)
    return keep


def _inconsistent_s(sp_of, dist, k_sp, e_sp):
    """Stations whose S picks to drop so every remaining pair satisfies
    |SP_i - SP_j| <= d_ij (1/Vs_min - 1/Vp_max) + e_SP. The station breaking the most pairs goes first;
    ties go to the one furthest from the median S minus P, then to the later S."""
    sp_of, drop = dict(sp_of), []
    while len(sp_of) >= 2:
        stas = sorted(sp_of)
        bad = {x: 0 for x in stas}
        for a_i in range(len(stas)):
            for b_i in range(a_i + 1, len(stas)):
                a, b = stas[a_i], stas[b_i]
                d = dist.get((a, b))
                if d is not None and abs(sp_of[a] - sp_of[b]) > d * k_sp + e_sp:
                    bad[a] += 1
                    bad[b] += 1
        if not any(bad.values()):
            break
        med = float(np.median(list(sp_of.values())))
        worst = max(stas, key=lambda x: (bad[x], abs(sp_of[x] - med), sp_of[x]))
        drop.append(worst)
        del sp_of[worst]
    return set(drop)


def load_station_terms(path):
    """{(station, phase): term in s} for the significant terms of a station_terms.csv (a stated choice: a term that
    does not differ from zero is not applied)."""
    t = pd.read_csv(path)
    t = t[t["significant"].astype(str).str.lower().isin(["true", "1"])]
    return {(str(r.station), str(r.phase)): float(r.term_s) for r in t.itertuples(index=False)}


def settings_for(s, picker, coords=None, vmodel=None, stations=None):
    """The settings one picker runs with. With its own margins (picker_margins), every limit that depends on them
    (the window, the S search, the pair limits) is derived again from the user's settings with those margins;
    otherwise s itself. Returns (settings, derived lines or None)."""
    pm = (getattr(s, "picker_margins", None) or {}).get(picker)
    if not pm and str(picker).startswith("MERGED_"):
        # A merged catalogue: the largest measured margins of the pickers it merges, wherever it is used (Build
        # events, the exports, the chance test), so all of them work with the same pick errors.
        from .merge import by_picker_margins, parse_merge_label
        pm = by_picker_margins(s, parse_merge_label(picker)[0])
    if not pm:
        return s, None
    from .derive import resolve
    base = AssocSettings.from_json((getattr(s, "_unresolved", None) or s).to_json())
    base.e_p, base.e_sp = float(pm[0]), float(pm[1])
    base.margin_source = str(pm[2]) if len(pm) > 2 and pm[2] else f"set for {picker}"
    return resolve(base, vmodel, getattr(s, "_model_name", ""), coords, stations)


def ensure_resolved(s, coords=None):
    """Settings with every derived value filled; unresolved settings use the global reference model."""
    if getattr(s, "resolved", False):
        return s
    from .derive import resolve
    return resolve(s, None, "", coords)[0]


def associate(mdf, s, progress=None, coords=None, account=None):
    """One model's picks (station, phase, epoch, confidence) into events.

    With coords and s.window_mode == "array", the window is the array's maximum moveout;
    with coords and s.pairwise, every pair of P picks in an event must be possible from
    one source, and picks that are not stay free to start the next event."""
    coords = coords or {}
    s = ensure_resolved(s, coords)
    window = s.coinc_s
    if s.window_mode == "array" and coords:
        aw = array_window(coords, s, set(mdf["station"]))
        if aw:
            window = aw["window_s"]
    dist = {}
    if coords:
        names, d = station_distances(coords)
        for a_i, a in enumerate(names):
            for b_i, b in enumerate(names):
                dist[(a, b)] = float(d[a_i, b_i])
    enforce_p = bool(s.pairwise and dist)
    test_sp = bool(s.sp_pair_test and dist)
    from .derive import sp_slowness
    k_sp = sp_slowness(s.vs_min, s.vp_min, s.vp_max, s.sp_limit)
    s_rejected = {}                                # (station, S index) -> reason, if it ends in no event
    mdf = mdf.copy()
    if "_row" not in mdf.columns:
        mdf["_row"] = np.arange(len(mdf))
    reasons = {}                                   # input row -> why it is in no event
    kept = dedup(mdf, s.dedup_s)
    for r in sorted(set(mdf["_row"]) - set(kept["_row"])):
        reasons[r] = f"merged: another pick of this station and phase within {s.dedup_s:g} s had higher confidence"
    mdf = kept
    P = mdf[mdf.phase == "P"].reset_index(drop=True)
    Pt, Psta, Pconf, Prow = P["epoch"].values, P["station"].values, P["confidence"].values, P["_row"].values
    S_t, S_c, S_row, S_used = {}, {}, {}, {}
    for sta, g in mdf[mdf.phase == "S"].groupby("station"):
        gg = g.sort_values("epoch")
        S_t[sta], S_c[sta], S_row[sta] = gg["epoch"].values, gg["confidence"].values, gg["_row"].values
        S_used[sta] = np.zeros(len(gg), dtype=bool)
    used = np.zeros(len(P), dtype=bool)
    events, i, n = [], 0, len(P)
    tick = max(1, n // 200)
    while i < n:
        if progress and i % tick == 0:
            progress((i, n))
        if used[i]:
            i += 1
            continue
        t0 = Pt[i]
        j_end = np.searchsorted(Pt, t0 + window, side="right")
        idxs = [k for k in range(i, j_end) if not used[k]]
        first_P = {}
        if enforce_p:
            # one P per station, then only the picks that one source could have produced
            for k in idxs:
                if Psta[k] not in first_P:
                    first_P[Psta[k]] = k
            chosen = _consistent_subset(sorted(first_P.values()), Pt, Psta, dist, s)
            first_P = {Psta[k]: k for k in chosen}
            idxs = chosen
        else:
            for k in idxs:
                if Psta[k] not in first_P:
                    first_P[Psta[k]] = k
        if len(first_P) >= s.min_sta:
            picks, per_sta, s_taken, rows = [], [], [], []
            for sta, k in first_P.items():
                pt = Pt[k]
                picks.append((sta, "P", pt, float(Pconf[k])))
                rows.append(int(Prow[k]))
                sp = None
                if sta in S_t:
                    st_, free = S_t[sta], ~S_used[sta]
                    lo = np.searchsorted(st_, pt + 0.3, side="left")
                    hi = np.searchsorted(st_, pt + s.s_window_s, side="right")
                    cand = np.nonzero(free[lo:hi])[0]          # an S already in an event is never reused
                    if len(cand):
                        j = lo + int(cand[0])
                        picks.append((sta, "S", st_[j], float(S_c[sta][j])))
                        rows.append(int(S_row[sta][j]))
                        s_taken.append((sta, j))
                        sp = st_[j] - pt
                per_sta.append((pt, sta, sp))
            if test_sp and len(s_taken) >= 2:
                drop = _inconsistent_s({sta: sp for _, sta, sp in per_sta if sp is not None}, dist, k_sp, s.e_sp)
                if drop:
                    for sta, j in [x for x in s_taken if x[0] in drop]:
                        s_rejected[(sta, j)] = ("rejected: its S minus P disagreed with the other stations of an "
                                                "event by more than a single source allows")
                    keep_rows = {int(S_row[sta][j]) for sta, j in s_taken if sta in drop}
                    picks = [p for p in picks if not (p[1] == "S" and p[0] in drop)]
                    rows = [r for r in rows if r not in keep_rows]
                    s_taken = [x for x in s_taken if x[0] not in drop]
                    per_sta = [(pt, sta, None if sta in drop else sp) for pt, sta, sp in per_sta]
            n_s = sum(1 for p in picks if p[1] == "S")
            if len(picks) >= s.min_phases and n_s >= s.min_s:
                for sta, j in s_taken:
                    S_used[sta][j] = True
                sps = [sp for _, _, sp in per_sta if sp is not None]
                sp_med = float(np.median(sps)) if sps else None
                per_sta.sort(key=lambda x: x[0])
                near = next((sta for _, sta, sp in per_sta if sp is not None), None)
                events.append({"origin": min(p[2] for p in picks), "n_stations": len(first_P),
                               "n_phases": len(picks), "nearest_station": near,
                               "sp_min": min(sps) if sps else None, "sp_median": sp_med,
                               "sp_max": max(sps) if sps else None, "n_pairs": len(sps),
                               "nearest_SP_s": sp_med, "type": classify(sp_med, s.classes),
                               "_picks": picks, "_rows": rows})
                in_event = set(idxs) - set(first_P.values())
                for k in in_event:
                    reasons[int(Prow[k])] = "a later P at the same station inside an event's window"
            else:
                for k in idxs:
                    reasons[int(Prow[k])] = (f"its group had fewer than {s.min_phases} picks or {s.min_s} S "
                                             f"pick{'s' if s.min_s != 1 else ''}")
            for k in idxs:
                used[k] = True
            i = i + 1 if enforce_p else j_end
        else:
            reasons[int(Prow[i])] = f"fewer than {s.min_sta} stations had a P inside its window"
            used[i] = True
            i += 1
    if account is not None:
        in_events = {r for e in events for r in e["_rows"]}
        for sta in S_t:
            for j in np.nonzero(~S_used[sta])[0]:
                r = int(S_row[sta][j])
                if r not in in_events and r not in reasons:
                    reasons[r] = s_rejected.get((sta, int(j)),
                                                "no P of an event at this station before it, within the S window")
        for k in np.nonzero(~used)[0]:
            reasons.setdefault(int(Prow[k]), "not reached by the grouping")
        account.update({r: why for r, why in reasons.items() if r not in in_events})
    return events


def chance_test(mdf, s, coords=None, n_shuffle=10, seed=42, progress=None, stop=None):
    """The chance test, with the shifts and the random seed recorded in its result, so anyone can repeat it."""
    r = _chance_test(mdf, s, coords=coords, n_shuffle=n_shuffle, seed=seed, progress=progress, stop=stop)
    r["seed"], r["n_shuffle"] = seed, n_shuffle
    return r


def _grouped(mdf, s, coords):
    """Events as the catalogue would have them: with Remove on, the hypocentre filter applies here too, so the
    chance test compares like with like."""
    ev = associate(mdf, s, coords=coords)
    if getattr(s, "hypo_filter", "flag") == "remove" and coords:
        from . import hypocentre as _hypo
        from .derive import REFERENCE as _REF
        ctx = getattr(s, "_hypo_ctx", None) or _hypo.setup(coords, s, getattr(s, "_model_table", None) or _REF)
        s._hypo_ctx = ctx
        ev = _hypo.apply_filter(_hypo.fit_events(ev, ctx, s), s)
    return ev


def _chance_test(mdf, s, coords=None, n_shuffle=10, seed=42, progress=None, stop=None):
    """Your notebook's test: shift each station's picks by a random whole number of days
    (keeping the time-of-day pattern of noise), regroup, and count. Real earthquakes cannot
    survive the shift; chance coincidences can. Returns observed, the shuffled counts and the
    rough formula, as in mutnovsky_picking section 8."""
    from math import comb
    s = ensure_resolved(s, coords)
    observed = len(_grouped(mdf, s, coords))
    t = mdf["epoch"].values
    day0 = np.floor(t.min() / 86400) * 86400
    ndays = int(np.ceil((t.max() - day0) / 86400))
    if ndays < 3:
        return {"observed": observed, "null": [], "null_mean": None, "rough": None, "ratio": None,
                "note": f"The picks cover {ndays} day{'s' if ndays != 1 else ''}. Shifting stations by whole "
                        f"days needs at least 3, or every station moves by the same day and nothing changes."}
    rng = np.random.default_rng(seed)
    null = []
    for k in range(n_shuffle):
        if stop and stop.is_set():
            break
        if progress:
            progress(f"Shuffle {k + 1} of {n_shuffle}")
        sh = mdf.copy()
        stations = list(sh["station"].unique())
        # A different whole-day shift for every station where there are enough days; stations
        # that must share a day are also moved by up to 30 minutes, or the parts of each real
        # event they recorded stay lined up and are counted as chance.
        days = np.arange(1, ndays)
        rng.shuffle(days)
        for n_i, sta in enumerate(stations):
            m = (sh["station"] == sta).values
            shift = float(days[n_i % len(days)]) * 86400
            if n_i >= len(days):
                shift += rng.uniform(-1800, 1800)
            sh.loc[m, "epoch"] = day0 + (sh.loc[m, "epoch"] - day0 + shift) % (ndays * 86400)
        null.append(len(_grouped(sh, s, coords)))
    P = mdf[mdf["phase"] == "P"]
    rates = [len(g) / max(g["epoch"].max() - g["epoch"].min(), 1.0) for _, g in P.groupby("station") if len(g) > 1]
    rough = None
    if rates:
        S, rate = len(rates), float(np.mean(rates))
        window = s.coinc_s
        if s.window_mode == "array" and coords:
            aw = array_window(coords, s, set(mdf["station"]))
            window = aw["window_s"] if aw else window
        q = 1 - np.exp(-rate * window)
        k = s.min_sta - 1
        p_k = sum(comb(S - 1, i) * q ** i * (1 - q) ** (S - 1 - i) for i in range(k, S))
        rough = len(P) * p_k
    null = np.array(null)
    return {"observed": observed, "null": null.tolist(), "null_mean": float(null.mean()) if len(null) else None,
            "rough": rough, "note": "",
            "ratio": (observed / null.mean() if null.mean() > 0 else (float("inf") if observed else None))
            if len(null) else None}


def assign_ids(events):
    from .catalogue_out import event_ids
    return event_ids(events)


def write_tier(events, name, out_dir, s):
    """events: dicts with event_id, origin (epoch), n_stations, n_phases, nearest_station,
    nearest_SP_s, type and _picks [(sta, phase, epoch, conf)]."""
    os.makedirs(out_dir, exist_ok=True)
    ev_rows, cat_rows, blk_rows = [], [], []
    for e in events:
        oid, otype, ostr = e["event_id"], e["type"], fmt(e["origin"])
        sp = e["nearest_SP_s"]
        dist = round(sp * s.km_per_s, 1) if (sp is not None and otype == s.local_name) else None
        ev_rows.append({"event_id": oid, "origin_UTC": ostr, "n_stations": e["n_stations"],
                        "n_phases": e["n_phases"], "nearest_station": e["nearest_station"],
                        "nearest_SP_s": round(sp, 2) if sp is not None else None,
                        "approx_dist_km": dist, "type": otype})
        for sta, ph, t, c in sorted(e["_picks"], key=lambda x: x[2]):
            row = {"event_id": oid, "origin_UTC": ostr, "station": sta, "phase": ph,
                   "phase_index": 1 if ph == "P" else 2, "arrival_UTC": fmt(t),
                   "confidence": round(c, 2), "type": otype}
            cat_rows.append(row)
            blk_rows.append(row)
        blk_rows.append({c: "" for c in CAT_COLUMNS})
    pd.DataFrame(ev_rows, columns=EVENT_COLUMNS).to_csv(os.path.join(out_dir, f"events_{name}.csv"), index=False)
    pd.DataFrame(cat_rows, columns=CAT_COLUMNS).to_csv(os.path.join(out_dir, f"catalogue_{name}.csv"), index=False)
    pd.DataFrame(blk_rows, columns=CAT_COLUMNS).to_csv(os.path.join(out_dir, f"catalogue_{name}_blocks.csv"), index=False)
    counts = defaultdict(int)
    for e in events:
        counts[e["type"]] += 1
    return {"name": name, "events": len(events), "picks": len(cat_rows), "types": dict(counts)}


def events_from_catalogue(cat, s):
    """Rebuild events from a pick catalogue (used for consensus), as the notebook's build()."""
    out = []
    for eid, g in cat.groupby("event_id"):
        stas = sorted(set(g["station"]))
        if len(stas) < s.min_sta:
            continue
        picks, per_sta = [], []
        for sta in stas:
            gs = g[g["station"] == sta]
            Pp = gs[gs["phase"] == "P"].sort_values("epoch")
            if not len(Pp):
                continue
            p = Pp.iloc[0]
            picks.append((sta, "P", p["epoch"], float(p["confidence"])))
            Ss = gs[(gs["phase"] == "S") & (gs["epoch"] > p["epoch"] + 0.3) &
                    (gs["epoch"] < p["epoch"] + s.s_window_s)].sort_values("epoch")
            sp = None
            if len(Ss):
                q = Ss.iloc[0]
                picks.append((sta, "S", q["epoch"], float(q["confidence"])))
                sp = q["epoch"] - p["epoch"]
            per_sta.append((p["epoch"], sta, sp))
        if len(picks) < s.min_phases:
            continue
        per_sta.sort(key=lambda x: x[0])
        sps = [sp for _, _, sp in per_sta if sp is not None]
        sp_med = float(np.median(sps)) if sps else None
        near = next((sta for _, sta, sp in per_sta if sp is not None), None)
        out.append({"event_id": str(eid), "origin": min(p[2] for p in picks), "n_stations": len(stas),
                    "n_phases": len(picks), "nearest_station": near, "nearest_SP_s": sp_med,
                    "sp_min": min(sps) if sps else None, "sp_median": sp_med, "sp_max": max(sps) if sps else None,
                    "n_pairs": len(sps), "type": classify(sp_med, s.classes), "_picks": picks})
    return sorted(out, key=lambda e: e["origin"])


def read_catalogue(path):
    cat = pd.read_csv(path, dtype={"station": str, "event_id": str})
    cat = cat.dropna(subset=["event_id"])
    epoch, ok = to_epoch(cat["arrival_UTC"])
    cat = cat.loc[ok].copy()
    cat["epoch"] = epoch[ok].values
    return cat


def consensus(eqt_cat, pnt_cat, s):
    idx = defaultdict(list)
    for r in pnt_cat.itertuples(index=False):
        idx[(r.station, r.phase)].append(r.epoch)
    for k in idx:
        idx[k] = np.sort(np.array(idx[k]))

    def agrees(sta, ph, t):
        arr = idx.get((sta, ph))
        if arr is None or not len(arr):
            return False
        j = np.searchsorted(arr, t)
        for k in (j - 1, j):
            if 0 <= k < len(arr) and abs(arr[k] - t) <= s.match_s:
                return True
        return False

    keep = [agrees(r.station, r.phase, r.epoch) for r in eqt_cat.itertuples(index=False)]
    agreed = eqt_cat[keep].copy()
    return events_from_catalogue(agreed, s), len(eqt_cat), len(agreed)


def consensus_n(cats, n_min, match_s):
    """Picks confirmed by at least n_min of the pickers in cats ({name: catalogue}, in order of priority): a pick
    counts as confirmed by every picker with a pick of the same station and phase within match_s. Each arrival is
    kept once, from the first picker in the order that has it. With EQTransformer then PhaseNet and n_min 2 this is
    exactly the original consensus (EQTransformer picks that PhaseNet agrees with).
    Returns (the kept picks, picks considered, picks kept)."""
    names = list(cats)
    idx = {}
    for m in names:
        d = defaultdict(list)
        for r in cats[m].itertuples(index=False):
            d[(r.station, r.phase)].append(r.epoch)
        idx[m] = {k: np.sort(np.array(v)) for k, v in d.items()}

    def near(arr, t):
        if arr is None or not len(arr):
            return False
        j = np.searchsorted(arr, t)
        return any(0 <= k < len(arr) and abs(arr[k] - t) <= match_s for k in (j - 1, j))

    kept, accepted, considered = [], defaultdict(list), 0
    for i, m in enumerate(names):
        rows = []
        for r in cats[m].itertuples(index=False):
            considered += 1
            key = (r.station, r.phase)
            if near(np.array(accepted[key]) if accepted[key] else None, r.epoch):
                rows.append(False)                        # already kept from an earlier picker
                continue
            votes = 1 + sum(near(idx[o].get(key), r.epoch) for o in names if o != m)
            if votes >= n_min:
                rows.append(True)
                accepted[key].append(r.epoch)
                accepted[key].sort()
            else:
                rows.append(False)
        if len(cats[m]):
            kept.append(cats[m][rows])
    out = pd.concat(kept, ignore_index=True) if kept else (cats[names[0]].iloc[0:0] if names else pd.DataFrame())
    return out, considered, len(out)


def hq(events, s, dist=None, g=None):
    """The high-quality subset of the types ticked, by the same rule as the HQ catalogue files (1.0.18; before, this
    table checked only stations and picks, so it listed more events than the HQ files held)."""
    from . import catalogue_out as CO
    h = CO.hq_rule(s)
    return [e for e in events if e["type"] in s.hq_types and CO.hq_ok(e, dist, g or {}, h)]


def _sp_distance(model, s):
    from .hypocentre import SPDistance
    return SPDistance(model, getattr(s, "moho_vp", 7.6))


KEEP_IN_CATALOGUE = {"previous", "benchmark", "calibration"}      # not made by Build events


def archive_previous(out_dir, catalogue_dir):
    """Move everything the previous Build events wrote (03_events, and in 05_catalogue all but earlier runs and the
    comparisons with manual picks) into 05_catalogue/previous/<date and time>, so the folders hold one run, the one
    the run card describes. Nothing is deleted. Returns the folder, or None when there was nothing to move."""
    import shutil
    from datetime import datetime
    if not catalogue_dir:
        return None
    items = []
    if out_dir and os.path.isdir(out_dir):
        items += [("03_events", os.path.join(out_dir, f)) for f in os.listdir(out_dir)]
    if os.path.isdir(catalogue_dir):
        items += [("", os.path.join(catalogue_dir, f)) for f in os.listdir(catalogue_dir) if f not in KEEP_IN_CATALOGUE]
    if not items:
        return None
    dest = os.path.join(catalogue_dir, "previous", datetime.now().strftime("%Y-%m-%d_%H%M%S"))
    for sub, path in items:
        target = os.path.join(dest, sub) if sub else dest
        os.makedirs(target, exist_ok=True)
        shutil.move(path, os.path.join(target, os.path.basename(path)))
    return dest


def drop_stations(df, s):
    """The picks without the stations left out of the events (Events page, section 1). One function for every place
    picks are grouped into events: Build events, the chance test, the Agreement comparison and PyOcto. The pick files
    themselves are never changed."""
    left_out = set(getattr(s, "exclude_stations", None) or [])
    return df[~df["station"].isin(left_out)] if left_out and len(df) else df


def _consensus_tiers(cons_name, names, cons_min, within, s, out_dir, tiers, say, stop, read_catalogue,
                     events_from_catalogue, write_tier, hq):
    """One consensus configuration's catalogues: named CONSENSUS_... (the Events page's own consensus keeps the names
    it always had; each further configuration is named by its pickers, minimum and tolerance)."""
    if len(names) < 2 or not 2 <= cons_min <= len(names) or (stop and stop.is_set()):
        return
    say(f"Building the consensus: picks confirmed by at least {cons_min} of {', '.join(names)}")
    agreed, n_all, n_agreed = consensus_n(
        {m: read_catalogue(os.path.join(out_dir, f"catalogue_{m}_RAW.csv")) for m in names}, cons_min, within)
    cons = events_from_catalogue(agreed, s)
    for t in s.class_names:
        tiers.append(write_tier([e for e in cons if e["type"] == t], f"{cons_name}_{t.upper()}", out_dir, s))
    tiers.append(write_tier([e for e in cons if e["type"] != "unclassified"], f"{cons_name}_ALL", out_dir, s))
    if s.write_hq:
        tiers.append(write_tier(hq(cons, s), f"{cons_name}_HQ", out_dir, s))
    tiers[-1]["agreement"] = (f"{n_agreed:,} of {n_all:,} picks confirmed by at least {cons_min} of "
                              f"{', '.join(names)} within {within:g} s; times from the first of them with the pick")


def run_all(picks_path, out_dir, s, progress=None, stop=None, coords=None, catalogue_dir=None,
            stations_df=None, inputs=None, vmodel=None):
    """Every tier the notebooks build, and, with catalogue_dir, the catalogue in the fixed LOTOS and
    READ_autopick format with the event table, HQ subset and pick accounting. Returns tier summaries."""
    from . import catalogue_out as CO
    s = ensure_resolved(s, coords)
    say = (lambda text: progress(text)) if progress else (lambda text: None)
    moved = archive_previous(out_dir, catalogue_dir)
    if moved:
        say(f"The previous run's files were moved to {moved}")
    df = drop_stations(load_picks(picks_path), s)
    df["_row"] = np.arange(len(df))
    # Station terms: grouping and every check use the corrected times; the catalogue keeps the observed times.
    terms = load_station_terms(s.station_terms_file) if getattr(s, "station_terms_file", "") else {}
    observed = df["epoch"].to_numpy().copy()
    dfc = df
    if terms:
        dfc = df.copy()
        dfc["epoch"] = df["epoch"] - [terms.get((a, b), 0.0) for a, b in zip(df["station"], df["phase"])]
        big = max(terms.items(), key=lambda kv: abs(kv[1]))
        inputs = dict(inputs or {})
        inputs["derived"] = list(inputs.get("derived", [])) + [
            f"Station terms applied from {s.station_terms_file}: {len(terms)} significant terms, the largest "
            f"{big[1]:+.3f} s ({big[0][0]} {big[0][1]}); grouping and the checks use corrected times, the catalogue "
            f"files the observed times."]
    # The merged picks join the run as one more picker, so they get exactly the same grouping, checks and files.
    merged_runs = []                                   # (label, report, sources), one per merge configuration
    merge_configs = ([{"pickers": s.merged_pickers, "rule": s.merge_rule}] if getattr(s, "write_merged", False) else [])
    merge_configs += list(getattr(s, "extra_merges", None) or [])
    base = df
    for mc in merge_configs:
        mnames = [m for m in (mc.get("pickers") or sorted(base["model"].unique())) if m in set(base["model"])]
        rule = mc.get("rule", "accuracy")
        from .merge import measured_errors, merge_label, merge_picks, report_text
        label = merge_label(mnames, rule)
        if len(mnames) >= 2 and label not in [r[0] for r in merged_runs]:
            say(f"Merging the picks of {', '.join(mnames)}")
            keep, merge_src, merge_rep = merge_picks(base[base["model"].isin(mnames)], s.dedup_s, rule,
                                                    measured_errors(s, mnames))
            merged_label = label
            merged_runs.append((merged_label, merge_rep, merge_src))
            add = df.loc[keep].copy()
            add["model"] = merged_label
            if terms:
                addc = dfc.loc[keep].copy()
                addc["model"] = merged_label
                dfc = pd.concat([dfc, addc])
            df = pd.concat([df, add])
            if not terms:
                dfc = df
            inputs = dict(inputs or {})
            inputs["derived"] = list(inputs.get("derived", [])) + [f"Merged ({merged_label}): " + report_text(merge_rep)]
    tiers, raw, summaries = [], {}, []
    dist = {}
    if coords:
        names, d = station_distances(coords)
        dist = {(a, b): float(d[i, j]) for i, a in enumerate(names) for j, b in enumerate(names)}
    from .derive import REFERENCE as _REF
    from .wadati import k_range
    g = {"vp_min": s.vp_min, "vs_min": s.vs_min, "vp_max": s.vp_max, "e_p": s.e_p, "e_sp": s.e_sp,
         "sp_limit": s.sp_limit, "wadati_k": k_range(vmodel or _REF), "settings": s,
         "sp_distance": _sp_distance(vmodel or _REF, s),
         "source": s.velocity_source, "margin_source": s.margin_source}
    if coords:
        from .array_check import local_xy
        from .derive import REFERENCE, pair_extremes
        px = pair_extremes(coords, set(df["station"]))
        if px:
            g.update({"model": vmodel or REFERENCE, "xy": local_xy(coords), "aperture": px["far"][2], "settings": s,
                      "near_km": px["far"][2] ** 2 / (8.0 * s.vp_rep * s.e_p)})
    h = CO.hq_rule(s)
    from . import hypocentre as _hypo
    hctx = _hypo.setup(coords, s, vmodel or _REF) if coords and getattr(s, "hypo_filter", "flag") != "off" else None
    per_picker = {}
    for model in sorted(df["model"].unique()):
        if stop and stop.is_set():
            break
        if s.pickers and model not in s.pickers and model not in [r[0] for r in merged_runs]:
            continue
        mdf = df[df["model"] == model]
        mdfc = dfc[dfc["model"] == model]
        sp, plines = settings_for(s, model, coords, vmodel, set(df["station"]))
        gp, hp = g, hctx
        if plines is not None:                           # this picker has its own margins
            per_picker[model] = (sp, plines)
            gp = dict(g, e_p=sp.e_p, e_sp=sp.e_sp, settings=sp, margin_source=sp.margin_source)
            if "aperture" in g:
                gp["near_km"] = g["aperture"] ** 2 / (8.0 * sp.vp_rep * sp.e_p)
            hp = _hypo.setup(coords, sp, vmodel or _REF) if coords else None
        say(f"Associating {model}: {len(mdf):,} picks")
        unused = {}
        ev = assign_ids(associate(mdfc, sp, progress=lambda v, m=model: say(f"Associating {m}: {v[0]:,} of {v[1]:,} P picks"),
                                  coords=coords, account=unused))
        if hp is not None:
            say(f"Fitting one hypocentre to each {model} event")
            ev = _hypo.fit_events(ev, hp, sp)
            if sp.hypo_filter == "remove":
                ev = assign_ids(_hypo.apply_filter(ev, sp, unused))
        elif getattr(sp, "hypo_filter", "flag") == "off":
            for e in ev:                                  # said in the file: not run, rather than an empty column
                e["_hypo"] = {**{c: None for c in _hypo.COLUMNS}, "hypo_picks_removed": "",
                              "hypo_check": "not run: switched off"}
        if terms:                                        # back to the observed times for every file written
            for e in ev:
                e["_picks"] = [(a, b, float(observed[r]), c) for (a, b, _t, c), r in zip(e["_picks"], e["_rows"])]
                e["origin"] = min(t for _, _, t, _ in e["_picks"])
        if catalogue_dir:
            say(f"Writing the {model} catalogue")
            summaries.append(CO.write_picker(str(catalogue_dir), model, ev, mdf, unused, dist, gp, h, sp.km_per_s,
                                             blocks=sp.blocks))
        raw[model] = ev
        tiers.append(write_tier(ev, f"{model}_RAW", out_dir, sp))
        if s.write_hq:
            tiers.append(write_tier(hq(ev, sp, dist, gp), f"{model}_HQ", out_dir, sp))
    eqt = next((m for m in raw if m.startswith("EQT")), None)
    pnt = next((m for m in raw if m.startswith("PhaseNet") and "-own-" not in m), None)
    cons_configs = ([("CONSENSUS", [m for m in (s.consensus_pickers or [eqt, pnt]) if m in raw], s.consensus_min,
                      s.match_s)] if s.write_consensus else [])
    for cc in getattr(s, "extra_consensus", None) or []:
        cn = [m for m in (cc.get("pickers") or []) if m in raw]
        within = float(cc.get("within", s.match_s))
        lab = (f"CONSENSUS_{int(cc.get('min', 2))}of{len(cn)}_{'+'.join(cn)}"
               + (f"_within{within:g}s" if within != AssocSettings().match_s else ""))
        if lab not in [c[0] for c in cons_configs]:
            cons_configs.append((lab, cn, int(cc.get("min", 2)), within))
    for cons_name, names, cons_min, cons_within in cons_configs:
        _consensus_tiers(cons_name, names, cons_min, cons_within, s, out_dir, tiers, say, stop, read_catalogue,
                         events_from_catalogue, write_tier, lambda evs, ss: hq(evs, ss, dist, g))
    import json as _json
    for merged_label, merge_rep, merge_src in merged_runs:
        for folder in [out_dir] + ([os.path.join(str(catalogue_dir), "catalogues", merged_label)] if catalogue_dir else []):
            if os.path.isdir(folder):
                merge_src.assign(time_UTC=pd.to_datetime(merge_src["epoch"], unit="s", utc=True).dt.strftime(
                    "%Y-%m-%dT%H:%M:%S.%f")).drop(columns="epoch").to_csv(
                    os.path.join(folder, f"merge_sources_{merged_label}.csv" if folder == out_dir else "merge_sources.csv"),
                    index=False)
                with open(os.path.join(folder, "merge_report.json" if folder != out_dir else
                                       f"merge_report_{merged_label}.json"), "w", encoding="utf-8") as fh:
                    _json.dump({**merge_rep, "label": merged_label}, fh, indent=1)
    pd.DataFrame([{k: v for k, v in t.items() if k != "types"} | {f"n_{k}": v for k, v in t["types"].items()}
                  for t in tiers]).to_csv(os.path.join(out_dir, "tiers_summary.csv"), index=False)
    if catalogue_dir:
        from . import __version__
        CO.write_stations(str(catalogue_dir), stations_df)
        extra = {"per_picker": [(m, ps.e_p, ps.e_sp, ps.margin_source, pl) for m, (ps, pl) in per_picker.items()]}
        CO.write_readme(str(catalogue_dir), {"picks": picks_path, **(inputs or {}), **extra}, s, g, h, summaries,
                        {"workbench": __version__})
    return tiers
