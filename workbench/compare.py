r"""Compare a prepared file with an existing reference file, channel by channel.

    python -m workbench.compare ours.mseed reference.mseed

Reads both files one hour at a time, so two 1.5 GB day files are never in memory
at once. For each channel it reports whether it is in both, how much time each
covers, whether the sample grids line up, and, where they do, how closely the
samples agree.

Channels are matched by station and channel code. Network and location codes
are compared but do not stop a match, because the reference may label them
differently.
"""

import argparse
import math
import sys
import warnings
from collections import defaultdict

import numpy as np

WINDOW_S = 3600.0


def _ids_and_span(read, path):
    st = read(str(path), format="MSEED", headonly=True)
    ids = defaultdict(lambda: [math.inf, -math.inf, set(), set()])
    for tr in st:
        k = (tr.stats.station, tr.stats.channel)
        v = ids[k]
        v[0] = min(v[0], tr.stats.starttime.timestamp)
        v[1] = max(v[1], tr.stats.endtime.timestamp)
        v[2].add(tr.stats.network)
        v[3].add(tr.stats.sampling_rate)
    return ids


def compare_files(ours, reference, progress=None, stop=None):
    from obspy import UTCDateTime, read
    warnings.filterwarnings("ignore")
    lines = [f"Ours:      {ours}", f"Reference: {reference}", ""]
    a_ids, b_ids = _ids_and_span(read, ours), _ids_and_span(read, reference)
    common = sorted(set(a_ids) & set(b_ids))
    only_a, only_b = sorted(set(a_ids) - set(b_ids)), sorted(set(b_ids) - set(a_ids))
    lines.append(f"Channels: {len(a_ids)} ours, {len(b_ids)} reference, {len(common)} in both.")
    if only_a:
        lines.append("Only in ours: " + ", ".join(f"{s} {c}" for s, c in only_a))
    if only_b:
        lines.append("Only in the reference: " + ", ".join(f"{s} {c}" for s, c in only_b))
    if not common:
        lines.append("Nothing to compare sample by sample.")
        return "\n".join(lines), {"common": 0}

    t0 = min(min(a_ids[k][0], b_ids[k][0]) for k in common)
    t1 = max(max(a_ids[k][1], b_ids[k][1]) for k in common)
    acc = {k: {"n": 0, "exact": 0, "maxdiff": 0.0, "sxy": 0.0, "sxx": 0.0, "syy": 0.0,
               "sx": 0.0, "sy": 0.0, "secs_a": 0.0, "secs_b": 0.0, "offsets": set()}
           for k in common}
    n_win = max(1, math.ceil((t1 - t0) / WINDOW_S))
    for i in range(n_win):
        if stop and stop.is_set():
            lines.append("Stopped before the end.")
            break
        w0, w1 = t0 + i * WINDOW_S, min(t1 + 1, t0 + (i + 1) * WINDOW_S)
        sa = read(str(ours), format="MSEED", starttime=UTCDateTime(w0), endtime=UTCDateTime(w1))
        sb = read(str(reference), format="MSEED", starttime=UTCDateTime(w0), endtime=UTCDateTime(w1))
        for st in (sa, sb):
            st.trim(UTCDateTime(w0), UTCDateTime(w1) - 1e-6, nearest_sample=False)
            st.merge(method=1, fill_value=None)
        for k in common:
            ta = [t for t in sa if (t.stats.station, t.stats.channel) == k]
            tb = [t for t in sb if (t.stats.station, t.stats.channel) == k]
            c = acc[k]
            for tr in ta:
                c["secs_a"] += tr.stats.npts * tr.stats.delta
            for tr in tb:
                c["secs_b"] += tr.stats.npts * tr.stats.delta
            for x in ta:
                for y in tb:
                    if abs(x.stats.sampling_rate - y.stats.sampling_rate) > 1e-9:
                        continue
                    dt = x.stats.delta
                    off = (x.stats.starttime.timestamp - y.stats.starttime.timestamp) / dt
                    shift = int(round(off))
                    c["offsets"].add(round((off - shift) * dt * 1000, 3))
                    xa = np.ma.filled(x.data, np.nan).astype(float)
                    ya = np.ma.filled(y.data, np.nan).astype(float)
                    # sample j of x is at the time of sample j + shift of y
                    j0 = max(0, -shift)
                    j1 = min(len(xa), len(ya) - shift)
                    if j1 <= j0:
                        continue
                    xs, ys = xa[j0:j1], ya[j0 + shift:j1 + shift]
                    ok = ~(np.isnan(xs) | np.isnan(ys))
                    xs, ys = xs[ok], ys[ok]
                    if not len(xs):
                        continue
                    d = np.abs(xs - ys)
                    c["n"] += len(xs)
                    c["exact"] += int((d == 0).sum())
                    c["maxdiff"] = max(c["maxdiff"], float(d.max()))
                    c["sx"] += xs.sum()
                    c["sy"] += ys.sum()
                    c["sxx"] += (xs * xs).sum()
                    c["syy"] += (ys * ys).sum()
                    c["sxy"] += (xs * ys).sum()
        if progress:
            progress(i + 1, n_win)

    lines.append("")
    lines.append(f"{'Station':<8}{'Chan':<6}{'Ours h':>8}{'Ref h':>8}{'Compared':>12}"
                 f"{'Identical':>11}{'Max diff':>10}{'r':>9}  Grid offset (ms)")
    worst = 1.0
    for k in common:
        c = acc[k]
        r = float("nan")
        if c["n"] > 1:
            n = c["n"]
            vx = c["sxx"] - c["sx"] ** 2 / n
            vy = c["syy"] - c["sy"] ** 2 / n
            if vx > 0 and vy > 0:
                r = (c["sxy"] - c["sx"] * c["sy"] / n) / math.sqrt(vx * vy)
                worst = min(worst, r)
        ident = f"{c['exact'] / c['n']:.1%}" if c["n"] else ""
        offs = ", ".join(f"{o:g}" for o in sorted(c["offsets"])) or ""
        lines.append(f"{k[0]:<8}{k[1]:<6}{c['secs_a'] / 3600:>8.2f}{c['secs_b'] / 3600:>8.2f}"
                     f"{c['n']:>12,}{ident:>11}{c['maxdiff']:>10.0f}"
                     f"{'' if math.isnan(r) else f'{r:.5f}':>9}  {offs}")
    nets_a = sorted({n for k in common for n in a_ids[k][2]})
    nets_b = sorted({n for k in common for n in b_ids[k][2]})
    lines.append("")
    lines.append(f"Network codes: ours {', '.join(nets_a)}; reference {', '.join(nets_b)}.")
    lines.append("Identical: share of compared samples with exactly the same value. r: correlation "
                 "of the samples. A non-zero grid offset means the two put their samples at "
                 "different times, so values cannot be identical even if the data agree.")
    return "\n".join(lines), {"common": len(common), "only_ours": only_a, "only_reference": only_b,
                              "worst_r": worst}


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ours")
    ap.add_argument("reference")
    a = ap.parse_args()
    text, _ = compare_files(a.ours, a.reference,
                            progress=lambda i, n: print(f"\r  hour {i} of {n}", end="",
                                                        flush=True, file=sys.stderr))
    print(file=sys.stderr)
    print(text)


if __name__ == "__main__":
    main()
