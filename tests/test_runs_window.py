"""1.0.17: the Runs window (names, raising a threshold, removing) and combining with a name and per-picker decisions."""

import json
import os
import time
from types import SimpleNamespace

import pandas as pd
import pytest

from test_join_and_show_runs import _run


def test_names_raise_threshold_and_dependents(tmp_path):
    from workbench import runs as R
    d = _run(tmp_path, "PhaseNet0.3", "PhaseNet", ["2026-08-14", "2026-08-15"], 0.3, rates=True)
    rates = pd.read_csv(d / "rates_per_day.csv")
    rates["hours_of_data"] = 12.0
    rates.to_csv(d / "rates_per_day.csv", index=False)
    before = (d / "all_picks.csv").read_bytes()
    assert R.made_by(d) == "picked" and R.label(d) == "PhaseNet0.3"
    R.set_label(d, "PhaseNet, first run")
    assert R.label(d) == "PhaseNet, first run" and d.exists(), "the folder keeps its name"
    out = R.raise_threshold(tmp_path, "PhaseNet0.3", {"PhaseNet": 0.4}, "PhaseNet at 0.4")
    new = pd.read_csv(out)
    assert len(new) and new["confidence"].min() >= 0.4
    r2 = pd.read_csv(out.parent / "rates_per_day.csv")
    day0 = new[new["time_UTC"].str.startswith("2026-08-14") & (new["station"] == "S0")]
    assert int(r2.iloc[0]["picks"]) == len(day0) and r2.iloc[0]["picks_per_day"] == pytest.approx(len(day0) * 2.0)
    assert R.made_by(out.parent) == "threshold raised" and R.label(out.parent) == "PhaseNet at 0.4"
    assert (d / "all_picks.csv").read_bytes() == before, "the original run is not changed"
    with pytest.raises(FileExistsError):
        R.raise_threshold(tmp_path, "PhaseNet0.3", {"PhaseNet": 0.5}, "PhaseNet at 0.4")
    (tmp_path / "02_picks" / "Mix").mkdir()
    (tmp_path / "02_picks" / "Mix" / "combined.json").write_text(json.dumps({"runs": ["PhaseNet0.3", "X"]}))
    (tmp_path / "05_catalogue").mkdir()
    (tmp_path / "05_catalogue" / "README.md").write_text("picks: C:\\proj\\02_picks\\PhaseNet0.3\\all_picks.csv")
    made, built = R.dependents(tmp_path, "PhaseNet0.3")
    assert made == ["Mix"] and built
    dest = R.move_to_cleared(tmp_path, "PhaseNet at 0.4")
    assert not out.parent.exists() and (dest / "02_picks" / "PhaseNet at 0.4" / "all_picks.csv").exists()


def test_decisions_and_named_combining(tmp_path):
    from workbench.picking import combine_named, refresh_combined, suggest_decisions
    proj = SimpleNamespace(dir=tmp_path, settings={})
    _run(tmp_path, "VolPickPN0.39", "VolPick-PhaseNet", ["2026-08-01", "2026-08-02"], 0.39, rates=True)
    _run(tmp_path, "Notebook", "VolPick_PhaseNet", ["2026-08-14", "2026-08-15", "2026-08-16"], 0.2)
    _run(tmp_path, "PhaseNetA", "PhaseNet", ["2026-08-01", "2026-08-02"], 0.3, rates=True)
    _run(tmp_path, "PhaseNetB", "PhaseNet", ["2026-08-01", "2026-08-02"], 0.5)
    sug = suggest_decisions(proj, ["VolPickPN0.39", "Notebook", "PhaseNetA", "PhaseNetB"])
    assert sug["volpickphasenet"]["decision"] == "join" and "different days" in sug["volpickphasenet"]["why"]
    assert sug["phasenet"]["decision"] == "apart" and "same days" in sug["phasenet"]["why"]
    assert suggest_decisions(proj, ["VolPickPN0.39", "PhaseNetA"])["phasenet"]["decision"] == "single"
    out = combine_named(proj, ["VolPickPN0.39", "Notebook", "PhaseNetA", "PhaseNetB"], "All mine")
    c = pd.read_csv(out)
    assert set(c["model"]) == {"VolPick-PhaseNet", "PhaseNet", "PhaseNet_4"}
    assert c[c["model"] == "VolPick-PhaseNet"]["confidence"].min() >= 0.39
    meta = json.loads((out.parent / "combined.json").read_text())
    assert meta["record"]["VolPick-PhaseNet"]["decision"] == "joined" and meta["label"] == "All mine"
    assert (out.parent / "run_label.txt").read_text() == "All mine"
    out2 = combine_named(proj, ["VolPickPN0.39", "Notebook"], "Kept apart", {"volpickphasenet": "apart"})
    assert set(pd.read_csv(out2)["model"]) == {"VolPick-PhaseNet", "VolPick_PhaseNet_2"}, "a decision can be changed"
    with pytest.raises(FileExistsError):
        combine_named(proj, ["VolPickPN0.39", "Notebook"], "Kept apart")
    n0 = len(c)
    time.sleep(1.1)
    src = tmp_path / "02_picks" / "Notebook" / "all_picks.csv"
    extra = pd.DataFrame([{"model": "VolPick_PhaseNet", "station": "S0", "trace_id": "XX.S.", "phase": "P",
                           "time_UTC": "2026-08-17T01:00:00.000000", "confidence": 0.9}])
    pd.concat([pd.read_csv(src), extra]).to_csv(src, index=False)
    refresh_combined(proj)
    c2 = pd.read_csv(out)
    assert len(c2) == n0 + 1 and set(c2["model"]) == {"VolPick-PhaseNet", "PhaseNet", "PhaseNet_4"}, "rebuilt the same way"


def test_the_runs_and_combine_windows(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtCore import Qt
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench import runs as R
    from workbench.gui.main_window import MainWindow
    from workbench.gui.runs_dialog import CombineDialog
    _run(tmp_path, "VolPickPN0.39", "VolPick-PhaseNet", ["2026-08-01", "2026-08-02"], 0.39, rates=True)
    _run(tmp_path, "Notebook", "VolPick_PhaseNet", ["2026-08-14", "2026-08-15", "2026-08-16"], 0.2)
    R.set_label(tmp_path / "02_picks" / "Notebook", "Notebook VolPick")
    win = MainWindow()
    win._testing = True
    win.project = SimpleNamespace(dir=tmp_path, data_dir=tmp_path, settings={}, save=lambda: None)
    dlg = win.open_runs()
    t0 = time.time()
    def counting():
        return dlg.table.rowCount() == 0 or any(dlg.table.item(r, 2).text() == "counting..." for r in range(dlg.table.rowCount()))
    while (win.busy() or counting()) and time.time() - t0 < 30:
        app.processEvents()
        time.sleep(0.02)
    names = {dlg.table.item(r, 0).text(): dlg.table.item(r, 1).text() for r in range(dlg.table.rowCount())}
    assert names == {"VolPickPN0.39": "picked", "Notebook VolPick": "imported"} or names == {
        "VolPickPN0.39": "picked", "Notebook VolPick": "picked"}
    assert "VolPick-PhaseNet 0.39" in dlg.table.item([r for r in range(2) if dlg.table.item(r, 0).text() == "VolPickPN0.39"][0], 2).text()
    cd = CombineDialog(win)
    for i in range(cd.list.count()):
        cd.list.item(i).setCheckState(Qt.Checked)
    assert cd.plan.rowCount() == 1 and cd.boxes["volpickphasenet"].currentData() == "join"
    assert cd.name.text() == "VolPick-PhaseNet, 5 days"
    cd._ok()
    assert cd.result_path is not None and R.label(cd.result_path.parent) == "VolPick-PhaseNet, 5 days"
    win.project = None
    win.close()
    app.processEvents()
