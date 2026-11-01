r"""Speed and correctness check for the inventory reader, to run on the real folder.

    python -m workbench.bench "D:\path\to\raw"

1. Lists the folder, skipping _processing, _workbench and any folder whose name
   starts with _ or . (add more with --skip).
2. Reads every file the fast way with 8 threads, and times it against the
   2-minute target.
3. Picks a sample covering every naming pattern and every file layout, reads
   those files in full with ObsPy, and checks that the fast summary agrees with
   it channel by channel: same channels, same rates, same first and last sample.

Reads only. The report goes to logs/bench_<time>.txt in the results folder.

Disk caching matters. The honest timing is the first run after a restart, or
after enough other disk activity to push these files out of memory.
"""

import argparse
import random
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from .fastmseed import LAYOUT_FULL, MIDDLE_PROBES, summarise_full
from .names import name_shape
from .project import software_versions, workbench_dir_for
from .scan import DEFAULT_WORKERS, list_files, read_files

TARGET_S = 120.0


def human(n):
    size = float(n)
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:,.0f} {unit}" if unit == "bytes" else f"{size:,.1f} {unit}"
        size /= 1024
    return f"{size:,.2f} TB"


def pick_sample(rows_by_file, n, seed=0):
    groups = defaultdict(list)
    for rel, rows in rows_by_file.items():
        layout = rows[0]["layout"]
        if layout == LAYOUT_FULL:
            continue
        groups[(name_shape(Path(rel).name), layout)].append(rel)
    rng = random.Random(seed)
    for g in groups.values():
        rng.shuffle(g)
    sample, k = [], 0
    while len(sample) < n and any(len(g) > k for g in groups.values()):
        for key in sorted(groups):
            if k < len(groups[key]) and len(sample) < n:
                sample.append(groups[key][k])
        k += 1
    return sample, sorted(groups)


def compare(fast_rows, ref):
    a = {(r["network"], r["station"], r["location"], r["channel"], r["sample_rate"]):
         (r["start_ts"], r["end_ts"]) for r in fast_rows}
    b = {(t["network"], t["station"], t["location"], t["channel"], t["rate"]):
         (float(t["start"].timestamp), float(t["end"].timestamp)) for t in ref["traces"]}
    problems = []
    for k in sorted(set(a) | set(b)):
        name = ".".join(k[:4]) + f" @ {k[4]:g} Hz"
        if k not in a:
            problems.append(f"{name}: in the full read, missed by the fast read")
        elif k not in b:
            problems.append(f"{name}: found by the fast read, not in the full read")
        else:
            ds, de = a[k][0] - b[k][0], a[k][1] - b[k][1]
            if abs(ds) > 1e-6 or abs(de) > 1e-6:
                problems.append(f"{name}: start differs by {ds:+.6f} s, end by {de:+.6f} s")
    return problems


def run_bench(data_dir, workers=DEFAULT_WORKERS, probes=MIDDLE_PROBES, verify=40, skip=(),
              keep_prefixed=False, out=print, progress=None, stop=None, results_dir=None):
    """Time the fast inventory and cross-check it. Returns (report text, report path)."""
    major, minor = sys.version_info[:2]
    data_dir = Path(data_dir).resolve()
    out_dir = (Path(results_dir) if results_dir else workbench_dir_for(data_dir)) / "logs"
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = []

    def say(text=""):
        out(text)
        lines.append(text)

    say("CATALOGUE WORKBENCH: INVENTORY BENCHMARK")
    say(f"Folder: {data_dir}")
    say(f"Run: {datetime.now():%Y-%m-%d %H:%M}   " + "   ".join(
        f"{k} {v}" for k, v in software_versions().items() if k != "platform"))
    say(f"Workers: {workers}   middle probes per file: {probes}")
    if (major, minor) != (3, 11):
        say(f"Note: Python {major}.{minor}. The workbench is specified for 3.11.")
    say()

    t0 = time.monotonic()
    files, documents, skipped, errors = list_files(data_dir, skip, not keep_prefixed)
    listing = time.monotonic() - t0
    total_bytes = sum(s for _, s, _ in files)
    say(f"1. LISTING took {listing:.1f} s")
    say(f"   {len(files):,} files to read, {human(total_bytes)}")
    say(f"   {len(documents):,} documents and images not read")
    say(f"   Skipped folders: {', '.join(skipped) if skipped else 'none'}")
    if errors:
        say(f"   {len(errors)} folders or files could not be listed, first: {errors[0]}")
    say()

    def read_progress(done, total, elapsed):
        if progress:
            progress(("Reading headers", done, total))

    t1 = time.monotonic()
    rows, bad, _ = read_files(data_dir, files, workers, probes, read_progress, stop)
    reading = time.monotonic() - t1
    rows_by_file = defaultdict(list)
    for r in rows:
        rows_by_file[r["path"]].append(r)
    layouts = Counter(v[0]["layout"] for v in rows_by_file.values())
    slow_reasons = Counter(v[0]["note"] for v in rows_by_file.values() if v[0]["layout"] == LAYOUT_FULL)
    touched = sum((v[0]["records_read"] or 0) * (v[0]["record_length"] or 0)
                  for v in rows_by_file.values() if v[0]["layout"] != LAYOUT_FULL)
    total = listing + reading
    say(f"2. READING took {reading:.1f} s, {len(files) / reading if reading else 0:,.0f} files/s")
    say(f"   Listing plus reading: {total:.1f} s. Target {TARGET_S:.0f} s: "
        f"{'MET' if total <= TARGET_S else 'NOT MET'}")
    say(f"   Bytes read by the fast path: about {human(touched)} of {human(total_bytes)}")
    say("   How files were read:")
    for k, v in layouts.most_common():
        say(f"     {v:>6,}  {k}")
    if slow_reasons:
        say("   Why some files needed a full read:")
        for k, v in slow_reasons.most_common():
            say(f"     {v:>6,}  {k}")
    say(f"   Unreadable: {len(bad):,}")
    for b in bad[:10]:
        say(f"     {b['path']}: {b['error']}")
    say()

    sample, groups = pick_sample(rows_by_file, verify)
    say(f"3. CROSS-CHECK against a full ObsPy read: {len(sample)} files from "
        f"{len(groups)} name-pattern and layout groups")
    for g in groups:
        say(f"     group: shape {g[0]}, {g[1]}")
    failures, t2 = [], time.monotonic()
    for i, rel in enumerate(sample, 1):
        if stop is not None and stop.is_set():
            say("   Stopped before the cross-check finished.")
            break
        if progress:
            progress(("Cross-checking", i, len(sample)))
        try:
            ref = summarise_full(data_dir / rel)
        except Exception as exc:
            failures.append((rel, [f"full read failed: {type(exc).__name__}: {exc}"]))
            continue
        problems = compare(rows_by_file[rel], ref)
        if problems:
            failures.append((rel, problems))
    full_time = time.monotonic() - t2
    if sample:
        per_file = full_time / len(sample)
        say(f"   A full read took {per_file:.2f} s per file here, so reading every file in "
            f"full would take about {per_file * len(files) / 60:,.0f} minutes.")
    if failures:
        say(f"   DISAGREEMENTS in {len(failures)} of {len(sample)} files. The fast "
            f"inventory may be incomplete until these files are examined:")
        for rel, problems in failures[:20]:
            say(f"     {rel}")
            for p in problems[:6]:
                say(f"       {p}")
    else:
        say(f"   The fast read agreed with the full read on every channel of all "
            f"{len(sample)} files.")
    say()
    say("Gaps inside a file are not seen by the fast read; start and end are the envelope.")
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report = out_dir / f"bench_{stamp}.txt"
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return "\n".join(lines), report


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("data_dir")
    ap.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    ap.add_argument("--probes", type=int, default=MIDDLE_PROBES,
                    help="records sampled from the middle of each file (default 3)")
    ap.add_argument("--verify", type=int, default=40,
                    help="files to cross-check with a full ObsPy read (default 40)")
    ap.add_argument("--skip", nargs="*", default=[], help="more folder names to skip")
    ap.add_argument("--keep-prefixed", action="store_true",
                    help="do not skip folders whose names start with _ or .")
    a = ap.parse_args()
    if sys.version_info[:2] >= (3, 14):
        sys.exit("Python 3.14 found. ObsPy's MiniSEED reader crashes on it. Use Python 3.11.")

    def progress(info):
        stage, done, total = info
        print(f"\r   {stage}: {done:,}/{total:,}   ", end="", flush=True)

    _, report = run_bench(a.data_dir, a.workers, a.probes, a.verify, a.skip, a.keep_prefixed,
                          out=print, progress=progress)
    print(f"\nReport written to {report}")


if __name__ == "__main__":
    main()
