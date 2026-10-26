"""The fast reader must agree with a full ObsPy header read, or fall back to one."""

import numpy as np
import pytest
from obspy import Trace, UTCDateTime

from make_synthetic import write
from workbench.fastmseed import LAYOUT_FULL, LAYOUT_SCAN, NotMiniSEED, summarise, summarise_full


def tr(cha, start="2026-08-14", seconds=3600, rate=100.0):
    t = Trace(np.random.default_rng(0).integers(-100, 100, int(seconds * rate)).astype(np.int32))
    t.stats.network, t.stats.station, t.stats.channel = "XX", "ABC", cha
    t.stats.sampling_rate, t.stats.starttime = rate, UTCDateTime(start)
    return t


def envelopes(summary):
    return {(t["network"], t["station"], t["location"], t["channel"], t["rate"]):
            (round(float(t["start"].timestamp), 6), round(float(t["end"].timestamp), 6))
            for t in summary["traces"]}


def assert_agrees(path):
    fast, ref = summarise(path), summarise_full(path)
    assert envelopes(fast) == envelopes(ref)
    return fast


def test_one_channel(tmp_path):
    p = tmp_path / "a.mseed"
    write(p, [tr("HHZ")])
    assert assert_agrees(p)["layout"] == "one channel"


def test_blocks_as_obspy_writes_them(tmp_path):
    p = tmp_path / "b.mseed"
    write(p, [tr("HH1"), tr("HH2"), tr("HHZ")])
    assert assert_agrees(p)["layout"] == "channels in blocks"


def test_interleaved_512_byte_records(tmp_path):
    p = tmp_path / "c.mseed"
    write(p, [tr("HH1"), tr("HH2"), tr("HHZ")], reclen=512, interleave=True)
    assert assert_agrees(p)["layout"] == "channels interleaved"


def test_channels_of_different_length(tmp_path):
    p = tmp_path / "d.mseed"
    write(p, [tr("HH1", seconds=3600), tr("HH2", seconds=1800), tr("HHZ", seconds=600)])
    assert_agrees(p)


def test_channel_split_into_two_blocks_falls_back(tmp_path):
    p = tmp_path / "e.mseed"
    write(p, [tr("HHZ", seconds=1800), tr("HHN"), tr("HHZ", start="2026-08-14T00:30:00", seconds=1800)])
    fast = assert_agrees(p)
    assert fast["layout"] in (LAYOUT_SCAN, LAYOUT_FULL) and fast["note"]


def test_stray_bytes_fall_back(tmp_path):
    p = tmp_path / "f.mseed"
    write(p, [tr("HHZ")])
    with open(p, "ab") as fh:
        fh.write(b"\0" * 100)
    fast = assert_agrees(p)
    assert fast["layout"] in (LAYOUT_SCAN, LAYOUT_FULL) and "whole number" in fast["note"]


def test_small_file_reads_every_record(tmp_path):
    p = tmp_path / "g.mseed"
    write(p, [tr("HHZ", seconds=20)])
    assert assert_agrees(p)["layout"] == "every record read"


def test_not_miniseed(tmp_path):
    p = tmp_path / "h.bin"
    p.write_bytes(b"this is not seismic data at all" * 10)
    with pytest.raises(NotMiniSEED):
        summarise(p)


def test_merged_many_station_file_scanned_exactly(tmp_path):
    """Like a merged all-station day file written hour by hour: every channel in many blocks."""
    p = tmp_path / "merged.mseed"
    traces = []
    for h in range(4):
        for k in range(12):
            for cha in ("HHZ", "HHN", "HHE"):
                t = tr(cha, start=f"2026-08-14T{h:02d}:00:00", seconds=600)
                t.stats.station = f"S{k:02d}"
                traces.append(t)
    write(p, traces)
    fast = assert_agrees(p)
    assert fast["layout"] == LAYOUT_SCAN and len(fast["traces"]) == 36


def test_little_endian(tmp_path):
    from obspy import Stream
    p = tmp_path / "le.mseed"
    Stream([tr("HHZ"), tr("HHN")]).write(str(p), format="MSEED", encoding="STEIM2", reclen=512, byteorder="<")
    assert_agrees(p)


def test_random_layouts_agree_with_full_read(tmp_path):
    """Random channel counts, block orders, record lengths and gaps: the summary must always match."""
    rng = np.random.default_rng(42)
    for n in range(40):
        traces = []
        n_cha = int(rng.integers(1, 7))
        blocks = int(rng.integers(1, 5))
        for b in range(blocks):
            for c in range(n_cha):
                if rng.random() < 0.15:
                    continue
                t = tr(["HHZ", "HHN", "HHE", "HH1", "HH2", "EHZ"][c],
                       start=f"2026-08-14T{b:02d}:{int(rng.integers(0, 50)):02d}:00",
                       seconds=int(rng.integers(30, 900)))
                t.stats.station = f"S{int(rng.integers(0, 3))}"
                traces.append(t)
        if not traces:
            continue
        if rng.random() < 0.5:
            rng.shuffle(traces)
        p = tmp_path / f"r{n}.mseed"
        write(p, traces, reclen=int(rng.choice([512, 4096])), interleave=bool(rng.random() < 0.3))
        assert_agrees(p)
