"""Fast MiniSEED summaries from a handful of records per file.

ObsPy's read(path, headonly=True) still reads every byte of the file. On the
author's data that ran at about 2 files per second. This module reads only the
records it needs to give, for every channel in a file, its sample rate and the
time of its first and last sample:

- up to 16 records at each end of the file, in one read each
- a few single records spread through the middle
- extra single records found by bisection, when a file holds its channels one
  after another rather than interleaved

Each record is decoded by obspy.io.mseed.util.get_record_information. That
function decodes ONE record: its endtime and npts belong to that record, not
to the file. Given an offset it can also fall back silently to the first
record of the file. So every record is copied into its own buffer first and
decoded there, where no fallback is possible.

A file this module cannot summarise with confidence raises NeedsFullRead, and
summarise() falls back to a full ObsPy header read for that file only. The
reason is kept, so the inventory shows which files took the slow path and why.

What this cannot see: gaps inside a file. Start and end are the envelope.
"""

import io
import os

import numpy as np

from obspy.io.mseed.util import get_record_information

DATA_MARKERS = (b"D", b"R", b"Q", b"M")
EDGE_RECORDS = 16
EDGE_MAX_BYTES = 64 * 1024
MIDDLE_PROBES = 3
MAX_PROBES = 256

LAYOUT_ALL = "every record read"
LAYOUT_ONE = "one channel"
LAYOUT_BLOCKS = "channels in blocks"
LAYOUT_INTERLEAVED = "channels interleaved"
LAYOUT_FULL = "full read"


class NeedsFullRead(Exception):
    """This file needs a full header read to be summarised correctly."""


class NotMiniSEED(Exception):
    """The file does not start like a MiniSEED file."""


def _decode(buf, reclen):
    if len(buf) != reclen:
        raise NeedsFullRead("a record is cut short at the end of the file")
    if buf[6:7] not in DATA_MARKERS:
        raise NeedsFullRead("something other than a data record sits where one was expected")
    info = get_record_information(io.BytesIO(buf))
    if info.get("record_length") != reclen:
        raise NeedsFullRead("record lengths vary within the file")
    seq = buf[0:6]
    info["_seq"] = int(seq) if seq.isdigit() else None
    return info


SEQ_MOD = 1_000_000


def _verify_blocks(runs, probes):
    """Prove each block of a multi-channel file is unbroken, from the record numbers.

    Probes can land on two blocks of one channel with nothing sampled between them,
    and everything between would then be taken for that channel. Within an unbroken
    block the record number rises by one per record (ObsPy restarts it for every block
    it writes; digitisers count per channel), so a hidden block shows as a mismatch.
    If numbering simply runs on across channels the check proves nothing, so such
    files are left to the full scan.
    """
    for k, a, b in runs:
        sa, sb = probes[a]["_seq"], probes[b]["_seq"]
        if sa is None or sb is None:
            raise NeedsFullRead("record numbers are missing, so blocks cannot be verified")
        if (sb - sa) % SEQ_MOD != (b - a) % SEQ_MOD:
            raise NeedsFullRead("a channel appears in more than one block")
    for (k1, a1, b1), (k2, a2, b2) in zip(runs, runs[1:]):
        if (probes[a2]["_seq"] - probes[b1]["_seq"]) % SEQ_MOD == 1:
            raise NeedsFullRead("record numbers run on across channels, so blocks cannot be verified")


def _key(info):
    return (info["network"], info["station"], info["location"], info["channel"],
            float(info["samp_rate"]))


def _trace_list(envelopes):
    out = []
    for (net, sta, loc, cha, rate), (start, end) in sorted(envelopes.items()):
        out.append({"network": net, "station": sta, "location": loc, "channel": cha,
                    "rate": rate, "start": start, "end": end})
    return out


def _envelopes_from(records):
    env = {}
    for info in records:
        k = _key(info)
        s, e = info["starttime"], info["endtime"]
        if k in env:
            env[k] = (min(env[k][0], s), max(env[k][1], e))
        else:
            env[k] = (s, e)
    return env


def _settle_blocks(read_one, probes, nrec):
    """Find where each channel's block of records begins and ends.

    Assumes records between two probes of the same channel are that channel.
    Probes and bisection make that assumption cheap to hold and cheap to test:
    the cross-check in bench.py compares the result with a full read.
    """
    while True:
        if len(probes) > MAX_PROBES:
            raise NeedsFullRead("too many channel changes to locate quickly")
        runs = []
        for i in sorted(probes):
            k = _key(probes[i])
            if runs and runs[-1][0] == k:
                runs[-1][2] = i
            else:
                runs.append([k, i, i])
        keys = [r[0] for r in runs]
        if len(keys) != len(set(keys)):
            raise NeedsFullRead("a channel appears in more than one block")
        gap = None
        for r1, r2 in zip(runs, runs[1:]):
            if r2[1] - r1[2] > 1:
                gap = (r1[2], r2[1])
                break
        if gap is None:
            if runs[0][1] != 0 or runs[-1][2] != nrec - 1:
                raise NeedsFullRead("could not locate the first or last record")
            return runs
        read_one((gap[0] + gap[1]) // 2)


def summarise_fast(path, middle_probes=MIDDLE_PROBES):
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        lead = f.read(8)
        if len(lead) < 8:
            raise NotMiniSEED("file is too small to hold a MiniSEED record")
        marker = lead[6:7]
        if marker == b"V":
            raise NeedsFullRead("file is a full SEED volume")
        if marker not in DATA_MARKERS:
            raise NotMiniSEED("file does not start like a MiniSEED file")
        f.seek(0)
        first = get_record_information(f)
        reclen = int(first["record_length"])
        if reclen < 128 or size % reclen:
            raise NeedsFullRead(f"file size is not a whole number of {reclen}-byte records")
        nrec = size // reclen
        probes = {}

        def read_span(i0, n):
            f.seek(i0 * reclen)
            buf = f.read(n * reclen)
            for k in range(n):
                probes[i0 + k] = _decode(buf[k * reclen:(k + 1) * reclen], reclen)

        def read_one(i):
            if i not in probes:
                f.seek(i * reclen)
                probes[i] = _decode(f.read(reclen), reclen)
            return probes[i]

        edge = max(1, min(EDGE_RECORDS, EDGE_MAX_BYTES // reclen))
        if nrec <= 2 * edge + middle_probes:
            read_span(0, nrec)
            layout, env = LAYOUT_ALL, _envelopes_from(probes.values())
        else:
            read_span(0, edge)
            read_span(nrec - edge, edge)
            for j in range(1, middle_probes + 1):
                read_one(j * nrec // (middle_probes + 1))
            head = [probes[i] for i in range(edge)]
            tail = [probes[i] for i in range(nrec - edge, nrec)]
            head_keys = {_key(r) for r in head}
            tail_keys = {_key(r) for r in tail}
            all_keys = {_key(r) for r in probes.values()}
            if len(head_keys) > 1 or len(tail_keys) > 1:
                if not head_keys == tail_keys == all_keys:
                    raise NeedsFullRead("channels are interleaved, but not every channel "
                                        "appears at both ends of the file")
                starts = _envelopes_from(head)
                ends = _envelopes_from(tail)
                env = {k: (starts[k][0], ends[k][1]) for k in all_keys}
                layout = LAYOUT_INTERLEAVED
            else:
                runs = _settle_blocks(read_one, probes, nrec)
                if len(runs) > 1:
                    _verify_blocks(runs, probes)
                env = {k: (probes[a]["starttime"], probes[b]["endtime"]) for k, a, b in runs}
                layout = LAYOUT_ONE if len(runs) == 1 else LAYOUT_BLOCKS

    return {
        "size": size, "record_length": reclen, "records": nrec,
        "encoding": first.get("encoding"), "layout": layout,
        "records_read": len(probes), "note": "",
        "timing_quality": first.get("timing_quality"),
        "clock_flags": first.get("io_and_clock_flags"),
        "traces": _trace_list(env),
    }


SCAN_CHUNK_RECORDS = 16384
LAYOUT_SCAN = "every header scanned"


def _u16(block, at, big):
    v = block[:, at:at + 2].astype(np.uint16)
    return (v[:, 0] << 8 | v[:, 1]) if big else (v[:, 1] << 8 | v[:, 0])


def _i16(block, at, big):
    return _u16(block, at, big).astype(np.int16).astype(np.int64)


def _i32(block, at, big):
    v = block[:, at:at + 4].astype(np.uint32)
    if big:
        u = v[:, 0] << 24 | v[:, 1] << 16 | v[:, 2] << 8 | v[:, 3]
    else:
        u = v[:, 3] << 24 | v[:, 2] << 16 | v[:, 1] << 8 | v[:, 0]
    return u.astype(np.int32).astype(np.int64)


def _rates(factor, mult):
    f, m = factor.astype(float), mult.astype(float)
    r = np.zeros(len(f))
    a = (f > 0) & (m > 0)
    r[a] = f[a] * m[a]
    b = (f > 0) & (m < 0)
    r[b] = -f[b] / m[b]
    c = (f < 0) & (m > 0)
    r[c] = -m[c] / f[c]
    d = (f < 0) & (m < 0)
    r[d] = 1.0 / (f[d] * m[d])
    return r


def _scan_arrays(path):
    """Every record's header, vectorised: (size, reclen, nrec, first, keys, starts, ends, rates)."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        lead = f.read(64)
    if len(lead) < 64 or lead[6:7] not in DATA_MARKERS:
        raise NeedsFullRead("file does not start with a plain data record")
    first = get_record_information(str(path))
    reclen = int(first["record_length"])
    nrec = size // reclen
    if reclen < 128 or nrec < 1:
        raise NeedsFullRead("record length could not be read")
    year_be = lead[20] << 8 | lead[21]
    big = 1900 <= year_be <= 2100
    exp = int(round(np.log2(reclen)))
    keys, starts, ends, rates_all = [], [], [], []
    for r0 in range(0, nrec, SCAN_CHUNK_RECORDS):
        n = min(SCAN_CHUNK_RECORDS, nrec - r0)
        raw = np.fromfile(path, dtype=np.uint8, count=n * reclen, offset=r0 * reclen)
        if raw.size < n * reclen:
            n = raw.size // reclen
            raw = raw[:n * reclen]
        block = raw.reshape(n, reclen)[:, :64].copy()
        del raw
        if not np.isin(block[:, 6], np.frombuffer(b"DRQM", dtype=np.uint8)).all():
            raise NeedsFullRead("a record that is not a data record sits inside the file")
        if not (_u16(block, 46, big) == 48).all() or not (_u16(block, 48, big) == 1000).all():
            raise NeedsFullRead("blockette layout differs from the plain one")
        if not (block[:, 54] == exp).all():
            raise NeedsFullRead("record lengths vary within the file")
        nxt = _u16(block, 50, big)
        mu = np.zeros(n)
        has_1001 = nxt == 56
        if (~np.isin(nxt, [0, 56])).any():
            raise NeedsFullRead("an unexpected blockette follows blockette 1000")
        if has_1001.any():
            if not (_u16(block[has_1001], 56, big) == 1001).all():
                raise NeedsFullRead("an unexpected blockette follows blockette 1000")
            mu[has_1001] = block[has_1001, 61].astype(np.int8).astype(float)
        year = _u16(block, 20, big).astype(np.int64)
        jday = _u16(block, 22, big).astype(np.int64)
        if ((year < 1900) | (year > 2100) | (jday < 1) | (jday > 366)).any():
            raise NeedsFullRead("a record header holds an impossible date")
        days = (year - 1970).astype("datetime64[Y]").astype("datetime64[D]").astype(np.int64) + jday - 1
        secs = (days * 86400 + block[:, 24].astype(np.int64) * 3600 + block[:, 25].astype(np.int64) * 60
                + block[:, 26].astype(np.int64)).astype(float)
        secs += _u16(block, 28, big).astype(float) * 1e-4 + mu * 1e-6
        not_applied = (block[:, 36] & 0x02) == 0
        corr = _i32(block, 40, big).astype(float) * 1e-4
        secs += np.where(not_applied, corr, 0.0)
        npts = _u16(block, 30, big).astype(float)
        rate = _rates(_i16(block, 32, big), _i16(block, 34, big))
        with np.errstate(divide="ignore", invalid="ignore"):
            end = np.where(rate > 0, secs + (npts - 1) / rate, secs)
        keys.append(block[:, 8:20].copy().view("S12").ravel())
        starts.append(secs)
        ends.append(end)
        rates_all.append(rate)
    keys = np.concatenate(keys)
    starts, ends, rates = np.concatenate(starts), np.concatenate(ends), np.concatenate(rates_all)
    return size, reclen, nrec, first, keys, starts, ends, rates


def summarise_scan(path):
    """Read the fixed header of every record, vectorised, without decoding any data.

    For files that hold many channels in many blocks, such as merged all-station
    day files. Reads the whole file once, at disk speed, but does no per-record
    Python work and no decompression. Only plain record layouts are accepted
    (blockette 1000 at byte 48, optionally blockette 1001 at byte 56); anything
    else raises NeedsFullRead and goes to ObsPy.
    """
    size, reclen, nrec, first, keys, starts, ends, rates = _scan_arrays(path)
    from obspy import UTCDateTime
    env = {}
    combo = np.char.add(keys, np.char.mod("%.6f", rates).astype("S"))
    uniq, inverse = np.unique(combo, return_inverse=True)
    for g in range(len(uniq)):
        sel = inverse == g
        k = keys[sel][0].decode("ascii", "replace")
        sta, loc, cha, net = k[0:5].strip(), k[5:7].strip(), k[7:10].strip(), k[10:12].strip()
        rate = float(rates[sel][0])
        env[(net, sta, loc, cha, rate)] = (UTCDateTime(float(starts[sel].min())),
                                           UTCDateTime(float(ends[sel].max())))
    return {
        "size": size, "record_length": reclen, "records": nrec,
        "encoding": first.get("encoding"), "layout": LAYOUT_SCAN, "records_read": nrec,
        "note": "", "timing_quality": first.get("timing_quality"),
        "clock_flags": first.get("io_and_clock_flags"), "traces": _trace_list(env),
    }


def summarise_full(path):
    """Reference summary from a full ObsPy header read. Slow: reads the whole file."""
    from obspy import read
    st = read(str(path), format="MSEED", headonly=True)
    env = {}
    for tr in st:
        s = tr.stats
        k = (s.network, s.station, s.location, s.channel, float(s.sampling_rate))
        if k in env:
            env[k] = (min(env[k][0], s.starttime), max(env[k][1], s.endtime))
        else:
            env[k] = (s.starttime, s.endtime)
    return {
        "size": os.path.getsize(path), "record_length": None, "records": None,
        "encoding": None, "layout": LAYOUT_FULL, "records_read": None, "note": "",
        "timing_quality": None, "clock_flags": None, "traces": _trace_list(env),
    }


def summarise_heavy(path, reason=""):
    """The thorough path: every header, then ObsPy as the last resort."""
    try:
        result = summarise_scan(path)
        result["note"] = reason
        return result
    except NotMiniSEED:
        raise
    except Exception as exc:
        reason = (reason + "; " if reason else "") + f"header scan: {exc}"
    result = summarise_full(path)
    result["note"] = reason
    return result


def summarise(path, middle_probes=MIDDLE_PROBES):
    """Fast summary, falling back to a full read only when the fast one cannot be trusted.

    Raises NotMiniSEED, or the reader's own exception, for files that cannot be read.
    """
    try:
        return summarise_fast(path, middle_probes)
    except NotMiniSEED:
        raise
    except Exception as exc:
        reason = str(exc) if isinstance(exc, NeedsFullRead) else f"{type(exc).__name__}: {exc}"
    try:
        result = summarise_scan(path)
        result["note"] = reason
        return result
    except NotMiniSEED:
        raise
    except Exception as exc:
        reason += f"; header scan: {exc}"
    result = summarise_full(path)
    result["note"] = reason
    return result


# ---------------------------------------------------------------- reading part of a file

_INDEX = {}
_INDEX_MAX = 12


def record_index(path):
    """Byte position, station and time span of every record, scanned once per file and kept
    in memory while the file is unchanged. Raises NeedsFullRead for layouts the scan refuses."""
    stt = os.stat(path)
    key = (str(path), stt.st_size, stt.st_mtime_ns)
    hit = _INDEX.get(key)
    if hit is not None:
        return hit
    size, reclen, nrec, first, keys, starts, ends, rates = _scan_arrays(path)
    sta = np.array([k[:5].strip() for k in keys])
    idx = {"reclen": reclen, "starts": starts, "ends": ends, "sta": sta}
    if len(_INDEX) >= _INDEX_MAX:
        _INDEX.pop(next(iter(_INDEX)))
    _INDEX[key] = idx
    return idx


def read_range(path, a, b, stations=None):
    """The records of one file that overlap [a, b] (epoch seconds), trimmed to it, without
    reading the rest of the file. Falls back to ObsPy's own selective read."""
    import io
    from obspy import Stream, UTCDateTime, read
    def half_open(st):
        # The app's rule everywhere: a sample exactly at b belongs to the next window.
        st.trim(UTCDateTime(a), UTCDateTime(b) - 1e-6, nearest_sample=False)
        return Stream([tr for tr in st if tr.stats.npts > 0])

    try:
        idx = record_index(path)
    except Exception:
        st = read(str(path), format="MSEED", starttime=UTCDateTime(a), endtime=UTCDateTime(b))
        if stations is not None:
            st = Stream([tr for tr in st if tr.stats.station in stations])
        return half_open(st)
    sel = (idx["ends"] >= a) & (idx["starts"] <= b)
    if stations is not None:
        sel &= np.isin(idx["sta"], [s.encode() for s in stations])
    recs = np.nonzero(sel)[0]
    if not len(recs):
        return Stream()
    cut = np.nonzero(np.diff(recs) != 1)[0]
    firsts = np.concatenate([[recs[0]], recs[cut + 1]])
    lasts = np.concatenate([recs[cut], [recs[-1]]])
    reclen = idx["reclen"]
    buf = bytearray()
    with open(path, "rb") as f:
        for r0, r1 in zip(firsts, lasts):
            f.seek(int(r0) * reclen)
            buf += f.read(int(r1 - r0 + 1) * reclen)
    return half_open(read(io.BytesIO(bytes(buf)), format="MSEED"))
