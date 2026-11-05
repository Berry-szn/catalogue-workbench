"""Stage 3, Pick: run one or more SeisBench models over every prepared day.

Follows the notebooks (mendeleev_ml_picking, full_continuous_run): PhaseNet and
EQTransformer with their original weights by default, permissive thresholds of 0.3
at this stage, one hour at a time, a pick file per hour so a stopped run resumes,
then one master pick table. Columns match the notebooks:

    model, station, trace_id, phase, time_UTC, confidence

No band-pass before picking: preprocessing is demeaning only. Filters belong to
the waveform viewer.
"""

import csv
import gc
import glob
import hashlib
import json
import os
import statistics
import time
import warnings
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone

import pandas as pd

PAD_S = 30.0
PICK_COLUMNS = ["model", "station", "trace_id", "phase", "time_UTC", "confidence"]
SHORT = {"PhaseNet": "PhaseNet", "EQTransformer": "EQT"}
KNOWN_WEIGHTS = ["original", "volpick", "instance", "stead", "ethz", "scedc"]
GPU_SPEEDUP_ASSUMED = 10.0


PICKERS = [
    ("PhaseNet", "original", "PhaseNet", "Zhu and Beroza 2019, original weights"),
    ("EQTransformer", "original", "EQTransformer", "Mousavi et al. 2020, original weights"),
    ("PhaseNet", "volpick", "VolPick PhaseNet", "PhaseNet retrained on volcano-tectonic and long-period "
     "earthquakes (Zhong and Tan 2024)"),
    ("EQTransformer", "volpick", "VolPick EQTransformer", "EQTransformer retrained on the same volcanic data"),
    ("PhaseNO", "authors", "PhaseNO", "Phase Neural Operator, picks all stations jointly (Sun et al. 2023). Needs "
     "station coordinates; its authors' 1 Hz high-pass and threshold 0.3. Slow without a GPU"),
    ("EdgePhase", "authors", "EdgePhase", "EQTransformer with a graph layer between stations (Feng et al. 2022). "
     "Needs station coordinates; its authors' 1 to 45 Hz band-pass and threshold 0.05"),
]
MULTISTATION = {"PhaseNO", "EdgePhase"}

# Starting thresholds, P and S: the authors' operating values as written in
# mutnovsky_picking_new_pickers.ipynb (VolPick from the weights' own metadata), 0.3 for the
# original PhaseNet and EQTransformer as in the Mendeleev notebooks. Every one can be changed.
DEFAULT_THRESH = {("PhaseNet", "original"): (0.30, 0.30), ("EQTransformer", "original"): (0.30, 0.30),
                  ("PhaseNet", "volpick"): (0.39, 0.39), ("EQTransformer", "volpick"): (0.22, 0.22),
                  ("PhaseNO", "authors"): (0.30, 0.30), ("EdgePhase", "authors"): (0.05, 0.05)}


def thresholds(m):
    """(P, S) threshold of one picker entry."""
    p0, s0 = DEFAULT_THRESH.get((m["model"], m["weights"]), (0.30, 0.30))
    return float(m.get("p", p0)), float(m.get("s", s0))


OWN = "file:"                          # weights given as "file:" + the base path of a SeisBench model.save()


def own_base(path):
    """The base path SeisBench loads from, given the .json or .pt it saved (or the base itself)."""
    p = str(path)
    for suffix in (".json", ".pt"):
        if p.endswith(suffix):
            return p[: -len(suffix)]
    return p


def model_label(model, weights):
    if str(weights).startswith(OWN):
        import re
        from pathlib import Path
        return SHORT.get(model, model) + "-own-" + re.sub(r"[^A-Za-z0-9_.-]", "_", Path(weights[len(OWN):]).name)
    if model in MULTISTATION:
        return model
    if weights == "volpick":
        return "VolPick-" + SHORT.get(model, model)
    return SHORT.get(model, model) + ("" if weights == "original" else f"-{weights}")


def default_models():
    return [{"model": "PhaseNet", "weights": "original"},
            {"model": "EQTransformer", "weights": "original"}]


@dataclass
class PickSettings:
    models: list = field(default_factory=default_models)
    own_models: list = field(default_factory=list)     # your own SeisBench models: dicts like models
    device: str = "auto"
    prepared: str = "day"
    date_from: str = ""
    date_to: str = ""

    @classmethod
    def from_json(cls, d):
        d = dict(d or {})
        s = cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})
        if not s.models:
            s.models = default_models()
        s.models = [dict(m) for m in s.models]
        for m in s.models:            # settings saved before thresholds were per picker
            if "p" not in m and "p_threshold" in d:
                m["p"], m["s"] = float(d["p_threshold"]), float(d.get("s_threshold", d["p_threshold"]))
        return s

    def threshold_of(self, label):
        for m in self.models:
            if model_label(m["model"], m["weights"]) == label:
                return thresholds(m)
        return 0.3, 0.3

    @property
    def lowest_threshold(self):
        return min((min(thresholds(m)) for m in self.models), default=0.3)

    def to_json(self):
        return asdict(self)

    @property
    def labels(self):
        return [model_label(m["model"], m["weights"]) for m in self.models]

    @property
    def tag(self):
        parts = []
        for m in self.models:
            pt, st = thresholds(m)
            th = f"{pt:g}" if pt == st else f"{pt:g}-{st:g}"
            parts.append(model_label(m["model"], m["weights"]) + th)
        return "+".join(parts)


# ---------------------------------------------------------------- verdicts

def verdict(rate):
    if rate is None:
        return "too little data", "Too little data to judge."
    if rate < 100:
        return "usual", "Under 100 picks per station per day."
    if rate <= 400:
        return "high", "100 to 400 picks per station per day; compare with the waveforms."
    return ("very high", "Over 400 picks per station per day, one every 3.6 minutes or more often; rates this high "
            "usually include noise. Compare with the waveforms or raise the threshold.")


def rate_table(picks, coverage_s, day):
    """picks: DataFrame for one day; coverage_s: {station: seconds}. One row per model and station."""
    rows = []
    models = sorted(picks["model"].unique()) if len(picks) else []
    for m in models:
        pm = picks[picks["model"] == m]
        for sta in sorted(set(pm["station"]) | set(coverage_s)):
            ps = pm[pm["station"] == sta]
            p, s = int((ps["phase"] == "P").sum()), int((ps["phase"] == "S").sum())
            secs = coverage_s.get(sta, 0.0)
            rate = (p + s) * 86400.0 / secs if secs >= 3600 else None
            rows.append({"day": day, "model": m, "station": sta, "p_picks": p, "s_picks": s,
                         "picks": p + s, "hours_of_data": round(secs / 3600, 2),
                         "picks_per_day": "" if rate is None else round(rate, 1),
                         "verdict": verdict(rate)[0]})
    return rows


def headlines(rows):
    out = {}
    for m in sorted({r["model"] for r in rows}):
        known = [r["picks_per_day"] for r in rows if r["model"] == m and r["picks_per_day"] != ""]
        if not known:
            continue
        med = statistics.median(known)
        out[m] = {"median": med, "label": verdict(med)[0], "text": verdict(med)[1],
                  "stations": len(known),
                  "very_high": [r["station"] for r in rows if r["model"] == m and r["verdict"] in ("very high", "not credible")],
                  "high": [r["station"] for r in rows if r["model"] == m and r["verdict"] == "high"]}
    return out


def threshold_sweep(picks, start=0.3, stop=0.95, step=0.05):
    """Picks surviving each threshold, per model and phase (iturup_picking, section 8)."""
    rows = []
    t = start
    while t <= stop + 1e-9:
        for (m, ph), g in picks.groupby(["model", "phase"]):
            rows.append({"threshold": round(t, 2), "model": m, "phase": ph,
                         "picks": int((g["confidence"] >= t).sum())})
        t += step
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- device and models

def weights_folder():
    """Where SeisBench keeps the picker weights it has downloaded: SEISBENCH_CACHE_ROOT when set, else .seisbench
    in the home folder. Copying this folder to the same place on another computer lets it pick offline."""
    import os
    from pathlib import Path
    root = os.environ.get("SEISBENCH_CACHE_ROOT")
    return Path(root) if root else Path.home() / ".seisbench"


def device_info():
    try:
        import torch
    except Exception as exc:
        return {"torch": None, "cuda": False, "name": "", "error": f"{type(exc).__name__}: {exc}"}
    cuda = bool(torch.cuda.is_available())
    return {"torch": torch.__version__, "cuda": cuda,
            "name": torch.cuda.get_device_name(0) if cuda else "", "error": ""}


def device_text(info):
    if info["torch"] is None:
        return "PyTorch is not installed, so nothing can be picked. " + info["error"]
    if info["cuda"]:
        return f"GPU found: {info['name']}. PyTorch {info['torch']}."
    return f"No GPU found. PyTorch {info['torch']} will run on the CPU."


def load_model(model, weights, device="auto"):
    if model in MULTISTATION:
        from . import multistation
        net = multistation.load(model, device)
        net.multistation = model
        return net
    import seisbench
    import seisbench.models as sbm
    import torch
    cls = getattr(sbm, model)
    if str(weights).startswith(OWN):
        base = weights[len(OWN):]
        try:
            m = cls.load(base)
        except Exception as exc:
            raise RuntimeError(f"Could not load your own {model} weights from {base}(.json and .pt). Check that both "
                               f"files are there and were saved with SeisBench's model.save(). "
                               f"({type(exc).__name__}: {exc})")
        if device == "cuda" or (device == "auto" and torch.cuda.is_available()):
            m.cuda()
        m.eval()
        return m
    try:
        m = cls.from_pretrained(weights)
    except Exception as exc:
        raise RuntimeError(
            f"Could not load {model} weights '{weights}'. If this computer is offline, connect "
            f"once to download them; they are then kept in {seisbench.cache_root}. "
            f"({type(exc).__name__}: {exc})")
    if device == "cuda" or (device == "auto" and torch.cuda.is_available()):
        m.cuda()
    m.eval()
    return m


def load_models(settings, cache=None):
    cache = cache if cache is not None else {}
    out = []
    for spec in settings.models:
        key = (spec["model"], spec["weights"], settings.device)
        if key not in cache:
            cache[key] = load_model(spec["model"], spec["weights"], settings.device)
        out.append((model_label(spec["model"], spec["weights"]), cache[key]))
    return out, cache


# ---------------------------------------------------------------- prepared data

STEP = {"day": 86400, "hour": 3600, "30min": 1800, "direct": 86400}


def prepared_units(project, chunk):
    path = project.dir / "01_prepared" / chunk / "units.csv"
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    if chunk == "direct":                  # no files: the raw data is read through plan.json
        if not (path.parent / "plan.json").exists():
            return []
        out = []
        for r in rows:
            if int(r.get("traces") or 0) > 0:
                a = datetime.fromisoformat(r["unit"][:10]).replace(tzinfo=timezone.utc).timestamp()
                out.append({"unit": r["unit"], "path": None, "day": r["unit"][:10], "start": a, "end": a + 86400,
                            "stations": int(r.get("stations") or 0)})
        return out
    out = []
    for r in rows:
        f = project.dir / "01_prepared" / chunk / r["file"]
        if r.get("file") and int(r.get("traces") or 0) > 0 and f.exists():
            d0 = datetime.fromisoformat(r["unit"][:10]).replace(tzinfo=timezone.utc).timestamp()
            a = d0 if chunk == "day" else d0 + int(r["unit"][11:13]) * 3600 + int(r["unit"][13:15]) * 60
            out.append({"unit": r["unit"], "path": f, "day": r["unit"][:10], "start": a,
                        "end": a + STEP[chunk], "stations": int(r.get("stations") or 0)})
    return out


def prepared_sets(project):
    out = {}
    for chunk in ("day", "hour", "30min", "direct"):
        units = prepared_units(project, chunk)
        if units:
            out[chunk] = sorted({u["day"] for u in units})
    return out


def files_for(units, w0, w1):
    return [u["path"] for u in units if u["start"] < w1 and u["end"] > w0]


def read_prepared(project, chunk, a, b, stations=None, units=None):
    """A window of prepared data: from the prepared files, or made from the raw files through the plan."""
    if chunk == "direct":
        from .prepare import direct_view
        return direct_view(project).read(a, b, stations)
    units = units if units is not None else prepared_units(project, chunk)
    return read_window(files_for(units, a, b), a, b, stations)


def read_window(files, a, b, stations=None):
    from obspy import Stream
    st = Stream()
    from .fastmseed import read_range
    for f in files:
        st += read_range(f, a, b, stations)
    if len(st):
        st.merge(method=1, fill_value=None)
        st = st.split()
    return st


def classify_kwargs(model_obj, label, settings):
    pt, st = settings.threshold_of(label)
    kw = {"P_threshold": pt, "S_threshold": st}
    if label == "VolPick-EQT":
        kw.update(detection_threshold=0.10, overlap=5500)   # the authors' recommendation, as in the notebook
    return kw


def run_model(label, model_obj, st, w0, w1, settings, coords, pad=PAD_S):
    """Picks as (station, trace_id, phase, epoch, confidence), with peaks inside [w0, w1)."""
    kind = getattr(model_obj, "multistation", None)
    if kind:
        from . import multistation as M
        if len(coords) < 2:
            return []
        fn = M.pick_phaseno if kind == "PhaseNO" else M.pick_edgephase
        net = next((tr.stats.network for tr in st), "")
        return [(sta, f"{net}.{sta}.", ph, t, conf)
                for sta, ph, t, conf in fn(model_obj, st, coords, w0, w1, pad, thresh=settings.threshold_of(label))]
    kw_p, kw_s = settings.threshold_of(label)
    out = model_obj.classify(st, **classify_kwargs(model_obj, label, settings))
    rows = []
    for pk in (out.picks if hasattr(out, "picks") else out):
        t = pk.peak_time.timestamp
        thr = kw_p if pk.phase == "P" else kw_s
        if w0 <= t < w1 and pk.peak_value is not None and pk.peak_value >= thr:
            rows.append((pk.trace_id.split(".")[1], pk.trace_id, pk.phase, t, float(pk.peak_value)))
    return rows


def is_memory_error(exc):
    """True for Python's MemoryError and PyTorch's out-of-memory errors."""
    if isinstance(exc, MemoryError):
        return True
    text = str(exc).lower()
    return isinstance(exc, RuntimeError) and any(k in text for k in (
        "not enough memory", "out of memory", "bad_alloc", "cannot allocate", "defaultcpuallocator"))


def pick_hour(label, model_obj, st, w0, w1, settings, coords, note=None):
    """One picker on one hour. If memory runs short, free it and pick the hour again on smaller and
    smaller groups of stations, rather than stopping the run. note(text) records each fallback."""
    from obspy import Stream
    try:
        return run_model(label, model_obj, st, w0, w1, settings, coords)
    except Exception as exc:
        if not is_memory_error(exc):
            raise
    stations = sorted({tr.stats.station for tr in st})
    multi = getattr(model_obj, "multistation", None)
    size = max(1, len(stations) // 2)
    while True:
        gc.collect()
        try:
            rows = []
            for i in range(0, len(stations), size):
                group = set(stations[i:i + size])
                sub = Stream([tr for tr in st if tr.stats.station in group])
                rows += run_model(label, model_obj, sub, w0, w1, settings,
                                  {k: v for k, v in coords.items() if k in group} if multi else coords)
            if note:
                note(f"memory ran short; {label} picked in groups of {size} of {len(stations)} stations"
                     + (" (a multi-station picker, so its picks may differ slightly from one pass)" if multi else ""))
            return rows
        except Exception as exc:
            if not is_memory_error(exc) or size == 1:
                raise
            size = max(1, size // 2)


def coverage_seconds(st, w0, w1):
    per = {}
    for tr in st:
        a = max(tr.stats.starttime.timestamp, w0)
        b = min(tr.stats.endtime.timestamp + tr.stats.delta, w1)
        if b > a:
            key = (tr.stats.station, tr.stats.channel)
            per[key] = per.get(key, 0.0) + (b - a)
    out = {}
    for (sta, _), secs in per.items():
        out[sta] = max(out.get(sta, 0.0), secs)
    return out


def _hash(obj):
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


def day_list(settings, units):
    days = sorted({u["day"] for u in units})
    if settings.date_from:
        days = [d for d in days if d >= settings.date_from]
    if settings.date_to:
        days = [d for d in days if d <= settings.date_to]
    return days


# ---------------------------------------------------------------- speed

def measure_speed(project, settings, minutes=10, max_stations=3, cache=None, coords=None):
    """Seconds per station-hour for each model, measured on the user's own prepared data."""
    warnings.filterwarnings("ignore")
    units = prepared_units(project, settings.prepared)
    days = day_list(settings, units) or sorted({u["day"] for u in units})
    if not days:
        raise RuntimeError("Nothing prepared yet.")
    models, cache = load_models(settings, cache)
    d0 = datetime.fromisoformat(days[0]).replace(tzinfo=timezone.utc).timestamp()
    st = None
    for h in range(24):
        w0 = d0 + h * 3600
        st = read_prepared(project, settings.prepared, w0, w0 + minutes * 60, units=units)
        if len(st):
            break
    if st is None or not len(st):
        raise RuntimeError("No data found to measure with.")
    have = sorted({tr.stats.station for tr in st})
    graph = [x for x in have if coords and x in coords]
    multi = any(m["model"] in MULTISTATION for m in settings.models)
    stations = (graph if multi and len(graph) >= 2 else have)[:max(max_stations, 3 if multi else max_stations)]
    st = type(st)([tr for tr in st if tr.stats.station in stations])
    st.detrend("demean")
    per = {}
    w0 = st[0].stats.starttime.timestamp
    w1 = min(tr.stats.endtime.timestamp for tr in st)
    for label, m in models:
        run_model(label, m, st.copy(), w0, w1, settings, coords or {}, pad=0)
        t0 = time.monotonic()
        run_model(label, m, st.copy(), w0, w1, settings, coords or {}, pad=0)
        per[label] = (time.monotonic() - t0) / (len(stations) * minutes / 60.0)
    dev = "cuda" if next(models[0][1].parameters()).is_cuda else "cpu"
    return {"per_model": per, "seconds_per_station_hour": sum(per.values()), "device": dev,
            "cache": cache}


def _fmt_duration(s):
    if s < 90:
        return f"{s:.0f} seconds"
    if s < 5400:
        return f"{s / 60:.0f} minutes"
    return f"{s / 3600:.1f} hours"


# The mark of an hour recorded as done by this version: it was read from files that could all be opened. An hour
# recorded by an earlier version (no mark, v2:) is trusted only when its data are unchanged since and something was
# read (earlier versions marked an hour done even when its files could not be reached).
DONE_MARK = "v3:"


def _readable(path):
    try:
        return path.is_file() and os.access(path, os.R_OK)
    except OSError:
        return False


def pick_key(s):
    """What decides an hour's picks, and nothing else: each picker with its weights and thresholds, your own
    models, and which prepared data are read. A setting added in a later version never changes it, so finished
    hours stay finished across versions (before 1.0.0rc17 the whole settings were used, and a new field such as
    own_models made every hour count as not done)."""
    def one(m):
        return [str(m.get("model")), str(m.get("weights", "")), m.get("p"), m.get("s"), str(m.get("path", ""))]
    return {"models": sorted(one(m) for m in s.models), "own": sorted(one(m) for m in (s.own_models or [])),
            "prepared": s.prepared}


def estimate_text(measured, n_stations, n_days, info, model_names):
    one = measured["seconds_per_station_hour"] * n_stations * 24
    full = one * n_days
    stations = f"{n_stations} station{'s' if n_stations != 1 else ''}"
    whole = (f"All {n_days} prepared days, every station every hour, would be about {_fmt_duration(full)}: an "
             f"upper limit, since stations without data and hours already picked take no time." if n_days > 1
             else "One day is prepared.")
    base = f"One day, {stations}, {model_names}: about {_fmt_duration(one)}. {whole}"
    if measured["device"] == "cuda":
        return base + " Measured on this machine's GPU."
    return (base + f" Measured on this machine's CPU. With a GPU: roughly "
            f"{_fmt_duration(full / GPU_SPEEDUP_ASSUMED)}, assuming a GPU is about "
            f"{GPU_SPEEDUP_ASSUMED:.0f} times faster; that part is not measured here.")


# ---------------------------------------------------------------- the run

class PickRun:
    def __init__(self, project, settings, progress=None, stop=None, cache=None, coords=None):
        self.p = project
        self.s = settings
        self.coords = coords or {}
        self.progress = progress
        self.stop = stop
        self.cache = cache if cache is not None else {}
        self.out_dir = project.dir / "02_picks" / settings.tag
        self.hours_dir = self.out_dir / "hours"
        self.done_path = project.logs / "done_pick.txt"

    def _done(self):
        done = {}
        if self.done_path.exists():
            for line in self.done_path.read_text(encoding="utf-8").splitlines():
                parts = line.split("\t")
                if len(parts) >= 3:
                    done[(parts[0], parts[1])] = parts[2]
        return done

    def plan(self):
        units = prepared_units(self.p, self.s.prepared)
        days = day_list(self.s, units)
        key = pick_key(self.s)
        hours = []
        for day in days:
            d0 = datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp()
            for h in range(24):
                w0, w1 = d0 + h * 3600, d0 + (h + 1) * 3600
                if not files_for(units, w0, w1):
                    continue
                if self.s.prepared == "direct":
                    from .prepare import direct_view
                    if not direct_view(self.p).covers(w0, w1):
                        continue
                files = files_for(units, w0 - PAD_S, w1 + PAD_S)
                hid = datetime.fromtimestamp(w0, tz=timezone.utc).strftime("%Y-%m-%d-%H")
                if self.s.prepared == "direct":
                    from .prepare import direct_view
                    # Per hour: only the raw files this hour reads and the settings (before 1.0.0rc17 it was the
                    # whole plan, so preparing more days made every finished hour count as not done).
                    fp = direct_view(self.p).window_fingerprint(w0 - PAD_S, w1 + PAD_S)
                    hours.append((hid, w0, w1, files, DONE_MARK + _hash({"s": key, "files": fp})))
                else:
                    fp = [(str(f.relative_to(self.p.dir)), f.stat().st_size, f.stat().st_mtime_ns) for f in files]
                    hours.append((hid, w0, w1, files, DONE_MARK + _hash({"s": key, "files": fp})))
        return hours

    def todo(self, hours, done):
        """The hours still to pick, and the hours picked by an earlier version that are kept: an hour whose
        fingerprint was made the old way counts as done when its pick file is newer than every file it read (the
        raw files without a copy, the prepared files with one)."""
        todo, kept, self.repaired = [], [], []
        for h in hours:
            f = self.hours_dir / f"picks_{h[0]}.csv"
            old = done.get((self.s.tag, h[0]))
            if f.exists() and old == h[4]:
                continue
            if f.exists() and old and not old.startswith(DONE_MARK):
                cov = self.hours_dir / f"coverage_{h[0]}.json"
                try:
                    nothing_read = cov.exists() and not json.loads(cov.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    nothing_read = True
                if nothing_read:                        # recorded without any data read: picked again
                    self.repaired.append(h[0])
                    todo.append(h)
                    continue
                if self.s.prepared == "direct":
                    from .prepare import direct_view
                    newest = direct_view(self.p).newest_file_time(h[1] - PAD_S, h[2] + PAD_S)
                else:
                    newest = max((x.stat().st_mtime for x in h[3] if x.exists()), default=0.0)
                if f.stat().st_mtime >= newest:
                    kept.append((h[0], h[4]))
                    continue
            todo.append(h)
        return todo, kept

    def expected_files(self, h):
        """The files an hour must read: the raw files without a copy, the prepared files with one."""
        if self.s.prepared == "direct":
            from .prepare import direct_view
            dv = direct_view(self.p)
            return [dv.data_dir / p for p in dv._rows(h[1] - PAD_S, h[2] + PAD_S).index]
        return list(h[3])

    def run(self):
        warnings.filterwarnings("ignore")
        self.hours_dir.mkdir(parents=True, exist_ok=True)
        done = self._done()
        hours = self.plan()
        if not hours:
            raise RuntimeError("No prepared data in that date range.")
        todo, kept = self.todo(hours, done)
        from .safeio import append_line
        for hid, hsh in kept:                       # recorded under the new fingerprint, so this happens once
            append_line(self.done_path, f"{self.s.tag}\t{hid}\t{hsh}")
        if kept:
            self.p.log_errors("pick", [{"path": "done_pick.txt", "error":
                                        f"{len(kept)} hours picked by an earlier version were kept: their raw "
                                        f"files are unchanged since they were picked."}])
        self.kept_from_earlier = len(kept)
        snap = self.p.snapshot("pick", {"pick_settings": self.s.to_json(), "hours_planned": len(hours)})
        models = []
        if todo:
            models, self.cache = load_models(self.s, self.cache)
            if self.coords and any(lbl.startswith("PhaseNO") for lbl, _ in models):
                from .multistation import phaseno_notes
                notes = phaseno_notes(self.coords)
                if notes:
                    self.p.log_errors("pick", [{"path": "PhaseNO", "error": n} for n in notes])
        t0, stopped, n_run = time.monotonic(), False, 0
        unreadable, in_a_row, stopped_unreadable = [], 0, ""
        for i, (hid, w0, w1, files, hsh) in enumerate(todo, 1):
            if self.stop and self.stop.is_set():
                stopped = True
                break
            missing = [str(x) for x in self.expected_files((hid, w0, w1, files, hsh)) if not _readable(x)]
            if missing:
                # Not done: nothing is written and the hour is picked when its files can be read again.
                unreadable.append(hid)
                in_a_row += 1
                self.p.log_errors("pick", [{"path": hid, "error": f"{len(missing)} file(s) could not be read, for "
                                            f"example {missing[0]}: the hour is not marked done"}])
                if in_a_row >= 2:
                    folder = os.path.dirname(missing[0])
                    stopped_unreadable = (f"The data cannot be read ({folder}): connect the drive or restore the "
                                          f"files, then press Pick again. Finished hours are kept.")
                    stopped = True
                    break
                continue
            in_a_row = 0
            st = read_prepared(self.p, self.s.prepared, w0 - PAD_S, w1 + PAD_S) if self.s.prepared == "direct" \
                else read_window(files, w0 - PAD_S, w1 + PAD_S)
            if self.stop and self.stop.is_set():          # stopped while reading: this hour is not kept
                stopped = True
                del st
                break
            rows, cov, abandoned = [], {}, False
            if len(st):
                cov = coverage_seconds(st, w0, w1)
                st.detrend("demean")
                notes = []
                for label, model in models:
                    if self.stop and self.stop.is_set():      # stopped between pickers: this hour is not kept
                        abandoned = True
                        break
                    for sta, tid, ph, t, conf in pick_hour(label, model, st, w0, w1, self.s, self.coords,
                                                           note=notes.append):
                        rows.append({"model": label, "station": sta, "trace_id": tid, "phase": ph,
                                     "time_UTC": datetime.fromtimestamp(t, tz=timezone.utc).strftime(
                                         "%Y-%m-%dT%H:%M:%S.%f"),
                                     "confidence": round(conf, 4)})
                if notes:
                    self.p.log_errors("pick", [{"path": hid, "error": n} for n in notes])
            if abandoned:                                  # nothing of this hour is written or marked done
                stopped = True
                del st
                gc.collect()
                break
            del st
            gc.collect()                                   # release the hour before the next one
            from .safeio import to_csv, write_text
            to_csv(pd.DataFrame(rows, columns=PICK_COLUMNS), self.hours_dir / f"picks_{hid}.csv", index=False)
            write_text(self.hours_dir / f"coverage_{hid}.json", json.dumps(cov))
            append_line(self.done_path, f"{self.s.tag}\t{hid}\t{hsh}")      # only now is the hour done
            n_run += 1
            if self.progress:
                el = time.monotonic() - t0
                self.progress({"hour": hid, "n": i, "total": len(todo), "elapsed": el,
                               "left": el / i * (len(todo) - i), "picks": len(rows),
                               "skipped": len(hours) - len(todo)})
        if stopped:
            self._say(f"Stopping: writing the results of {len(hours) - len(todo) + n_run:,} finished hours...")
        master = self.write_master()
        result = {"hours_run": n_run, "hours_planned": len(hours),
                  "hours_already_done": len(hours) - len(todo), "stopped": stopped,
                  "hours_kept_from_earlier_version": getattr(self, "kept_from_earlier", 0),
                  "hours_unreadable": len(unreadable), "stopped_unreadable": stopped_unreadable,
                  "hours_repaired": len(getattr(self, "repaired", [])),
                  "took_s": round(time.monotonic() - t0, 1), "master": str(master),
                  "picks": int(self.count(master))}
        data = json.loads(snap.read_text(encoding="utf-8"))
        data["result"] = result
        snap.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        return result

    @staticmethod
    def count(path):
        if not os.path.exists(path):
            return 0
        with open(path, encoding="utf-8") as fh:
            return max(0, sum(1 for _ in fh) - 1)

    def _say(self, text):
        """A message for the window while stopping or writing; it carries every field a progress reader expects."""
        if getattr(self, "progress", None):
            self.progress({"message": text, "hour": "", "n": 0, "total": 1, "elapsed": 0.0, "left": 0.0,
                           "picks": 0, "skipped": 0})

    def write_master(self):
        """One table of every pick, as the notebooks' all_picks.csv, plus per-day rates."""
        frames = []
        files = sorted(glob.glob(str(self.hours_dir / "picks_*.csv")))
        for i, f in enumerate(files, 1):
            if i % 100 == 0:
                self._say(f"Writing the results: {i:,} of {len(files):,} hours read")
            try:
                d = pd.read_csv(f, dtype={"station": str, "trace_id": str})
            except Exception:
                continue
            if len(d):
                frames.append(d)
        allp = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=PICK_COLUMNS)
        allp = allp.sort_values("time_UTC").reset_index(drop=True)
        master = self.out_dir / "all_picks.csv"
        tmp = master.with_suffix(".tmp")
        allp.to_csv(tmp, index=False)
        os.replace(tmp, master)
        self.write_rates(allp)
        return master

    def write_rates(self, allp):
        rows = rates_rows(self.hours_dir, allp)
        pd.DataFrame(rows).to_csv(self.out_dir / "rates_per_day.csv", index=False)
        return rows


def rates_rows(hours_dir, allp):
    """Picks per station per day, from the finished hours' coverage: the same numbers whether a run has ended or not."""
    if True:
        cov_by_day = {}
        for f in glob.glob(str(hours_dir / "coverage_*.json")):
            day = os.path.basename(f)[9:19]
            for sta, secs in json.loads(open(f, encoding="utf-8").read()).items():
                cov_by_day.setdefault(day, {})
                cov_by_day[day][sta] = cov_by_day[day].get(sta, 0.0) + secs
        rows = []
        if len(allp):
            allp = allp.assign(day=allp["time_UTC"].str[:10])
        for day in sorted(cov_by_day):
            sub = allp[allp["day"] == day] if len(allp) else allp
            rows += rate_table(sub, cov_by_day[day], day)
        return rows


def partial_result(project, settings):
    """The run so far, from its finished hours only, read on request and written nowhere."""
    hours_dir = project.dir / "02_picks" / settings.tag / "hours"
    frames = []
    for f in sorted(glob.glob(str(hours_dir / "picks_*.csv"))):
        try:
            d = pd.read_csv(f, dtype={"station": str, "trace_id": str})
        except Exception:
            continue
        if len(d):
            frames.append(d)
    allp = pd.concat(frames, ignore_index=True).sort_values("time_UTC") if frames else pd.DataFrame(columns=PICK_COLUMNS)
    n = len(glob.glob(str(hours_dir / "picks_*.csv")))
    return {"picks": allp, "rates": rates_rows(hours_dir, allp), "tag": settings.tag, "partial": True,
            "master": f"{n:,} finished hours of the run in progress ({hours_dir})"}


def load_result(project, settings):
    out_dir = project.dir / "02_picks" / settings.tag
    master = out_dir / "all_picks.csv"
    rates = out_dir / "rates_per_day.csv"
    if not master.exists():
        return None
    allp = pd.read_csv(master, dtype={"station": str, "trace_id": str})
    rows = pd.read_csv(rates).to_dict("records") if rates.exists() and rates.stat().st_size > 2 else []
    for r in rows:
        if isinstance(r.get("picks_per_day"), float) and r["picks_per_day"] != r["picks_per_day"]:
            r["picks_per_day"] = ""
    return {"picks": allp, "rates": rows, "master": str(master), "tag": settings.tag}


def picker_key(name):
    """One key for the same picker under different spellings (VolPick_EQTransformer, VolPick-EQT)."""
    import re
    return re.sub(r"[^a-z0-9]", "", str(name).lower()).replace("eqtransformer", "eqt")


def run_result(run_dir):
    """Results of any run folder. A run picked here has its measured rates; for a run imported or combined, the
    rates are estimated from the picks: every station-day with a pick from any picker of the run counts as a full
    day of data, for the days on which each picker has picks."""
    from pathlib import Path
    run_dir = Path(run_dir)
    master = run_dir / "all_picks.csv"
    if not master.exists():
        return None
    allp = pd.read_csv(master, dtype={"station": str, "trace_id": str})
    rates = run_dir / "rates_per_day.csv"
    estimated = not (rates.exists() and rates.stat().st_size > 2)
    if not estimated:
        rows = pd.read_csv(rates).to_dict("records")
        for r in rows:
            if isinstance(r.get("picks_per_day"), float) and r["picks_per_day"] != r["picks_per_day"]:
                r["picks_per_day"] = ""
    else:
        rows = []
        if len(allp):
            day = pd.to_datetime(allp["time_UTC"], utc=True, format="mixed").dt.strftime("%Y-%m-%d")
            d = allp[["model", "station", "phase"]].assign(day=day.values)
            present = d[["station", "day"]].drop_duplicates()
            counts = d.groupby(["model", "station", "day", "phase"]).size().unstack(fill_value=0)
            for m, days in d.groupby("model")["day"]:
                sd = present[present["day"].isin(set(days))]
                for st, dy in sd.itertuples(index=False):
                    c = counts.loc[(m, st, dy)] if (m, st, dy) in counts.index else None
                    p = int(c.get("P", 0)) if c is not None else 0
                    s = int(c.get("S", 0)) if c is not None else 0
                    rows.append({"day": dy, "model": m, "station": st, "p_picks": p, "s_picks": s, "picks": p + s,
                                 "hours_of_data": 24.0, "picks_per_day": float(p + s), "verdict": verdict(p + s)[0]})
    return {"picks": allp, "rates": rows, "master": str(master), "tag": run_dir.name, "estimated_rates": estimated}


SUMMARY_VERSION = 1


def _summary_valid(run_dir):
    import json
    from pathlib import Path
    run_dir = Path(run_dir)
    cache, master = run_dir / "pick_summary.json", run_dir / "all_picks.csv"
    if not (cache.exists() and master.exists()):
        return None
    try:
        d = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    st = master.stat()
    ok = (d.get("version") == SUMMARY_VERSION and d.get("source_size") == st.st_size
          and abs(d.get("source_mtime", 0) - st.st_mtime) < 1e-3)
    return d if ok else None


def run_summary(run_dir, progress=None, stop=None):
    """Counts that describe a run without holding its picks, saved as pick_summary.json in the run folder and made
    again when all_picks.csv changes: picks per picker, station, day and phase; a histogram of pick probability per
    picker and phase in steps of 0.01 (for the threshold sweep); and the per-day rates (measured for a run picked
    here, estimated for one imported or combined: every station-day with a pick of any picker counts as a full day,
    on the days each picker has picks)."""
    import json
    from pathlib import Path
    import numpy as np
    run_dir = Path(run_dir)
    have = _summary_valid(run_dir)
    if have is not None:
        return have
    master = run_dir / "all_picks.csv"
    st = master.stat()
    parts, hist, total = [], {}, 0
    for ch in pd.read_csv(master, usecols=["model", "station", "phase", "time_UTC", "confidence"],
                          dtype={"model": str, "station": str, "phase": str, "time_UTC": str}, chunksize=1_000_000):
        if stop is not None and stop.is_set():
            return None
        ch["day"] = ch["time_UTC"].str.slice(0, 10)
        parts.append(ch.groupby(["model", "station", "day", "phase"]).size())
        b = np.clip(np.floor(pd.to_numeric(ch["confidence"], errors="coerce").fillna(0).to_numpy() * 100), 0, 100).astype(int)
        for (m, ph), idx in ch.groupby(["model", "phase"]).indices.items():
            key = f"{m}|{ph}"
            h = np.bincount(b[idx], minlength=101)
            hist[key] = (np.asarray(hist[key]) + h).tolist() if key in hist else h.tolist()
        total += len(ch)
        if progress:
            progress({"text": f"Counting {run_dir.name}: {total:,} picks"})
    if parts:
        c = pd.concat(parts).groupby(level=[0, 1, 2, 3]).sum().rename("n").reset_index()
    else:
        c = pd.DataFrame(columns=["model", "station", "day", "phase", "n"])
    rates_f = run_dir / "rates_per_day.csv"
    estimated = not (rates_f.exists() and rates_f.stat().st_size > 2)
    if not estimated:
        rates = pd.read_csv(rates_f).to_dict("records")
        for r in rates:
            if isinstance(r.get("picks_per_day"), float) and r["picks_per_day"] != r["picks_per_day"]:
                r["picks_per_day"] = ""
    else:
        rates = []
        if len(c):
            wide = c.pivot_table(index=["model", "station", "day"], columns="phase", values="n", aggfunc="sum",
                                 fill_value=0).reset_index()
            for col in ("P", "S"):
                if col not in wide:
                    wide[col] = 0
            present = c[["station", "day"]].drop_duplicates()
            for m, days in c.groupby("model")["day"]:
                sd = present[present["day"].isin(set(days))].assign(model=m)
                sd = sd.merge(wide[wide["model"] == m], on=["model", "station", "day"], how="left").fillna({"P": 0, "S": 0})
                for row in sd.itertuples(index=False):
                    p_, s_ = int(row.P), int(row.S)
                    rates.append({"day": row.day, "model": m, "station": row.station, "p_picks": p_, "s_picks": s_,
                                  "picks": p_ + s_, "hours_of_data": 24.0, "picks_per_day": float(p_ + s_),
                                  "verdict": verdict(p_ + s_)[0]})
    out = {"version": SUMMARY_VERSION, "source_size": st.st_size, "source_mtime": st.st_mtime, "picks": total,
           "estimated": estimated, "counts": c[["model", "station", "day", "phase", "n"]].astype(
               {"n": int}).values.tolist(), "hist": hist, "rates": rates}
    try:
        (run_dir / "pick_summary.json").write_text(json.dumps(out), encoding="utf-8")
    except OSError:
        pass                                             # a read-only run folder: counted again next time
    return out


def run_models(run_dir):
    """The pickers of a run, without reading all its picks when a record says which they are."""
    import json
    from pathlib import Path
    run_dir = Path(run_dir)
    d = _summary_valid(run_dir)
    if d is not None:
        return sorted({k.split("|")[0] for k in d["hist"]})
    imp = run_dir / "import.json"
    if imp.exists():
        try:
            return sorted(v["name"] for v in json.loads(imp.read_text(encoding="utf-8"))["pickers"].values())
        except (OSError, ValueError, KeyError):
            pass
    rates = run_dir / "rates_per_day.csv"
    if rates.exists() and rates.stat().st_size > 2:
        try:
            return sorted(pd.read_csv(rates, usecols=["model"])["model"].dropna().unique())
        except (OSError, ValueError, KeyError):
            pass
    try:
        return sorted(pd.read_csv(run_dir / "all_picks.csv", usecols=["model"], nrows=300_000)["model"].dropna().unique())
    except (OSError, ValueError, KeyError):
        return []


def summary_sweep(summary, models=None, start=None, stop=0.95, step=0.05):
    """The threshold sweep from a run summary: picks surviving each threshold, per picker and phase."""
    rows = []
    for key, h in summary["hist"].items():
        m, ph = key.split("|")
        if models is not None and m not in models:
            continue
        lo = start if start is not None else max(0.05, (next((i for i, v in enumerate(h) if v), 0) // 5) * 0.05)
        t = lo
        while t <= stop + 1e-9:
            rows.append({"threshold": round(t, 2), "model": m, "phase": ph, "picks": int(sum(h[int(round(t * 100)):]))})
            t += step
    return pd.DataFrame(rows)


def summarise_days(rows):
    """Across days: per model and station, the median picks per day."""
    if not rows:
        return [], {}
    df = pd.DataFrame(rows)
    df = df[df["picks_per_day"] != ""].copy()
    if not len(df):
        return [], {}
    df["picks_per_day"] = df["picks_per_day"].astype(float)
    per = (df.groupby(["model", "station"])
             .agg(days=("day", "nunique"), picks=("picks", "sum"), picks_per_day=("picks_per_day", "median"))
             .reset_index())
    per["verdict"] = [verdict(r)[0] for r in per["picks_per_day"]]
    out = per.to_dict("records")
    return out, headlines([{**r, "picks_per_day": r["picks_per_day"]} for r in out])


def days_between(span):
    if not span:
        return 0
    a = datetime.fromtimestamp(span[0], tz=timezone.utc).date()
    b = datetime.fromtimestamp(span[1] - 1, tz=timezone.utc).date()
    return (b - a).days + 1


__all__ = ["PickSettings", "PickRun", "measure_speed", "estimate_text", "device_info", "device_text",
           "verdict", "rate_table", "headlines", "threshold_sweep", "prepared_sets", "prepared_units",
           "load_result", "summarise_days", "days_between", "model_label", "KNOWN_WEIGHTS", "PICKERS",
           "MULTISTATION", "run_model", "DEFAULT_THRESH", "thresholds", "read_prepared",
           "files_for", "read_window", "date", "timedelta"]


def combine_runs(project, runs, join=False):
    """One set of picks from several finished runs; nothing is picked again and the runs are not changed.

    join False: a picker in more than one run keeps its name in the first and gets a number in the others
    (PhaseNet_2), so the runs can be compared. join True: the same picker in several runs (spellings such as
    VolPick_EQTransformer and VolPick-EQT count as the same) becomes one picker, for runs that cover different days:
    every part is cut to the highest of the parts' thresholds, so all days are alike, and a day already covered by
    an earlier run in the list is taken from that run only. Returns the combined pick file."""
    if join:
        return _join_runs(project, runs)
    import json
    d = project.dir / "02_picks"
    out = d / ("Combined_" + "_and_".join(runs))
    frames, seen, renamed, cover = [], set(), {}, {}
    for k, r in enumerate(runs, 1):
        p = pd.read_csv(d / r / "all_picks.csv", dtype={"station": str, "trace_id": str})
        mapping = {}
        for m in sorted(p["model"].dropna().unique()):
            new = m if m not in seen else f"{m}_{k}"
            mapping[m] = new
            seen.add(new)
            if new != m:
                renamed[f"{m} ({r})"] = new
        p["model"] = p["model"].map(mapping)
        t = pd.to_datetime(p["time_UTC"], utc=True, format="mixed") if len(p) else pd.Series(dtype="datetime64[ns, UTC]")
        cover[r] = {"first_day": t.min().strftime("%Y-%m-%d") if len(t) else "",
                    "last_day": t.max().strftime("%Y-%m-%d") if len(t) else "", "picks": int(len(p)),
                    "pickers": [mapping[m] for m in sorted(mapping)]}
        frames.append(p)
    out.mkdir(parents=True, exist_ok=True)
    allp = pd.concat(frames, ignore_index=True).sort_values("time_UTC")
    allp.to_csv(out / "all_picks.csv", index=False)
    (out / "combined.json").write_text(json.dumps({"runs": list(runs), "renamed": renamed, "covers": cover},
                                                  indent=1), encoding="utf-8")
    lines = [f"# {out.name}", "", "The picks of these runs together; nothing was picked again and the runs are not "
             "changed. Built again by itself whenever one of the runs changes.", ""]
    lines += [f"- {r}: {c['first_day']} to {c['last_day']}, {c['picks']:,} picks, pickers {', '.join(c['pickers'])}"
              for r, c in cover.items()]
    if renamed:
        lines += ["", "A picker in more than one run is numbered in the later runs:"] + \
                 [f"- {a} is {b}" for a, b in renamed.items()]
    (out / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out / "all_picks.csv"


def _join_runs(project, runs):
    import json
    d = project.dir / "02_picks"
    out = d / ("Joined_" + "_and_".join(runs))
    parts = []
    for r in runs:
        p = pd.read_csv(d / r / "all_picks.csv", dtype={"station": str, "trace_id": str})
        p["day"] = pd.to_datetime(p["time_UTC"], utc=True, format="mixed").dt.strftime("%Y-%m-%d")
        p["key"] = p["model"].map(picker_key)
        picked_here = (d / r / "rates_per_day.csv").exists()
        parts.append((r, p, picked_here))
    names = {}
    for r, p, here in sorted(parts, key=lambda x: not x[2]):     # a name the program uses wins
        for m in p["model"].unique():
            names.setdefault(picker_key(m), m)
    frames, joined = [], {}
    for key, name in names.items():
        pieces = [(r, p[p["key"] == key]) for r, p, _ in parts if (p["key"] == key).any()]
        thr = max(float(x["confidence"].min()) for _, x in pieces)
        taken, info = set(), []
        for r, x in pieces:
            own = sorted(set(x["day"]))
            overlap = [dy for dy in own if dy in taken]
            keep = x[(~x["day"].isin(taken)) & (x["confidence"] >= thr)].copy()
            keep["model"] = name
            frames.append(keep)
            info.append({"run": r, "name_there": str(x["model"].iloc[0]), "threshold_there": round(float(x["confidence"].min()), 4),
                         "days": len(own), "first_day": own[0], "last_day": own[-1], "days_left_to_an_earlier_run": overlap,
                         "picks_kept": int(len(keep))})
            taken.update(own)
        joined[name] = {"threshold": round(thr, 4), "days": len(taken), "parts": info}
    out.mkdir(parents=True, exist_ok=True)
    allp = pd.concat(frames, ignore_index=True).drop(columns=["day", "key"]).sort_values("time_UTC")
    allp.to_csv(out / "all_picks.csv", index=False)
    (out / "combined.json").write_text(json.dumps({"runs": list(runs), "join": True, "joined": joined}, indent=1),
                                      encoding="utf-8")
    lines = [f"# {out.name}", "", "The same pickers from several runs joined into one, for runs covering different "
             "days; nothing was picked again and the runs are not changed. Built again by itself whenever one of the "
             "runs changes.", ""]
    for name, j in joined.items():
        lines.append(f"- {name}: threshold {j['threshold']:g} for every day (the highest of its parts), {j['days']} days")
        for q in j["parts"]:
            extra = (f"; {len(q['days_left_to_an_earlier_run'])} day(s) already covered by an earlier run were taken "
                     f"from that run") if q["days_left_to_an_earlier_run"] else ""
            lines.append(f"  - from {q['run']} (as {q['name_there']}, threshold {q['threshold_there']:g}): "
                         f"{q['first_day']} to {q['last_day']}, {q['days']} days, {q['picks_kept']:,} picks kept{extra}")
    (out / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out / "all_picks.csv"


def run_days(run_dir):
    """{picker: set of days with picks} from the run's records, reading its picks only when there is no record."""
    import json
    from pathlib import Path
    run_dir = Path(run_dir)
    d = _summary_valid(run_dir)
    out = {}
    if d is not None:
        for m, _st, day, _ph, _n in d["counts"]:
            out.setdefault(m, set()).add(day)
        return out
    rates = run_dir / "rates_per_day.csv"
    if rates.exists() and rates.stat().st_size > 2:
        r = pd.read_csv(rates, usecols=["model", "day"], dtype=str)
        for m, g in r.groupby("model"):
            out[m] = set(g["day"])
        return out
    imp = run_dir / "import.json"
    if imp.exists():
        try:
            for v in json.loads(imp.read_text(encoding="utf-8"))["pickers"].values():
                out[v["name"]] = set(v["covered_days"])
            return out
        except (OSError, ValueError, KeyError):
            out = {}
    for ch in pd.read_csv(run_dir / "all_picks.csv", usecols=["model", "time_UTC"], dtype=str, chunksize=1_000_000):
        ch["day"] = ch["time_UTC"].str.slice(0, 10)
        for m, g in ch.groupby("model"):
            out.setdefault(m, set()).update(g["day"].unique())
    return out


def suggest_decisions(project, runs, days=None):
    """For every picker in the chosen runs: copied (one run), joined (several runs, different days) or kept apart
    (several runs, mostly the same days), with the reason in words. days: {run: run_days(run)} if already known."""
    d = project.dir / "02_picks"
    days = days or {r: run_days(d / r) for r in runs}
    by_key = {}
    for r in runs:
        for m, ds in days[r].items():
            by_key.setdefault(picker_key(m), []).append((r, m, ds))
    out = {}
    for key, parts in by_key.items():
        here = [m for r, m, _ds in parts if (d / r / "rates_per_day.csv").exists()]
        name = here[0] if here else parts[0][1]             # the spelling this program uses, as combining does
        if len(parts) == 1:
            out[key] = {"name": name, "decision": "single", "why": "one run only: copied as it is", "parts": parts}
            continue
        seen, overlap = set(), 0
        for _r, _m, ds in parts:
            overlap += len(ds & seen)
            seen |= ds
        small = min(len(ds) for _r, _m, ds in parts) or 1
        if overlap <= 0.1 * small:
            why = f"found in {len(parts)} runs on different days: joined into one picker, {len(seen)} days"
            out[key] = {"name": name, "decision": "join", "why": why, "parts": parts}
        else:
            why = f"found in {len(parts)} runs on the same days ({overlap} shared): kept apart, to compare them"
            out[key] = {"name": name, "decision": "apart", "why": why, "parts": parts}
    return out


def combine_named(project, runs, name, decisions=None, out_dir=None):
    """Combine runs under a name of your choice, deciding for each picker found in several runs whether to join it
    (runs covering different days: one picker, cut to the highest of the parts' thresholds, a day in two runs taken
    from the run listed first) or keep it apart (numbered in the later runs: PhaseNet_2). decisions: {picker key:
    "join" or "apart"}; missing keys follow suggest_decisions. Returns the combined pick file."""
    import json
    from pathlib import Path
    d = project.dir / "02_picks"
    clean = "".join("_" if c in '\\/:*?"<>|' else c for c in " ".join(str(name).split())).strip()
    if not clean:
        raise ValueError("Give the combined run a name.")
    out = Path(out_dir) if out_dir else d / clean
    if out_dir is None and out.exists():
        raise FileExistsError(f"A run called {clean} already exists; choose another name.")
    plan = {k: v["decision"] for k, v in suggest_decisions(project, runs).items()}
    plan.update(decisions or {})
    parts = []
    for r in runs:
        p = pd.read_csv(d / r / "all_picks.csv", dtype={"station": str, "trace_id": str})
        p["day"] = p["time_UTC"].astype(str).str.slice(0, 10)
        p["key"] = p["model"].map(picker_key)
        parts.append((r, p, (d / r / "rates_per_day.csv").exists()))
    names = {}
    for r, p, here in sorted(parts, key=lambda x: not x[2]):
        for m in p["model"].unique():
            names.setdefault(picker_key(m), m)
    frames, record = [], {}
    for key, cname in names.items():
        pieces = [(i, r, p[p["key"] == key]) for i, (r, p, _) in enumerate(parts, 1) if (p["key"] == key).any()]
        if len(pieces) == 1 or plan.get(key) == "single":
            i, r, x = pieces[0]
            frames.append(x)
            record[cname] = {"decision": "copied", "runs": [r]}
        elif plan.get(key) == "join":
            thr = max(float(x["confidence"].min()) for _, _, x in pieces)
            taken, info = set(), []
            for _i, r, x in pieces:
                own = sorted(set(x["day"]))
                keep = x[(~x["day"].isin(taken)) & (x["confidence"] >= thr)].copy()
                keep["model"] = cname
                frames.append(keep)
                info.append({"run": r, "first_day": own[0], "last_day": own[-1], "days": len(own),
                             "days_left_to_an_earlier_run": [dy for dy in own if dy in taken], "picks_kept": int(len(keep))})
                taken.update(own)
            record[cname] = {"decision": "joined", "threshold": round(thr, 4), "days": len(taken), "parts": info}
        else:
            names_out = []
            for n, (i, r, x) in enumerate(pieces):
                x = x.copy()
                if n:
                    x["model"] = x["model"] + f"_{i}"
                frames.append(x)
                names_out.append(f"{x['model'].iloc[0]} from {r}")
            record[cname] = {"decision": "kept apart", "as": names_out}
    out.mkdir(parents=True, exist_ok=True)
    allp = pd.concat(frames, ignore_index=True).drop(columns=["day", "key"]).sort_values("time_UTC")
    allp.to_csv(out / "all_picks.csv", index=False)
    (out / "combined.json").write_text(json.dumps({"runs": list(runs), "label": " ".join(str(name).split()),
                                                   "decisions": plan, "record": record}, indent=1), encoding="utf-8")
    (out / "run_label.txt").write_text(" ".join(str(name).split()), encoding="utf-8")
    lines = [f"# {' '.join(str(name).split())}", "", "Picks of these runs together; nothing was picked again and the "
             "runs are not changed. Built again by itself whenever one of the runs changes.", "",
             "Runs: " + ", ".join(runs), ""]
    for m, rec in record.items():
        if rec["decision"] == "joined":
            lines.append(f"- {m}: joined, threshold {rec['threshold']:g} for every day, {rec['days']} days")
            lines += [f"  - from {q['run']}: {q['first_day']} to {q['last_day']}, {q['days']} days, "
                      f"{q['picks_kept']:,} picks kept" for q in rec["parts"]]
        elif rec["decision"] == "kept apart":
            lines.append(f"- {m}: kept apart, as " + "; ".join(rec["as"]))
        else:
            lines.append(f"- {m}: copied from {rec['runs'][0]}")
    (out / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out / "all_picks.csv"


def refresh_combined(project):
    """Build a combined run again when one of its runs has changed (for example a run that picked more hours)."""
    import json
    for f in (project.dir / "02_picks").glob("*/combined.json"):
        try:
            runs = json.loads(f.read_text(encoding="utf-8"))["runs"]
            mine = f.parent / "all_picks.csv"
            srcs = [project.dir / "02_picks" / r / "all_picks.csv" for r in runs]
            if all(p.exists() for p in srcs) and (not mine.exists() or
                                                   max(p.stat().st_mtime for p in srcs) > mine.stat().st_mtime):
                meta = json.loads(f.read_text(encoding="utf-8"))
                if "decisions" in meta:
                    combine_named(project, runs, meta.get("label") or f.parent.name, meta["decisions"], out_dir=f.parent)
                else:
                    combine_runs(project, runs, join=bool(meta.get("join")))
        except (OSError, ValueError, KeyError):
            continue
