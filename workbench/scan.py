"""Building the inventory: walk the folder, reuse the cache, read what changed.

The cache is per file. A file is read again only if its size or modification
time has changed, so a second launch reads nothing, and adding a day of data
reads only that day.
"""

import json
import os
import threading
import time
import warnings
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from . import __version__
from .fastmseed import (LAYOUT_FULL, MIDDLE_PROBES, NeedsFullRead, NotMiniSEED, summarise_fast,
                        summarise_heavy)

READER_VERSION = 3   # 3: every cache made by 0.4 and earlier is read once more
DEFAULT_WORKERS = 8

# Never source data, whatever the settings say.
ALWAYS_SKIP = {"_processing", "_workbench", "$RECYCLE.BIN", "System Volume Information"}

# Files with these endings are documents or images, not waveforms. They are
# counted and listed, but not read and not flagged as unreadable.
DOCUMENT_SUFFIXES = {
    ".txt", ".csv", ".tsv", ".xlsx", ".xls", ".ods", ".pdf", ".doc", ".docx", ".md",
    ".json", ".xml", ".kml", ".kmz", ".png", ".jpg", ".jpeg", ".gif", ".zip", ".7z",
    ".ini", ".db", ".py", ".ipynb", ".html", ".htm", ".log",
}

INVENTORY_COLUMNS = [
    "path", "network", "station", "location", "channel", "sample_rate",
    "start", "end", "start_ts", "end_ts", "span_samples", "file_size", "file_mtime_ns",
    "layout", "records_read", "record_length", "encoding", "timing_quality",
    "clock_flags", "note",
]
CODE_COLUMNS = ["path", "network", "station", "location", "channel", "start", "end",
                "layout", "note"]


# ---------------------------------------------------------------- walking

def should_skip_folder(name, extra_skip, skip_prefixed):
    if name in ALWAYS_SKIP or name in extra_skip:
        return True
    return skip_prefixed and name[:1] in ("_", ".")


def list_files(data_dir, extra_skip=(), skip_prefixed=True):
    """Return (files, documents, skipped_folders, errors).

    files and documents are lists of (relative path, size, mtime_ns).
    """
    data_dir = Path(data_dir)
    extra_skip = set(extra_skip)
    files, documents, skipped, errors = [], [], [], []
    stack = [data_dir]
    while stack:
        folder = stack.pop()
        try:
            with os.scandir(folder) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError as exc:
            errors.append(f"{folder}: {exc}")
            continue
        for e in entries:
            try:
                rel = Path(e.path).relative_to(data_dir).as_posix()
                if e.is_dir(follow_symlinks=False):
                    if should_skip_folder(e.name, extra_skip, skip_prefixed) \
                            or os.path.exists(os.path.join(e.path, "project.json")):   # a results folder
                        skipped.append(rel)
                    else:
                        stack.append(Path(e.path))
                elif e.is_file():           # a link to a file is followed; links to folders are not (loops)
                    if e.name.startswith(".") or e.name.startswith("~$") \
                            or e.name in ("Thumbs.db", "desktop.ini"):
                        continue
                    st = e.stat()
                    entry = (rel, st.st_size, st.st_mtime_ns)
                    if Path(e.name).suffix.lower() in DOCUMENT_SUFFIXES:
                        documents.append(entry)
                    else:
                        files.append(entry)
            except OSError as exc:
                errors.append(f"{e.path}: {exc}")
    files.sort()
    documents.sort()
    skipped.sort()
    return files, documents, skipped, errors


# ---------------------------------------------------------------- reading

def _rows_for(rel, size, mtime, summary):
    rows = []
    for t in summary["traces"]:
        start, end, rate = t["start"], t["end"], t["rate"]
        span = int(round((end - start) * rate)) + 1 if rate > 0 else 1
        rows.append({
            "path": rel, "network": t["network"], "station": t["station"],
            "location": t["location"], "channel": t["channel"], "sample_rate": rate,
            "start": str(start), "end": str(end),
            "start_ts": float(start.timestamp), "end_ts": float(end.timestamp),
            "span_samples": span, "file_size": size, "file_mtime_ns": mtime,
            "layout": summary["layout"], "records_read": summary["records_read"],
            "record_length": summary["record_length"], "encoding": summary["encoding"],
            "timing_quality": summary["timing_quality"],
            "clock_flags": summary["clock_flags"], "note": summary["note"],
        })
    return rows


def read_quick(data_dir, rel, size, mtime, middle_probes=MIDDLE_PROBES):
    """Return (rows, error, needs_heavy). needs_heavy holds the reason when the quick read declined."""
    try:
        summary = summarise_fast(Path(data_dir) / rel, middle_probes)
    except NotMiniSEED as exc:
        return [], str(exc), None
    except NeedsFullRead as exc:
        return [], None, str(exc)
    except Exception as exc:
        return [], None, f"{type(exc).__name__}: {exc}"
    if not summary["traces"]:
        return [], "file holds no data records", None
    return _rows_for(rel, size, mtime, summary), None, None


def read_heavy(data_dir, rel, size, mtime, reason):
    try:
        summary = summarise_heavy(Path(data_dir) / rel, reason)
    except NotMiniSEED as exc:
        return [], str(exc)
    except Exception as exc:
        return [], f"{type(exc).__name__}: {exc}"
    if not summary["traces"]:
        return [], "file holds no data records"
    return _rows_for(rel, size, mtime, summary), None


def read_one_file(data_dir, rel, size, mtime, middle_probes=MIDDLE_PROBES):
    rows, error, heavy = read_quick(data_dir, rel, size, mtime, middle_probes)
    if heavy is not None:
        return read_heavy(data_dir, rel, size, mtime, heavy)
    return rows, error


HEAVY_WORKERS = 1   # files that need every header read go one at a time: one disk, read in order


def read_files(data_dir, entries, workers=DEFAULT_WORKERS, middle_probes=MIDDLE_PROBES,
               progress=None, stop=None):
    """Read many files. Returns (rows, unreadable, stopped).

    Quick reads run in parallel. Files the quick read cannot settle (merged many-station
    files, stray bytes) are then read one at a time, so a single disk is read in order
    rather than in eight places at once, and Stop never waits on more than one file.
    """
    warnings.filterwarnings("ignore", module=r"obspy\.io\.mseed")
    rows, unreadable, heavy = [], [], []
    stop = stop or threading.Event()
    total = len(entries)
    done = 0
    t0 = time.monotonic()
    ex = ThreadPoolExecutor(max_workers=workers)
    futures = {ex.submit(read_quick, data_dir, rel, size, mtime, middle_probes): (rel, size, mtime)
               for rel, size, mtime in entries}
    try:
        for fut in as_completed(futures):
            rel, size, mtime = futures[fut]
            file_rows, error, needs = fut.result()
            if needs is not None:
                heavy.append((rel, size, mtime, needs))
                continue
            if error:
                unreadable.append({"path": rel, "file_size": size, "file_mtime_ns": mtime, "error": error})
            else:
                rows.extend(file_rows)
            done += 1
            if progress:
                progress(done, total, time.monotonic() - t0)
            if stop.is_set():
                return rows, unreadable, True
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
    for rel, size, mtime, reason in sorted(heavy):
        if stop.is_set():
            return rows, unreadable, True
        file_rows, error = read_heavy(data_dir, rel, size, mtime, reason)
        if error:
            unreadable.append({"path": rel, "file_size": size, "file_mtime_ns": mtime, "error": error})
        else:
            rows.extend(file_rows)
        done += 1
        if progress:
            progress(done, total, time.monotonic() - t0)
    return rows, unreadable, False


# ---------------------------------------------------------------- cache

class Paths:
    def __init__(self, workbench_dir):
        self.root = Path(workbench_dir)
        self.inventory = self.root / "inventory.csv"
        self.unreadable = self.root / "inventory_unreadable.csv"
        self.meta = self.root / "inventory_meta.json"


def load_inventory(paths):
    if not (paths.inventory.exists() and paths.meta.exists()):
        return None, None, None
    try:
        meta = json.loads(paths.meta.read_text(encoding="utf-8"))
        if meta.get("reader_version") != READER_VERSION:
            return None, None, None
        inv = pd.read_csv(paths.inventory, dtype={c: str for c in CODE_COLUMNS},
                          keep_default_na=False, na_values=[])
        for c in ("timing_quality", "clock_flags", "records_read", "record_length", "encoding"):
            inv[c] = pd.to_numeric(inv[c], errors="coerce")
        if paths.unreadable.exists():
            bad = pd.read_csv(paths.unreadable, dtype={"path": str, "error": str},
                              keep_default_na=False, na_values=[])
        else:
            bad = pd.DataFrame(columns=["path", "file_size", "file_mtime_ns", "error"])
        return inv, bad, meta
    except Exception:
        return None, None, None


def saved_inventory_result(workbench_dir):
    """The inventory as last saved in the results folder, in the form build_inventory returns, for opening a project
    without its data folder (results only). Raises ValueError when no usable inventory was saved."""
    inv, bad, meta = load_inventory(Paths(workbench_dir))
    if inv is None:
        raise ValueError("No saved list of the data files in this results folder; the data folder is needed once.")
    return {"inventory": inv, "unreadable": bad, "documents": [], "skipped_folders": [], "walk_errors": [],
            "complete": True, "stopped": False, "files_listed": int(inv["path"].nunique()) if len(inv) else 0,
            "files_read": 0, "headers_read": meta.get("headers_read", 0), "read_by": meta.get("read_by", {}),
            "files_reused": int(inv["path"].nunique()) if len(inv) else 0, "full_reads": 0, "listing_s": 0.0,
            "reading_s": 0.0, "saved_copy": True}


def save_inventory(paths, inv, bad, meta):
    paths.root.mkdir(parents=True, exist_ok=True)
    inv.to_csv(paths.inventory, index=False)
    bad.to_csv(paths.unreadable, index=False)
    paths.meta.write_text(json.dumps(meta, indent=2), encoding="utf-8")


def empty_inventory():
    return pd.DataFrame(columns=INVENTORY_COLUMNS)


def _same_content(data_dir, rel, rows):
    """A file whose size matches the cache but whose modification time does not, as after copying the data to
    another computer: unchanged when its first record still starts, and its last record still ends, a trace the
    cache recorded for it (same station and channel, within a sample and a half). A file that was really changed
    almost always changes size or one of its ends, and is read again in full."""
    from obspy.io.mseed.util import get_record_information
    path = Path(data_dir) / rel
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            first = get_record_information(f)
            reclen = int(first["record_length"])
            last = get_record_information(f, offset=size - reclen)
    except Exception:
        return False

    def matches(info, col):
        sta, cha = str(info.get("station", "")).strip(), str(info.get("channel", "")).strip()
        t = float((info["starttime"] if col == "start_ts" else info["endtime"]).timestamp)
        tol = 1.5 / max(float(info.get("samp_rate") or 1.0), 1e-3)
        return any(str(r.station) == sta and str(r.channel) == cha and abs(float(getattr(r, col)) - t) <= tol
                   for r in rows.itertuples(index=False))
    return matches(first, "start_ts") and matches(last, "end_ts")


def build_inventory(data_dir, workbench_dir, extra_skip=(), skip_prefixed=True,
                    rebuild=False, workers=DEFAULT_WORKERS, middle_probes=MIDDLE_PROBES,
                    progress=None, stop=None, status=None):
    """Walk, reuse the cache, read what changed, save. Returns a result dict."""
    t0 = time.monotonic()
    paths = Paths(workbench_dir)
    if status:
        status("Listing files")
    files, documents, skipped, errors = list_files(data_dir, extra_skip, skip_prefixed)
    listing_s = time.monotonic() - t0

    cached_inv, cached_bad, cached_meta = (None, None, None) if rebuild else load_inventory(paths)
    keep_rows, keep_bad, to_read = [], [], []
    if cached_inv is not None:
        seen = {}
        for rel, size, mtime in cached_inv[["path", "file_size", "file_mtime_ns"]] \
                .drop_duplicates("path").itertuples(index=False):
            seen[rel] = (int(size), int(mtime))
        for rel, size, mtime in cached_bad[["path", "file_size", "file_mtime_ns"]] \
                .itertuples(index=False):
            seen[rel] = (int(size), int(mtime))
        current = {rel: (size, mtime) for rel, size, mtime in files}
        unchanged = {rel for rel, sm in current.items() if seen.get(rel) == sm}
        # Same size, new modification time (copied to another computer, or touched): check the first record.
        touched = [rel for rel, (size, mtime) in current.items()
                   if rel not in unchanged and rel in seen and seen[rel][0] == size]
        if touched:
            if status:
                status(f"Checking {len(touched):,} files whose dates changed but whose size did not")
            by_path = dict(tuple(cached_inv[cached_inv["path"].isin(touched)].groupby("path")))
            confirmed = {rel for rel in touched if rel in by_path and _same_content(data_dir, rel, by_path[rel])}
            if confirmed:
                cached_inv = cached_inv.copy()
                new_mtime = cached_inv["path"].map({rel: current[rel][1] for rel in confirmed})
                cached_inv["file_mtime_ns"] = new_mtime.fillna(cached_inv["file_mtime_ns"]).astype("int64")
                unchanged |= confirmed
        to_read = [f for f in files if f[0] not in unchanged]
        keep_rows = cached_inv[cached_inv["path"].isin(unchanged)]
        keep_bad = cached_bad[cached_bad["path"].isin(unchanged)]
    else:
        to_read = list(files)

    if status:
        status(f"Reading headers of {len(to_read):,} files" if to_read
               else "Inventory is up to date")
    t1 = time.monotonic()
    rows, bad, stopped = read_files(data_dir, to_read, workers, middle_probes, progress, stop)
    reading_s = time.monotonic() - t1

    parts = [df for df in (keep_rows if isinstance(keep_rows, pd.DataFrame) else None,
                           pd.DataFrame(rows, columns=INVENTORY_COLUMNS) if rows else None)
             if df is not None and len(df)]
    inv = pd.concat(parts, ignore_index=True) if parts else empty_inventory()
    inv = inv.sort_values(["path", "channel"]).reset_index(drop=True)
    bad_parts = [df for df in (keep_bad if isinstance(keep_bad, pd.DataFrame) else None,
                               pd.DataFrame(bad) if bad else None)
                 if df is not None and len(df)]
    bad_df = pd.concat(bad_parts, ignore_index=True) if bad_parts else \
        pd.DataFrame(columns=["path", "file_size", "file_mtime_ns", "error"])

    read_paths = set(inv["path"]) | set(bad_df["path"])
    complete = not stopped and all(f[0] in read_paths for f in files)
    nothing_new = cached_meta is not None and not to_read
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    meta = {
        "reader_version": READER_VERSION, "workbench_version": __version__,
        "headers_read": (cached_meta.get("headers_read") or cached_meta.get("written")) if nothing_new else now,
        "read_by": (cached_meta.get("read_by") or cached_meta.get("workbench_version")) if nothing_new else __version__,
        "data_dir": str(data_dir), "skip_folders": sorted(set(extra_skip)),
        "skip_prefixed": skip_prefixed, "complete": complete,
        "written": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    save_inventory(paths, inv, bad_df, meta)
    full_reads = inv.loc[inv["layout"] == LAYOUT_FULL, "path"].nunique() if len(inv) else 0
    return {
        "inventory": inv, "unreadable": bad_df, "documents": documents,
        "skipped_folders": skipped, "walk_errors": errors, "complete": complete,
        "stopped": stopped, "files_listed": len(files), "files_read": len(to_read),
        "headers_read": meta["headers_read"], "read_by": meta["read_by"],
        "files_reused": len(files) - len(to_read), "full_reads": int(full_reads),
        "listing_s": listing_s, "reading_s": reading_s,
        "total_s": time.monotonic() - t0,
    }
