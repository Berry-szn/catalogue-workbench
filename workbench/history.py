"""Picker history: how each picker did across builds, kept on this computer (picker_history.csv in the same folder
as the optional features), so runs of every project can be compared.

One row per picker per Build events. Everything is a rate (per station per day, per day, or a share), so a 3-day run
and a 60-day run compare directly; nothing is interpolated: each run is one point. A pick run counts as complete only
when its own snapshot (logs/run_*_pick.json) says every planned hour was picked and it was not stopped; a run from
before such snapshots is "unknown". Runs are grouped by network: the set of station codes, identified by a short hash.
"""

import glob
import hashlib
import json
import os
from datetime import datetime, timezone

import pandas as pd

from .features import home

COLUMNS = ["built_at", "version", "project", "network", "stations", "days", "pick_run", "pick_run_status", "picker",
           "picks_per_station_per_day", "events_per_day", "events", "hq_events", "share_breaking_P_limit",
           "share_no_single_source", "share_off_wadati_line", "run_card"]
MEASURES = {"picks_per_station_per_day": "Picks per station per day", "events_per_day": "Events per day",
            "share_breaking_P_limit": "Share of events breaking the P limit",
            "share_no_single_source": "Share of events no single source fits",
            "share_off_wadati_line": "Share of judged events off the Wadati line"}


def path():
    return home() / "picker_history.csv"


def pick_status(project_dir, tag):
    """complete, partial or unknown, from the latest snapshot of the pick run with this tag."""
    from .picking import PickSettings
    latest = None
    for f in sorted(glob.glob(os.path.join(str(project_dir), "logs", "run_*_pick.json"))):
        try:
            d = json.loads(open(f, encoding="utf-8").read())
            if PickSettings.from_json(d.get("pick_settings") or {}).tag == tag:
                latest = d
        except (OSError, ValueError, TypeError):
            continue
    r = (latest or {}).get("result")
    if not r:
        return "unknown"
    done = int(r.get("hours_run", 0)) + int(r.get("hours_already_done", 0))
    return "complete" if (not r.get("stopped") and done >= int(r.get("hours_planned", 1))) else "partial"


def network_id(stations):
    s = sorted(set(map(str, stations)))
    return f"{len(s)} stations, {hashlib.sha1(','.join(s).encode()).hexdigest()[:6]}"


def record(project_dir, catalogue_dir, pick_path):
    """Append one row per picker of the build just finished. Returns the rows."""
    from . import __version__
    summ = pd.read_csv(os.path.join(catalogue_dir, "summary.csv"))
    picks = pd.read_csv(pick_path, usecols=["station", "time_UTC"])
    days = int(pd.to_datetime(picks["time_UTC"], utc=True, format="mixed").dt.date.nunique()) if len(picks) else 0
    tag = os.path.basename(os.path.dirname(pick_path))
    status = pick_status(project_dir, tag)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    get = lambda r, k: r.get(k) if k in r and r.get(k) == r.get(k) else None       # NaN to None
    rows = [{"built_at": now, "version": __version__, "project": os.path.basename(str(project_dir).rstrip("/\\")),
             "network": network_id(picks["station"]), "stations": int(picks["station"].nunique()), "days": days,
             "pick_run": tag, "pick_run_status": status, "picker": r["picker"],
             "picks_per_station_per_day": get(r, "picks_per_station_per_day_mean"),
             "events_per_day": get(r, "events_per_day"), "events": get(r, "events"), "hq_events": get(r, "hq_events"),
             "share_breaking_P_limit": get(r, "share_violating_P_ALL"),
             "share_no_single_source": get(r, "share_hypo_no_single_source_ALL"),
             "share_off_wadati_line": get(r, "share_wadati_inconsistent_ALL"),
             "run_card": os.path.join(catalogue_dir, "README.md")} for r in summ.to_dict("records")]
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=COLUMNS).to_csv(p, mode="a", header=not p.exists(), index=False)
    return rows


def load(include_partial=False, network=None):
    p = path()
    if not p.exists():
        return pd.DataFrame(columns=COLUMNS)
    df = pd.read_csv(p)
    if not include_partial:
        df = df[df["pick_run_status"] == "complete"]
    if network:
        df = df[df["network"] == network]
    return df.reset_index(drop=True)


def figure(df, measure, png):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(7.0, 3.2), dpi=120)
    runs = list(dict.fromkeys(df["built_at"] + " " + df["pick_run"]))
    for picker, g in df.groupby("picker"):
        x = [runs.index(a + " " + b) + 1 for a, b in zip(g["built_at"], g["pick_run"])]
        ax.plot(x, g[measure], marker="o", lw=1.4, label=picker)
    ax.set_xlabel("build, oldest first", fontsize=8)
    ax.set_ylabel(MEASURES.get(measure, measure), fontsize=8)
    ax.tick_params(labelsize=7)
    if len(df):
        ax.set_xticks(range(1, len(runs) + 1))
        ax.legend(fontsize=7, frameon=False)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.tight_layout()
    fig.savefig(png)
    plt.close(fig)
    return png
