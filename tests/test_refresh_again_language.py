"""1.0.3: Refresh on the Pick page, Start again, and a language choice made during a job."""

import json
import os
from types import SimpleNamespace

import pandas as pd
import pytest


def _qt():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    return QtWidgets, QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _hours(tmp_path, tag):
    h = tmp_path / "02_picks" / tag / "hours"
    h.mkdir(parents=True)
    for hour, n in (("2026-08-01-00", 5), ("2026-08-01-01", 3)):
        pd.DataFrame({"model": ["PhaseNet"] * n, "station": ["ASA"] * n, "trace_id": ["MG.ASA.00."] * n,
                      "phase": ["P"] * n, "time_UTC": [f"2026-08-01T{hour[-2:]}:0{i}:00" for i in range(n)],
                      "confidence": [0.5] * n}).to_csv(h / f"picks_{hour}.csv", index=False)
        (h / f"coverage_{hour}.json").write_text(json.dumps({"ASA": 3600.0}))
    return h


def test_the_run_so_far_is_read_and_nothing_written(tmp_path):
    from workbench.picking import PickSettings, partial_result
    s = PickSettings()
    h = _hours(tmp_path, s.tag)
    r = partial_result(SimpleNamespace(dir=tmp_path), s)
    assert len(r["picks"]) == 8 and r["partial"] and r["rates"] and "2 finished hours" in r["master"]
    assert not (h.parent / "all_picks.csv").exists() and not (h.parent / "rates_per_day.csv").exists()


def test_refresh_during_a_run_and_start_again(tmp_path, monkeypatch):
    QtWidgets, app = _qt()
    from workbench.gui.main_window import MainWindow
    from workbench.picking import PickSettings
    win = MainWindow()
    pp = win.pick_page
    pp.project = SimpleNamespace(dir=tmp_path, settings={}, save=lambda: None)
    pp.settings = PickSettings()
    _hours(tmp_path, pp.settings.tag)
    pp._running = True
    pp.refresh_results()
    assert pp.headline.text().startswith("So far:")
    pp._running = False
    monkeypatch.setattr(win, "picks_changed", lambda: None)
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", staticmethod(lambda *a, **k: QtWidgets.QMessageBox.Yes))
    dest = pp.start_again()
    assert not (tmp_path / "02_picks" / pp.settings.tag).exists()
    assert (dest / "02_picks" / pp.settings.tag / "hours" / "picks_2026-08-01-00.csv").exists()
    pp.project = None
    win.close()
    app.processEvents()


def test_a_language_chosen_during_a_job_switches_when_it_ends(tmp_path, monkeypatch):
    QtWidgets, app = _qt()
    monkeypatch.setenv("CATALOGUE_WORKBENCH_HOME", str(tmp_path / "home"))
    from workbench import features as FT
    from workbench import i18n
    from workbench.gui import app as A
    from workbench.gui.main_window import MainWindow
    win = MainWindow()
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", staticmethod(lambda *a, **k: QtWidgets.QMessageBox.Yes))
    busy = [True]
    monkeypatch.setattr(win, "busy", lambda: busy[0])
    assert win.edit_language("ru") == "ru"
    assert win._language_pending and FT.load_appearance()["language"] == "ru"
    busy[0] = False
    win._apply_pending_language()
    for _ in range(20):
        app.processEvents()
    assert A._windows and "&Проект" in [x.text() for x in A._windows[0].menuBar().actions()]
    assert app.quitOnLastWindowClosed(), "restored after the swap"
    i18n.load("en")
    A._windows[0].close()
    app.processEvents()


def test_days_without_picks_are_gaps_and_stopping_is_shown(tmp_path):
    QtWidgets, app = _qt()
    from workbench.gui.main_window import MainWindow
    win = MainWindow()
    pp = win.pick_page
    picks = pd.DataFrame({"model": ["PhaseNet"] * 3, "time_UTC": ["2026-08-29T10:00:00", "2026-08-30T10:00:00",
                                                                  "2026-09-04T10:00:00"]})
    d = picks.assign(day=pd.to_datetime(picks["time_UTC"].str[:10]))
    pp._plot_daily(d.groupby(["day", "model"]).size().unstack(fill_value=0))     # as the Pick page draws it (1.0.16)
    line = pp.daily.figure.axes[0].lines[0]
    y = list(line.get_ydata())
    assert len(y) == 7 and sum(v != v for v in y) == 4, "29 Aug to 4 Sep: the 4 days without picks are gaps"
    pp._on_progress({"message": "Writing the results: 400 of 1,146 hours read", "n": 0, "total": 1})
    assert pp.progress_text.text().startswith("Writing the results: 400")
    win.close()
    app.processEvents()
