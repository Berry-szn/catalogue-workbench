"""The ten guardrails, run from headers only.

Every check returns Flag objects. A flag carries a plain English message about
what the problem would cost, the specifics behind it, and the files affected.
Thresholds that are not in the specification are named constants here and are
stated in each flag's detail text, so nobody has to read code to know the rule.
"""

import hashlib
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import PurePosixPath

import numpy as np
import pandas as pd

from .names import parse_name_date

DAY = 86400.0
PRE_INSTALL_TOLERANCE_S = 60.0  # check 3 ignores slivers shorter than this
DEPLOYMENT_GAP_SHARE = 0.25  # a gap shorter than this share of the whole data span keeps one deployment
FAR_FACTOR = 10.0            # a station this many times the network's median spread from its middle
SPREAD_FACTOR = 3.0          # starts more than this many interquartile spreads before the median start
COVERAGE_MIN = 0.90         # check 9
PRESENT_MIN_S = 60.0        # a channel counts as present on a day with at least this much
BAND_PREFERENCE = ["HH", "BH", "SH", "EH", "HN"]
SEED_CODE = re.compile(r"^[A-Z][A-Z0-9][A-Z0-9]$")

SEVERITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}
CHECK_TITLES = {
    1: "File day mismatch", 2: "Implausible coordinates", 3: "Recording outside deployment",
    4: "Clock not locked", 5: "Duplicate instruments", 6: "Mixed sample rates",
    7: "Incomplete components", 8: "Unknown channel codes", 9: "Coverage gaps",
    10: "Unreadable files",
}


@dataclass
class Flag:
    check: int
    severity: str
    scope: str
    summary: str
    message: str
    detail: str = ""
    files: list = field(default_factory=list)
    stations: list = field(default_factory=list)
    evidence: list = field(default_factory=list)
    suggestion: dict = None
    extra: dict = None

    @property
    def title(self):
        return CHECK_TITLES[self.check]

    @property
    def key(self):
        return f"{self.check}:{self.scope}"

    @property
    def blocking(self):
        return self.severity != "low"

    @property
    def critical(self):
        return self.severity == "critical"

    @property
    def signature(self):
        items = self.evidence if self.evidence else self.files
        return hashlib.sha1("\n".join(sorted(map(str, items))).encode()).hexdigest()[:16]


# ---------------------------------------------------------------- formatting

def fmt_time(ts, seconds=False):
    if ts is None or not np.isfinite(ts):
        return "unknown"
    t = datetime.fromtimestamp(ts, tz=timezone.utc)
    return t.strftime("%Y-%m-%d %H:%M:%S" if seconds else "%Y-%m-%d %H:%M")


def fmt_day(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")


def fmt_seconds(s):
    if s < 60:
        return f"{s:.2f} s"
    if s < 3600:
        return f"{s / 60:.1f} min"
    if s < 2 * DAY:
        return f"{s / 3600:.1f} h"
    return f"{s / DAY:.1f} days"


def fmt_size(n):
    size = float(n)
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:,.0f} {unit}" if unit == "bytes" else f"{size:,.1f} {unit}"
        size /= 1024
    return f"{size:,.2f} TB"


def fmt_rate(r):
    return f"{r:.6g}"


def files_text(n):
    return f"{n:,} file" if n == 1 else f"{n:,} files"


def day_ranges(day_indexes):
    """Compress sorted day indexes into 'a to b' ranges."""
    out, run = [], []
    for d in sorted(day_indexes):
        if run and d == run[-1] + 1:
            run.append(d)
        else:
            if run:
                out.append(run)
            run = [d]
    if run:
        out.append(run)
    text = []
    for r in out:
        a, b = fmt_day(r[0] * DAY), fmt_day(r[-1] * DAY)
        text.append(a if a == b else f"{a} to {b}")
    return ", ".join(text)


def file_list_text(files, limit=12):
    shown = "\n".join(f"  {f}" for f in files[:limit])
    more = f"\n  ... and {len(files) - limit:,} more" if len(files) > limit else ""
    return shown + more


# ---------------------------------------------------------------- time helpers

def merge_intervals(intervals, tolerance=1.0):
    merged = []
    for s, e in sorted(intervals):
        if merged and s <= merged[-1][1] + tolerance:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return merged


def covered_seconds(merged, a, b):
    total = 0.0
    for s, e in merged:
        if e <= a:
            continue
        if s >= b:
            break
        total += min(e, b) - max(s, a)
    return total


def days_touched(start_ts, end_ts, minimum=PRESENT_MIN_S, cap=400):
    d0 = int(math.floor(start_ts / DAY))
    d1 = min(int(math.floor(end_ts / DAY)), d0 + cap)
    out = []
    for d in range(d0, d1 + 1):
        if min(end_ts, (d + 1) * DAY) - max(start_ts, d * DAY) >= minimum:
            out.append(d)
    return out


def find_main_span(inv):
    """The longest block of days with data, by station-days. Returns (start_ts, end_ts)."""
    per_day = defaultdict(set)
    for sta, s, e in zip(inv["station"], inv["start_ts"], inv["end_ts"]):
        for d in days_touched(s, e):
            per_day[d].add(sta)
    if not per_day:
        return None
    days = sorted(per_day)
    gap_days = max(1, int(round(DEPLOYMENT_GAP_SHARE * (days[-1] - days[0] + 1))))   # from the data's own span
    runs = [[days[0], days[0], len(per_day[days[0]])]]
    for d in days[1:]:
        if d - runs[-1][1] <= gap_days:
            runs[-1][1] = d
            runs[-1][2] += len(per_day[d])
        else:
            runs.append([d, d, len(per_day[d])])
    best = max(runs, key=lambda r: r[2])
    return best[0] * DAY, (best[1] + 1) * DAY


def _files(df):
    return sorted(df["path"].unique().tolist())


def _file_bytes(df):
    return int(df.drop_duplicates("path")["file_size"].sum())


# ---------------------------------------------------------------- check 1

def check_day_names(inv):
    if not len(inv):
        return []
    per_file = inv.groupby("path").agg(start=("start_ts", "min"), end=("end_ts", "max"),
                                       station=("station", "first"))
    early, late, none_of_day = defaultdict(list), defaultdict(list), 0
    affected = []
    for path, row in per_file.iterrows():
        named = parse_name_date(PurePosixPath(path).name)
        if named is None:
            continue
        midnight = datetime(named.year, named.month, named.day, tzinfo=timezone.utc).timestamp()
        if row.start < midnight - 1e-6:
            early[row.station].append(midnight - row.start)
        elif row.start >= midnight + DAY:
            late[row.station].append(row.start - midnight - DAY)
        else:
            continue
        affected.append(path)
        if row.end < midnight or row.start >= midnight + DAY:
            none_of_day += 1
    if not affected:
        return []
    n_early = sum(len(v) for v in early.values())
    n_late = sum(len(v) for v in late.values())
    parts = []
    if n_early:
        parts.append(f"{files_text(n_early)} start before the day in their name")
    if n_late:
        parts.append(f"{n_late:,} start after it")
    lines = []
    for sta in sorted(set(early) | set(late)):
        if early.get(sta):
            v = early[sta]
            lines.append(f"{sta}: {files_text(len(v))} start early, typically by "
                         f"{fmt_seconds(float(np.median(v)))}, at most {fmt_seconds(max(v))}")
        if late.get(sta):
            v = late[sta]
            lines.append(f"{sta}: {files_text(len(v))} start after their named day has ended")
    if none_of_day:
        lines.append(f"{none_of_day:,} of these files hold no data from their named day at all.")
    lines.append("Rule: the day is read from the file name and compared with the first "
                 "sample in the file.")
    stations = sorted(set(early) | set(late))
    return [Flag(1, "high", "dataset", "; ".join(parts),
                 "These files are named for one day but start before it. Matching files to "
                 "days by start date would file them under the wrong day. The tool matches "
                 "by overlap.",
                 "\n".join(lines), sorted(affected), stations, evidence=stations)]


# ---------------------------------------------------------------- check 2

def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(min(1.0, math.sqrt(a)))


def _decimal_candidates(raw, limit):
    s = str(raw).strip()
    sign = "-" if s.startswith("-") else ""
    digits = s.lstrip("+-").replace(".", "")
    if not digits.isdigit() or len(digits) < 2:
        return []
    out = []
    for k in range(1, min(4, len(digits))):
        v = float(f"{sign}{digits[:k]}.{digits[k:]}")
        if abs(v) <= limit:
            out.append((v, k))
    return out


def _ordinal(k):
    return {1: "first", 2: "second", 3: "third"}[k]


def far_limit_km(stations, med):
    """FAR_FACTOR times the network's median distance from its middle. Decimal-point and swapped-coordinate errors
    put a station an order of magnitude or more outside the network, whether it is 2 km or 2,000 km across."""
    if med is None or stations is None:
        return float("inf")
    ok = stations[np.isfinite(stations["lat"]) & np.isfinite(stations["lon"]) &
                  (stations["lat"].abs() <= 90) & (stations["lon"].abs() <= 180)]
    if len(ok) < 4:
        return float("inf")
    d = [haversine_km(a, b, med[0], med[1]) for a, b in zip(ok["lat"], ok["lon"])]
    return FAR_FACTOR * max(float(np.median(d)), 0.01)


def suggest_coordinate(row, med, far_km=float("inf")):
    """Suggest where a missing decimal point belongs, if one placement fits the network."""
    lat_ok = np.isfinite(row.lat) and abs(row.lat) <= 90
    lon_ok = np.isfinite(row.lon) and abs(row.lon) <= 180
    lats = [(row.lat, None)] if lat_ok else _decimal_candidates(row.lat_raw, 90)
    lons = [(row.lon, None)] if lon_ok else _decimal_candidates(row.lon_raw, 180)
    if not lats or not lons or med is None:
        return None
    best = None
    for la, ka in lats:
        for lo, ko in lons:
            km = haversine_km(la, lo, med[0], med[1])
            if best is None or km < best[0]:
                best = (km, la, lo, ka, ko)
    km, la, lo, ka, ko = best
    if km > far_km:
        return None
    bits = []
    if ka:
        bits.append(f"latitude {row.lat_raw} as {la:.6g}, with the decimal point after the "
                    f"{_ordinal(ka)} digit")
    if ko:
        bits.append(f"longitude {row.lon_raw} as {lo:.6g}, with the decimal point after the "
                    f"{_ordinal(ko)} digit")
    return {"lat": la, "lon": lo, "km": km,
            "text": "Reading " + " and ".join(bits) +
                    f" places it {km:,.1f} km from the middle of the network."}


def network_median(stations):
    if stations is None or not len(stations):
        return None
    ok = stations[np.isfinite(stations["lat"]) & np.isfinite(stations["lon"])
                  & (stations["lat"].abs() <= 90) & (stations["lon"].abs() <= 180)]
    if len(ok) < 3:
        return None
    return float(ok["lat"].median()), float(ok["lon"].median())


def check_coordinates(stations, data_stations):
    if stations is None or not len(stations):
        return []
    flags = []
    med = network_median(stations)
    far_km = far_limit_km(stations, med)
    in_data = {s.upper() for s in data_stations}
    for row in stations.itertuples(index=False):
        note = "" if row.station.upper() in in_data else \
            "\nThis station has no data in the folder, so it does not affect any result yet."
        raw = f"latitude {row.lat_raw or '(blank)'}, longitude {row.lon_raw or '(blank)'}"
        evidence = [row.lat, row.lon]
        if not (np.isfinite(row.lat) and np.isfinite(row.lon)):
            flags.append(Flag(2, "critical", row.station,
                              f"{row.station}: coordinate cannot be read ({raw})",
                              "This coordinate could not be read as a number. Without it the "
                              "station cannot be placed on the map or used in any location.",
                              f"As written in the station file: {raw}.{note}",
                              stations=[row.station], evidence=evidence))
        elif abs(row.lat) > 90 or abs(row.lon) > 180:
            sug = suggest_coordinate(row, med, far_km)
            detail = f"As written in the station file: {raw}."
            if sug:
                detail += "\n" + sug["text"]
            flags.append(Flag(2, "critical", row.station,
                              f"{row.station}: coordinate outside the possible range ({raw})",
                              "This coordinate is outside the possible range. A missing decimal "
                              "point is the usual cause.", detail + note,
                              stations=[row.station], evidence=evidence, suggestion=sug))
        elif med is not None:
            km = haversine_km(row.lat, row.lon, med[0], med[1])
            if km > far_km:
                flags.append(Flag(2, "critical", row.station,
                                  f"{row.station}: {km:,.0f} km from the rest of the network",
                                  "This station is far from the rest of the network. A missing "
                                  "decimal point or a swapped latitude and longitude are the "
                                  "usual causes. If it is right, confirm it.",
                                  f"As written in the station file: {raw}.\nThe middle of the "
                                  f"network (median of all stations) is {med[0]:.5f}, "
                                  f"{med[1]:.5f}. Rule: more than {FAR_FACTOR:g} times the network's median distance from it, "
                                  f"{far_km:,.1f} km for this network."
                                  + note, stations=[row.station], evidence=evidence))
    return flags


# ---------------------------------------------------------------- check 3

def station_first_starts(inv):
    return inv.groupby("station")["start_ts"].min() if len(inv) else pd.Series(dtype=float)


def check_pre_install(inv, stations, median_start):
    if not len(inv):
        return []
    installs = {}
    if stations is not None and len(stations):
        for row in stations.itertuples(index=False):
            if np.isfinite(row.install_ts):
                installs[row.station.upper()] = row.install_ts
    flags, early = [], []
    first = inv.groupby("station")["start_ts"].min().values
    q1, q3 = (np.percentile(first, [25, 75]) if len(first) else (0.0, 0.0))
    early_limit = max(DAY, SPREAD_FACTOR * (q3 - q1))        # from the spread of the stations' own start times
    for sta, df in inv.groupby("station"):
        ref = installs.get(sta.upper())
        if ref is not None:
            basis = f"before its install date of {fmt_time(ref)} in the station file"
        else:
            # Without an install date there is no telling a permanent station that simply
            # started earlier from one recording before it was installed. Note it, cut nothing.
            if median_start is not None and df["start_ts"].min() < median_start - early_limit:
                early.append((sta, df["start_ts"].min()))
            continue
        hit = df[df["start_ts"] < ref - PRE_INSTALL_TOLERANCE_S]
        if not len(hit):
            continue
        files = _files(hit)
        straddle = int((hit.groupby("path")["end_ts"].max() > ref).sum())
        detail = (f"{files_text(len(files))}, {fmt_size(_file_bytes(hit))}, from "
                  f"{fmt_time(hit['start_ts'].min())} onwards, start {basis}.")
        if straddle:
            detail += (f"\n{straddle:,} of them also hold data from after that time, so part "
                       f"of each is good.")
        detail += (f"\nRule: a file counts when it starts more than "
                   f"{PRE_INSTALL_TOLERANCE_S:.0f} s before that time.")
        flags.append(Flag(3, "high", sta,
                          f"{sta}: {files_text(len(files))} ({fmt_size(_file_bytes(hit))}) "
                          f"recorded before installation",
                          "These traces predate the deployment. They were recorded somewhere "
                          "else.", detail, files, [sta], extra={"cut_ts": float(ref)}))
    if early:
        lines = [f"{sta}: from {fmt_day(t)}" for sta, t in sorted(early)]
        flags.append(Flag(3, "low", "early-starters",
                          f"{len(early)} station{'s' if len(early) != 1 else ''} start well before "
                          f"most of the network",
                          "These stations start more than 7 days before most stations. Permanent "
                          "stations often do. Add install dates to the station file if any of them "
                          "recorded before they were installed; only then is anything cut.",
                          "\n".join(lines) + f"\nMost stations start around {fmt_day(median_start)}.",
                          stations=[s for s, _ in early]))
    return flags


# ---------------------------------------------------------------- check 4

def check_clock(inv, span):
    """Returns (flags, mask of rows outside the deployment)."""
    if not len(inv) or span is None:
        return [], pd.Series(False, index=inv.index)
    margin = max(DAY, span[1] - span[0])                     # one deployment length, from the data
    lo, hi = span[0] - margin, span[1] + margin
    mask = (inv["end_ts"] < lo) | (inv["start_ts"] > hi)
    flags = []
    for sta, df in inv[mask].groupby("station"):
        files = _files(df)
        detail = (f"{files_text(len(files))} with timestamps from {fmt_time(df['start_ts'].min())} "
                  f"to {fmt_time(df['end_ts'].max())}. The rest of the network records from "
                  f"{fmt_day(span[0])} to {fmt_day(span[1] - 1)}.\nRule: a trace that ends "
                  f"more than one deployment length ({margin / DAY:.0f} days) before that span or starts "
                  f"more than that after it.")
        flags_known = df["clock_flags"].dropna()
        if len(flags_known):
            locked = int(((flags_known.astype(int) & 0x20) > 0).sum())
            detail += (f"\nHeader clock-locked bit is set in {locked} of {len(flags_known)} "
                       f"of these traces. Not every digitiser sets it.")
        flags.append(Flag(4, "critical", sta,
                          f"{sta}: {files_text(len(files))} timestamped outside the deployment",
                          "These timestamps are inconsistent with the rest of the network. The "
                          "digitiser never acquired GPS lock. This data cannot be associated.",
                          detail, files, [sta]))
    return flags, mask


# ---------------------------------------------------------------- check 5

def instrument_groups(df):
    groups = defaultdict(set)
    for loc, cha in zip(df["location"], df["channel"]):
        if SEED_CODE.match(cha):
            groups[(loc, cha[:2])].add(cha)
    return groups


def preferred_band(prefixes):
    for p in BAND_PREFERENCE:
        if p in prefixes:
            return p
    return sorted(prefixes)[0]


def check_bands(inv):
    flags = []
    for sta, df in inv.groupby("station"):
        groups = instrument_groups(df)
        if len(groups) < 2:
            continue
        names = [f"{p} (location {loc or 'blank'})" for loc, p in sorted(groups, key=lambda g: g[1])]
        lines = []
        for (loc, p), chans in sorted(groups.items(), key=lambda g: g[0][1]):
            sub = df[(df["location"] == loc) & (df["channel"].str[:2] == p)]
            rates = ", ".join(fmt_rate(r) for r in sorted(sub["sample_rate"].unique()))
            lines.append(f"{p} at location {loc or 'blank'}: {', '.join(sorted(chans))}, "
                         f"{rates} Hz, {files_text(sub['path'].nunique())}")
        keep = preferred_band({p for _, p in groups})
        lines.append(f"The preference order {', '.join(BAND_PREFERENCE)} would keep {keep}.")
        flags.append(Flag(5, "medium", sta,
                          f"{sta}: {len(groups)} instruments, " + " and ".join(names),
                          f"This site has {len(groups)} instruments recording the same ground. Picking more "
                          f"than one counts every arrival {'twice' if len(groups) == 2 else f'{len(groups)} times'}. "
                          f"Prepare keeps one band per site, {keep} here by the preference order, and you can "
                          f"choose another on the Prepare page. Acknowledge to accept that; Dismiss, with a reason, "
                          f"if you disagree with this flag.",
                          "\n".join(lines), _files(df), [sta],
                          evidence=[f"{loc}.{p}" for loc, p in groups]))
    return flags


# ---------------------------------------------------------------- check 6

def check_rates(inv):
    if not len(inv):
        return []
    # Rates that differ by less than one sample per day (1/86400 Hz) are one rate written two ways,
    # such as 124.99999237 and 125.0 in different recorders' headers.
    groups = []
    for r in sorted(inv["sample_rate"].unique()):
        if groups and r - groups[-1][-1] < 1.0 / 86400:
            groups[-1].append(r)
        else:
            groups.append([r])
    rates = [float(np.mean(g)) for g in groups]
    if len(rates) == 1 and abs(rates[0] - 100.0) < 1.0 / 86400:
        return []
    lines = []
    for r, g in zip(rates, groups):
        stas = sorted(inv.loc[inv["sample_rate"].isin(g), "station"].unique())
        lines.append(f"{fmt_rate(r)} Hz: {len(stas)} stations ({', '.join(stas[:15])}"
                     f"{', ...' if len(stas) > 15 else ''})")
    text = ", ".join(fmt_rate(r) for r in rates)
    title = f"Sample rate {text} Hz" if len(rates) == 1 else f"Sample rates present: {text} Hz"
    return [Flag(6, "medium", "dataset", title,
                 f"Rates present: {text} Hz. The pickers expect 100. Anything not already at "
                 f"100 Hz will be resampled.", "\n".join(lines),
                 evidence=[fmt_rate(r) for r in rates])]


# ---------------------------------------------------------------- check 7

def check_components(inv):
    flags = []
    for sta, df in inv.groupby("station"):
        per_day = defaultdict(lambda: defaultdict(set))
        for loc, cha, s, e in zip(df["location"], df["channel"], df["start_ts"], df["end_ts"]):
            group = (loc, cha[:2]) if SEED_CODE.match(cha) else (loc, "non-standard")
            for d in days_touched(s, e):
                per_day[d][group].add(cha)
        bad = {d: g for d, g in per_day.items() if max(len(c) for c in g.values()) < 3}
        if not bad:
            continue
        chans = sorted({c for g in bad.values() for cs in g.values() for c in cs})
        summary = f"{sta}: fewer than three components on {len(bad)} of {len(per_day)} days"
        if len(bad) == len(per_day):
            summary += f" ({', '.join(chans)} only)"
        files = []
        for d in bad:
            m = (df["start_ts"] < (d + 1) * DAY) & (df["end_ts"] > d * DAY)
            files.extend(df.loc[m, "path"].tolist())
        detail = (f"Days: {day_ranges(bad)}.\nChannels present on those days: "
                  f"{', '.join(chans)}.\nRule: a day needs three channels from one instrument, "
                  f"each with at least {PRESENT_MIN_S:.0f} s of data.")
        flags.append(Flag(7, "medium", sta, summary,
                          "These station-days have fewer than three components. The pickers "
                          "need Z, N and E.", detail, sorted(set(files)), [sta],
                          evidence=chans))
    return flags


# ---------------------------------------------------------------- check 8

def check_codes(inv):
    if not len(inv):
        return []
    odd = inv[~inv["channel"].str.match(SEED_CODE)]
    if not len(odd):
        return []
    codes = sorted(odd["channel"].unique())
    stas = sorted(odd["station"].unique())
    if {"p0", "p1", "p2"} & set(codes):
        message = ("These channel codes are not standard. p0, p1 and p2 from a DataCube are "
                   "usually Z, N and E in that order. Confirm the mapping.")
    else:
        message = ("These channel codes are not standard SEED codes. Confirm what each one "
                   "records before the data is prepared.")
    lines = []
    for c in codes:
        sub = odd[odd["channel"] == c]
        lines.append(f"'{c}': {', '.join(sorted(sub['station'].unique()))}, "
                     f"{files_text(sub['path'].nunique())}")
    return [Flag(8, "medium", "dataset",
                 f"Non-standard channel codes {', '.join(codes)} at {', '.join(stas)}",
                 message, "\n".join(lines), _files(odd), stas, evidence=codes)]


# ---------------------------------------------------------------- coverage, check 9

def coverage_matrix(inv, span):
    """Share of each day with data, per station, over the deployment span."""
    if not len(inv) or span is None:
        return [], [], np.zeros((0, 0))
    d0, d1 = int(span[0] // DAY), int(span[1] // DAY)
    days = list(range(d0, d1))
    stations = sorted(inv["station"].unique())
    mat = np.zeros((len(stations), len(days)))
    for i, sta in enumerate(stations):
        df = inv[inv["station"] == sta]
        merged = merge_intervals(zip(df["start_ts"], df["end_ts"]))
        for j, d in enumerate(days):
            mat[i, j] = covered_seconds(merged, d * DAY, (d + 1) * DAY) / DAY
    return stations, days, mat


def check_coverage(stations, days, mat):
    if not len(stations):
        return []
    lines, total = [], 0
    for i, sta in enumerate(stations):
        active = np.nonzero(mat[i] * DAY >= PRESENT_MIN_S)[0]
        if not len(active):
            continue
        row = mat[i, active[0]:active[-1] + 1]
        low = [days[active[0] + k] for k in np.nonzero(row < COVERAGE_MIN)[0]]
        if low:
            total += len(low)
            lines.append(f"{sta}: {len(low)} day{'s' if len(low) != 1 else ''}, {day_ranges(low)}")
    if not total:
        return []
    return [Flag(9, "low", "dataset",
                 f"{total:,} station-days below {COVERAGE_MIN:.0%} coverage at "
                 f"{len(lines)} stations",
                 "Days where a station recorded less than 90 per cent of 24 hours. They are "
                 "shown on the coverage map and do not block anything.",
                 "\n".join(lines) + "\nCounted between each station's first and last day. "
                 "From file start and end times: gaps inside a single file are not seen here.")]


# ---------------------------------------------------------------- check 10

def check_unreadable(bad):
    if bad is None or not len(bad):
        return []
    lines = [f"{r.path}: {r.error}" for r in bad.head(40).itertuples(index=False)]
    if len(bad) > 40:
        lines.append(f"... and {len(bad) - 40:,} more")
    return [Flag(10, "medium", "dataset", f"{files_text(len(bad))} could not be read",
                 "These files could not be read as MiniSEED. They will be skipped.",
                 "\n".join(lines), sorted(bad["path"].tolist()))]


# ---------------------------------------------------------------- station table

def station_summary(inv, stations):
    rows = []
    coords = {}
    if stations is not None and len(stations):
        coords = {r.station.upper(): r for r in stations.itertuples(index=False)}
    for sta, df in inv.groupby("station"):
        merged = merge_intervals(zip(df["start_ts"], df["end_ts"]))
        first, last = df["start_ts"].min(), df["end_ts"].max()
        span = max(last - first, 1e-9)
        present = set()
        for s, e in merged:
            present.update(days_touched(s, e))
        c = coords.get(sta.upper())
        rows.append({
            "station": sta,
            "network": ", ".join(sorted({n or "(blank)" for n in df["network"]})),
            "channels": ", ".join(sorted(df["channel"].unique())),
            "rates": ", ".join(fmt_rate(r) for r in sorted(df["sample_rate"].unique())),
            "first": first, "last": last, "days": len(present),
            "coverage": covered_seconds(merged, first, last) / span,
            "files": df["path"].nunique(), "bytes": _file_bytes(df),
            "lat": c.lat if c is not None else float("nan"),
            "lon": c.lon if c is not None else float("nan"),
            "elev": c.elev if c is not None else float("nan"),
            "lat_raw": c.lat_raw if c is not None else "",
            "lon_raw": c.lon_raw if c is not None else "",
            "install_ts": c.install_ts if c is not None else float("nan"),
            "corrected": bool(getattr(c, "corrected", False)) if c is not None else False,
            "in_station_file": c is not None,
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- all together

def run_checks(inv, unreadable, stations):
    """Run every check. Returns (flags, context)."""
    span = find_main_span(inv) if len(inv) else None
    clock_flags, outside = check_clock(inv, span)
    inv_ok = inv[~outside] if len(inv) else inv
    firsts = station_first_starts(inv_ok)
    median_start = float(firsts.median()) if len(firsts) else None

    flags = []
    flags += check_day_names(inv)
    flags += check_coordinates(stations, inv["station"].unique() if len(inv) else [])
    flags += check_pre_install(inv_ok, stations, median_start)
    flags += clock_flags
    flags += check_bands(inv_ok)
    flags += check_rates(inv_ok)
    flags += check_components(inv_ok)
    flags += check_codes(inv_ok)
    cov_stations, cov_days, cov = coverage_matrix(inv_ok, span)
    flags += check_coverage(cov_stations, cov_days, cov)
    flags += check_unreadable(unreadable)
    flags.sort(key=lambda f: (SEVERITY_RANK[f.severity], f.check, f.scope))

    context = {
        "span": span, "median_start": median_start, "outside_rows": int(outside.sum()) if len(inv) else 0,
        "coverage": (cov_stations, cov_days, cov),
        "stations": station_summary(inv, stations) if len(inv) else pd.DataFrame(),
        "median_coord": network_median(stations),
    }
    return flags, context
