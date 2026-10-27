"""A project whose catalogue was built by an earlier version, opened in this one (a report from rc10)."""

import os
import time
from types import SimpleNamespace

import pandas as pd
import pytest

from test_pipeline import _ring


def _qt():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    return QtWidgets, QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def test_an_old_summary_is_shown_not_a_crash(tmp_path):
    QtWidgets, app = _qt()
    from workbench.gui.main_window import MainWindow
    (tmp_path / "05_catalogue").mkdir()
    pd.DataFrame([{"picker": "PhaseNet", "events": 579, "share_violating_P_ALL": 0.12},
                  {"picker": "EQT", "events": 61}]).to_csv(tmp_path / "05_catalogue" / "summary.csv", index=False)
    win = MainWindow()
    ev = win.events_page
    ev.project = SimpleNamespace(dir=tmp_path)
    ev._show_checks()
    t = ev.checks_text.text()
    assert "P limit broken by 12 per cent" in t and "EQT</b>: no checks recorded" in t and "earlier version" in t
    ev.project = None
    win.close()


def test_one_page_failing_leaves_the_others_loaded(tmp_path, monkeypatch):
    QtWidgets, app = _qt()
    from workbench.gui.main_window import MainWindow
    st = _ring(20.0, 4)
    data = tmp_path / "data"
    data.mkdir()
    st.to_csv(tmp_path / "stations.csv", index=False)
    win = MainWindow()
    win.open_folder(str(data), out=str(tmp_path / "results"), station_file=str(tmp_path / "stations.csv"))
    while win.busy():
        app.processEvents()
        time.sleep(0.02)
    warned = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", staticmethod(lambda *a, **k: warned.append(a[2])))
    monkeypatch.setattr(win.events_page, "set_context", lambda *a: (_ for _ in ()).throw(KeyError("hypo_tested_ALL")))
    win.locate_page.project = None
    win._evaluate(None)
    assert win.locate_page.project is win.project, "the Locate page still receives the project"
    assert warned and "KeyError" in warned[0] and "The other pages are ready" in warned[0]
    win.close()


def test_the_export_says_why_hypodd_is_empty(tmp_path):
    from workbench.exports import export
    folder = tmp_path / "catalogues" / "EQT"
    folder.mkdir(parents=True)
    pd.DataFrame({"event_id": ["20260801000000"], "origin_UTC": ["2026-08-01T00:00:00"]}).to_csv(folder / "events_EQT.csv", index=False)
    pd.DataFrame({"event_id": ["20260801000000"] * 2, "origin_UTC": ["2026-08-01T00:00:00"] * 2, "station": ["A", "B"],
                  "phase": ["P", "P"], "phase_index": [1, 1], "arrival_UTC": ["2026-08-01T00:00:01", "2026-08-01T00:00:02"],
                  "confidence": [0.8, 0.7], "type": ["local", "local"]}).to_csv(folder / "picks_EQT_ALL.dat", index=False)
    r = export(str(tmp_path), "EQT", {}, 0.17, 0.52)
    assert r["events_hypodd"] == 0 and "earlier version" in r["hypodd_none_because"]
