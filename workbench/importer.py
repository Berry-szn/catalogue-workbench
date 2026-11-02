"""Import picks made elsewhere (a notebook, another program) as a pick run.

The files are read in chunks, so very large files need little memory. A run is written under 02_picks/<name>/ in
the program's own format, with import.json recording the source files, the column mapping, each picker's
threshold and the days each picker covered. Days without picks cannot be told apart from days not picked, so the
covered days are those on which a picker has at least one pick; the record says so."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from . import __version__

FIELDS = ("station", "phase", "time", "prob", "picker", "network")
REQUIRED = ("station", "phase", "time")
NAMES = {
    "station": ("station", "sta", "station_code", "stat", "code"),
    "phase": ("phase", "phase_hint", "phase_type", "type", "phase_label"),
    "time": ("time_utc", "time", "peak_time", "phase_time", "pick_time", "timestamp", "arrival_time", "datetime"),
    "prob": ("confidence", "prob", "probability", "peak_value", "phase_score", "phase_prob", "score"),
    "picker": ("model", "picker", "method", "model_name"),
    "network": ("network", "net", "network_code"),
}
CHUNK = 500_000


def detect_columns(header):
    """{field: column} for the fields recognised in a header (case and spaces ignored)."""
    norm = {str(c).strip().lower().replace(" ", "_"): c for c in header}
    out = {}
    for field, names in NAMES.items():
        for n in names:
            if n in norm:
                out[field] = norm[n]
                break
    return out


def read_header(path):
    return list(pd.read_csv(path, nrows=0).columns)


def _chunks(paths, mapping, stop=None):
    cols = [c for c in mapping.values()]
    for p in paths:
        for ch in pd.read_csv(p, usecols=cols, chunksize=CHUNK, dtype=str):
            if stop is not None and stop.is_set():
                return
            ch = ch.rename(columns={v: k for k, v in mapping.items()})
            if "picker" not in ch:
                ch["picker"] = Path(p).stem
            ch["prob"] = pd.to_numeric(ch["prob"], errors="coerce") if "prob" in ch else 1.0
            ch["phase"] = ch["phase"].astype(str).str.strip().str.upper().str[:1]
            ch = ch[ch["phase"].isin(("P", "S"))]
            yield p, ch


def _times(series):
    t = pd.to_datetime(series, utc=True, format="mixed", errors="coerce")
    return t


def scan(paths, mapping, progress=None, stop=None):
    """Per picker: picks, P, S, lowest and highest probability, days with picks, stations."""
    stats, done = {}, 0
    for p, ch in _chunks(paths, mapping, stop):
        t = _times(ch["time"])
        ch = ch.assign(day=t.dt.strftime("%Y-%m-%d")).loc[t.notna()]
        for name, g in ch.groupby("picker"):
            s = stats.setdefault(name, {"picks": 0, "P": 0, "S": 0, "min_prob": None, "max_prob": None,
                                        "days": set(), "stations": set()})
            s["picks"] += len(g)
            s["P"] += int((g["phase"] == "P").sum())
            s["S"] += int((g["phase"] == "S").sum())
            lo, hi = g["prob"].min(), g["prob"].max()
            s["min_prob"] = float(lo) if s["min_prob"] is None else min(s["min_prob"], float(lo))
            s["max_prob"] = float(hi) if s["max_prob"] is None else max(s["max_prob"], float(hi))
            s["days"].update(g["day"].unique())
            s["stations"].update(g["station"].unique())
        done += len(ch)
        if progress:
            progress({"text": f"Scanned {done:,} picks in {Path(p).name}"})
    return stats


def import_picks(project_dir, paths, mapping, keep, run_name, progress=None, stop=None):
    """Write the chosen pickers, each at its own threshold, as the run 02_picks/<run_name>/.

    keep: {picker in the file: (name in the program, threshold)}. Returns the run's all_picks.csv, or None when
    stopped (the partly written run is removed)."""
    run = Path(project_dir) / "02_picks" / run_name
    if run.exists():
        raise FileExistsError(f"A run called {run_name} already exists; choose another name.")
    run.mkdir(parents=True)
    out = run / "all_picks.csv"
    counts = {orig: {"name": new, "threshold": thr, "picks": 0, "P": 0, "S": 0, "days": set(), "stations": set()}
              for orig, (new, thr) in keep.items()}
    first, done = True, 0
    try:
        for p, ch in _chunks(paths, mapping, stop):
            ch = ch[ch["picker"].isin(keep.keys())]
            if len(ch):
                thr = ch["picker"].map({k: v[1] for k, v in keep.items()})
                ch = ch[ch["prob"].fillna(1.0) >= thr]
            t = _times(ch["time"])
            ch = ch.loc[t.notna()].copy()
            t = t[t.notna()]
            if len(ch):
                net = ch["network"].fillna("XX") if "network" in ch else "XX"
                rows = pd.DataFrame({
                    "model": ch["picker"].map({k: v[0] for k, v in keep.items()}),
                    "station": ch["station"].astype(str).str.strip(),
                    "trace_id": (net + "." + ch["station"].astype(str).str.strip() + "."),
                    "phase": ch["phase"],
                    "time_UTC": t.dt.strftime("%Y-%m-%dT%H:%M:%S.%f"),
                    "confidence": ch["prob"].fillna(1.0).round(4),
                })
                rows.to_csv(out, mode="w" if first else "a", header=first, index=False)
                first = False
                day = t.dt.strftime("%Y-%m-%d")
                for orig, g in ch.assign(day=day.values).groupby("picker"):
                    c = counts[orig]
                    c["picks"] += len(g)
                    c["P"] += int((g["phase"] == "P").sum())
                    c["S"] += int((g["phase"] == "S").sum())
                    c["days"].update(g["day"].unique())
                    c["stations"].update(g["station"].unique())
            done += len(ch)
            if progress:
                progress({"text": f"Imported {done:,} picks ({Path(p).name})"})
        if stop is not None and stop.is_set():
            shutil.rmtree(run, ignore_errors=True)
            return None
        if first:
            pd.DataFrame(columns=["model", "station", "trace_id", "phase", "time_UTC", "confidence"]).to_csv(out, index=False)
    except Exception:
        shutil.rmtree(run, ignore_errors=True)
        raise
    record = {
        "imported": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "program_version": __version__,
        "source_files": [str(p) for p in paths],
        "columns": mapping,
        "covered_days_rule": "a day counts as covered for a picker when that picker has at least one pick on it",
        "pickers": {orig: {"name": c["name"], "threshold": c["threshold"], "picks": c["picks"], "P": c["P"], "S": c["S"],
                           "covered_days": sorted(c["days"]), "stations": sorted(c["stations"])}
                    for orig, c in counts.items()},
    }
    (run / "import.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    lines = [f"# {run_name}", "", "Picks imported from files made outside this program; nothing was picked here.", "",
             "Source files:"] + [f"- {p}" for p in paths] + ["", "Pickers:"]
    for orig, c in counts.items():
        d = sorted(c["days"])
        span = f"{d[0]} to {d[-1]}, {len(d)} days with picks" if d else "no picks"
        lines.append(f"- {orig} as {c['name']}: threshold {c['threshold']:g}, {c['picks']:,} picks "
                     f"({c['P']:,} P, {c['S']:,} S), {len(c['stations'])} stations, {span}")
    lines += ["", "A day counts as covered when the picker has at least one pick on it. Days without picks cannot be "
              "told apart from days that were not picked."]
    (run / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out
