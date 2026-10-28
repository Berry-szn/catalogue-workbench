"""1.0.4: the comparison with manual picks on the Agreement page, with catalogues, pictures and the events table."""

import os
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest


def test_against_manual_picks_on_the_agreement_page(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from test_pipeline import _ring
    from workbench import benchmark as B
    from workbench import synthetic as SY
    from workbench.associate import AssocSettings, coords_from, run_all
    from workbench.derive import REFERENCE, REFERENCE_NAME, resolve
    from workbench.gui.main_window import MainWindow
    co = coords_from(_ring(30.0, 8))
    true_picks, _ = SY.generate(co, REFERENCE, SY.SyntheticSpec(days=1, e_p=0, e_sp=0, detect_p=1, detect_s=1,
                                                                noise_per_station_day=0, seed=9))
    manual_csv = tmp_path / "manual.csv"
    t = true_picks.rename(columns={"truth": "event_id"})
    t[t.event_id >= 0][["event_id", "station", "phase", "time_UTC"]].to_csv(manual_csv, index=False)
    rng = np.random.default_rng(2)
    auto = true_picks.copy()
    auto["epoch"] = auto["epoch"] + rng.normal(0, 0.05, len(auto))
    auto["trace_id"] = "SY." + auto["station"] + "."
    auto["time_UTC"] = pd.to_datetime(auto["epoch"], unit="s", utc=True).dt.strftime("%Y-%m-%dT%H:%M:%S.%f")
    s, _ = resolve(AssocSettings(window_mode="array"), REFERENCE, REFERENCE_NAME, co, set(auto.station))
    proj = tmp_path / "proj"
    pick_file = tmp_path / "auto.csv"
    auto[["model", "station", "trace_id", "phase", "time_UTC", "confidence"]].to_csv(pick_file, index=False)
    run_all(str(pick_file), str(proj / "03_events"), s, coords=co, catalogue_dir=str(proj / "05_catalogue"))
    win = MainWindow()
    win.project = SimpleNamespace(dir=proj, settings={}, save=lambda: None)
    win.events_page.source.addItem("auto", str(pick_file))
    panel = win.open_benchmark()
    ag = win.agreement_page
    assert win.tabs.currentWidget() is ag and ag.tabs.currentWidget() is panel.results_tabs
    assert "Synthetic" in panel.cat_boxes and "Synthetic" in panel.boxes
    out = proj / "05_catalogue" / "benchmark" / "x"
    res, manual, _ = B.run_benchmark(out, [str(manual_csv)], auto, s, co, REFERENCE,
                                     catalogues={"Synthetic": str(proj / "05_catalogue" / "catalogues" / "Synthetic")})
    panel._done((res, manual, out))
    tab = panel.events_table
    heads = [tab.horizontalHeaderItem(j).text() for j in range(tab.columnCount())]
    assert tab.rowCount() == len(manual) and heads[2:] == ["Synthetic", "Synthetic catalogue"]
    assert tab.item(0, 2).text().startswith(("found", "missed"))
    assert panel.pic_lay.count() >= 5, "the pictures are shown"
    assert [panel.margin_of.itemText(i) for i in range(panel.margin_of.count())] == ["Synthetic"]
    loaded = []
    monkeypatch.setattr(win.waveforms_page, "load", lambda: loaded.append(True))
    t0 = panel.open_waveforms(0)
    assert win.tabs.currentWidget() is win.waveforms_page and loaded
    assert win.waveforms_page.start.dateTime().toSecsSinceEpoch() == int(t0)
    win.project = None
    win.close()
    app.processEvents()
