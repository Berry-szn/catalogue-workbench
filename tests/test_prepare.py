"""Stage 2 on small synthetic data with real signal."""

import threading

import numpy as np
import pytest
from obspy import read
from obspy.io.mseed.util import get_record_information

from prepare_data import build, expected
from workbench.checks import run_checks
from workbench.prepare import (PrepareRun, PrepareSettings, auto_mapping,
                               trim_half_open, validate)
from workbench.project import Project
from workbench.scan import build_inventory


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    root = tmp_path_factory.mktemp("prep")
    data = build(root)
    project = Project.open(data)
    inv = build_inventory(data, project.dir)["inventory"]
    _, ctx = run_checks(inv, None, None)
    return project, inv, ctx["span"]


def settings(inv, chunk="day", keep=None, **kw):
    kw.setdefault("write_files", True)          # these tests are about the written files
    s = PrepareSettings(network="ZZ", chunk=chunk, **kw)
    s.mapping = auto_mapping(inv)
    if keep:
        for r in s.mapping:
            r.keep = r.keep and r.station in keep
    return s


@pytest.fixture(scope="module")
def day_run(setup):
    project, inv, span = setup
    result = PrepareRun(project, inv, settings(inv), span, {}).run()
    return project, result


def test_mapping_and_validation(setup):
    _, inv, _ = setup
    s = settings(inv)
    m = {(r.station, r.channel): r for r in s.mapping}
    assert (m[("BJE", "p0")].out_channel, m[("BJE", "p1")].out_channel,
            m[("BJE", "p2")].out_channel) == ("HHZ", "HHN", "HHE")
    assert validate(s)[0] == []
    s.network = ""
    assert any("network code" in e for e in validate(s)[0])
    s.network = "ZZ"
    m[("BJE", "p1")].out_channel = "HHZ"
    assert any("would all be written" in e for e in validate(s)[0])


def test_resampled_to_one_continuous_grid(day_run):
    project, _ = day_run
    st = read(str(project.dir / "01_prepared/day/ZZ_2026-08-10.mseed"))
    sca = st.select(station="SCA")
    assert len(sca) == 3, "one continuous trace per channel across all 24 hours"
    for tr in sca:
        assert tr.stats.sampling_rate == 100.0
        assert tr.stats.starttime.ns % 10_000_000 == 0
        assert tr.data.dtype == np.int32
        t = tr.stats.starttime.timestamp + np.arange(tr.stats.npts) / 100.0
        k = {"HH1": 0, "HH2": 1, "HHZ": 2}[tr.stats.channel]
        err = np.abs(tr.data - expected(t, phase=k))[300:-300]
        assert err.max() < 2.0, "within two counts of the true signal away from the data edges"


def test_steim2_4096(day_run):
    project, _ = day_run
    info = get_record_information(str(project.dir / "01_prepared/day/ZZ_2026-08-10.mseed"))
    assert info["record_length"] == 4096 and info["encoding"] == 11


def test_every_station_100hz_and_datacube_names(day_run):
    project, _ = day_run
    st = read(str(project.dir / "01_prepared/day/ZZ_2026-08-10.mseed"))
    assert {tr.stats.sampling_rate for tr in st} == {100.0}
    assert sorted(tr.stats.channel for tr in st.select(station="BJE")) == ["HHE", "HHN", "HHZ"]
    assert {tr.stats.network for tr in st} == {"ZZ"}


def test_kbgs_file_lands_in_its_named_day(day_run):
    project, _ = day_run
    d11 = read(str(project.dir / "01_prepared/day/ZZ_2026-08-11.mseed")).select(station="KBA")
    assert len(d11) == 1 and str(d11[0].stats.starttime) == "2026-08-11T00:00:00.000000Z"
    drops = (project.dir / "01_prepared/day/dropped.csv").read_text()
    assert "2026-08-10,ZZ.KBA.02.EHZ,2026-08-10T23:59:59.700000Z,30" in drops


def test_no_sample_twice_across_units(day_run):
    project, _ = day_run
    a = read(str(project.dir / "01_prepared/day/ZZ_2026-08-10.mseed")).select(station="BJE", channel="HHZ")
    b = read(str(project.dir / "01_prepared/day/ZZ_2026-08-11.mseed")).select(station="BJE", channel="HHZ")
    assert b[0].stats.starttime - a[-1].stats.endtime == pytest.approx(0.01)


def test_thirty_minute_chunks_give_48_files(setup):
    project, inv, span = setup
    s = settings(inv, chunk="30min", keep={"BJE"}, date_from="2026-08-10", date_to="2026-08-10")
    PrepareRun(project, inv, s, span, {}).run()
    files = list((project.dir / "01_prepared/30min/2026-08-10").glob("*.mseed"))
    assert len(files) == 48


def test_stop_mid_unit_discards_only_that_unit(tmp_path):
    data = build(tmp_path)
    project = Project.open(data)
    inv = build_inventory(data, project.dir)["inventory"]
    _, ctx = run_checks(inv, None, None)
    s = settings(inv, keep={"BJE"})
    stop = threading.Event()

    def progress(info):
        if info["n"] == 2 and info["window"] == 5:
            stop.set()

    first = PrepareRun(project, inv, s, ctx["span"], {}, progress=progress, stop=stop).run()
    assert first["stopped"] and first["units_written"] == 1
    assert not list((project.dir / "01_prepared").rglob("*.partial"))
    assert not (project.dir / "01_prepared/day/ZZ_2026-08-11.mseed").exists()
    second = PrepareRun(project, inv, s, ctx["span"], {}).run()
    assert second["units_skipped_as_done"] == 1 and second["units_written"] == 1
    assert (project.dir / "01_prepared/day/ZZ_2026-08-11.mseed").exists()


def test_pre_install_cut_and_empty_units(setup):
    project, inv, span = setup
    s = settings(inv, chunk="hour", keep={"BJE"}, date_from="2026-08-10", date_to="2026-08-10")
    cut = 1786320000.0 + 6 * 3600   # 06:00 on 2026-08-10
    res = PrepareRun(project, inv, s, span, {"BJE": cut}).run()
    rows = {r["unit"]: r for r in res["table"]}
    assert rows["2026-08-10T0500"]["file"] == "(no data)" and rows["2026-08-10T0500"]["traces"] == 0
    assert not (project.dir / "01_prepared/hour/2026-08-10/ZZ_2026-08-10T0500.mseed").exists()
    first = read(str(project.dir / "01_prepared/hour/2026-08-10/ZZ_2026-08-10T0600.mseed"))
    assert str(first[0].stats.starttime) == "2026-08-10T06:00:00.000000Z"
    again = PrepareRun(project, inv, s, span, {"BJE": cut}).run()
    assert again["units_written"] == 0, "empty units count as done"


def test_half_open_trim():
    from obspy import Trace, UTCDateTime
    tr = Trace(np.arange(1000, dtype=np.int32))
    tr.stats.sampling_rate = 100.0
    tr.stats.starttime = UTCDateTime("2026-08-10T00:00:00")
    trim_half_open(tr, UTCDateTime("2026-08-10T00:00:02").timestamp,
                   UTCDateTime("2026-08-10T00:00:05").timestamp)
    assert tr.stats.npts == 300 and tr.data[0] == 200 and tr.data[-1] == 499



def test_no_copy_reads_exactly_what_prepare_would_write(tmp_path):
    """Plan only: no MiniSEED written, and every window read through the plan is identical to the written
    files, across the relabelled DataCube channels, the pre-install cut and the edges of the date range."""
    import numpy as np
    from workbench.picking import read_prepared
    from workbench.prepare import PrepareRun, PrepareSettings, auto_mapping
    from workbench.project import Project
    from workbench.scan import build_inventory
    from workbench.checks import run_checks
    from make_synthetic import make
    data, station_file = make(tmp_path / "syn", days=5)
    p = Project.open(data, tmp_path / "results")
    inv = build_inventory(data, p.dir)["inventory"]
    _, ctx = run_checks(inv, None, None)
    d0 = __import__("pandas").Timestamp("2026-08-12", tz="UTC").timestamp()
    cuts = {"MGF02": d0 + 3.5 * 3600}              # a pre-install cut inside the hour compared below
    base = dict(network="ZZ", chunk="day", date_from="2026-08-12", date_to="2026-08-12")
    s = PrepareSettings(**base)
    s.mapping = auto_mapping(inv)
    r = PrepareRun(p, inv, s, ctx["span"], cuts).run()
    assert r["mode"] == "direct" and r["units_written"] == 0
    assert not list((p.dir / "01_prepared").rglob("*.mseed")), "nothing copied"
    assert (p.dir / "01_prepared" / "direct" / "units.csv").exists() and (p.dir / "01_prepared" / "direct" / "dropped.csv").exists()
    w = PrepareSettings.from_json({**s.to_json(), "write_files": True})
    PrepareRun(p, inv, w, ctx["span"], cuts).run()
    for a, b in ((d0 + 3 * 3600, d0 + 4 * 3600), (d0 - 600, d0 + 600), (d0 + 86400 - 600, d0 + 86400 + 600)):
        x, y = read_prepared(p, "direct", a, b), read_prepared(p, "day", a, b)
        K = lambda tr: (tr.id, round(tr.stats.starttime.timestamp, 4), tr.stats.npts)
        fy = {K(tr): tr for tr in y}
        assert len(x) and sorted(K(tr) for tr in x) == sorted(fy), (a, b)
        assert all(np.array_equal(tr.data, fy[K(tr)].data) for tr in x)
        assert not any(tr.stats.channel[:2].lower() == "p0" or tr.stats.channel in ("p0", "p1", "p2") for tr in x), \
            "DataCube codes relabelled"
    cut = read_prepared(p, "direct", d0 + 3 * 3600, d0 + 4 * 3600, stations={"MGF02"})
    assert len(cut) and min(tr.stats.starttime.timestamp for tr in cut) >= d0 + 3.5 * 3600 - 0.01, "pre-install cut"


def _make_apart(root, days):
    """make_synthetic.make in a process of its own, so the memory used to build days of data is freed before the test
    goes on: on a small machine, building it after the other tests here ran out of memory."""
    import json
    import subprocess
    import sys
    from pathlib import Path
    tools = Path(__file__).resolve().parents[1] / "tools"
    code = (f"import sys, json; sys.path.insert(0, {str(tools)!r}); from make_synthetic import make; "
            f"d, s = make({str(root)!r}, {days}); print(json.dumps([str(d), str(s)]))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    d, st = json.loads(out.stdout.strip().splitlines()[-1])
    return Path(d), Path(st)


def test_writing_in_30_minute_chunks_still_works(tmp_path):
    from workbench.prepare import PrepareRun, PrepareSettings, auto_mapping
    from workbench.project import Project
    from workbench.scan import build_inventory
    from workbench.checks import run_checks
    data, station_file = _make_apart(tmp_path / "syn", days=5)
    p = Project.open(data, tmp_path / "results")
    inv = build_inventory(data, p.dir)["inventory"]
    _, ctx = run_checks(inv, None, None)
    s = PrepareSettings(network="ZZ", chunk="30min", write_files=True, date_from="2026-08-12", date_to="2026-08-12")
    s.mapping = auto_mapping(inv)
    r = PrepareRun(p, inv, s, ctx["span"], {}).run()
    files = list((p.dir / "01_prepared" / "30min").rglob("*.mseed"))
    assert r["units_written"] == 48 and len(files) == 48, "30-minute files for software that needs them"
