"""1.0.2: the Events page in sections, earlier runs moved aside, the hypocentre check switched off, stations without
coordinates named, Clear results, and the language switched in the running window."""

import os
from types import SimpleNamespace

import pandas as pd
import pytest

from test_consensus import _picks, _run


def _qt():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    return QtWidgets, QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_the_new_layout_carries_every_setting(tmp_path):
    """Layout only: settings loaded into the page and read back are the same, field by field."""
    QtWidgets, app = _qt()
    from workbench.associate import AssocSettings
    from workbench.gui.main_window import MainWindow
    st, co, path = _picks(tmp_path)
    win = MainWindow()
    ev = win.events_page
    ev.source.addItem("run", str(path))
    ev.source.setCurrentIndex(ev.source.count() - 1)
    want = AssocSettings(min_sta=5, min_phases=7, min_s=2, dedup_s=0.7, match_s=1.4, write_hq=False,
                         write_consensus=True, consensus_min=3, consensus_pickers=["EQT", "PhaseNet", "VolPick"],
                         write_merged=True, merged_pickers=["PhaseNet", "VolPick"], merge_rule="confidence",
                         hq_min_stations=6, hq_min_phases=8, hq_min_pairs=2, hq_min_p_conf=0.6, hypo_filter="off",
                         pairwise=True, sp_limit="strict")
    store = {"settings": {}}
    ev.project = SimpleNamespace(settings=store["settings"], save=lambda: None, dir=tmp_path)
    ev.settings = AssocSettings.from_json(want.to_json())
    ev.refresh()
    ev._source_changed()
    ev._edited()
    got = ev.settings.to_json()
    for k in ("min_sta", "min_phases", "min_s", "dedup_s", "match_s", "write_hq", "write_consensus", "consensus_min",
              "consensus_pickers", "write_merged", "merged_pickers", "merge_rule", "hq_min_stations", "hq_min_phases",
              "hq_min_pairs", "hq_min_p_conf", "hypo_filter", "pairwise", "sp_limit"):
        assert got[k] == want.to_json()[k], k
    assert ev.write_merged.isCheckable() and ev.write_cons.isChecked() and not ev.write_hq.isChecked()
    ev.project = None
    win.close()
    app.processEvents()


def test_each_build_moves_the_previous_run_aside(tmp_path):
    st, co, path = _picks(tmp_path)
    s, out = _run(tmp_path, "p", st, co, path, write_merged=True, merged_pickers=["PhaseNet", "VolPick"])
    cats = out / "cat" / "catalogues"
    assert (cats / "MERGED_PhaseNet+VolPick").is_dir()
    s2, out2 = _run(tmp_path, "p", st, co, path)            # the same project, the merge switched off
    assert not (cats / "MERGED_PhaseNet+VolPick").exists(), "no stale catalogue from the earlier run"
    earlier = list((out / "cat" / "previous").glob("*"))
    assert len(earlier) == 1 and (earlier[0] / "catalogues" / "MERGED_PhaseNet+VolPick").is_dir()
    assert (earlier[0] / "03_events").is_dir(), "the earlier 03_events too"


def test_the_hypocentre_check_switched_off(tmp_path):
    from workbench.exports import export
    st, co, path = _picks(tmp_path)
    s, out = _run(tmp_path, "off", st, co, path, hypo_filter="off")
    ev = pd.read_csv(out / "cat" / "catalogues" / "EQT" / "events_EQT.csv")
    assert (ev["hypo_check"] == "not run: switched off").all() and ev["hypo_lat"].isna().all()
    summ = pd.read_csv(out / "cat" / "summary.csv").set_index("picker")
    assert bool(summ.loc["EQT", "hypo_off_ALL"]) and summ.loc["EQT", "hypo_tested_ALL"] == 0
    r = export(str(out / "cat"), "EQT", co, 0.17, 0.52)
    assert r["events_hypodd"] == 0 and "switched off" in r["hypodd_none_because"]


def test_stations_without_coordinates_are_named():
    from workbench.associate import AssocSettings
    from workbench.derive import REFERENCE, REFERENCE_NAME, resolve
    co = {"A": (52.0, 158.0, 0.0), "B": (52.1, 158.1, 0.0), "C": (52.0, 158.2, 0.0)}
    _, lines = resolve(AssocSettings(), REFERENCE, REFERENCE_NAME, co, {"A", "B", "C", "MGF01", "MGF02"})
    assert lines[0].startswith("WARNING: only 3 of the 5 stations with picks have coordinates") and "MGF01, MGF02" in lines[0]


def test_clear_results_moves_what_was_ticked(tmp_path):
    from workbench.gui.clear_dialog import choices, clear
    for d in ("02_picks/runA", "02_picks/runB", "03_events", "05_catalogue/catalogues", "05_catalogue/previous/x",
              "04_located"):
        (tmp_path / d).mkdir(parents=True)
        (tmp_path / d / "f.txt").write_text("x")
    labels = [c[0] for c in choices(tmp_path)]
    assert labels == ["Pick run runA", "Pick run runB", "Events and catalogues (03_events, 05_catalogue)",
                      "Earlier runs kept in 05_catalogue/previous", "Located events (04_located)"]
    paths = dict(choices(tmp_path))
    dest = clear(tmp_path, paths["Pick run runA"] + paths["Events and catalogues (03_events, 05_catalogue)"])
    assert (dest / "02_picks" / "runA" / "f.txt").exists() and (dest / "03_events" / "f.txt").exists()
    assert (tmp_path / "02_picks" / "runB").exists() and (tmp_path / "05_catalogue" / "previous").exists()
    assert not (tmp_path / "02_picks" / "runA").exists()


def test_the_language_switches_in_the_running_window(tmp_path, monkeypatch):
    QtWidgets, app = _qt()
    monkeypatch.setenv("CATALOGUE_WORKBENCH_HOME", str(tmp_path / "home"))
    from workbench import features as FT
    from workbench import i18n
    from workbench.gui.main_window import MainWindow
    win = MainWindow()
    a = FT.load_appearance()
    FT.save_appearance({**a, "language": "ru"})
    new = win.restart()
    assert "&Проект" in [x.text() for x in new.menuBar().actions()]
    FT.save_appearance({**a, "language": "en"})
    back = new.restart()
    assert "&Project" in [x.text() for x in back.menuBar().actions()]
    i18n.load("en")
    back.close()
    app.processEvents()
