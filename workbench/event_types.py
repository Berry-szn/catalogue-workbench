"""Volcanic event types from the frequency index, with the boundary fitted to the data, not chosen.

Frequency index (Buurman and West 2010, in The 2006 Eruption of Augustine Volcano, Alaska, USGS Professional Paper
1769): FI = log10( mean spectral amplitude in a high band / mean in a low band ), here on the vertical component in
a window starting at each station's P pick, from the same data the pickers saw; the event's FI is the median over
its stations. Volcano-tectonic (VT) events are rich in high frequencies, long-period (LP) events depleted in them.

The boundary between the two is not a number chosen here. A two-group Gaussian mixture is fitted to the events' FI
(expectation-maximisation, started deterministically from the quartiles, so a rerun gives the same answer) and
compared with a single group by the Bayesian information criterion. Only if two groups fit better are events
labelled: VT or LP when their group's probability is at least `confidence`, "unclear" otherwise ("hybrid" names a
physical type the index alone cannot show). With one group, every event keeps its FI and no type.

Every setting, the fitted groups and the boundary are written beside the results.
"""

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd


@dataclass
class TypeSettings:
    low_hz: tuple = (1.0, 2.0)          # Buurman and West (2010), Augustine
    high_hz: tuple = (10.0, 20.0)       # Buurman and West (2010), Augustine
    before_s: float = 0.5               # the window starts this long before the P pick
    window_s: float = 5.0               # and lasts this long
    confidence: float = 0.9             # a group's probability needed to name a type
    min_events: int = 30                # fewer events than this: no attempt at two groups (five numbers to fit)
    min_group_events: float = 5.0       # each group must hold at least this many events: no type from an outlier


def fi_of_trace(tr, t_pick, s):
    """The frequency index of one vertical trace in the window from t_pick - before_s, or NaN."""
    sr = tr.stats.sampling_rate
    if s.high_hz[1] >= sr / 2:
        return np.nan                                  # the high band is above the Nyquist frequency
    i0 = int(round((t_pick - s.before_s - tr.stats.starttime.timestamp) * sr))
    n = int(round(s.window_s * sr))
    if i0 < 0 or i0 + n > len(tr.data):
        return np.nan
    x = np.asarray(tr.data[i0:i0 + n], float)
    x = (x - x.mean()) * np.hanning(n)
    amp = np.abs(np.fft.rfft(x))
    f = np.fft.rfftfreq(n, 1.0 / sr)
    lo = amp[(f >= s.low_hz[0]) & (f <= s.low_hz[1])]
    hi = amp[(f >= s.high_hz[0]) & (f <= s.high_hz[1])]
    if not len(lo) or not len(hi) or lo.mean() <= 0:
        return np.nan
    return float(np.log10(hi.mean() / lo.mean()))


def event_fi(view, events, picks, s=None, progress=None, stop=None):
    """events: a table with event_id; picks: with event_id, station, phase, epoch. The FI of every event."""
    s = s or TypeSettings()
    say = progress or (lambda _t: None)
    P = picks[picks["phase"] == "P"]
    rows = []
    for k, (eid, g) in enumerate(P.groupby("event_id")):
        if stop is not None and stop.is_set():
            break
        if k % 25 == 0:
            say(f"Event {k + 1:,} of {P['event_id'].nunique():,}")
        t0, t1 = g["epoch"].min() - s.before_s - 2.0, g["epoch"].max() + s.window_s + 2.0
        st = view.read(t0, t1, set(g["station"]))
        vals = []
        for r in g.itertuples(index=False):
            z = [tr for tr in st if tr.stats.station == r.station and tr.stats.channel[-1:] == "Z"
                 and tr.stats.starttime.timestamp <= r.epoch <= tr.stats.endtime.timestamp]
            if z:
                v = fi_of_trace(z[0], float(r.epoch), s)
                if np.isfinite(v):
                    vals.append(v)
        rows.append({"event_id": eid, "fi": round(float(np.median(vals)), 3) if vals else None,
                     "stations": len(vals)})
    out = pd.DataFrame(rows, columns=["event_id", "fi", "stations"])
    return events[["event_id"]].merge(out, on="event_id", how="left")


def _normal(x, m, sd):
    return np.exp(-0.5 * ((x - m) / sd) ** 2) / (sd * np.sqrt(2 * np.pi))


def fit_groups(x, min_events=30, min_group_events=5.0, iters=500):
    """One group against two, by BIC. Returns a dict with both fits and which is preferred. Two groups need at least
    min_events events, and each group at least min_group_events of them."""
    x = np.asarray(x, float)
    x = x[np.isfinite(x)]
    n = len(x)
    out = {"n": n, "two_groups": False}
    if n < max(min_events, 6):
        out["reason"] = (f"only {n} events have a frequency index; two groups need at least {max(min_events, 6)}, "
                         f"so no types are given")
        return out
    m1, s1 = float(x.mean()), float(max(x.std(), 1e-3))
    ll1 = float(np.log(_normal(x, m1, s1)).sum())
    bic1 = float(2 * np.log(n) - 2 * ll1)
    w, mu, sd = 0.5, np.quantile(x, [0.25, 0.75]), np.array([s1 / 2, s1 / 2])     # deterministic start
    for _ in range(iters):
        p = np.vstack([w * _normal(x, mu[0], sd[0]), (1 - w) * _normal(x, mu[1], sd[1])])
        tot = np.maximum(p.sum(0), 1e-300)
        r = p / tot
        nk = r.sum(1)
        new_mu = (r * x).sum(1) / nk
        new_sd = np.sqrt(np.maximum((r * (x - new_mu[:, None]) ** 2).sum(1) / nk, 1e-6))
        new_w = nk[0] / n
        if np.allclose(new_mu, mu) and np.allclose(new_sd, sd) and abs(new_w - w) < 1e-9:
            break
        w, mu, sd = new_w, new_mu, new_sd
    p = np.vstack([w * _normal(x, mu[0], sd[0]), (1 - w) * _normal(x, mu[1], sd[1])])
    ll2 = float(np.log(np.maximum(p.sum(0), 1e-300)).sum())
    bic2 = float(5 * np.log(n) - 2 * ll2)
    lo, hi = (0, 1) if mu[0] < mu[1] else (1, 0)
    weights = (w, 1 - w)
    out.update({"one_group": {"mean": round(m1, 3), "sd": round(s1, 3), "bic": round(bic1, 2)},
                "low_group": {"mean": round(float(mu[lo]), 3), "sd": round(float(sd[lo]), 3),
                              "weight": round(float(weights[lo]), 3)},
                "high_group": {"mean": round(float(mu[hi]), 3), "sd": round(float(sd[hi]), 3),
                               "weight": round(float(weights[hi]), 3)},
                "bic_two": round(bic2, 2), "two_groups": bool(bic2 < bic1)})
    smallest = min(weights) * n
    if out["two_groups"] and smallest < min_group_events:
        out["two_groups"] = False
        out["reason"] = (f"the second group would hold only {smallest:.1f} events (at least {min_group_events:g} "
                         f"needed), so no types are given")
    if out["two_groups"]:
        grid = np.linspace(mu[lo], mu[hi], 2001)
        a = weights[lo] * _normal(grid, mu[lo], sd[lo])
        b = weights[hi] * _normal(grid, mu[hi], sd[hi])
        out["boundary_fi"] = round(float(grid[int(np.argmin(np.abs(a - b)))]), 3)
    return out


def classify(fi, fit, confidence=0.9):
    """VT, LP or unclear for each FI, from a two-group fit; None everywhere when one group fits better."""
    fi = np.asarray(fi, float)
    if not fit.get("two_groups"):
        return [None] * len(fi), [None] * len(fi)
    L, H = fit["low_group"], fit["high_group"]
    a = L["weight"] * _normal(fi, L["mean"], L["sd"])
    b = H["weight"] * _normal(fi, H["mean"], H["sd"])
    p_vt = b / np.maximum(a + b, 1e-300)
    kinds, probs = [], []
    for v, p in zip(fi, p_vt):
        if not np.isfinite(v):
            kinds.append(None)
            probs.append(None)
        elif p >= confidence:
            kinds.append("VT")
            probs.append(round(float(p), 3))
        elif 1 - p >= confidence:
            kinds.append("LP")
            probs.append(round(float(1 - p), 3))
        else:
            kinds.append("unclear")
            probs.append(round(float(max(p, 1 - p)), 3))
    return kinds, probs


def run(project, catalogue_dir, picker, s=None, progress=None, stop=None):
    """Every event of a picker's checked catalogue: FI, the fit and the types, written to
    catalogue_dir/event_types/PICKER with a figure and the settings."""
    import json
    import os
    from .prepare import direct_view
    s = s or TypeSettings()
    view = direct_view(project)
    if view is None:
        raise ValueError("Event types need the no-copy plan of Prepare (Prepared data: from the raw files).")
    folder = os.path.join(catalogue_dir, "catalogues", picker)
    events = pd.read_csv(os.path.join(folder, f"events_{picker}.csv"), dtype={"event_id": str})
    picks = pd.read_csv(os.path.join(folder, f"picks_{picker}_ALL.dat"), dtype={"event_id": str})
    picks["epoch"] = (pd.to_datetime(picks["arrival_UTC"], utc=True, format="mixed")
                      - pd.Timestamp("1970-01-01", tz="UTC")) / pd.Timedelta(seconds=1)
    table = event_fi(view, events, picks, s, progress, stop)
    fit = fit_groups(table["fi"], s.min_events, s.min_group_events)
    table["type"], table["probability"] = classify(table["fi"], fit, s.confidence)
    out = os.path.join(catalogue_dir, "event_types", picker)
    os.makedirs(out, exist_ok=True)
    table.to_csv(os.path.join(out, "event_types.csv"), index=False)
    with open(os.path.join(out, "fit.json"), "w", encoding="utf-8") as fh:
        json.dump({"settings": asdict(s), "fit": fit}, fh, indent=1)
    figure(table, fit, os.path.join(out, "frequency_index.png"), picker)
    return table, fit, out


def figure(table, fit, path, picker=""):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    x = table["fi"].dropna().to_numpy()
    fig, ax = plt.subplots(figsize=(6.4, 3.2), dpi=130)
    if len(x):
        ax.hist(x, bins=max(8, int(np.sqrt(len(x)) * 2)), density=True, color="#9BC4C8", edgecolor="white")
        g = np.linspace(x.min() - 0.3, x.max() + 0.3, 400)
        if fit.get("two_groups"):
            for key, c in (("low_group", "#6E6E6E"), ("high_group", "#2B6E74")):
                G = fit[key]
                ax.plot(g, G["weight"] * _normal(g, G["mean"], G["sd"]), color=c, lw=1.5,
                        label=("LP group" if key == "low_group" else "VT group"))
            ax.axvline(fit["boundary_fi"], color="#C62828", ls="--", lw=1.2, label=f"boundary {fit['boundary_fi']:g}")
        elif "one_group" in fit:
            G = fit["one_group"]
            ax.plot(g, _normal(g, G["mean"], G["sd"]), color="#6E6E6E", lw=1.5, label="one group fits better")
    ax.set_xlabel("frequency index", fontsize=8)
    ax.set_ylabel("density", fontsize=8)
    ax.set_title(f"{picker}: frequency index of {len(x)} events", fontsize=9)
    ax.tick_params(labelsize=7)
    if ax.get_legend_handles_labels()[0]:
        ax.legend(fontsize=7, frameon=False)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
