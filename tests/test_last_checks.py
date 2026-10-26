"""The last checks before presenting: failure paths give words, not tracebacks, and pages reconcile with files."""

import pandas as pd
import pytest

from test_pipeline import SLOW, synthetic
from workbench.associate import AssocSettings, coords_from, load_picks, run_all
from workbench.derive import REFERENCE, REFERENCE_NAME, resolve


def test_one_station_and_a_mismatched_station_file_say_so():
    one = {"S00": (52.5, 158.2, 0.1)}
    r, lines = resolve(AssocSettings(window_mode="array"), REFERENCE, REFERENCE_NAME, one, {"S00"})
    assert any(ln.startswith("Fewer than two stations with picks") for ln in lines)
    other = {"X1": (10.0, 10.0, 0.0), "X2": (10.1, 10.1, 0.0)}
    r, lines = resolve(AssocSettings(window_mode="array"), REFERENCE, REFERENCE_NAME, other, {"S00", "S01"})
    assert any(ln.startswith("None of the stations with picks is in the station file") for ln in lines)
    r, lines = resolve(AssocSettings(window_mode="array"), REFERENCE, REFERENCE_NAME, {}, None)
    assert any(ln.startswith("No station coordinates") for ln in lines)


def test_a_one_layer_model_works_everywhere(tmp_path):
    from workbench import array_check as AC
    one = {"depth": [0.0], "vp": [5.0], "vs": [2.9]}
    path, st, truth = synthetic(tmp_path, n_ev=3, far_every=0)
    co = coords_from(st)
    r, lines = resolve(AssocSettings(window_mode="array"), one, "one layer", co)
    assert r.vp_min == r.vp_max == 5.0 and r.km_per_s > 0 and any("Event window" in ln for ln in lines)
    assert AC.expected_v_range(one, 50.0, r.moho_vp)[0] == pytest.approx(5.0, rel=0.01)
    run_all(path, str(tmp_path / "ev"), r, coords=co, catalogue_dir=str(tmp_path / "cat"), stations_df=st, vmodel=one)
    assert (tmp_path / "cat" / "summary.csv").exists()


def test_the_pages_and_the_files_agree(tmp_path):
    from workbench import catalogue as C
    path, st, truth = synthetic(tmp_path, n_ev=8, far_every=3)
    co = coords_from(st)
    r, lines = resolve(AssocSettings(window_mode="array", **SLOW), REFERENCE, REFERENCE_NAME, co)
    tiers = run_all(path, str(tmp_path / "ev"), r, coords=co, catalogue_dir=str(tmp_path / "cat"), stations_df=st,
                    inputs={"derived": lines}, vmodel=REFERENCE)
    raw = next(t for t in tiers if t["name"] == "PhaseNet_RAW")
    dat = pd.read_csv(tmp_path / "cat" / "catalogues" / "PhaseNet" / "picks_PhaseNet_ALL.dat", dtype={"event_id": str})
    assert raw["events"] == dat["event_id"].nunique(), "the Events page count equals the events in the .dat"
    summary = pd.read_csv(tmp_path / "cat" / "summary.csv").set_index("picker")
    assert summary.loc["PhaseNet", "input_picks"] == len(load_picks(path)), "the picks the Pick page made"
    assert summary.loc["PhaseNet", "picks_in_events"] == len(dat), "picks in events equal rows in the .dat"
    table = pd.read_csv(tmp_path / "cat" / "catalogues" / "PhaseNet" / "events_PhaseNet.csv", dtype={"event_id": str})
    cat = C.load(*[c for c in C.available_in(str(tmp_path / "ev")) if c[0].endswith("PhaseNet_RAW")][0]) \
        if hasattr(C, "available_in") else None
    if cat is None:
        cat = C.Catalogue("PhaseNet_RAW", None, None, False, "")
        cat = C.load_external(str(tmp_path / "ev" / "catalogue_PhaseNet_RAW_blocks.csv"))
    g = C.geometric_check(cat, st, r.vp_min, r.vs_min, r.vp_max, r.e_p, r.e_sp).set_index("event_id")
    for row in table.itertuples(index=False):
        if row.violates_P_limit == row.violates_P_limit:                 # not missing
            assert bool(g.loc[row.event_id, "consistent"]) == (not row.violates_P_limit and not row.violates_SP_limit), \
                f"the Catalogue page and the event table disagree on {row.event_id}"
    readme = open(tmp_path / "cat" / "README.md", encoding="utf-8").read()
    for ln in lines:
        assert ln in readme, f"shown on the Events page but not in the run card: {ln[:60]}"


def test_a_typed_s_search_shorter_than_the_classes_warns():
    co = {"A": (52.5, 158.2, 0.0), "B": (52.6, 158.5, 0.0)}
    classes = [["local", 5.0], ["regional", 25.0], ["far", None]]
    r, lines = resolve(AssocSettings(window_mode="array", classes=classes, s_window_s=2.0), REFERENCE, REFERENCE_NAME, co)
    assert "no event can be classed regional, far" in r.s_window_warning and lines[0].startswith("WARNING")
    r, _ = resolve(AssocSettings(window_mode="array", classes=classes, s_window_s=10.0), REFERENCE, REFERENCE_NAME, co)
    assert "classed far" in r.s_window_warning and "regional" not in r.s_window_warning.split("classed")[1]
    r, _ = resolve(AssocSettings(window_mode="array", classes=classes), REFERENCE, REFERENCE_NAME, co)
    assert not r.s_window_warning, "derived: no warning"


def test_a_lotos_station_file_with_tabs_and_spaces(tmp_path):
    """The Bannie station file: a tab after the code, then spaces, elevation in kilometres."""
    from workbench.coords import load_stations
    f = tmp_path / "stations.dat"
    f.write_bytes(b"BBB01\t 52.887977  157.738186  -0.352 \r\nBBB02\t 52.877334  157.782561  -0.391 \r\n"
                  b"BSP32\t 52.872446  157.895773  -0.489 ")
    st = load_stations(str(f))[0]
    assert list(st["station"]) == ["BBB01", "BBB02", "BSP32"] and st["lon"].iloc[2] == pytest.approx(157.895773)


def test_one_rate_written_two_ways_is_one_rate():
    from workbench.checks import check_rates
    inv = pd.DataFrame({"station": ["A", "B"], "sample_rate": [124.99999237060547, 125.0]})
    flags = check_rates(inv)
    assert len(flags) == 1 and flags[0].summary == "Sample rate 125 Hz"
