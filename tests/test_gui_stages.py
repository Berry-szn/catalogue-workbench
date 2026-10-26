"""Every stage after Open, through its page in the real window, on located synthetic events."""

import os
import time

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")

from prepare_data import build_located  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def wait(app, win, timeout=600):
    t0 = time.monotonic()
    while win.busy():
        app.processEvents()
        time.sleep(0.02)
        assert time.monotonic() - t0 < timeout
    for _ in range(10):
        app.processEvents()


def test_whole_pipeline_through_the_pages(app, tmp_path):
    pytest.importorskip("seisbench")
    pytest.importorskip("pyocto")
    from workbench.associate import to_epoch
    from workbench.gui.main_window import MainWindow
    data, station_file, truth = build_located(tmp_path)
    win = MainWindow()
    win.show()
    win.open_folder(str(data))
    wait(app, win)
    win.project.set_station_file(str(station_file), None)
    win.load_station_file(ask=False)
    win.evaluate()
    assert win.stations_effective is not None and len(win.stations_effective) == 8
    for it in [i for i in win.items if i.needs_decision]:
        win.project.decide(it.flag, "acknowledged")
    win.evaluate()

    pp = win.prepare_page
    win.tabs.setCurrentWidget(pp)
    assert pp.network.text() == "XX" and pp.run_btn.isEnabled(), "the data's own network code is filled in"
    pp.network.setText("zz")
    pp._network_edited("zz")
    pp.chunk.setCurrentIndex(pp.chunk.findData("30min"))
    pp.start()
    wait(app, win)
    assert pp.units.rowCount() == 1, "one day planned, nothing copied"
    assert not list((win.project.dir / "01_prepared").rglob("*.mseed"))
    assert win.next_btn.isVisible() and win.next_btn.text().startswith("Continue to Pick")

    win.tabs.setCurrentWidget(win.pick_page)
    wait(app, win)
    pk = win.pick_page
    if pk.measured is None:
        pytest.skip("model weights not available: " + pk.estimate.text())
    for key, cb in pk.use.items():
        cb.setChecked(key == ("PhaseNet", "original"))
    pk.start()
    wait(app, win)
    assert "picks per station per day" in pk.headline.text() and pk.table.rowCount() == 8
    assert win.next_btn.text().startswith("Continue to Events")
    win.next_btn.click()
    assert win.tabs.currentWidget() is win.events_page

    win.tabs.setCurrentWidget(win.events_page)
    ev = win.events_page
    assert ev.model.currentText().startswith("ak135"), "a neutral model until the network's is chosen"
    ev.model.setCurrentText("Gorely shallow plus standard crust and mantle (approximate)")   # this network's model
    app.processEvents()
    assert "Gorely" in ev.geometry_note.text() and "Event window" in ev.geometry_note.text()
    ev.start()
    wait(app, win)
    assert f"{len(truth)} events" in ev.summary.text()
    assert win.next_btn.text().startswith("Continue to Agreement")
    win.next_btn.click()
    assert win.tabs.currentWidget() is win.agreement_page and not win.agreement_page.run_btn.isEnabled(), \
        "one picker: nothing to compare"
    assert (win.project.dir / "05_catalogue" / "catalogues" / "PhaseNet" / "picks_PhaseNet_ALL.dat").exists()
    wp = win.waveforms_page
    win.tabs.setCurrentWidget(wp)
    wp.ev_cat.setCurrentIndex(wp.ev_cat.findText("Events, not located: PhaseNet_RAW"))
    app.processEvents()
    assert wp.ev_table.rowCount() == len(truth), "every event is listed on the Waveforms page"
    wp.ev_table.selectRow(0)
    wait(app, win)
    assert wp.title.text().startswith("Event ") and "traces" in wp.fig.note.text()
    win.tabs.setCurrentWidget(win.events_page)

    win.tabs.setCurrentWidget(win.locate_page)
    lp = win.locate_page
    assert lp.source.currentText().startswith("PhaseNet picks") and "Starting with PhaseNet" in lp.source_note.text()
    lp.start()
    wait(app, win)
    assert f"{len(truth)} located events" in lp.summary.text()
    assert not win.next_btn.isVisible(), "Locate is the last, optional, stage"

    win.tabs.setCurrentWidget(win.catalogue_page)
    cp = win.catalogue_page
    assert cp.choice.currentText().startswith("PyOcto, located"), "the catalogue just located is shown"
    cp.choice.setCurrentIndex(0)
    app.processEvents()
    located = cp.shown_events
    t = located["time"].values
    errs = [np.hypot((located.iloc[int(np.argmin(np.abs(t - t0)))].latitude - la) * 111.2,
                     (located.iloc[int(np.argmin(np.abs(t - t0)))].longitude - lo) * 111.2 * np.cos(np.radians(la)))
            for t0, la, lo, z in truth]
    assert np.median(errs) < 2.0, f"epicentres {np.median(errs):.2f} km out"
    cp._geo()
    wait(app, win)
    assert "0 of" in cp.geo_summary.text()
    cp._export_qml()
    assert "Written" in cp.exp_note.text()

    cp.table.selectRow(0)
    app.processEvents()
    cp._waveforms()
    wait(app, win)
    wp = win.waveforms_page
    assert wp.title.text().startswith("Event ") and "8 traces" in wp.fig.note.text()
    wp._step(1)
    wait(app, win)
    assert to_epoch([wp.current_event["time_UTC"]])[0][0] > to_epoch([located.iloc[0]["time_UTC"]])[0][0]
    ev.e_p.setValue(0.55)
    ev.rep_depth.setValue(5.0)
    ev.min_s.setValue(2)
    wp.fmin.setValue(3.0)
    wp.order.setCurrentIndex(1)
    order_text = wp.order.currentText()
    win.close()

    win2 = MainWindow()                       # reopened, as after a crash: nothing rebuilt, everything restored
    win2.show()
    win2.open_folder(str(data))
    wait(app, win2)
    ev2, wp2, pk2 = win2.events_page, win2.waveforms_page, win2.pick_page
    assert ev2.e_p.value() == 0.55 and ev2.rep_depth.value() == 5.0 and ev2.min_s.value() == 2
    assert ev2.model.currentText().startswith("Gorely"), "the chosen model is restored"
    assert wp2.fmin.value() == 3.0 and wp2.order.currentText() == order_text
    assert "picks per station per day" in pk2.headline.text(), "the pick results show without picking again"
    assert f"{len(truth)} events" in ev2.summary.text(), "the events show without building them again"
    win2.tabs.setCurrentWidget(wp2)
    app.processEvents()
    assert wp2.ev_cat.currentText() == "Events, not located: PhaseNet_RAW" and wp2.ev_table.rowCount() == len(truth)
    win2.close()
