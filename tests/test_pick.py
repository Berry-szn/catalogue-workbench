"""Stage 3 engine. The picking part is skipped when SeisBench or the weights are not available."""

import os
import threading
import time
from datetime import datetime, timezone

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
    assert "upper limit" in t and "hours already picked take no time" in t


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


def test_preparing_more_days_keeps_finished_hours(prepared):
    """No-copy picking: an hour's fingerprint covers only its own raw files and the settings, so preparing a longer
    date range or adding files for other days does not make finished hours count as not done (a report on rc14)."""
    import json
    project, ps, cache = prepared
    plan_path = project.dir / "01_prepared" / "direct" / "plan.json"
    orig = plan_path.read_text(encoding="utf-8")
    try:
        before = {h[0]: h[4] for h in PickRun(project, ps).plan()}
        plan = json.loads(orig)
        plan["settings"]["date_to"] = "2026-09-30"
        if plan.get("range"):
            plan["range"] = [plan["range"][0], plan["range"][1] + 40 * 86400]
        later = datetime(2026, 8, 20, tzinfo=timezone.utc).timestamp()
        plan["env"].append({"path": "LATER/later_day.mseed", "start": later, "end": later + 86400, "size": 1000})
        plan_path.write_text(json.dumps(plan), encoding="utf-8")
        assert {h[0]: h[4] for h in PickRun(project, ps).plan()} == before
        plan["settings"]["target_rate"] = 50.0
        plan_path.write_text(json.dumps(plan), encoding="utf-8")
        after = {h[0]: h[4] for h in PickRun(project, ps).plan()}
        assert all(after[k] != before[k] for k in before), "a changed setting still means picking again"
    finally:
        plan_path.write_text(orig, encoding="utf-8")


def test_hours_picked_by_an_earlier_version_are_kept(prepared):
    project, ps, cache = prepared
    PickRun(project, ps, cache=cache).run()
    done_path = project.logs / "done_pick.txt"
    orig = done_path.read_text(encoding="utf-8")
    try:
        old = "\n".join(f"{a}\t{b}\t0123456789abcdef" if a == ps.tag else ln
                        for ln in orig.splitlines() for a, b, *_ in [ln.split("\t") + ["", ""]]) + "\n"
        done_path.write_text(old, encoding="utf-8")
        run = PickRun(project, ps, cache=cache)
        hours = run.plan()
        todo, kept = run.todo(hours, run._done())
        assert not todo and len(kept) == len(hours), "unchanged data: every hour kept, nothing picked again"
        from workbench.prepare import direct_view
        dv = direct_view(project)
        h = hours[0]
        raw = [dv.data_dir / p for p in dv._rows(h[1] - 60, h[2] + 60).index]
        future = time.time() + 3600
        was = raw[0].stat()
        os.utime(raw[0], (future, future))
        todo, kept = run.todo(hours, run._done())
        reads = [x[0] for x in hours if raw[0] in [dv.data_dir / p for p in dv._rows(x[1] - 60, x[2] + 60).index]]
        assert sorted(x[0] for x in todo) == sorted(reads), "exactly the hours that read the changed file"
        res = PickRun(project, ps, cache=cache).run()
        assert res["hours_kept_from_earlier_version"] == len(hours) - len(todo)
        os.utime(raw[0], ns=(was.st_atime_ns, was.st_mtime_ns))    # the shared test data as they were
    finally:
        done_path.write_text(orig, encoding="utf-8")


def test_the_fingerprint_holds_only_what_changes_picks():
    from workbench.picking import pick_key
    s = PickSettings(prepared="direct")
    other = PickSettings.from_json({**s.to_json(), "device": "cuda", "date_from": "2026-08-01", "date_to": "2026-10-06"})
    assert pick_key(other) == pick_key(s) and set(pick_key(s)) == {"models", "own", "prepared"}
    s.models[0]["p"] = 0.5
    assert pick_key(s) != pick_key(other), "a threshold does change the picks"


def test_copied_files_keep_hours_from_an_earlier_version(prepared, tmp_path):
    project, ps, cache = prepared
    s = PickSettings(models=ps.models, prepared="30min", date_from=ps.date_from, date_to=ps.date_to)
    run = PickRun(project, s)
    run.hours_dir.mkdir(parents=True, exist_ok=True)
    src = tmp_path / "unit.mseed"
    src.write_bytes(b"x")
    old = time.time() - 3600
    os.utime(src, (old, old))
    picks = run.hours_dir / "picks_2026-08-10-05.csv"
    picks.write_text("x\n")
    h = ("2026-08-10-05", 0.0, 3600.0, [src], "v2:new")
    todo, kept = run.todo([h], {(s.tag, h[0]): "0123456789abcdef"})
    assert not todo and kept == [(h[0], "v2:new")], "file unchanged since: kept"
    os.utime(src, (time.time() + 60, time.time() + 60))
    todo, kept = run.todo([h], {(s.tag, h[0]): "0123456789abcdef"})
    assert todo == [h] and not kept, "file rewritten since: picked again"
    picks.unlink()


def _fresh(ps, p):
    """The same picker with another threshold: a new run, with nothing done yet."""
    return PickSettings(models=[{**ps.models[0], "p": p, "s": p}], prepared="direct",
                        date_from=ps.date_from, date_to=ps.date_to)


def test_unreadable_data_stops_the_run_and_nothing_is_marked_done(prepared):
    """A disconnected data drive (a report on rc17: 146 hours marked done in a minute with nothing read)."""
    project, ps, cache = prepared
    s = _fresh(ps, 0.31)
    data = project.data_dir
    away = data.with_name(data.name + "_unplugged")
    os.rename(data, away)
    try:
        res = PickRun(project, s, cache=cache).run()
        assert res["hours_run"] == 0 and res["hours_unreadable"] == 2 and "cannot be read" in res["stopped_unreadable"]
        done = (project.logs / "done_pick.txt").read_text(encoding="utf-8") if (project.logs / "done_pick.txt").exists() else ""
        assert s.tag not in done, "nothing is marked done"
        assert not list(PickRun(project, s).hours_dir.glob("picks_*.csv")), "and nothing is written"
    finally:
        os.rename(away, data)
    res = PickRun(project, s, cache=cache).run()
    assert res["hours_run"] == 2 and not res["stopped_unreadable"] and res["picks"] > 0, "picked once it is back"


def test_empty_hours_from_an_earlier_version_are_picked_again(prepared):
    project, ps, cache = prepared
    PickRun(project, ps, cache=cache).run()
    run = PickRun(project, ps)
    hours = run.plan()
    first = run.hours_dir / f"coverage_{hours[0][0]}.json"
    done_path = project.logs / "done_pick.txt"
    orig_done, orig_cov = done_path.read_text(encoding="utf-8"), first.read_text(encoding="utf-8")
    try:
        old = "\n".join(f"{a}\t{b}\t0123456789abcdef" if a == ps.tag else ln
                        for ln in orig_done.splitlines() for a, b, *_ in [ln.split("\t") + ["", ""]]) + "\n"
        done_path.write_text(old, encoding="utf-8")
        first.write_text("{}", encoding="utf-8")            # recorded by an earlier version with nothing read
        todo, kept = run.todo(hours, run._done())
        assert [h[0] for h in todo] == [hours[0][0]] and run.repaired == [hours[0][0]]
        assert len(kept) == len(hours) - 1, "hours that read data are kept"
    finally:
        done_path.write_text(orig_done, encoding="utf-8")
        first.write_text(orig_cov, encoding="utf-8")


def test_a_readable_hour_without_data_is_done_and_not_retried(prepared, monkeypatch):
    from obspy import Stream
    import workbench.picking as P
    project, ps, cache = prepared
    s = _fresh(ps, 0.33)
    monkeypatch.setattr(P, "read_prepared", lambda *a, **k: Stream())   # files there, no data in the hour
    res = PickRun(project, s, cache=cache).run()
    assert res["hours_run"] == 2 and res["hours_unreadable"] == 0
    run = PickRun(project, s)
    todo, kept = run.todo(run.plan(), run._done())
    assert not todo and not run.repaired, "a genuine gap is done, not picked again every time"


def test_stop_while_reading_leaves_that_hour_to_be_picked_again(prepared, monkeypatch):
    """1.0.5: Stop is checked after an hour is read and between pickers; the hour in progress is never written."""
    from workbench import picking as PK
    project, ps, cache = prepared
    ps = PickSettings.from_json({**ps.to_json(), "p_threshold": 0.45, "s_threshold": 0.45})
    stop, said = threading.Event(), []
    real = PK.read_prepared

    def read_then_stop(*a, **k):
        st = real(*a, **k)
        stop.set()                                   # Stop pressed while this hour was being read
        return st
    monkeypatch.setattr(PK, "read_prepared", read_then_stop)
    first = PickRun(project, ps, cache=cache, stop=stop, progress=said.append).run()
    assert first["stopped"] and first["hours_run"] == 0
    run = PickRun(project, ps, cache=cache)
    assert not list(run.hours_dir.glob("picks_*.csv")), "the abandoned hour wrote nothing"
    assert any("Stopping: writing the results" in d.get("message", "") for d in said)
    assert all("n" in d for d in said), "every message carries the usual fields"
    monkeypatch.setattr(PK, "read_prepared", real)
    second = PickRun(project, ps, cache=cache).run()
    assert second["hours_already_done"] == 0 and second["picks"] == 3 * 46
