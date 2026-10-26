"""The coverage heat map and the station map, drawn onto a matplotlib Figure."""

import math
from datetime import datetime, timezone

import numpy as np
from matplotlib.colors import LinearSegmentedColormap

DAY = 86400.0
INK = "#1D2730"
MUTED = "#6B7680"
GRID = "#E3E6E9"
CRITICAL = "#A61B1B"
STATION = "#1E5F74"

COVERAGE_CMAP = LinearSegmentedColormap.from_list(
    "coverage", ["#F2F3F5", "#C7DCE3", "#5E9DB1", "#1E5F74", "#0E3442"])


def _style(ax):
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.tick_params(colors=MUTED, labelsize=8, length=3)


def _label(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%d %b")


def draw_coverage(fig, stations, days, mat, installs=None, outside_rows=0):
    """Stations down the side, days across. Returns the axes, for hover lookups."""
    fig.clear()
    if not len(stations) or not len(days):
        ax = fig.add_subplot(111)
        ax.axis("off")
        ax.text(0.5, 0.5, "No readable data to show.", ha="center", va="center",
                color=MUTED, transform=ax.transAxes)
        return None
    ax = fig.add_axes([0.10, 0.16, 0.80, 0.76])
    cax = fig.add_axes([0.92, 0.16, 0.012, 0.76])
    im = ax.imshow(mat, aspect="auto", interpolation="nearest", cmap=COVERAGE_CMAP,
                   vmin=0, vmax=1, origin="upper")
    _style(ax)
    ax.set_yticks(range(len(stations)))
    ax.set_yticklabels(stations, fontsize=8 if len(stations) <= 40 else 6, color=INK)
    step = max(1, int(math.ceil(len(days) / 12)))
    ticks = list(range(0, len(days), step))
    ax.set_xticks(ticks)
    ax.set_xticklabels([_label(days[i] * DAY) for i in ticks], fontsize=8)
    ax.set_xticks(np.arange(-0.5, len(days), 1), minor=True)
    ax.set_yticks(np.arange(-0.5, len(stations), 1), minor=True)
    ax.grid(which="minor", color="white", linewidth=0.6)
    ax.tick_params(which="minor", length=0)
    if installs:
        first_day = days[0]
        xs, ys = [], []
        for i, sta in enumerate(stations):
            ts = installs.get(sta.upper())
            if ts is not None and np.isfinite(ts):
                xs.append(ts / DAY - first_day - 0.5)
                ys.append(i)
        if xs:
            ax.scatter(xs, ys, marker="|", s=90, color=INK, linewidths=1.6, zorder=3,
                       label="Install date from the station file")
            ax.legend(loc="lower left", bbox_to_anchor=(0, -0.2), frameon=False, fontsize=8,
                      labelcolor=MUTED, handletextpad=0.3)
    title = "Share of each day with data"
    if outside_rows:
        title += f". {outside_rows:,} traces with timestamps outside these dates are not shown."
    ax.set_title(title, loc="left", fontsize=9, color=MUTED, pad=8)
    cb = fig.colorbar(im, cax=cax, ticks=[0, 0.5, 0.9, 1])
    cb.ax.set_yticklabels(["0", "50%", "90%", "100%"], fontsize=7, color=MUTED)
    cb.outline.set_visible(False)
    return ax


def draw_station_map(fig, table, flagged=(), median=None):
    """table: the station summary, with lat and lon. flagged: station codes to show in red."""
    fig.clear()
    ax = fig.add_axes([0.10, 0.10, 0.84, 0.82])
    _style(ax)
    flagged = {s.upper() for s in flagged}
    if table is None or not len(table) or "lat" not in table:
        ax.axis("off")
        ax.text(0.5, 0.5, "Choose a station file to see the map.", ha="center", va="center",
                color=MUTED, transform=ax.transAxes)
        return
    lat, lon = table["lat"].to_numpy(float), table["lon"].to_numpy(float)
    finite = np.isfinite(lat) & np.isfinite(lon)
    placeable = finite & (np.abs(lat) <= 90) & (np.abs(lon) <= 180)
    missing = table.loc[~finite & ~table["in_station_file"], "station"].tolist()
    unplaceable = table[table["in_station_file"] & ~placeable]
    shown = table[placeable]
    if not len(shown):
        ax.axis("off")
    for row in shown.itertuples(index=False):
        bad = row.station.upper() in flagged
        ax.scatter(row.lon, row.lat, s=46 if bad else 30, zorder=3,
                   facecolor="white" if row.corrected else (CRITICAL if bad else STATION),
                   edgecolor=CRITICAL if bad else STATION, linewidths=1.4)
        ax.annotate(row.station, (row.lon, row.lat), xytext=(4, 3), textcoords="offset points",
                    fontsize=8, color=CRITICAL if bad else INK,
                    fontweight="bold" if bad else "normal")
    if len(shown):
        mean_lat = float(np.nanmedian(shown["lat"]))
        ax.set_aspect(1.0 / max(math.cos(math.radians(mean_lat)), 0.05), adjustable="datalim")
        ax.set_xlabel("Longitude", fontsize=8, color=MUTED)
        ax.set_ylabel("Latitude", fontsize=8, color=MUTED)
        ax.grid(color=GRID, linewidth=0.6)
        ax.ticklabel_format(useOffset=False, style="plain")
    notes = []
    if len(unplaceable):
        notes.append("Cannot be placed:")
        for row in unplaceable.itertuples(index=False):
            notes.append(f"  {row.station}  latitude {row.lat_raw or '(blank)'}, "
                         f"longitude {row.lon_raw or '(blank)'}")
    if missing:
        notes.append(f"Not in the station file: {', '.join(missing)}")
    if notes:
        ax.text(0.01, 0.99, "\n".join(notes), transform=ax.transAxes, va="top", ha="left",
                fontsize=8, color=CRITICAL if len(unplaceable) else MUTED, zorder=5,
                bbox=dict(boxstyle="round,pad=0.5", facecolor="white", edgecolor=GRID))
    ax.set_title("Stations from the station file. Red: a coordinate flag. Hollow: corrected "
                 "by you.", loc="left", fontsize=9, color=MUTED, pad=8)
