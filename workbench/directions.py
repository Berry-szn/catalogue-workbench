"""Where the earthquakes come from: the back azimuths of the array check, per picker, as a rose diagram.

Only events the array check could judge have a direction (beyond the array, enough stations). Events that pass the
check and events it flagged are counted separately: a flagged event's direction is less trustworthy. The mean
direction is the circular mean of the passing events, and its spread the circular standard deviation; the mean is
reported only when the Rayleigh test rejects uniform directions at alpha (0.05, a stated choice)."""

import glob
import os

import numpy as np
import pandas as pd


def collect(catalogue_dir):
    rows = []
    for f in sorted(glob.glob(os.path.join(catalogue_dir, "catalogues", "*", "events_*.csv"))):
        df = pd.read_csv(f, dtype={"event_id": str})
        if "backazimuth_deg" not in df:
            continue
        picker = os.path.basename(f)[len("events_"):-4]
        d = df[pd.to_numeric(df["backazimuth_deg"], errors="coerce").notna()]
        for r in d.itertuples(index=False):
            rows.append({"picker": picker, "event_id": r.event_id, "backazimuth_deg": float(r.backazimuth_deg) % 360,
                         "passed": str(getattr(r, "array_check", "")) == "consistent"})
    return pd.DataFrame(rows, columns=["picker", "event_id", "backazimuth_deg", "passed"])


def circular(deg):
    a = np.radians(np.asarray(deg, float))
    if not len(a):
        return None, None
    c, s = np.cos(a).mean(), np.sin(a).mean()
    r = float(np.hypot(c, s))
    spread = float(np.degrees(np.sqrt(-2 * np.log(r)))) if 0 < r < 1 else (0.0 if r >= 1 else None)
    return float(np.degrees(np.arctan2(s, c)) % 360), spread


def rayleigh(deg):
    """The Rayleigh test that the directions are uniform: its p-value (Zar, Biostatistical Analysis, eq. 27.4).
    Small p: a preferred direction is real."""
    a = np.radians(np.asarray(deg, float))
    n = len(a)
    if n < 2:
        return None
    rn = float(np.hypot(np.cos(a).sum(), np.sin(a).sum()))
    return float(min(1.0, np.exp(np.sqrt(1 + 4 * n + 4 * (n * n - rn * rn)) - (1 + 2 * n))))


def make(catalogue_dir, bin_deg=15.0, alpha=0.05):
    """The rose diagram and its table, written to catalogue_dir/directions. Returns (png path, summary rows)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    data = collect(catalogue_dir)
    out = os.path.join(catalogue_dir, "directions")
    os.makedirs(out, exist_ok=True)
    pickers = sorted(data["picker"].unique()) if len(data) else []
    edges = np.arange(0, 360 + bin_deg / 2, bin_deg)
    n = max(len(pickers), 1)
    fig = plt.figure(figsize=(3.6 * n, 3.9), dpi=130)
    summary = []
    for k, p in enumerate(pickers or ["none"]):
        ax = fig.add_subplot(1, n, k + 1, projection="polar")
        ax.set_theta_zero_location("N")
        ax.set_theta_direction(-1)
        d = data[data.picker == p]
        ok, bad = d[d.passed]["backazimuth_deg"], d[~d.passed]["backazimuth_deg"]
        h_ok = np.histogram(ok, edges)[0]
        h_bad = np.histogram(bad, edges)[0]
        width = np.radians(bin_deg)
        theta = np.radians(edges[:-1] + bin_deg / 2)
        ax.bar(theta, h_ok, width=width, color="#2B6E74", edgecolor="white", label="passes the array check")
        ax.bar(theta, h_bad, width=width, bottom=h_ok, color="#BDBDBD", edgecolor="white", label="flagged")
        mean, spread = circular(ok)
        p_val = rayleigh(ok)
        preferred = p_val is not None and p_val < alpha
        if mean is not None and preferred:
            ax.annotate("", xy=(np.radians(mean), max(h_ok.max(), 1)), xytext=(0, 0),
                        arrowprops=dict(arrowstyle="->", color="#C62828", lw=1.6))
        ax.set_title(f"{p}: {len(ok)} pass, {len(bad)} flagged", fontsize=9)
        ax.tick_params(labelsize=7)
        summary.append({"picker": p, "passing": int(len(ok)), "flagged": int(len(bad)),
                        "mean_direction_deg": round(mean, 1) if (mean is not None and preferred) else None,
                        "spread_deg": round(spread, 1) if spread is not None else None,
                        "rayleigh_p": round(p_val, 4) if p_val is not None else None,
                        "preferred_direction": bool(preferred)})
    if pickers:
        h, lab = fig.axes[0].get_legend_handles_labels()
        fig.legend(h, lab, loc="lower center", ncol=2, fontsize=8, frameon=False)
    fig.suptitle(f"Back azimuth from the array check, {bin_deg:g} degree bins.\nRed arrow: mean direction of the passing "
                 f"events, drawn only when the Rayleigh test finds a preferred direction (p < {alpha:g}).", fontsize=9)
    fig.tight_layout(rect=(0, 0.07, 1, 0.94))
    png = os.path.join(out, "rose_diagram.png")
    fig.savefig(png)
    plt.close(fig)
    data.to_csv(os.path.join(out, "backazimuths.csv"), index=False)
    pd.DataFrame(summary).to_csv(os.path.join(out, "summary.csv"), index=False)
    return png, summary
