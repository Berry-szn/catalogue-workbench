"""Pick runs as the Runs window shows them: what each run is, its name, raising a threshold, and removing a run.

A run is a folder in 02_picks with all_picks.csv. Its folder name never changes, so picking, resuming and what was
built from it keep working; the name shown can be changed (run_label.txt)."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

BAD = '\\/:*?"<>|'


def label(run_dir):
    f = Path(run_dir) / "run_label.txt"
    try:
        text = f.read_text(encoding="utf-8").strip()
        return text or Path(run_dir).name
    except OSError:
        return Path(run_dir).name


def set_label(run_dir, text):
    text = " ".join(str(text).split())
    if not text:
        raise ValueError("Give the run a name.")
    (Path(run_dir) / "run_label.txt").write_text(text, encoding="utf-8")
    return text


def made_by(run_dir):
    d = Path(run_dir)
    if (d / "combined.json").exists():
        try:
            meta = json.loads((d / "combined.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
        if meta.get("join") or any(v == "join" for v in (meta.get("decisions") or {}).values()):
            return "joined"
        return "combined"
    if (d / "raised.json").exists():
        return "threshold raised"
    if (d / "import.json").exists():
        return "imported"
    return "picked"


def run_info(run_dir):
    """Name, how the run was made, its pickers with their lowest probability, days, picks and size. Days, picks and
    thresholds need the run's counts (pick_summary.json); without them they are None."""
    from .picking import _summary_valid
    d = Path(run_dir)
    s = _summary_valid(d)
    info = {"folder": d.name, "path": str(d), "label": label(d), "made_by": made_by(d),
            "size_mb": (d / "all_picks.csv").stat().st_size / 1e6, "pickers": None, "days": None, "picks": None}
    if s is not None:
        lows = {}
        for key, h in s["hist"].items():
            m = key.split("|")[0]
            first = next((i for i, v in enumerate(h) if v), None)
            if first is not None:
                lows[m] = min(lows.get(m, 1.0), first / 100)
        info["pickers"] = dict(sorted(lows.items()))
        info["days"] = len({row[2] for row in s["counts"]})
        info["picks"] = int(s["picks"])
    return info


def dependents(project_dir, folder):
    """Runs combined or joined from this run, and whether the current catalogue was built from it."""
    out, d = [], Path(project_dir)
    for f in (d / "02_picks").glob("*/combined.json"):
        try:
            if folder in json.loads(f.read_text(encoding="utf-8")).get("runs", []):
                out.append(label(f.parent))
        except (OSError, ValueError):
            continue
    card = d / "05_catalogue" / "README.md"
    built = False
    if card.exists():
        try:
            text = card.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            text = ""
        built = any(f"02_picks{sep}{folder}{sep}" in text for sep in ("/", "\\"))
    return out, built


def raise_threshold(project_dir, folder, keep, name, progress=None, stop=None):
    """A new run with the chosen pickers' picks at or above their new thresholds; the run itself is not changed.

    keep: {picker: threshold}. A run picked here keeps measured rates: its hours of data per station and day are
    carried over and the rates counted again from the picks kept."""
    from .picking import verdict
    src = Path(project_dir) / "02_picks" / folder
    clean = "".join("_" if c in BAD else c for c in " ".join(str(name).split())).strip()
    if not clean:
        raise ValueError("Give the new run a name.")
    out = src.parent / clean
    if out.exists():
        raise FileExistsError(f"A run called {clean} already exists; choose another name.")
    out.mkdir(parents=True)
    first, kept = True, 0
    try:
        for ch in pd.read_csv(src / "all_picks.csv", dtype={"station": str, "trace_id": str}, chunksize=1_000_000):
            if stop is not None and stop.is_set():
                raise InterruptedError
            ch = ch[ch["model"].isin(keep.keys())]
            ch = ch[ch["confidence"] >= ch["model"].map(keep)]
            ch.to_csv(out / "all_picks.csv", mode="w" if first else "a", header=first, index=False)
            first = False
            kept += len(ch)
            if progress:
                progress({"text": f"Keeping picks above the new thresholds: {kept:,}"})
        if first:
            pd.DataFrame(columns=["model", "station", "trace_id", "phase", "time_UTC", "confidence"]).to_csv(
                out / "all_picks.csv", index=False)
        rates = src / "rates_per_day.csv"
        if rates.exists() and rates.stat().st_size > 2:
            hours = pd.read_csv(rates)
            hours = hours[hours["model"].isin(keep.keys())]
            p = pd.read_csv(out / "all_picks.csv", usecols=["model", "station", "phase", "time_UTC"], dtype=str)
            p["day"] = p["time_UTC"].str.slice(0, 10)
            c = p.groupby(["model", "station", "day", "phase"]).size().unstack(fill_value=0)
            rows = []
            for r in hours.to_dict("records"):
                key = (r["model"], str(r["station"]), str(r["day"]))
                pp = int(c.loc[key].get("P", 0)) if key in c.index else 0
                ss = int(c.loc[key].get("S", 0)) if key in c.index else 0
                h = float(r.get("hours_of_data") or 0)
                ppd = (pp + ss) * 24.0 / h if h >= 1 else ""
                rows.append({**r, "p_picks": pp, "s_picks": ss, "picks": pp + ss, "picks_per_day": ppd,
                             "verdict": verdict(ppd if ppd != "" else None)[0]})
            pd.DataFrame(rows).to_csv(out / "rates_per_day.csv", index=False)
        (out / "raised.json").write_text(json.dumps({"from_run": folder, "thresholds": keep}, indent=1), encoding="utf-8")
        (out / "run_label.txt").write_text(" ".join(str(name).split()), encoding="utf-8")
        lines = [f"# {' '.join(str(name).split())}", "", f"The picks of {label(src)} ({folder}) at or above new "
                 "thresholds; nothing was picked again and that run is not changed.", ""]
        lines += [f"- {m}: {t:g}" for m, t in keep.items()]
        if (out / "rates_per_day.csv").exists():
            lines += ["", "Rates are measured: the hours of data of the original run are kept."]
        (out / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    except BaseException:
        import shutil
        shutil.rmtree(out, ignore_errors=True)
        raise
    return out / "all_picks.csv"


def move_to_cleared(project_dir, folder):
    """Fallback when the Recycle Bin cannot be used: the run goes to _cleared/<date and time>/02_picks/."""
    from .gui.clear_dialog import clear
    return clear(project_dir, [Path(project_dir) / "02_picks" / folder])
