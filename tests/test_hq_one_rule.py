"""1.0.18: the results table's high-quality subset and the HQ catalogue files use one rule (stations, picks, stations
with P and S, mean P confidence, P and S limits). Before, the table checked only stations and picks."""

import numpy as np
import pandas as pd


def _build(tmp_path):
    from test_pipeline import _ring
    from workbench import synthetic as SY
    from workbench.associate import AssocSettings, coords_from, run_all
    from workbench.derive import REFERENCE, REFERENCE_NAME, resolve
    co = coords_from(_ring(30.0, 12))
    tp, _ = SY.generate(co, REFERENCE, SY.SyntheticSpec(days=1, e_p=0, e_sp=0, detect_p=1, detect_s=1,
                                                        noise_per_station_day=0, seed=9))
    rng = np.random.default_rng(2)
    a = tp.copy()
    a["epoch"] += rng.normal(0, 0.05, len(a))
    a = a[rng.random(len(a)) < 0.75]
    a["confidence"] = np.round(rng.uniform(0.25, 0.75, len(a)), 2)     # many events below a mean P confidence of 0.5
    a["trace_id"] = "SY." + a["station"] + "."
    a["time_UTC"] = pd.to_datetime(a["epoch"], unit="s", utc=True).dt.strftime("%Y-%m-%dT%H:%M:%S.%f")
    s, _ = resolve(AssocSettings(window_mode="array"), REFERENCE, REFERENCE_NAME, co, set(a.station))
    a[["model", "station", "trace_id", "phase", "time_UTC", "confidence"]].to_csv(tmp_path / "auto.csv", index=False)
    run_all(str(tmp_path / "auto.csv"), str(tmp_path / "ev"), s, coords=co, catalogue_dir=str(tmp_path / "cat"))
    return s


def test_the_table_and_the_hq_files_hold_the_same_events(tmp_path):
    s = _build(tmp_path)
    table = pd.read_csv(tmp_path / "ev" / "catalogue_Synthetic_HQ.csv")
    files = pd.read_csv(tmp_path / "cat" / "catalogues" / "Synthetic" / "HQ" / "picks_Synthetic_HQ_ALL.dat")
    files = files[files["type"].isin(s.hq_types)]
    assert len(table) == len(files) > 0
    # the event tables write times truncated to 0.01 s and the catalogue files rounded: match within 0.011 s
    t = table.assign(t=pd.to_datetime(table["arrival_UTC"]).astype("int64") / 1e9).sort_values("t")
    f = files.assign(t=pd.to_datetime(files["arrival_UTC"]).astype("int64") / 1e9).sort_values("t")
    m = pd.merge_asof(t, f[["station", "phase", "t"]].rename(columns={"t": "t_file"}), left_on="t", right_on="t_file",
                      by=["station", "phase"], direction="nearest", tolerance=0.011)
    assert m["t_file"].notna().all(), "every pick of the table's HQ subset is in the HQ files"
    ev = pd.read_csv(tmp_path / "ev" / "events_Synthetic_HQ.csv")
    assert ev["event_id"].nunique() == files["event_id"].nunique()


def test_the_old_two_setting_rule_would_have_listed_more(tmp_path):
    s = _build(tmp_path)
    raw = pd.read_csv(tmp_path / "ev" / "events_Synthetic_RAW.csv")
    old = raw[raw["type"].isin(s.hq_types) & (raw["n_stations"] >= s.hq_min_stations)
              & (raw["n_phases"] >= s.hq_min_phases)]
    now = pd.read_csv(tmp_path / "ev" / "events_Synthetic_HQ.csv")
    assert len(old) > len(now) > 0, (len(old), len(now))
