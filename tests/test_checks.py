"""Each guardrail fires on the synthetic pattern it exists to catch. Synthetic data only."""

import pytest

from make_synthetic import make
from workbench.checks import run_checks
from workbench.coords import apply_corrections, load_stations
from workbench.scan import build_inventory


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    root = tmp_path_factory.mktemp("synth")
    data, station_file = make(root, days=5)
    built = build_inventory(data, root / "_workbench")
    again = build_inventory(data, root / "_workbench")
    stations = load_stations(station_file)[0]
    flags, ctx = run_checks(built["inventory"], built["unreadable"], stations)
    return built, stations, flags, ctx, again


def by_check(flags, n):
    return [f for f in flags if f.check == n]


def test_processing_folder_skipped(result):
    built = result[0]
    assert built["skipped_folders"] == ["_processing"]
    assert not built["inventory"]["path"].str.startswith("_processing").any()


def test_second_build_reads_nothing(result):
    built, again = result[0], result[4]
    assert built["files_read"] > 0 and again["files_read"] == 0
    assert len(again["inventory"]) == len(built["inventory"])


def test_1_day_mismatch(result):
    (f,) = by_check(result[2], 1)
    assert set(f.stations) == {"MTV", "KRL", "SBN"} and f.severity == "high"
    assert "0.30 s" in f.detail


def test_2_coordinates(result):
    flags = by_check(result[2], 2)
    assert {f.scope for f in flags} == {"MGF03", "SBN"}
    assert all(f.critical and f.suggestion for f in flags)
    assert abs(next(f for f in flags if f.scope == "MGF03").suggestion["lat"] - 52.5317) < 1e-9


def test_2_resolved_by_correction(result):
    built, stations = result[0], result[1]
    fixed = apply_corrections(stations, {"MGF03": {"lat": 52.5317, "lon": 13.3612},
                                         "SBN": {"lat": 52.5254, "lon": 13.4321}})
    flags, _ = run_checks(built["inventory"], built["unreadable"], fixed)
    assert not by_check(flags, 2)


def test_3_pre_install(result):
    assert {f.scope for f in by_check(result[2], 3)} == {"MGF02", "MGF04", "MGF05"}


def test_4_clock(result):
    flags = by_check(result[2], 4)
    assert [f.scope for f in flags] == ["MGF07"] and flags[0].critical


def test_5_duplicate_instruments(result):
    assert [f.scope for f in by_check(result[2], 5)] == ["MTV"]


def test_6_rates(result):
    (f,) = by_check(result[2], 6)
    assert "100, 125, 200" in f.message


def test_7_components(result):
    assert [f.scope for f in by_check(result[2], 7)] == ["MGF06"]


def test_8_codes(result):
    (f,) = by_check(result[2], 8)
    assert "DataCube" in f.message and f.stations == ["BJE"]


def test_9_coverage_is_not_blocking(result):
    (f,) = by_check(result[2], 9)
    assert not f.blocking


def test_10_unreadable(result):
    (f,) = by_check(result[2], 10)
    assert f.files == ["MTV/2026-08-12.YY.MTV.02.BHZ"]
