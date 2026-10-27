"""Signal-to-noise per pick, an independent look at each pick that does not use the picker's own confidence.

For every pick, the data the pickers saw (through the no-copy plan: band selection, relabelling, the pre-install
cut and the resampling) are band-passed, and the ratio of the RMS amplitude in a window after the pick to the RMS in
a window before it is computed: on the vertical component for P, on both horizontals together for S. Each
station-hour is read once. The band and the windows are stated settings; the summary gives quantiles, not a pass
mark, because a cut-off would be a number chosen here, not measured.
"""

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd


@dataclass
class SNRSettings:
    band_hz: tuple = (1.0, 20.0)        # a common band for local and volcanic earthquakes; a stated choice
    noise_s: float = 2.0                # window before the pick
    signal_s: float = 1.0               # window after the pick
    gap_s: float = 0.1                  # left out just before the pick, against pick error


def _rms(x):
    return float(np.sqrt(np.mean(np.square(x)))) if len(x) else np.nan


def _ratio(traces, t, s):
    """RMS after over RMS before the pick time t (epoch), over the traces given together."""
    num, den = [], []
    for tr in traces:
        t0 = tr.stats.starttime.timestamp
        sr = tr.stats.sampling_rate
        i = int(round((t - t0) * sr))
        a_n, b_n = i - int(round((s.noise_s + s.gap_s) * sr)), i - int(round(s.gap_s * sr))
        b_s = i + int(round(s.signal_s * sr))
        if a_n < 0 or b_s > len(tr.data):
            return np.nan
        num.append(tr.data[i:b_s])
        den.append(tr.data[a_n:b_n])
    if not num:
        return np.nan
    n, d = _rms(np.concatenate(num)), _rms(np.concatenate(den))
    return n / d if d > 0 else np.nan


def pick_snr(view, picks, s=None, progress=None, stop=None):
    """picks: a table with model, station, phase, epoch. Returns it with snr and snr_db columns."""
    s = s or SNRSettings()
    say = progress or (lambda _t: None)
    out = picks.copy()
    out["snr"] = np.nan
    pad = s.noise_s + s.gap_s + s.signal_s + 5.0
    hours = (out["epoch"] // 3600).astype(int)
    groups = list(out.groupby(hours))
    for k, (h, g) in enumerate(groups):
        if stop is not None and stop.is_set():
            break
        say(f"Hour {k + 1:,} of {len(groups):,}")
        st = view.read(h * 3600.0 - pad, (h + 1) * 3600.0 + pad, set(g["station"]))
        if not len(st):
            continue
        st = st.copy()
        st.detrend("demean")
        st.taper(0.01)
        st.filter("bandpass", freqmin=s.band_hz[0], freqmax=s.band_hz[1], corners=4, zerophase=True)
        by = {}
        for tr in st:
            by.setdefault(tr.stats.station, []).append(tr)
        for idx, r in g.iterrows():
            trs = by.get(r["station"], [])
            want = [tr for tr in trs if tr.stats.channel[-1:] == "Z"] if r["phase"] == "P" else \
                   [tr for tr in trs if tr.stats.channel[-1:] != "Z"]
            want = [tr for tr in want if tr.stats.starttime.timestamp <= r["epoch"] <= tr.stats.endtime.timestamp]
            out.at[idx, "snr"] = _ratio(want, float(r["epoch"]), s)
    out["snr_db"] = 20 * np.log10(out["snr"])
    return out


def summary(table):
    """Quantiles of the ratio per picker and phase, and per station."""
    def q(g):
        v = g["snr"].dropna()
        return pd.Series({"picks": len(g), "measured": len(v),
                          "snr_10th": round(float(v.quantile(0.1)), 2) if len(v) else None,
                          "snr_median": round(float(v.median()), 2) if len(v) else None,
                          "snr_90th": round(float(v.quantile(0.9)), 2) if len(v) else None})
    by_picker = table.groupby(["model", "phase"]).apply(q, include_groups=False).reset_index()
    by_station = table.groupby(["model", "station", "phase"]).apply(q, include_groups=False).reset_index()
    for t in (by_picker, by_station):
        t[["picks", "measured"]] = t[["picks", "measured"]].astype(int)
    return by_picker, by_station


def run(project, pick_path, s=None, progress=None, stop=None):
    """Signal-to-noise for every pick of a pick run, written beside it: snr.csv, snr_summary.csv,
    snr_by_station.csv and snr_settings.json. Needs the no-copy plan of Prepare."""
    import json
    import os
    from .associate import load_picks
    from .prepare import direct_view
    s = s or SNRSettings()
    try:
        view = direct_view(project)
    except (OSError, ValueError, KeyError):
        view = None
    if view is None:
        raise ValueError("Signal-to-noise needs the no-copy plan of Prepare (Prepared data: from the raw files).")
    picks = load_picks(pick_path)
    table = pick_snr(view, picks, s, progress, stop)
    folder = os.path.dirname(pick_path)
    cols = [c for c in ("model", "station", "trace_id", "phase", "time_UTC", "confidence", "snr", "snr_db") if c in table]
    table[cols].to_csv(os.path.join(folder, "snr.csv"), index=False)
    by_picker, by_station = summary(table)
    by_picker.to_csv(os.path.join(folder, "snr_summary.csv"), index=False)
    by_station.to_csv(os.path.join(folder, "snr_by_station.csv"), index=False)
    with open(os.path.join(folder, "snr_settings.json"), "w", encoding="utf-8") as fh:
        json.dump(asdict(s), fh, indent=1)
    return by_picker, folder
