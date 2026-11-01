"""1.0.12: combining finished pick runs, and several merge and consensus configurations in one build."""

import json
import os
import time
from types import SimpleNamespace

import pandas as pd
import pytest

from test_consensus import _picks, _run


def _two_runs(tmp_path):
    st, co, path = _picks(tmp_path)
    allp = pd.read_csv(path)
    proj = SimpleNamespace(dir=tmp_path / "proj", settings={})
    a = proj.dir / "02_picks" / "EQT0.3+PhaseNet0.3"
    b = proj.dir / "02_picks" / "VolPick0.39+PhaseNet0.5"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    allp[allp.model.isin(["EQT", "PhaseNet"])].to_csv(a / "all_picks.csv", index=False)
    allp[allp.model.isin(["VolPick", "PhaseNet"])].to_csv(b / "all_picks.csv", index=False)
    return proj, a, b, st, co


def test_combining_runs_numbers_a_repeated_picker_and_refreshes(tmp_path):
    from workbench.picking import combine_runs, refresh_combined
    proj, a, b, st, co = _two_runs(tmp_path)
    out = combine_runs(proj, [a.name, b.name])
    c = pd.read_csv(out)
    assert sorted(c.model.unique()) == ["EQT", "PhaseNet", "PhaseNet_2", "VolPick"]
    meta = json.loads((out.parent / "combined.json").read_text())
    assert meta["renamed"] == {f"PhaseNet ({b.name})": "PhaseNet_2"} and meta["runs"] == [a.name, b.name]
    assert "PhaseNet (VolPick0.39+PhaseNet0.5) is PhaseNet_2" in (out.parent / "README.md").read_text()
    n0 = len(c)
    time.sleep(1.1)
    extra = pd.read_csv(a / "all_picks.csv").head(5)
    pd.concat([pd.read_csv(a / "all_picks.csv"), extra]).to_csv(a / "all_picks.csv", index=False)
    refresh_combined(proj)
    assert len(pd.read_csv(out)) == n0 + 5, "built again when a run changed"
    from workbench.gui.events_page import pick_runs
    assert any(lab.startswith("Combined_") for lab, _ in pick_runs(proj))


def test_several_merges_and_consensus_in_one_build(tmp_path):
    st, co, path = _picks(tmp_path)
    s, out = _run(tmp_path, "m", st, co, path, write_merged=True, merged_pickers=["PhaseNet", "VolPick"],
                  extra_merges=[{"pickers": ["EQT", "VolPick"], "rule": "confidence"}],
                  extra_consensus=[{"pickers": ["EQT", "VolPick"], "min": 2, "within": 1.0}])
    cats = out / "cat" / "catalogues"
    for name in ("MERGED_PhaseNet+VolPick", "MERGED_EQT+VolPick_confidence"):
        assert (cats / name / "merge_sources.csv").exists(), name
    ev = out / "ev"
    assert (ev / "catalogue_CONSENSUS_ALL.csv").exists(), "the Events page's own consensus keeps its names"
    assert (ev / "catalogue_CONSENSUS_2of2_EQT+VolPick_within1s_ALL.csv").exists()
    from workbench.associate import AssocSettings, settings_for
    from workbench.merge import parse_merge_label
    assert parse_merge_label("MERGED_EQT+VolPick_confidence") == (["EQT", "VolPick"], "confidence")
    from workbench.derive import REFERENCE, REFERENCE_NAME, resolve
    sm, _ = resolve(AssocSettings(window_mode="fixed", picker_margins={
        "EQT": [0.2, 0.3, "measured from 43 manual events"], "VolPick": [0.4, 0.5, "measured from 43 manual events"]}),
        REFERENCE, REFERENCE_NAME)
    sp, _ = settings_for(sm, "MERGED_EQT+VolPick_confidence")
    assert (sp.e_p, sp.e_sp) == (0.4, 0.5), "margins from the pickers named in the label"


def test_the_events_page_adds_and_removes_configurations(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    st, co, path = _picks(tmp_path)
    win = MainWindow()
    ev = win.events_page
    ev.project = SimpleNamespace(dir=tmp_path, settings={}, save=lambda: None)
    ev.source.addItem("run", str(path))
    ev.source.setCurrentIndex(ev.source.count() - 1)
    ev._source_changed()
    for m, b in ev.merge_boxes.items():
        b.setChecked(m in ("EQT", "VolPick"))
    ev._add_merge()
    for m, b in ev.cons_boxes.items():
        b.setChecked(m in ("PhaseNet", "VolPick"))
    ev._add_cons()
    assert ev.settings.extra_merges == [{"pickers": ["EQT", "VolPick"], "rule": "accuracy"}]
    assert ev.settings.extra_consensus[0]["pickers"] == ["PhaseNet", "VolPick"]
    assert ev.more_merges.item(0).text() == "MERGED_EQT+VolPick"
    assert ev.more_cons.item(0).text().startswith("CONSENSUS_2of2_PhaseNet+VolPick")
    ev.more_merges.setCurrentRow(0)
    ev._del_merge()
    assert ev.settings.extra_merges == [] and ev.more_merges.count() == 0
    ev.project = None
    win.close()
    app.processEvents()
