"""1.0.15: any run's results on the Pick page, and joining the same picker from runs covering different days."""

import json
import os
import time
from types import SimpleNamespace

import pandas as pd
import pytest


def _run(root, name, model, days, low, rates=False):
    d = root / "02_picks" / name
    d.mkdir(parents=True)
    rows = []
    for i, day in enumerate(days):
        for k in range(10):
            rows.append({"model": model, "station": f"S{k % 3}", "trace_id": "XX.S.", "phase": "PS"[k % 2],
                         "time_UTC": f"{day}T{k:02d}:00:00.000000", "confidence": round(low + 0.05 * (k % 5), 3)})
    pd.DataFrame(rows).to_csv(d / "all_picks.csv", index=False)
    if rates:
        pd.DataFrame([{"day": days[0], "model": model, "station": "S0", "p_picks": 2, "s_picks": 2, "picks": 4,
                       "hours_of_data": 24.0, "picks_per_day": 4.0, "verdict": "usual"}]).to_csv(d / "rates_per_day.csv", index=False)
    return d


def test_rates_are_estimated_for_an_imported_run(tmp_path):
    from workbench.picking import run_result
    d = _run(tmp_path, "Notebook", "VolPick_PhaseNet", ["2026-08-14", "2026-08-15"], 0.2)
    r = run_result(d)
    assert r["estimated_rates"] and len(r["picks"]) == 20
    per = pd.DataFrame(r["rates"])
    assert set(per["day"]) == {"2026-08-14", "2026-08-15"} and per["picks"].sum() == 20
    assert not run_result(_run(tmp_path, "Here", "PhaseNet", ["2026-08-14"], 0.3, rates=True))["estimated_rates"]


def test_joining_makes_one_picker_at_one_threshold(tmp_path):
    from workbench.picking import combine_runs, refresh_combined
    proj = SimpleNamespace(dir=tmp_path, settings={})
    _run(tmp_path, "VolPickPN0.39", "VolPick-PhaseNet", ["2026-08-01", "2026-08-02"], 0.39, rates=True)
    _run(tmp_path, "Notebook", "VolPick_PhaseNet", ["2026-08-02", "2026-08-03", "2026-08-04"], 0.2)
    out = combine_runs(proj, ["VolPickPN0.39", "Notebook"], join=True)
    j = pd.read_csv(out)
    assert set(j["model"]) == {"VolPick-PhaseNet"}, "one picker, under the name this program uses"
    assert j["confidence"].min() >= 0.39, "every part cut to the highest threshold"
    day = j["time_UTC"].str[:10]
    assert sorted(day.unique()) == ["2026-08-01", "2026-08-02", "2026-08-03", "2026-08-04"]
    assert (day == "2026-08-02").sum() == 10, "a day in both runs is taken from the first run only"
    meta = json.loads((out.parent / "combined.json").read_text())
    assert meta["join"] and meta["joined"]["VolPick-PhaseNet"]["parts"][1]["days_left_to_an_earlier_run"] == ["2026-08-02"]
    assert "threshold 0.39 for every day" in (out.parent / "README.md").read_text()
    assert out.parent.name.startswith("Joined_")
    n0 = len(j)
    time.sleep(1.1)
    src = tmp_path / "02_picks" / "Notebook" / "all_picks.csv"
    extra = pd.DataFrame([{"model": "VolPick_PhaseNet", "station": "S0", "trace_id": "XX.S.", "phase": "P",
                           "time_UTC": "2026-08-05T01:00:00.000000", "confidence": 0.9}])
    pd.concat([pd.read_csv(src), extra]).to_csv(src, index=False)
    refresh_combined(proj)
    j2 = pd.read_csv(out)
    assert len(j2) == n0 + 1 and set(j2["model"]) == {"VolPick-PhaseNet"}, "rebuilt, still joined"


def test_the_pick_page_shows_ticked_pickers_from_any_runs(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtCore import Qt
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    _run(tmp_path, "PhaseNet0.3+EQT0.3", "PhaseNet", ["2026-08-14", "2026-08-15"], 0.3, rates=True)
    _run(tmp_path, "Notebook EdgePhase", "EdgePhase", ["2026-08-14", "2026-08-15", "2026-08-16"], 0.05)
    win = MainWindow()
    pp = win.pick_page
    pp.project = win.project = SimpleNamespace(dir=tmp_path, settings={}, save=lambda: None)
    pp._fill_show_runs()
    items = {pp.show_list.item(i).text(): pp.show_list.item(i) for i in range(pp.show_list.count())}
    assert set(items) == {"PhaseNet \u00b7 PhaseNet0.3+EQT0.3", "EdgePhase \u00b7 Notebook EdgePhase"}
    for it in items.values():
        it.setCheckState(Qt.Checked)                   # starts counting both runs in the background
    t0 = time.time()
    while (win.busy() or pp.table.rowCount() == 0 or getattr(pp, "_counting", False)) and time.time() - t0 < 30:
        app.processEvents()
        time.sleep(0.02)
    models = {pp.table.item(r, 0).text() for r in range(pp.table.rowCount())}
    assert models == {"PhaseNet", "EdgePhase"}, models
    assert len(pp.sweep.figure.axes[0].get_lines()) == 2 and len(pp.daily.figure.axes[0].get_lines()) == 2
    assert "estimated" in pp.where.text()
    assert (tmp_path / "02_picks" / "Notebook EdgePhase" / "pick_summary.json").exists()
    pp.project = win.project = None
    win.close()
    app.processEvents()


def test_the_summary_matches_the_picks_and_is_kept(tmp_path):
    from workbench.picking import run_models, run_summary, summary_sweep, threshold_sweep, _summary_valid
    d = _run(tmp_path, "Notebook VolPick", "VolPick_PhaseNet", ["2026-08-14", "2026-08-15"], 0.2)
    s1 = run_summary(d)
    picks = pd.read_csv(d / "all_picks.csv")
    assert s1["picks"] == len(picks) and sum(r[4] for r in s1["counts"]) == len(picks)
    a = summary_sweep(s1, start=0.2).sort_values(["model", "phase", "threshold"]).reset_index(drop=True)
    b = threshold_sweep(picks, start=0.2).sort_values(["model", "phase", "threshold"]).reset_index(drop=True)
    assert a[["threshold", "model", "phase", "picks"]].equals(b[["threshold", "model", "phase", "picks"]]), "same sweep"
    assert _summary_valid(d) is not None and run_models(d) == ["VolPick_PhaseNet"]
    time.sleep(1.1)
    pd.concat([picks, picks.head(3)]).to_csv(d / "all_picks.csv", index=False)
    assert _summary_valid(d) is None, "the picks changed, so the summary is counted again"
    assert run_summary(d)["picks"] == len(picks) + 3


def test_two_million_picks_are_counted_in_reasonable_time(tmp_path):
    import numpy as np
    from workbench.picking import run_summary
    d = tmp_path / "02_picks" / "Big"
    d.mkdir(parents=True)
    n = 2_000_000
    rng = np.random.default_rng(1)
    days = pd.date_range("2026-08-14", periods=51).strftime("%Y-%m-%d").to_numpy()
    df = pd.DataFrame({"model": "VolPick-EQT", "station": np.array([f"S{i:02d}" for i in range(30)])[rng.integers(0, 30, n)],
                       "trace_id": "XX.S.", "phase": np.where(rng.random(n) < 0.5, "P", "S"),
                       "time_UTC": np.char.add(days[rng.integers(0, 51, n)].astype(str), "T01:02:03.000000"),
                       "confidence": np.round(rng.uniform(0.2, 1.0, n), 4)})
    df.to_csv(d / "all_picks.csv", index=False)
    t0 = time.time()
    s = run_summary(d)
    first = time.time() - t0
    t0 = time.time()
    run_summary(d)
    again = time.time() - t0
    assert s["picks"] == n and first < 60 and again < 2, (first, again)

def test_the_import_window_suggests_this_programs_names():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.import_dialog import ImportDialog
    st = {n: {"picks": 1, "P": 1, "S": 0, "min_prob": 0.2, "max_prob": 0.9, "days": {"2026-08-14"}, "stations": {"A"}}
          for n in ("EQTransformer", "VolPick_PhaseNet", "VolPick_EQTransformer", "EdgePhase")}
    d = ImportDialog(None, ["x.csv"], st, "Imported x")
    assert {k: v[0] for k, v in d.choices().items()} == {"EQTransformer": "EQT", "VolPick_PhaseNet": "VolPick-PhaseNet",
                                                          "VolPick_EQTransformer": "VolPick-EQT", "EdgePhase": "EdgePhase"}
    d.close()
    app.processEvents()
