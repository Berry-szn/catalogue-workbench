"""Stage 2, Prepare: merge, resample, choose one band per station, write units.

The nine steps from the specification, in order, for every hour of every unit:

 1. Files are chosen for a unit by overlap with it, never by start date.
 2. One hour is read at a time, for all stations together. ObsPy memory-maps each
    file and, for single-channel files, bisects straight to the hour.
 3. Network, station and channel are relabelled from the mapping table.
 4. Only traces not already at the target rate are resampled.
 5. merge(method=1, fill_value=None) then split(), so gaps become separate traces.
 6. Traces are trimmed to the window with nearest_sample=False.
 7. Traces shorter than 100 samples are dropped, and every drop is reported.
 8. Data becomes int32 with np.require(np.round(tr.data), dtype=np.int32).
 9. Output is written with encoding="STEIM2", reclen=4096.

Choices the specification leaves open, made here and stated in the README:

- Resampling is a zero-phase low-pass (only when the rate goes down) followed
  by Lanczos interpolation onto the absolute grid, sample times that are whole
  multiples of 1/rate. Every hour, every unit and every station then shares one
  grid, so hours join without gaps or overlaps. Each hour is read with 20 s of
  padding either side, so filter edges fall outside what is kept.
- Pieces of one channel that touch are joined before resampling, so a file seam
  does not become a filter edge. Step 5 still runs after resampling.
- Windows are half-open: a sample exactly on the end boundary belongs to the next
  unit, so no sample is written twice.
- The 100-sample rule is applied to whole traces. A short piece that only ends
  because the hour ended, and carries on in the next hour, is kept.
"""

import csv
import hashlib
import io
import json
import math
import os

import pandas as pd
import re
import time
import warnings
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone

import numpy as np

from .checks import BAND_PREFERENCE, SEED_CODE

ENGINE_VERSION = 1
PAD_S = 20.0
LANCZOS_A = 12      # within 0.6 counts of a 40-sample kernel on test signals, 40% faster than 20
MIN_SAMPLES = 100
CHUNKS = {"day": 86400, "hour": 3600, "30min": 1800}
CHUNK_LABELS = {"day": "Daily", "hour": "Hourly", "30min": "30 minutes", "direct": "From the raw files (no copy)"}
DIRECT = "direct"
DATACUBE = {"p0": "HHZ", "p1": "HHN", "p2": "HHE"}
NET_RE = re.compile(r"^[A-Z0-9]{1,2}$")
STA_RE = re.compile(r"^[A-Z0-9]{1,5}$")
CHA_RE = re.compile(r"^[A-Z0-9]{3}$")


# ---------------------------------------------------------------- settings

@dataclass
class MapRow:
    station: str
    location: str
    channel: str
    rate: float
    keep: bool
    out_station: str
    out_channel: str
    note: str = ""

    @property
    def key(self):
        return (self.station, self.location, self.channel, round(float(self.rate), 6))


@dataclass
class PrepareSettings:
    chunk: str = "day"
    target_rate: float = 100.0
    network: str = ""
    date_from: str = ""
    date_to: str = ""
    remove_pre_install: bool = True
    write_files: bool = False          # False: no copy; Pick and Waveforms read the raw files through the plan
    mapping: list = field(default_factory=list)

    def to_json(self):
        d = asdict(self)
        d["mapping"] = [asdict(r) if isinstance(r, MapRow) else r for r in self.mapping]
        return d

    @classmethod
    def from_json(cls, d):
        if not d:
            return cls()
        s = cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__ and k != "mapping"})
        s.mapping = [MapRow(**r) for r in d.get("mapping", [])]
        return s


def auto_mapping(inv):
    """One band per station by preference; p0 p1 p2 become HHZ HHN HHE."""
    rows = []
    if inv is None or not len(inv):
        return rows
    combos = inv.drop_duplicates(["station", "location", "channel", "sample_rate"])
    for sta, df in combos.groupby("station"):
        groups = {}
        for r in df.itertuples(index=False):
            g = (r.location, r.channel[:2]) if SEED_CODE.match(r.channel) else (r.location, "")
            groups.setdefault(g, []).append(r)
        standard = [g for g in groups if g[1]]
        chosen = None
        for band in BAND_PREFERENCE:
            chosen = next((g for g in standard if g[1] == band), None)
            if chosen:
                break
        if chosen is None:
            chosen = sorted(standard)[0] if standard else sorted(groups)[0]
        several = len(groups) > 1
        for g, members in sorted(groups.items()):
            for r in sorted(members, key=lambda r: (r.channel, r.sample_rate)):
                keep = g == chosen
                if g[1]:
                    out, note = r.channel, ""
                elif r.channel in DATACUBE:
                    out, note = DATACUBE[r.channel], "DataCube code, confirm the mapping"
                else:
                    out, note = "", "Non-standard code: enter the output channel"
                if several:
                    note = (note + "; " if note else "") + (
                        "kept by the preference order" if keep else
                        "second instrument at this site, not kept")
                rows.append(MapRow(sta, r.location, r.channel, float(r.sample_rate), keep,
                                   sta, out, note))
    return rows


def merge_mapping(saved, inv):
    """Keep the user's rows, add rows for channels that have appeared, drop vanished ones."""
    auto = auto_mapping(inv)
    have = {r.key: r for r in saved}
    out = []
    for r in auto:
        out.append(have.get(r.key, r))
    return out


def validate(settings):
    """Return (errors, warnings). Errors stop a run."""
    errors, notes = [], []
    if not NET_RE.match(settings.network or ""):
        errors.append("Enter a network code of one or two capital letters or digits.")
    if not settings.target_rate or settings.target_rate <= 0:
        errors.append("The target sample rate must be above zero.")
    kept = [r for r in settings.mapping if r.keep]
    if not kept:
        errors.append("No channel is set to be kept.")
    outputs = defaultdict(set)
    per_station = defaultdict(set)
    for r in kept:
        if not CHA_RE.match(r.out_channel or ""):
            errors.append(f"{r.station} {r.channel}: the output channel must be three capital "
                          f"letters or digits.")
        if not STA_RE.match(r.out_station or ""):
            errors.append(f"{r.station}: the output station must be one to five capital letters "
                          f"or digits.")
        outputs[(r.out_station, r.location, r.out_channel)].add((r.station, r.channel))
        per_station[r.out_station].add(r.out_channel)
    for (sta, loc, cha), sources in outputs.items():
        if len(sources) > 1:
            names = ", ".join(f"{s} {c}" for s, c in sorted(sources))
            errors.append(f"{names} would all be written as {sta} {cha}. Give each its own "
                          f"output channel or keep only one.")
    for sta, chans in sorted(per_station.items()):
        if len(chans) < 3:
            notes.append(f"{sta} will have {len(chans)} component"
                         f"{'s' if len(chans) != 1 else ''}: {', '.join(sorted(chans))}. "
                         f"The pickers need three.")
        bands = {c[:2] for c in chans}
        if len(bands) > 1:
            notes.append(f"{sta} keeps more than one band ({', '.join(sorted(bands))}). "
                         f"Picking both counts every arrival twice.")
    return errors, notes


# ---------------------------------------------------------------- units

def day_range(settings, span):
    if span is None:
        return []
    first = datetime.fromtimestamp(span[0], tz=timezone.utc).date()
    last = datetime.fromtimestamp(span[1] - 1, tz=timezone.utc).date()
    if settings.date_from:
        first = max(first, date.fromisoformat(settings.date_from))
    if settings.date_to:
        last = min(last, date.fromisoformat(settings.date_to))
    out, d = [], first
    while d <= last:
        out.append(d)
        d += timedelta(days=1)
    return out


def unit_list(settings, span):
    """Return [(unit_id, start_ts, end_ts, relative output path)]."""
    step = CHUNKS[settings.chunk]
    net = settings.network or "XX"
    units = []
    for d in day_range(settings, span):
        d0 = datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()
        for k in range(86400 // step):
            a = d0 + k * step
            t = datetime.fromtimestamp(a, tz=timezone.utc)
            if settings.chunk == "day":
                uid, rel = d.isoformat(), f"{net}_{d.isoformat()}.mseed"
            else:
                uid = t.strftime("%Y-%m-%dT%H%M")
                rel = f"{d.isoformat()}/{net}_{uid}.mseed"
            units.append((uid, a, a + step, rel))
    return units


def windows(u0, u1):
    """Hours inside a unit; a 30-minute unit is one window."""
    out, a = [], u0
    while a < u1:
        b = min(u1, (math.floor(a / 3600) + 1) * 3600)
        out.append((a, b))
        a = b
    return out


# ---------------------------------------------------------------- signal steps

def resample_to_grid(tr, rate):
    """Low-pass if the rate goes down, then Lanczos onto times that are whole multiples of 1/rate."""
    from obspy import UTCDateTime
    src = float(tr.stats.sampling_rate)
    tr.data = np.asarray(tr.data, dtype=np.float64)
    if src > rate:
        tr.filter("lowpass", freq=0.4 * rate, corners=8, zerophase=True)
    step = 1e9 / rate
    k0 = math.ceil(tr.stats.starttime.ns / step - 1e-9)
    k1 = math.floor(tr.stats.endtime.ns / step + 1e-9)
    while k0 * step < tr.stats.starttime.ns:
        k0 += 1
    while k1 * step > tr.stats.endtime.ns:
        k1 -= 1
    if k1 < k0:
        return None
    start = UTCDateTime(ns=int(round(k0 * step)))
    tr.interpolate(sampling_rate=rate, method="lanczos", a=LANCZOS_A, starttime=start,
                   npts=k1 - k0 + 1)
    tr.stats.starttime = start
    return tr


def trim_half_open(tr, a, b):
    """Keep samples with a <= t < b."""
    from obspy import UTCDateTime
    end = UTCDateTime(b)
    tr.trim(UTCDateTime(a), end, nearest_sample=False)
    if tr.stats.npts and (tr.stats.endtime - end) > -1e-3 * tr.stats.delta:
        tr.data = tr.data[:-1]
    return tr


def to_int32(tr):
    tr.data = np.require(np.round(tr.data), dtype=np.int32)
    return tr


# ---------------------------------------------------------------- run helpers

def _hash(obj):
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _fast_read(path, format=None, starttime=None, endtime=None):
    """ObsPy's read(starttime, endtime) without reading the rest of the file."""
    from .fastmseed import read_range
    return read_range(path, starttime.timestamp, endtime.timestamp)


def peak_memory():
    try:
        import psutil
        info = psutil.Process().memory_info()
        return getattr(info, "peak_wset", info.rss)
    except Exception:
        try:
            import resource
            return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        except Exception:
            return 0


def read_done(path):
    done = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            parts = line.split("\t")
            if len(parts) >= 3:
                done[(parts[0], parts[1])] = parts[2]
    return done


def _write_csv(path, rows, cols):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in cols})
    os.replace(tmp, path)


def _read_csv(path):
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


UNIT_COLUMNS = ["unit", "file", "traces", "stations", "channels", "samples", "bytes",
                "channel_hours", "took_s", "dropped", "incomplete", "errors"]
DROP_COLUMNS = ["unit", "id", "start", "samples", "reason"]


# ---------------------------------------------------------------- the run

class PrepareRun:
    def __init__(self, project, inventory, settings, span, cuts, progress=None, stop=None):
        """inventory: the effective Stage 1 inventory (exclusions applied).
        cuts: {station: timestamp} for pre-install removal, from Stage 1 check 3."""
        self.p = project
        self.inv = inventory
        self.s = settings
        self.span = span
        self.cuts = cuts if settings.remove_pre_install else {}
        self.progress = progress
        self.stop = stop
        self.out_dir = project.dir / "01_prepared" / settings.chunk
        self.done_path = project.logs / "done_prepare.txt"
        self.maps = {r.key: r for r in settings.mapping if r.keep}

    def plan(self):
        units = unit_list(self.s, self.span)
        inv = self.inv
        rate_key = inv["sample_rate"].round(6)
        mask = [(s, l, c, r) in self.maps for s, l, c, r in
                zip(inv["station"], inv["location"], inv["channel"], rate_key)]
        inv = inv[mask]
        files = inv.groupby("path").agg(start=("start_ts", "min"), end=("end_ts", "max"),
                                        station=("station", "first"), size=("file_size", "first"),
                                        mtime=("file_mtime_ns", "first"))
        plans = []
        for uid, a, b, rel in units:
            hit = files[(files["start"] < b + PAD_S) & (files["end"] > a - PAD_S)]
            sources = [(p, int(r.size), int(r.mtime)) for p, r in hit.iterrows()]
            stations = sorted(set(hit["station"]))
            fingerprint = _hash({
                "engine": ENGINE_VERSION, "chunk": self.s.chunk, "rate": self.s.target_rate,
                "network": self.s.network, "sources": sources,
                "maps": sorted([list(k) + [m.out_station, m.out_channel]
                                for k, m in self.maps.items() if k[0] in stations]),
                "cuts": {k: v for k, v in self.cuts.items() if k in stations},
            })
            plans.append({"unit": uid, "start": a, "end": b, "rel": rel,
                          "sources": [s[0] for s in sources], "hash": fingerprint})
        return plans

    def _snapshot(self, plans, extra=None):
        return self.p.snapshot("prepare", {
            "prepare_settings": self.s.to_json(), "cuts": self.cuts,
            "units": [{k: v for k, v in u.items() if k != "sources"} for u in plans],
            **(extra or {})})

    def mapped_inventory(self):
        inv = self.inv
        rate_key = inv["sample_rate"].round(6)
        mask = [(s, l, c, r) in self.maps for s, l, c, r in
                zip(inv["station"], inv["location"], inv["channel"], rate_key)]
        return inv[mask]

    def write_plan(self):
        """No copy: record what Prepare would do, so Pick and Waveforms can do it to each window in
        memory. Writes plan.json, and units.csv and dropped.csv from the headers alone."""
        from .safeio import write_text
        t_start = time.monotonic()
        out = self.p.dir / "01_prepared" / DIRECT
        out.mkdir(parents=True, exist_ok=True)
        keep = self.s
        self.s = PrepareSettings.from_json({**keep.to_json(), "chunk": "day"})
        try:
            plans = self.plan()
        finally:
            self.s = keep
        inv = self.mapped_inventory()
        rows = []
        for u in plans:
            sub = inv[inv["path"].isin(u["sources"]) & (inv["end_ts"] > u["start"]) & (inv["start_ts"] < u["end"])]
            outs = [(self.maps[(r.station, r.location, r.channel, round(float(r.sample_rate), 6))].out_station,
                     self.maps[(r.station, r.location, r.channel, round(float(r.sample_rate), 6))].out_channel)
                    for r in sub.itertuples(index=False)]
            comps = defaultdict(set)
            for sta, cha in outs:
                comps[sta].add(cha)
            hours = float((np.minimum(sub["end_ts"], u["end"]) - np.maximum(sub["start_ts"], u["start"])).clip(lower=0).sum()) / 3600
            rows.append({"unit": u["unit"], "file": "", "traces": len(sub), "stations": len(comps),
                         "channels": len(set(outs)), "samples": 0, "bytes": 0, "channel_hours": round(hours, 2),
                         "took_s": 0, "dropped": 0, "incomplete": " ".join(sorted(k for k, v in comps.items() if len(v) < 3)),
                         "errors": 0})
        _write_csv(out / "units.csv", rows, UNIT_COLUMNS)
        drops = []
        for m in self.s.mapping:
            if not m.keep:
                drops.append({"unit": "all", "id": f"{m.station}.{m.location}.{m.channel}", "start": "", "samples": "",
                              "reason": "not kept: " + (getattr(m, "note", "") or "unticked in the mapping")})
        for sta, cut in sorted(self.cuts.items()):
            drops.append({"unit": "all", "id": sta, "start": datetime.fromtimestamp(cut, tz=timezone.utc).isoformat(),
                          "samples": "", "reason": "recorded before installation: cut at this time"})
        _write_csv(out / "dropped.csv", drops, DROP_COLUMNS)
        env = inv.groupby("path").agg(start=("start_ts", "min"), end=("end_ts", "max"),
                                      size=("file_size", "first"), mtime=("file_mtime_ns", "first"))
        plan = {"engine": ENGINE_VERSION, "settings": self.s.to_json(), "cuts": self.cuts,
                "range": [min(u["start"] for u in plans), max(u["end"] for u in plans)] if plans else [0, 0],
                "env": [{"path": pth, "start": float(r.start), "end": float(r.end), "size": int(r.size),
                         "mtime": int(r.mtime)} for pth, r in env.iterrows()]}
        write_text(out / "plan.json", json.dumps(plan))
        return {"stopped": False, "units_written": 0, "units_planned": len(rows), "units_skipped_as_done": 0,
                "took_s": time.monotonic() - t_start, "peak_memory_bytes": peak_memory(), "errors": 0,
                "mode": DIRECT, "dir": str(out)}

    def run(self):
        if not self.s.write_files:
            return self.write_plan()
        from obspy import Stream, UTCDateTime
        warnings.filterwarnings("ignore")
        plans = self.plan()
        self.out_dir.mkdir(parents=True, exist_ok=True)
        done = read_done(self.done_path)
        table = {r["unit"]: r for r in _read_csv(self.out_dir / "units.csv")}
        drops = defaultdict(list)
        for r in _read_csv(self.out_dir / "dropped.csv"):
            drops[r["unit"]].append(r)
        snap = self._snapshot(plans)
        todo = [u for u in plans if done.get((self.s.chunk, u["unit"])) != u["hash"]
                or (table.get(u["unit"], {}).get("file") != "(no data)"
                    and not (self.out_dir / u["rel"]).exists())]
        skipped = len(plans) - len(todo)
        t_start, peak, stopped, errors_total, written = time.monotonic(), 0, False, 0, 0
        data_dir = self.p.data_dir

        for n, u in enumerate(todo, 1):
            if self.stop and self.stop.is_set():
                stopped = True
                break
            t_unit = time.monotonic()
            final = self.out_dir / u["rel"]
            final.parent.mkdir(parents=True, exist_ok=True)
            partial = final.with_name(final.name + ".partial")
            stats = {"traces": 0, "samples": 0, "ids": set(), "stations": defaultdict(set),
                     "seconds": 0.0, "dropped": [], "errors": [], "last_end": {}}
            wins = windows(u["start"], u["end"])
            src_rows = self.inv[self.inv["path"].isin(u["sources"])]
            env = src_rows.groupby("path").agg(start=("start_ts", "min"), end=("end_ts", "max"))
            with open(partial, "wb") as out:
                for wi, (w0, w1) in enumerate(wins):
                    if self.stop and self.stop.is_set():
                        stopped = True
                        break
                    st = self._window(_fast_read, Stream, UTCDateTime, data_dir, env, w0, w1,
                                      u["start"], u["end"], stats)
                    if len(st):
                        buf = io.BytesIO()
                        st.write(buf, format="MSEED", encoding="STEIM2", reclen=4096)
                        out.write(buf.getvalue())
                    peak = max(peak, peak_memory())
                    if self.progress:
                        self.progress({"unit": u["unit"], "n": n, "total": len(todo),
                                       "window": wi + 1, "windows": len(wins),
                                       "elapsed": time.monotonic() - t_start,
                                       "unit_elapsed": time.monotonic() - t_unit,
                                       "peak": peak, "skipped": skipped})
            if stopped:
                partial.unlink(missing_ok=True)
                break
            if stats["traces"]:
                with open(partial, "rb+") as fh:          # on disk before it takes the final name
                    os.fsync(fh.fileno())
                os.replace(partial, final)
                size = final.stat().st_size
            else:
                partial.unlink(missing_ok=True)
                final.unlink(missing_ok=True)
                size = 0
            incomplete = sorted(s for s, c in stats["stations"].items() if len(c) < 3)
            table[u["unit"]] = {
                "unit": u["unit"], "file": u["rel"] if stats["traces"] else "(no data)",
                "traces": stats["traces"],
                "stations": len(stats["stations"]), "channels": len(stats["ids"]),
                "samples": stats["samples"], "bytes": size,
                "channel_hours": round(stats["seconds"] / 3600, 2),
                "took_s": round(time.monotonic() - t_unit, 1),
                "dropped": len(stats["dropped"]), "incomplete": " ".join(incomplete),
                "errors": len(stats["errors"]),
            }
            drops[u["unit"]] = [dict(unit=u["unit"], **d) for d in stats["dropped"]]
            _write_csv(self.out_dir / "units.csv", [table[k] for k in sorted(table)], UNIT_COLUMNS)
            _write_csv(self.out_dir / "dropped.csv",
                       [r for k in sorted(drops) for r in drops[k]], DROP_COLUMNS)
            if stats["errors"]:
                errors_total += len(stats["errors"])
                self.p.log_errors("prepare", stats["errors"])
            from .safeio import append_line
            append_line(self.done_path, f"{self.s.chunk}\t{u['unit']}\t{u['hash']}")
            written += 1

        result = {"units_planned": len(plans), "units_skipped_as_done": skipped,
                  "units_written": written, "stopped": stopped, "peak_memory_bytes": peak, "errors": errors_total,
                  "took_s": round(time.monotonic() - t_start, 1)}
        snap_data = json.loads(snap.read_text(encoding="utf-8"))
        snap_data["result"] = result
        snap.write_text(json.dumps(snap_data, indent=2, default=str), encoding="utf-8")
        result["table"] = [table[k] for k in sorted(table)]
        return result

    def _window(self, read, Stream, UTCDateTime, data_dir, env, w0, w1, u0, u1, stats):
        rate = float(self.s.target_rate)
        t0, t1 = w0 - PAD_S, w1 + PAD_S
        raw = Stream()
        for path, e in env.iterrows():
            if e.end < t0 or e.start > t1:
                continue
            try:
                st = read(str(data_dir / path), format="MSEED",
                          starttime=UTCDateTime(t0), endtime=UTCDateTime(t1))
            except Exception as exc:
                stats["errors"].append({"path": path, "error": f"{type(exc).__name__}: {exc}"})
                continue
            for tr in st:
                s = tr.stats
                m = self.maps.get((s.station, s.location, s.channel, round(float(s.sampling_rate), 6)))
                if m is None:
                    continue
                cut = self.cuts.get(s.station)
                if cut is not None:
                    if tr.stats.endtime.timestamp < cut:
                        continue
                    tr.trim(starttime=UTCDateTime(cut), nearest_sample=False)
                    if not tr.stats.npts:
                        continue
                s.network, s.station, s.channel = self.s.network, m.out_station, m.out_channel
                raw.append(tr)

        # Join touching pieces of each channel at its own rate, so seams are not filter edges.
        joined = Stream()
        groups = defaultdict(Stream)
        for tr in raw:
            groups[(tr.id, round(float(tr.stats.sampling_rate), 6))].append(tr)
        for g in groups.values():
            g.merge(method=1, fill_value=None)
            joined += g.split()

        # Step 4: resample only what is not at the target rate.
        ready = Stream()
        for tr in joined:
            if abs(float(tr.stats.sampling_rate) - rate) > 1e-9:
                if tr.stats.npts < 2:
                    continue
                tr = resample_to_grid(tr, rate)
                if tr is None:
                    continue
            ready.append(tr)

        # Step 5.
        ready.merge(method=1, fill_value=None)
        ready = ready.split()

        # Steps 6 to 8.
        out = Stream()
        delta = 1.0 / rate
        for tr in ready:
            trim_half_open(tr, w0, w1)
            if not tr.stats.npts:
                continue
            a, b = tr.stats.starttime.timestamp, tr.stats.endtime.timestamp
            touches = (w0 > u0 and a - w0 < tr.stats.delta * 1.001) or \
                      (w1 < u1 and w1 - b <= tr.stats.delta * 1.001)
            if tr.stats.npts < MIN_SAMPLES and not touches:
                stats["dropped"].append({"id": tr.id, "start": str(tr.stats.starttime),
                                         "samples": tr.stats.npts,
                                         "reason": f"shorter than {MIN_SAMPLES} samples"})
                continue
            to_int32(tr)
            out.append(tr)
            last = stats["last_end"].get(tr.id)
            if last is None or abs(a - (last + delta)) > 0.01 * delta:
                stats["traces"] += 1
            stats["last_end"][tr.id] = b
            stats["samples"] += tr.stats.npts
            stats["ids"].add(tr.id)
            stats["stations"][tr.stats.station].add(tr.stats.channel)
            stats["seconds"] += tr.stats.npts * delta
        out.sort()
        return out


# ---------------------------------------------------------------- reading without a copy

_VIEWS = {}


class DirectView:
    """Any window of the data as Prepare would have written it, made in memory from the raw files
    through plan.json: the band selection, the relabelling, the pre-install cut and the resampling."""

    def __init__(self, project):
        path = project.dir / "01_prepared" / DIRECT / "plan.json"
        plan = json.loads(path.read_text(encoding="utf-8"))
        s = PrepareSettings.from_json(plan["settings"])
        self.run = PrepareRun(project, None, s, None, {k: float(v) for k, v in plan["cuts"].items()})
        self.env = pd.DataFrame(plan["env"]).set_index("path") if plan["env"] else pd.DataFrame(columns=["start", "end"])
        self.data_dir = project.data_dir
        self.range = tuple(plan.get("range") or (float("-inf"), float("inf")))
        self.fingerprint = _hash(plan)
        # What decides the data of a window: the settings (not the date range, which only says which windows
        # exist), the pre-install cuts, and the raw files overlapping it.
        self._key = {"engine": plan.get("engine"), "cuts": plan.get("cuts", {}),
                     "settings": {k: v for k, v in plan["settings"].items()
                                  if k not in ("date_from", "date_to", "chunk", "write_files")}}

    def _rows(self, a, b):
        return self.env[(self.env["start"] < b) & (self.env["end"] >= a)] if len(self.env) else self.env

    def window_fingerprint(self, a, b):
        """A fingerprint of the data in [a, b): it changes only when a file read for it, or a setting, changes.
        Preparing more days, or adding files for other days, leaves it as it was."""
        rows = self._rows(a, b)
        files = sorted((str(p), round(float(r["start"]), 3), round(float(r["end"]), 3),
                        int(r["size"]) if "size" in rows and r["size"] == r["size"] else 0)
                       for p, r in rows.iterrows())
        return _hash({**self._key, "files": files})

    def newest_file_time(self, a, b):
        """The latest modification time of the raw files read for [a, b) (0 when none can be found)."""
        times = []
        for p in self._rows(a, b).index:
            try:
                times.append((self.data_dir / p).stat().st_mtime)
            except OSError:
                pass
        return max(times) if times else 0.0

    def covers(self, a, b):
        """Whether any raw file in the plan has data inside [a, b), within the date range."""
        a, b = max(a, self.range[0]), min(b, self.range[1])
        if a >= b or not len(self.env):
            return False
        return bool(((self.env["start"] < b) & (self.env["end"] >= a)).any())

    def read(self, a, b, stations=None):
        from obspy import Stream, UTCDateTime
        a, b = max(a, self.range[0]), min(b, self.range[1])     # only the date range Prepare was given
        if a >= b:
            return Stream()
        stats = {"traces": 0, "samples": 0, "ids": set(), "stations": defaultdict(set), "seconds": 0.0,
                 "dropped": [], "errors": [], "last_end": {}}
        st = self.run._window(_fast_read, Stream, UTCDateTime, self.data_dir, self.env, a, b, a, b, stats)
        if stations is not None:
            st = Stream([tr for tr in st if tr.stats.station in stations])
        return st


def direct_view(project):
    path = project.dir / "01_prepared" / DIRECT / "plan.json"
    key = (str(path), path.stat().st_mtime_ns)
    v = _VIEWS.get(key)
    if v is None:
        _VIEWS.clear()
        v = _VIEWS[key] = DirectView(project)
    return v
