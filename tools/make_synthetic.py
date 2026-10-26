r"""Write a synthetic dataset that reproduces the problems the specification lists.

FOR TESTING THE CODE ONLY. It proves the checks fire on the patterns they are
meant to catch. It does not prove anything about the real data, and the
acceptance criteria are judged on the real folder, not on this.

What it contains, all as full-length day files:

  Scout-like     MGF01 to MGF06, one file per station-day, HH1 HH2 HHZ at 125 Hz.
                 MGF01 to MGF03 interleave their channels record by record,
                 MGF04 to MGF06 hold them in blocks, as ObsPy writes them.
                 MGF02, MGF04 and MGF05 have two days from before installation.
                 MGF06 stops at 18:00 on day 4 and has no HHZ on day 5.
                 MGF07 has one day timestamped 2000-01-01: clock never locked.
  KBGS-like      MTV, KRL, SBN, one file per station-day-channel, each starting
                 0.3 s before midnight of the day in its name. MTV has both a
                 BH (100 Hz) and an SH (200 Hz) instrument. KRL is EH at 200 Hz.
                 One MTV file is corrupt. One KRL file has 100 stray bytes at
                 the end, which forces the slow path.
  DataCube-like  BJE, p0 p1 p2 at 100 Hz, files named c0BJEyymmddhhmmss.pri0.
  _processing    a merged file that must be skipped.
  stations.csv   beside the data folder, with two coordinates missing their
                 decimal point and install dates for every station.

Usage:
    python tools/make_synthetic.py <empty folder> [--days 6]
"""

import argparse
import io
from pathlib import Path

import numpy as np
from obspy import Stream, Trace, UTCDateTime

DAY = 86400


def trace(net, sta, loc, cha, rate, start, seconds):
    tr = Trace(np.zeros(int(round(seconds * rate)), dtype=np.int32))
    tr.stats.network, tr.stats.station = net, sta
    tr.stats.location, tr.stats.channel = loc, cha
    tr.stats.sampling_rate, tr.stats.starttime = rate, UTCDateTime(start)
    return tr


def write(path, traces, reclen=4096, interleave=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not interleave:
        Stream(traces).write(str(path), format="MSEED", encoding="STEIM2", reclen=reclen)
        return
    blocks = []
    for tr in traces:
        buf = io.BytesIO()
        tr.write(buf, format="MSEED", encoding="STEIM2", reclen=reclen)
        b = buf.getvalue()
        blocks.append([b[i:i + reclen] for i in range(0, len(b), reclen)])
    out = bytearray()
    for k in range(max(len(r) for r in blocks)):
        for recs in blocks:
            if k < len(recs):
                out += recs[k]
    path.write_bytes(bytes(out))


def make(root, days):
    root = Path(root)
    data = root / "raw"
    first = UTCDateTime("2026-08-10")
    dates = [first + i * DAY for i in range(days)]

    # Scout-like
    for n in range(1, 7):
        sta = f"MGF{n:02d}"
        reclen = 512 if n == 1 else 4096
        extra = [first - 5 * DAY, first - 4 * DAY] if sta in ("MGF02", "MGF04", "MGF05") else []
        for d in extra + dates:
            seconds = DAY
            chans = ["HH1", "HH2", "HHZ"]
            if sta == "MGF06" and d == dates[3]:
                seconds = 18 * 3600
            if sta == "MGF06" and d == dates[4]:
                chans = ["HH1", "HH2"]
            trs = [trace("XX", sta, "", c, 125, d, seconds) for c in chans]
            write(data / sta / f"{sta}_{d.strftime('%Y%m%d')}.mseed", trs, reclen, interleave=n <= 3)
    d = UTCDateTime("2000-01-01")
    write(data / "MGF07" / "MGF07_20000101.mseed",
          [trace("XX", "MGF07", "", c, 125, d, DAY) for c in ("HH1", "HH2", "HHZ")])

    # KBGS-like
    kbgs = {"MTV": ("02", [("BH", 100), ("SH", 200)]), "KRL": ("02", [("EH", 200)]),
            "SBN": ("00", [("HN", 100)])}
    for sta, (loc, bands) in kbgs.items():
        for d in dates:
            for band, rate in bands:
                for comp in "ZNE":
                    cha = band + comp
                    name = f"{d.strftime('%Y-%m-%d')}.YY.{sta}.{loc}.{cha}"
                    write(data / sta / name, [trace("YY", sta, loc, cha, rate, d - 0.3, DAY)])
    (data / "MTV" / f"{dates[2].strftime('%Y-%m-%d')}.YY.MTV.02.BHZ").write_bytes(
        np.random.default_rng(1).integers(0, 255, 4096, dtype=np.uint8).tobytes())
    with open(data / "KRL" / f"{dates[3].strftime('%Y-%m-%d')}.YY.KRL.02.EHN", "ab") as fh:
        fh.write(b"\0" * 100)

    # DataCube-like
    for d in dates:
        start = d + (21 * 3600 + 20 * 60 + 1 if d == dates[0] else 0)
        seconds = (d + DAY) - start
        for k in range(3):
            name = f"c0BJE{start.strftime('%y%m%d%H%M%S')}.pri{k}"
            write(data / "BJE" / name, [trace("", "BJE", "", f"p{k}", 100, start, seconds)])

    # A folder that is not source data, and a document
    write(data / "_processing" / "merged_20260812.mseed",
          [trace("XX", "MGF01", "", "HHZ", 100, dates[2], 3600)])
    (data / "README.txt").write_text("Field notes.\n", encoding="utf-8")

    # Station file, beside the data. Two coordinates have lost their decimal point.
    rows = [
        ("MGF01", "52.51646", "13.38211", "41", "2026-08-10"),
        ("MGF02", "52.52811", "13.40112", "38", "2026-08-10"),
        ("MGF03", "5253170", "13.36120", "44", "2026-08-10"),
        ("MGF04", "52.50120", "13.41002", "40", "2026-08-10"),
        ("MGF05", "52.49533", "13.37500", "39", "2026-08-10"),
        ("MGF06", "52.53994", "13.39340", "42", "2026-08-10"),
        ("MGF07", "52.54410", "13.42010", "45", "2026-08-10"),
        ("MTV", "52.51200", "13.35040", "37", "2026-08-10"),
        ("KRL", "52.48871", "13.39910", "36", "2026-08-10"),
        ("SBN", "52.52540", "1343210", "43", "2026-08-10"),
        ("BJE", "52.50650", "13.42650", "40", "2026-08-10 21:00"),
    ]
    lines = ["station,lat,lon,elev,install"] + [",".join(r) for r in rows]
    (root / "stations.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return data, root / "stations.csv"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder")
    ap.add_argument("--days", type=int, default=6)
    a = ap.parse_args()
    d, s = make(a.folder, a.days)
    print(f"Data written to {d}\nStation file written to {s}")
