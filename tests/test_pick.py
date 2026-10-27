"""Stage 3 engine. The picking part is skipped when SeisBench or the weights are not available."""

import threading

import pandas as pd
import pytest

from workbench.picking import PickRun, PickSettings, estimate_text, rate_table, threshold_sweep, verdict


def test_verdict_thresholds():
    assert verdict(99.9)[0] == "plausible"
    assert verdict(100)[0] == "high" and verdict(400)[0] == "high"
    assert verdict(400.1)[0] == "not credible"
    assert "3.5 minutes" in verdict(1910)[1]
    assert verdict(None)[0] == "too little data"


def test_rates_scale_to_a_day():
    picks = pd.DataFrame({"model": ["PhaseNet"] * 50, "station": ["A"] * 50, "phase": ["P"] * 30 + ["S"] * 20})
    rows = rate_table(picks, {"A": 12 * 3600, "B": 1800}, "2026-08-10")
    a = next(r for r in rows if r["station"] == "A")
    assert a["picks_per_day"] == 100.0 and a["verdict"] == "high"
    assert next(r for r in rows if r["station"] == "B")["verdict"] == "too little data"


def test_threshold_sweep_counts_down():
    picks = pd.DataFrame({"model": "EQT", "phase": "P", "confidence": [0.31, 0.5, 0.75, 0.9]})
    sw = threshold_sweep(picks)
    assert sw[sw.threshold == 0.3]["picks"].item() == 4 and sw[sw.threshold == 0.8]["picks"].item() == 1


def test_estimate_states_what_is_assumed():
    t = estimate_text({"seconds_per_station_hour": 2.0, "device": "cpu"}, 30, 51, {"name": ""}, "PhaseNet")
    assert "about 24 minutes" in t and "20.4 hours" in t and "not measured here" in t


@pytest.fixture(scope="module")
def prepared(tmp_path_factory):
    pytest.importorskip("seisbench")
    from prepare_data import build_events
    from workbench.checks import run_checks
    from workbench.prepare import PrepareRun, PrepareSettings, auto_mapping
    from workbench.project import Project
    from workbench.scan import build_inventory
    root = tmp_path_factory.mktemp("pick")
    data = build_events(root)
    project = Project.open(data)
    inv = build_inventory(data, project.dir)["inventory"]
    _, ctx = run_checks(inv, None, None)
    s = PrepareSettings(network="ZZ", chunk="30min")
    s.mapping = auto_mapping(inv)
    PrepareRun(project, inv, s, ctx["span"], {}).run()
    ps = PickSettings(models=[{"model": "PhaseNet", "weights": "original"}], prepared="direct",
                      date_from="2026-08-10", date_to="2026-08-10")
    try:
        from workbench.picking import load_models
        _, cache = load_models(ps)
    except RuntimeError as exc:
        pytest.skip(f"model weights not available: {exc}")
    return project, ps, cache


def test_picks_every_arrival_in_notebook_columns(prepared):
    project, ps, cache = prepared
    res = PickRun(project, ps, cache=cache).run()
    df = pd.read_csv(res["master"])
    assert list(df.columns) == ["model", "station", "trace_id", "phase", "time_UTC", "confidence"]
    assert res["picks"] == 3 * 46 and set(df["model"]) == {"PhaseNet"}
    assert (df["time_UTC"].str.startswith("2026-08-10T06:30:0")).any(), "a pick on a file boundary"


def test_pick_stop_and_resume(prepared):
    project, ps, cache = prepared
    ps = PickSettings.from_json({**ps.to_json(), "p_threshold": 0.5, "s_threshold": 0.5})
    stop = threading.Event()
    first = PickRun(project, ps, cache=cache, stop=stop,
                    progress=lambda info: stop.set() if info["n"] == 1 else None).run()
    assert first["stopped"] and first["hours_run"] == 1
    second = PickRun(project, ps, cache=cache).run()
    assert second["hours_already_done"] == 1 and second["hours_run"] == 1 and second["picks"] == 3 * 46


@pytest.mark.parametrize("name", ["EdgePhase", "PhaseNO"])
def test_multistation_pickers_pick_synthetic_arrivals(tmp_path, name):
    """The authors' weights, verified, picking travel-time-consistent synthetic events on 8 stations."""
    pytest.importorskip("seisbench")
    from prepare_data import build_located
    from workbench import multistation as M
    from workbench.associate import coords_from
    from workbench.coords import load_stations
    from workbench.picking import read_prepared
    from workbench.checks import run_checks
    from workbench.prepare import PrepareRun, PrepareSettings, auto_mapping
    from workbench.project import Project
    from workbench.scan import build_inventory
    try:
        net = M.load(name, "cpu")
    except RuntimeError as exc:
        pytest.skip(f"weights not available here: {exc}")
    data, station_file, truth = build_located(tmp_path)
    project = Project.open(data)
    inv = build_inventory(data, project.dir)["inventory"]
    _, ctx = run_checks(inv, None, None)
    s = PrepareSettings(network="ZZ", chunk="30min")
    s.mapping = auto_mapping(inv)
    PrepareRun(project, inv, s, ctx["span"], {}).run()
    co = coords_from(load_stations(str(station_file))[0])
    t0, la, lo, z = truth[2]
    a, b = t0 - 20, t0 + 40
    st = read_prepared(project, "direct", a - 30, b + 30)
    st.detrend("demean")
    fn = M.pick_phaseno if name == "PhaseNO" else M.pick_edgephase
    rows = fn(net, st, co, a, b, 30)
    p = [r for r in rows if r[1] == "P"]
    assert len({r[0] for r in p}) >= 6, f"{name} picked P at only {len({r[0] for r in p})} of 8 stations"


def test_a_crash_mid_run_loses_nothing_finished(prepared):
    """The process dies abruptly after its first hour, as on a power cut; the resumed run redoes nothing."""
    import json
    import subprocess
    import sys
    from pathlib import Path
    project, ps, cache = prepared
    ps = PickSettings.from_json({**ps.to_json(), "models": [{"model": "PhaseNet", "weights": "original",
                                                              "p": 0.55, "s": 0.55}]})
    root = Path(__file__).resolve().parents[1]
    script = (f"import os, sys, json; sys.path.insert(0, {str(root)!r})\n"
              f"from workbench.project import Project\n"
              f"from workbench.picking import PickRun, PickSettings\n"
              f"p = Project.open({str(project.data_dir)!r}, {str(project.dir)!r})\n"
              f"s = PickSettings.from_json(json.loads({json.dumps(json.dumps(ps.to_json()))}))\n"
              f"PickRun(p, s, progress=lambda info: os._exit(3) if info['n'] == 1 else None).run()\n")
    r = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=600)
    assert r.returncode == 3, r.stderr[-2000:]
    done = [ln for ln in (project.logs / "done_pick.txt").read_text().splitlines() if ln.startswith(ps.tag + "\t")]
    assert len(done) == 1, "exactly the finished hour is recorded"
    hid = done[0].split("\t")[1]
    first = pd.read_csv(project.dir / "02_picks" / ps.tag / "hours" / f"picks_{hid}.csv")
    assert len(first) > 0, "the finished hour's file is complete"
    res = PickRun(project, ps, cache=cache).run()
    assert res["hours_already_done"] == 1 and res["hours_run"] == 1 and res["picks"] == 3 * 46


def test_a_broken_project_file_falls_back_to_the_last_good_copy(tmp_path):
    from workbench.project import Project
    data = tmp_path / "data"
    data.mkdir()
    p = Project.open(data, tmp_path / "results")
    p.settings["events"] = {"e_p": 0.5}
    p.save()
    p.settings["events"] = {"e_p": 0.6}
    p.save()
    (tmp_path / "results" / "project.json").write_text('{"events": {"e_p": 0.7', encoding="utf-8")   # cut short
    q = Project.open(data, tmp_path / "results")
    assert getattr(q, "restored_from_backup", False) and q.settings["events"]["e_p"] == 0.5


def test_running_short_of_memory_picks_in_smaller_groups(prepared, monkeypatch):
    """A picker that runs out of memory on more than two stations still finishes the hour, with the same picks."""
    import pandas as pd_
    import workbench.picking as P
    project, ps, cache = prepared
    models, cache = P.load_models(ps, cache)
    label, model = models[0]
    a = pd_.Timestamp("2026-08-10T06:00:00", tz="UTC").timestamp()
    st = P.read_prepared(project, "direct", a - 30, a + 3630)
    st.detrend("demean")
    full = P.run_model(label, model, st.copy(), a, a + 3600, ps, {})
    real = P.run_model

    def small_laptop(lbl, m, stream, w0, w1, s, coords, pad=P.PAD_S):
        if len({tr.stats.station for tr in stream}) > 2:
            raise RuntimeError("[enforce fail at alloc_cpu.cpp:114] DefaultCPUAllocator: not enough memory")
        return real(lbl, m, stream, w0, w1, s, coords, pad)

    monkeypatch.setattr(P, "run_model", small_laptop)
    notes = []
    grouped = P.pick_hour(label, model, st.copy(), a, a + 3600, ps, {}, note=notes.append)
    assert sorted(grouped) == sorted(full) and len(full) > 0, "the same picks, found in smaller groups"
    assert notes and "picked in groups of" in notes[0]
    with pytest.raises(ValueError):
        monkeypatch.setattr(P, "run_model", lambda *a_, **k: (_ for _ in ()).throw(ValueError("not memory")))
        P.pick_hour(label, model, st.copy(), a, a + 3600, ps, {})


def test_own_weights_pick_exactly_like_the_same_published_weights(prepared, tmp_path):
    """The published PhaseNet saved as if it were your own model: same picks, under its own label."""
    import seisbench.models as sbm
    from workbench.picking import OWN, model_label, own_base
    project, ps, cache = prepared
    base = str(tmp_path / "kamchatka_v1")
    sbm.PhaseNet.from_pretrained("original").save(base)
    assert own_base(base + ".json") == base == own_base(base + ".pt")
    own = {"model": "PhaseNet", "weights": OWN + base, "p": 0.3, "s": 0.3}
    assert model_label(own["model"], own["weights"]) == "PhaseNet-own-kamchatka_v1"
    s2 = PickSettings(models=[own], prepared="direct", date_from="2026-08-10", date_to="2026-08-10")
    res = PickRun(project, s2).run()
    df = pd.read_csv(res["master"])
    assert set(df["model"]) == {"PhaseNet-own-kamchatka_v1"} and res["picks"] == 3 * 46


def test_own_weights_never_run_when_switched_off(tmp_path, monkeypatch):
    import os
    monkeypatch.setenv("CATALOGUE_WORKBENCH_HOME", str(tmp_path / "home"))
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench import features as FT
    from workbench.gui.main_window import MainWindow
    win = MainWindow()
    pk = win.pick_page
    own = {"model": "PhaseNet", "weights": "file:/x/kamchatka_v1", "p": 0.3, "s": 0.3}
    pk.settings.own_models = [own]
    pk.settings.models = [{"model": "PhaseNet", "weights": "original", "p": 0.3, "s": 0.3}, dict(own)]
    pk.apply_features()
    assert pk.own_box.isHidden() and all(not m["weights"].startswith("file:") for m in pk.settings.models)
    FT.save({"own_weights": True})
    win.apply_features()
    assert not pk.own_box.isHidden() and pk._own_in_use() == [own] and pk.own_list.count() == 1
    win.close()
    app.processEvents()


def test_signal_to_noise_tells_arrivals_from_noise(prepared):
    """PhaseNet's picks on the synthetic earthquakes stand well above the noise; picks at random times do not."""
    import numpy as np
    from workbench import snr as SN
    from workbench.associate import load_picks
    project, ps, cache = prepared
    res = PickRun(project, ps, cache=cache).run()
    by_picker, folder = SN.run(project, res["master"])
    med = by_picker.set_index(["model", "phase"]).loc[("PhaseNet", "P"), "snr_median"]
    assert med > 3, by_picker
    picks = load_picks(res["master"])
    rng = np.random.default_rng(0)
    rand = picks.copy()
    rand["epoch"] = rng.uniform(picks["epoch"].min() + 60, picks["epoch"].max() - 60, len(rand))
    from workbench.prepare import direct_view
    noise = SN.pick_snr(direct_view(project), rand)
    assert 0.5 < float(noise["snr"].median()) < 2.0, noise["snr"].describe()
    import os
    assert all(os.path.exists(os.path.join(folder, f)) for f in ("snr.csv", "snr_summary.csv", "snr_by_station.csv",
                                                                  "snr_settings.json"))
