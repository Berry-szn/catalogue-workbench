"""Reviewing a catalogue: rule-based flags for each pick, and edits kept apart from the catalogue.

Flags come from the physics the program already uses, not from training: for one earthquake a station further away
has a later P and a larger S minus P, so a pick that breaks that order, sits far from the line through the other
stations, or lies far from the rest of the event in time is flagged with the reason in words. Only the P limit needs
station coordinates; the other rules work without them.

Edits never change the catalogue they are made on. They are kept in 06_review/<catalogue>/edits.csv, each with who
made it, why and how the new time was found, and the reviewed catalogue REVIEWED_<catalogue> is built from the
original picks plus the edits. An edit finds its pick by station, phase and time, not by event id, so edits are
applied again after the events are built again; any that no longer find their pick are listed, never dropped."""

import os
from datetime import datetime, timezone

import numpy as np
import pandas as pd

EDIT_COLUMNS = ["when_UTC", "reviewer", "catalogue", "action", "event_id", "station", "phase", "old_UTC", "new_UTC",
                "new_phase", "new_event_id", "reason", "method", "source"]
ACTIONS = ("move", "delete", "add", "phase", "reassign", "not_earthquake")
MATCH_S = 0.006                       # an edit finds its pick within this (catalogue files keep times to 10 ms)


def _epoch(text):
    t = pd.to_datetime(pd.Series(list(text)), utc=True, format="mixed")
    return ((t - pd.Timestamp("1970-01-01", tz="UTC")).dt.total_seconds()).values


def _utc(epoch):
    return datetime.fromtimestamp(float(epoch), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]


# ------------------------------------------------------------------ flags

def _loo(x, y, i):
    m = np.ones(len(x), bool)
    m[i] = False
    if m.sum() < 3 or np.ptp(x[m]) == 0:
        return np.nan
    k, c = np.polyfit(x[m], y[m], 1)
    return float(y[i] - (k * x[i] + c))


def flags_for_event(picks, coords=None, vp_min=None, e_p=0.47, tol=1.0, dist=None):
    """The rule-based flags of one event's picks: [{station, phase, epoch, rule, text, severity}]. picks: one event,
    with station, phase and epoch. tol: how far from the other stations' line a pick may sit before it is flagged."""
    out = []
    P = {r.station: r.epoch for r in picks[picks["phase"] == "P"].itertuples()}
    S = {r.station: r.epoch for r in picks[picks["phase"] == "S"].itertuples()}
    both = [s for s in P if s in S]

    def add(sta, ph, rule, text, sure):
        out.append({"station": sta, "phase": ph, "epoch": P[sta] if ph == "P" else S[sta], "rule": rule, "text": text,
                    "severity": "sure" if sure else "check"})
    if len(both) >= 4:
        tp = np.array([P[s] for s in both])
        sp = np.array([S[s] - P[s] for s in both])
        for i, sta in enumerate(both):
            r_order = _loo(sp, tp, i)          # P time against S minus P: an early P with a large S minus P
            r_line = _loo(tp, sp, i)           # S minus P against P time: an S off the line
            if r_order == r_order and abs(r_order) > tol:
                add(sta, "P", "order", f"P is {abs(r_order):.1f} s {'earlier' if r_order < 0 else 'later'} than its "
                    f"S minus P ({sp[i]:.1f} s) puts it among the other stations", abs(r_order) > 3 * tol)
            if r_line == r_line and abs(r_line) > tol:
                add(sta, "S", "line", f"S minus P ({sp[i]:.1f} s) is {abs(r_line):.1f} s off the line through the "
                    f"other stations", abs(r_line) > 3 * tol)
    if len(P) >= 3:
        tp = np.array(list(P.values()))
        med = float(np.median(tp))
        mad = float(np.median(np.abs(tp - med)))
        for sta, t in P.items():
            others = np.array([u for s, u in P.items() if s != sta])
            gap = float(np.min(np.abs(others - t)))
            if abs(t - med) > 3 * mad + 2 * tol and gap > 2 * tol:
                add(sta, "P", "far", f"P is {gap:.1f} s from the nearest other P pick of the event "
                    f"({t - med:+.1f} s from their middle): another event, or a glitch", gap > 5 * tol)
    if len(both) >= 3:
        sp_all = {s: S[s] - P[s] for s in both}
        med = float(np.median(list(sp_all.values())))
        mad = float(np.median(np.abs(np.array(list(sp_all.values())) - med)))
        for sta, v in sp_all.items():
            if abs(v - med) > 3 * mad + 2 * tol and not any(f["station"] == sta and f["rule"] == "line" for f in out):
                add(sta, "S", "sp", f"S minus P is {v:.1f} s against {med:.1f} s for the event", abs(v - med) > 5 * tol)
    if coords and vp_min and dist:
        with_c = [s for s in P if s in coords]
        for sta, t in P.items():
            if sta not in coords:
                continue
            br = [s for s in with_c if s != sta and abs(P[s] - t) > dist(sta, s) / vp_min + e_p]
            if len(br) >= max(2, len(with_c) // 3):
                add(sta, "P", "p_limit", f"breaks the P limit with {len(br)} stations ({', '.join(sorted(br)[:4])}"
                    f"{', ...' if len(br) > 4 else ''})", len(br) >= len(with_c) // 2)
    return out


def flag_catalogue(picks, **kw):
    """Flags for every event of a catalogue's picks (event_id, station, phase, epoch): one row per flag."""
    rows = []
    for eid, g in picks.groupby("event_id"):
        for f in flags_for_event(g, **kw):
            rows.append({"event_id": eid, **f})
    return pd.DataFrame(rows, columns=["event_id", "station", "phase", "epoch", "rule", "text", "severity"])


# ------------------------------------------------------------------ edits

def review_dir(project_dir, catalogue):
    return os.path.join(str(project_dir), "06_review", catalogue)


def load_edits(project_dir, catalogue):
    f = os.path.join(review_dir(project_dir, catalogue), "edits.csv")
    return pd.read_csv(f, dtype=str).fillna("") if os.path.exists(f) else pd.DataFrame(columns=EDIT_COLUMNS)


def record_edit(project_dir, catalogue, action, reviewer, reason, event_id="", station="", phase="", old=None,
                new=None, new_phase="", new_event_id="", method="by hand", source="reviewer"):
    """Append one edit to the catalogue's edits file. old and new are epoch seconds (or None)."""
    if action not in ACTIONS:
        raise ValueError(f"unknown edit {action!r}")
    if not str(reviewer).strip():
        raise ValueError("every edit records who made it: give the reviewer's name")
    d = review_dir(project_dir, catalogue)
    os.makedirs(d, exist_ok=True)
    row = {"when_UTC": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f"), "reviewer": reviewer,
           "catalogue": catalogue, "action": action, "event_id": str(event_id), "station": station, "phase": phase,
           "old_UTC": _utc(old) if old is not None else "", "new_UTC": _utc(new) if new is not None else "",
           "new_phase": new_phase, "new_event_id": str(new_event_id), "reason": reason, "method": method,
           "source": source}
    f = os.path.join(d, "edits.csv")
    pd.DataFrame([row], columns=EDIT_COLUMNS).to_csv(f, mode="a", header=not os.path.exists(f), index=False)
    return row


def undo_last(project_dir, catalogue):
    """Remove the last edit (every other one stays as it was). Returns the edit removed, or None."""
    f = os.path.join(review_dir(project_dir, catalogue), "edits.csv")
    e = load_edits(project_dir, catalogue)
    if not len(e):
        return None
    last = e.iloc[-1].to_dict()
    e.iloc[:-1].to_csv(f, index=False)
    return last


def apply_edits(picks, edits):
    """The reviewed picks: the catalogue's picks (event_id, station, phase, epoch, ...) with the edits applied in the
    order they were made. Returns (picks, applied, unmatched)."""
    p = picks.copy().reset_index(drop=True)
    p["edited"] = ""
    applied, unmatched, gone = 0, [], set()
    for e in edits.sort_values("when_UTC").to_dict("records"):
        a = e["action"]
        if a == "not_earthquake":
            if (p["event_id"] == e["event_id"]).any():
                gone.add(e["event_id"])
                applied += 1
            else:
                unmatched.append(e)
            continue
        if a == "add":
            row = {c: (np.nan if c == "confidence" else "") for c in p.columns}
            row.update({"event_id": e["event_id"], "station": e["station"], "phase": e["phase"],
                        "epoch": float(_epoch([e["new_UTC"]])[0]), "edited": "added"})
            p = pd.concat([p, pd.DataFrame([row])], ignore_index=True)
            applied += 1
            continue
        t_old = float(_epoch([e["old_UTC"]])[0])
        hit = p.index[(p["station"] == e["station"]) & (p["phase"] == e["phase"]) &
                      ((p["epoch"] - t_old).abs() <= MATCH_S)]
        if not len(hit):
            unmatched.append(e)
            continue
        i = hit[0]
        if a == "move":
            p.at[i, "epoch"] = float(_epoch([e["new_UTC"]])[0])
            p.at[i, "edited"] = "moved"
        elif a == "delete":
            p = p.drop(index=i)
        elif a == "phase":
            p.at[i, "phase"] = e["new_phase"]
            p.at[i, "edited"] = "phase changed"
        elif a == "reassign":
            p.at[i, "event_id"] = e["new_event_id"]
            p.at[i, "edited"] = "moved to another event"
        applied += 1
    p = p[~p["event_id"].isin(gone)].sort_values(["event_id", "epoch"]).reset_index(drop=True)
    return p, applied, unmatched


def write_reviewed(project_dir, catalogue, note=""):
    """REVIEWED_<catalogue>: its events and picks files in 03_events (so every page lists it), built from the
    original's files plus the edits, and a README in 06_review/<catalogue>. Returns a summary."""
    ev_dir = os.path.join(str(project_dir), "03_events")
    ev = pd.read_csv(os.path.join(ev_dir, f"events_{catalogue}.csv"), dtype={"event_id": str})
    raw = pd.read_csv(os.path.join(ev_dir, f"catalogue_{catalogue}.csv"), dtype={"event_id": str, "station": str})
    cols = list(raw.columns)
    raw["epoch"] = _epoch(raw["arrival_UTC"])
    edits = load_edits(project_dir, catalogue)
    rev, applied, unmatched = apply_edits(raw, edits)
    rev["arrival_UTC"] = [_utc(t) for t in rev["epoch"]]
    per = rev.groupby("event_id").agg(n_stations=("station", "nunique"), n_phases=("station", "size"))
    kept = ev[ev["event_id"].isin(per.index)].copy()
    kept["n_stations"] = kept["event_id"].map(per["n_stations"])
    kept["n_phases"] = kept["event_id"].map(per["n_phases"])
    touched = edits.groupby("event_id").size() if len(edits) else pd.Series(dtype=int)
    kept["edits"] = kept["event_id"].map(touched).fillna(0).astype(int)
    name = f"REVIEWED_{catalogue}"
    kept.to_csv(os.path.join(ev_dir, f"events_{name}.csv"), index=False)
    rev[[c for c in cols if c in rev.columns]].to_csv(os.path.join(ev_dir, f"catalogue_{name}.csv"), index=False)
    d = review_dir(project_dir, catalogue)
    os.makedirs(d, exist_ok=True)
    who = sorted(set(edits["reviewer"])) if len(edits) else []
    lines = [f"# {name}", "", f"Built from {catalogue} and {len(edits)} edits in edits.csv, by "
             f"{', '.join(who) or 'nobody yet'}; {applied} applied, {len(unmatched)} no longer find their pick "
             f"(listed below). {len(ev) - len(kept)} events removed, {len(kept)} kept.", "",
             "Each edit records who made it, when, why and how the new time was found; the original catalogue is "
             "never changed, so this one can be built again from it and edits.csv.", ""]
    if unmatched:
        lines += ["## Edits that no longer find their pick", ""] + \
                 [f"- {u['when_UTC']} {u['reviewer']}: {u['action']} {u['station']} {u['phase']} {u['old_UTC']}"
                  for u in unmatched] + [""]
    if note:
        lines += [note, ""]
    with open(os.path.join(d, "README.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    return {"catalogue": name, "edits": len(edits), "applied": applied, "unmatched": len(unmatched),
            "events_kept": len(kept), "events_removed": len(ev) - len(kept)}


def aic_onset(times, data, t_guess, half=1.0):
    """The onset nearest a guess by the Akaike information criterion (Maeda, 1985) in a window of +-half seconds:
    the sample where the signal's variance changes most. Returns the guess unchanged when the window is too short."""
    times = np.asarray(times, float)
    data = np.asarray(data, float)
    m = (times >= t_guess - half) & (times <= t_guess + half)
    x = data[m]
    n = len(x)
    if n < 20:
        return float(t_guess)
    x = x - x.mean()
    aic = np.full(n, np.inf)
    for k in range(5, n - 5):
        v1, v2 = np.var(x[:k]), np.var(x[k:])
        if v1 > 0 and v2 > 0:
            aic[k] = k * np.log(v1) + (n - k - 1) * np.log(v2)
    k = int(np.argmin(aic))
    return float(times[m][k]) if np.isfinite(aic[k]) else float(t_guess)


def recheck_event(picks, s, model, coords=None, ctx=None):
    """The event's verdicts as Build events gives them: the Wadati check (no coordinates needed) and the hypocentre
    check (at least four stations with coordinates). picks: one event with station, phase, epoch (and confidence).
    Returns {"wadati": text, "hypocentre": text, "ctx": the hypocentre set-up, for reuse}."""
    from . import hypocentre as H
    from . import wadati as W
    conf = picks["confidence"] if "confidence" in picks else pd.Series(0.5, index=picks.index)
    e = {"_picks": [(r.station, r.phase, float(r.epoch), float(c) if c == c else 0.5)
                    for r, c in zip(picks.itertuples(), conf)]}
    k_lo, k_hi = W.k_range(model)
    out = {"wadati": str(W.check_event(e, s, k_lo, k_hi).get("wadati_check", "")), "ctx": ctx}
    n_c = len({st for st in picks["station"] if coords and st in coords})
    if coords and n_c >= 4:
        if ctx is None:
            ctx = H.setup(coords, s, model)
        H.fit_events([e], ctx, s)
        out["hypocentre"] = str((e.get("_hypo") or {}).get("hypo_check", ""))
        out["ctx"] = ctx
    else:
        out["hypocentre"] = f"not checked: {n_c} of the event's stations have coordinates, four are needed"
    return out
