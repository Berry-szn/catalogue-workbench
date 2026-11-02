"""1.0.14: importing picks made elsewhere (for example a notebook) as a pick run."""

import json
import os
import threading
import time
from types import SimpleNamespace

import pandas as pd
import pytest

from workbench import importer as I


def _notebook_files(tmp_path):
    """Two daily files in a notebook's layout: day, sta, picker, phase, time, prob."""
    rows = []
    for day in ("2026-08-14", "2026-08-15"):
        for k in range(40):
            for picker, prob in (("PhaseNet", 0.2 + 0.02 * (k % 30)), ("EQTransformer", 0.25 + 0.01 * k)):
                rows.append({"day": day, "sta": f"MGF{k % 5:02d}", "picker": picker, "phase": "PS"[k % 2],
                             "time": f"{day} {k % 24:02d}:{k:02d}:01.250000+00:00", "prob": round(prob, 3)})
    df = pd.DataFrame(rows)
    paths = []
    for day, g in df.groupby("day"):
        p = tmp_path / f"picks_{day}.csv"
        g.to_csv(p, index=False)
        paths.append(str(p))
    return paths, df


def test_columns_are_recognised():
    assert I.detect_columns(["day", "sta", "picker", "phase", "time", "prob"]) == {
        "station": "sta", "phase": "phase", "time": "time", "prob": "prob", "picker": "picker"}
    assert I.detect_columns(["model", "station", "trace_id", "phase", "time_UTC", "confidence"]) == {
        "station": "station", "phase": "phase", "time": "time_UTC", "prob": "confidence", "picker": "model"}


def test_scan_and_import_with_thresholds_names_and_days(tmp_path):
    paths, df = _notebook_files(tmp_path)
    mp = I.detect_columns(I.read_header(paths[0]))
    st = I.scan(paths, mp)
    assert sorted(st) == ["EQTransformer", "PhaseNet"]
    assert st["PhaseNet"]["picks"] == 80 and sorted(st["PhaseNet"]["days"]) == ["2026-08-14", "2026-08-15"]
    (tmp_path / "proj").mkdir()
    out = I.import_picks(tmp_path / "proj", paths, mp, {"PhaseNet": ("PhaseNet", 0.5), "EQTransformer": ("EQT", 0.3)},
                         "Notebook")
    got = pd.read_csv(out)
    want_pn = int((df[df.picker == "PhaseNet"].prob >= 0.5).sum())
    want_eqt = int((df[df.picker == "EQTransformer"].prob >= 0.3).sum())
    assert (got.model == "PhaseNet").sum() == want_pn and (got.model == "EQT").sum() == want_eqt
    assert got.time_UTC.iloc[0].endswith(".250000") and "T" in got.time_UTC.iloc[0]
    rec = json.loads((out.parent / "import.json").read_text())
    assert rec["pickers"]["EQTransformer"]["name"] == "EQT" and rec["pickers"]["PhaseNet"]["threshold"] == 0.5
    assert rec["pickers"]["PhaseNet"]["covered_days"] == ["2026-08-14", "2026-08-15"]
    assert "2026-08-14 to 2026-08-15" in (out.parent / "README.md").read_text()
    from workbench.associate import load_picks
    assert len(load_picks(out)) == want_pn + want_eqt
    with pytest.raises(FileExistsError):
        I.import_picks(tmp_path / "proj", paths, mp, {"PhaseNet": ("PhaseNet", 0.5)}, "Notebook")


def test_stop_leaves_nothing_behind(tmp_path):
    paths, _ = _notebook_files(tmp_path)
    mp = I.detect_columns(I.read_header(paths[0]))
    stop = threading.Event()
    stop.set()
    assert I.import_picks(tmp_path, paths, mp, {"PhaseNet": ("PhaseNet", 0.2)}, "Stopped", stop=stop) is None
    assert not (tmp_path / "02_picks" / "Stopped").exists()


def test_the_window_imports_and_the_events_page_lists_the_run(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    paths, _ = _notebook_files(tmp_path)
    proj = tmp_path / "proj"
    proj.mkdir()
    win = MainWindow()
    win._testing = True
    win.project = SimpleNamespace(dir=proj, settings={}, save=lambda: None)
    refreshed = []
    win.picks_changed = lambda: refreshed.append(True)
    assert win.import_picks(paths)["station"] == "sta"
    t0 = time.time()
    while (win.busy() or not refreshed) and time.time() - t0 < 30:
        app.processEvents()
        time.sleep(0.02)
    run = proj / "02_picks" / ("Imported " + os.path.splitext(os.path.basename(paths[0]))[0])
    assert (run / "all_picks.csv").exists() and refreshed, "imported, and the pages told"
    from workbench.gui.events_page import pick_runs
    assert any(lab == run.name for lab, _ in pick_runs(win.project))
    assert win.pick_page.import_btn.text() == "Import picks..."
    win.project = None
    win.close()
    app.processEvents()


def test_unrecognised_columns_are_matched_by_hand():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.import_dialog import ColumnDialog
    d = ColumnDialog(None, ["stn", "kind", "t", "p"], {})
    d._ok()
    assert "Still needed" in d.note.text()
    for f, col in (("station", "stn"), ("phase", "kind"), ("time", "t"), ("prob", "p")):
        d.boxes[f].setCurrentIndex(d.boxes[f].findData(col))
    assert d.mapping() == {"station": "stn", "phase": "kind", "time": "t", "prob": "p"}
    d.close()
    app.processEvents()
