"""A run report: the whole project in one self-contained HTML file, pictures embedded, that opens in any browser and
can be e-mailed or printed. It holds only what the project has; a section with nothing behind it is left out. It
reports what the files say and repeats no calculation, so it can never disagree with them."""

import base64
import glob
import html
import os
from datetime import datetime, timezone

import pandas as pd

CSS = """body{font-family:Calibri,Carlito,Arial,sans-serif;max-width:1050px;margin:24px auto;padding:0 16px;color:#222}
h1{color:#2B6E74;margin-bottom:2px}h2{color:#2B6E74;border-bottom:1px solid #ccc;padding-bottom:3px;margin-top:28px}
h3{margin-bottom:4px}table{border-collapse:collapse;font-size:12.5px;margin:6px 0 12px}
th,td{border:1px solid #ccc;padding:3px 6px;text-align:left}th{background:#2B6E74;color:#fff}
.muted{color:#6e6e6e;font-size:12.5px}img{max-width:100%;border:1px solid #ddd;margin:6px 0}
pre{background:#f5f5f5;padding:8px;white-space:pre-wrap;font-size:12px}"""


def _img(path, caption=""):
    with open(path, "rb") as fh:
        data = base64.b64encode(fh.read()).decode()
    return (f'<figure><img src="data:image/png;base64,{data}" alt="{html.escape(caption)}">'
            f'<figcaption class="muted">{html.escape(caption)}</figcaption></figure>')


def _table(df, cols=None, rename=None):
    if df is None or not len(df):
        return ""
    d = df[[c for c in (cols or df.columns) if c in df.columns]].copy()
    if rename:
        d = d.rename(columns=rename)
    return d.to_html(index=False, border=0, na_rep="", float_format=lambda v: f"{v:.3g}")


def _md_lines(path, start, stop=None):
    """The lines of a run card's section, as plain text."""
    try:
        lines = open(path, encoding="utf-8").read().replace("\r", "").splitlines()
    except OSError:
        return []
    out, on = [], False
    for ln in lines:
        if ln.startswith("## "):
            on = ln[3:].strip().startswith(start)
            continue
        if on and ln.strip():
            out.append(ln.strip().lstrip("- "))
    return out


def make(project_dir, out_path=None):
    """Write the report and return its path."""
    from . import __version__
    from .history import pick_status
    p = str(project_dir)
    cat = os.path.join(p, "05_catalogue")
    card = os.path.join(cat, "README.md")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    name = os.path.basename(p.rstrip("/").rstrip(chr(92)))
    parts = [f"<h1>Run report: {html.escape(name)}</h1>",
             f'<p class="muted">Catalogue Workbench {__version__}, {now}. Everything below is read from the project\'s '
             f"own files; the run card ({html.escape(card)}) holds every setting and where it came from.</p>"]

    inv = os.path.join(p, "inventory.csv")
    if os.path.exists(inv):
        d = pd.read_csv(inv, usecols=lambda c: c in ("station", "start_ts", "end_ts"))
        if len(d):
            t0, t1 = pd.to_datetime(d["start_ts"].min(), unit="s"), pd.to_datetime(d["end_ts"].max(), unit="s")
            parts += ["<h2>Data</h2>", f"<p>{d['station'].nunique()} stations, {t0:%Y-%m-%d %H:%M} to {t1:%Y-%m-%d %H:%M} UTC "
                      f"({(t1 - t0).total_seconds() / 86400:.1f} days).</p>"]
    for f, cap in (("station_map.png", "Stations"), ("coverage.png", "Data coverage")):
        fp = os.path.join(p, "03_figures", f)
        if os.path.exists(fp):
            parts.append(_img(fp, cap))

    runs = sorted(glob.glob(os.path.join(p, "02_picks", "*", "all_picks.csv")))
    if runs:
        rows = []
        for r in runs:
            tag = os.path.basename(os.path.dirname(r))
            d = pd.read_csv(r, usecols=["model", "station", "time_UTC"])
            days = pd.to_datetime(d["time_UTC"], utc=True, format="mixed").dt.date.nunique() if len(d) else 0
            for m, g in d.groupby("model"):
                rows.append({"pick run": tag, "status": pick_status(p, tag), "picker": m, "picks": len(g),
                             "stations": g["station"].nunique(), "days": days,
                             "picks per station per day": round(len(g) / max(g["station"].nunique(), 1) / max(days, 1), 1)})
        parts += ["<h2>Picks</h2>", _table(pd.DataFrame(rows))]
        snr = [s for s in (os.path.join(os.path.dirname(r), "snr_summary.csv") for r in runs) if os.path.exists(s)]
        if snr:
            parts += ["<h3>Signal-to-noise per pick</h3>", _table(pd.concat(pd.read_csv(s) for s in snr))]

    summ = os.path.join(cat, "summary.csv")
    if os.path.exists(summ):
        s = pd.read_csv(summ)
        parts += ["<h2>Events</h2>", _table(s, ["picker", "events", "events_per_day", "events_local", "events_intermediate",
                                               "events_regional", "hq_events", "picks_per_station_per_day_mean"],
                                           {"events_per_day": "per day", "hq_events": "HQ",
                                            "picks_per_station_per_day_mean": "picks per station per day"}),
                  "<h3>Checks on every event</h3>",
                  _table(s, ["picker", "share_violating_P_ALL", "hypo_tested_ALL", "share_hypo_no_single_source_ALL",
                             "wadati_judged_ALL", "share_wadati_inconsistent_ALL", "share_array_inconsistent_ALL"],
                         {"share_violating_P_ALL": "share breaking the P limit", "hypo_tested_ALL": "hypocentre tested",
                          "share_hypo_no_single_source_ALL": "share no single source",
                          "wadati_judged_ALL": "Wadati judged", "share_wadati_inconsistent_ALL": "share off the Wadati line",
                          "share_array_inconsistent_ALL": "share flagged by the array check"})]
    derived = _md_lines(card, "Derived")
    if derived:
        parts += ["<h3>Limits derived for this array and model</h3>", "<pre>" + html.escape("\n".join(derived)) + "</pre>"]
    chance = sorted(glob.glob(os.path.join(cat, "chance_test_*.csv")))
    if chance:
        parts += ["<h2>Chance test</h2>"] + [f"<h3>{html.escape(os.path.basename(c)[12:-4])}</h3>" + _table(pd.read_csv(c))
                                             for c in chance]

    for sub, title in (("benchmark", "Comparison with manual picks"), ("calibration", "Station terms and velocity model")):
        found = sorted(glob.glob(os.path.join(cat, sub, "*", "README.md")))
        if found:
            parts += [f"<h2>{title}</h2>", f'<p class="muted">The latest run, {html.escape(found[-1])}.</p>',
                      "<pre>" + html.escape(open(found[-1], encoding="utf-8").read()) + "</pre>"]
    for pattern, title in ((os.path.join(cat, "directions", "rose_diagram.png"), "Directions"),
                           (os.path.join(cat, "event_types", "*", "frequency_index.png"), "Event types")):
        for f in sorted(glob.glob(pattern)):
            who = os.path.basename(os.path.dirname(f)) if title == "Event types" else ""
            parts += [f"<h2>{title}{': ' + html.escape(who) if who else ''}</h2>", _img(f, os.path.relpath(f, p))]

    sha = [ln for ln in open(card, encoding="utf-8").read().replace("\r", "").splitlines() if "SHA-256" in ln] \
        if os.path.exists(card) else []
    parts += ["<h2>Reproducibility</h2>",
              "<p>Every setting, every derived number and where it came from are in the run card. "
              + (f"Input checksums:</p><pre>{html.escape(chr(10).join(s.strip('- ') for s in sha))}</pre>" if sha else "</p>")]
    out = out_path or os.path.join(cat if os.path.isdir(cat) else p, f"report_{datetime.now():%Y%m%d_%H%M%S}.html")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Run report</title>'
                 f"<style>{CSS}</style></head><body>{''.join(parts)}</body></html>")
    return out
