"""1.0.11: stations left out of the events (Events page, section 1) are left out wherever picks are grouped, and the
pick files are never changed."""

import hashlib
import os
from types import SimpleNamespace

import pandas as pd
import pytest

from test_consensus import _picks, _run


def test_build_events_leaves_the_station_out_and_keeps_the_picks(tmp_path):
    st, co, path = _picks(tmp_path)
    before = hashlib.sha256(open(path, "rb").read()).hexdigest()
    gone = sorted(pd.read_csv(path)["station"].unique())[0]
    s, out = _run(tmp_path, "x", st, co, path, exclude_stations=[gone])
    for f in (out / "cat" / "catalogues").glob("*/picks_*_ALL.dat"):
        assert gone not in set(pd.read_csv(f)["station"]), f
    assert hashlib.sha256(open(path, "rb").read()).hexdigest() == before, "the pick file is never changed"
    from workbench.derive import REFERENCE, REFERENCE_NAME, resolve
    from workbench.associate import AssocSettings
    _, lines = resolve(AssocSettings(exclude_stations=[gone]), REFERENCE, REFERENCE_NAME, co, set(st["station"]))
    assert any(l.startswith(f"Stations left out of the events: {gone}") for l in lines)


def test_the_list_shows_the_picked_stations_and_keeps_the_choice(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtCore import Qt
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.associate import AssocSettings
    from workbench.gui.main_window import MainWindow
    st, co, path = _picks(tmp_path)
    picked = sorted(pd.read_csv(path)["station"].unique())
    win = MainWindow()
    ev = win.events_page
    ev.project = SimpleNamespace(dir=tmp_path, settings={}, save=lambda: None)
    ev.source.addItem("run", str(path))
    ev.source.setCurrentIndex(ev.source.count() - 1)
    ev._source_changed()
    shown = [ev.station_list.item(i).text() for i in range(ev.station_list.count())]
    assert shown == picked, "exactly the stations with picks: stations left out on the Prepare page never appear"
    ev.station_list.item(0).setCheckState(Qt.Unchecked)
    ev._edited()
    assert ev.settings.exclude_stations == [picked[0]]
    assert f"{len(picked) - 1} of {len(picked)} stations used; left out: {picked[0]}" in ev.station_note.text()
    assert picked[0] not in ev._picked_stations(), "the window and limits use only the stations in the events"
    again = AssocSettings.from_json(ev.settings.to_json())
    ev.settings = again
    ev._fill_stations()
    assert ev.station_list.item(0).checkState() == Qt.Unchecked, "the choice is kept"
    tabs = [win.tabs.tabText(i) for i in range(win.tabs.count())]
    assert "8  Location" in tabs
    ev.project = None
    win.close()
    app.processEvents()


def test_pyocto_leaves_the_station_out_too(tmp_path):
    from workbench.associate import AssocSettings
    from workbench.locate import load_source_picks
    st, co, path = _picks(tmp_path)
    gone = sorted(pd.read_csv(path)["station"].unique())[0]
    project = SimpleNamespace(dir=tmp_path, settings={"events": AssocSettings(exclude_stations=[gone]).to_json()})
    for src in (f"picks:{path}|PhaseNet", f"merged:{path}|EQT+PhaseNet"):
        got = load_source_picks(project, src)
        assert len(got) and gone not in set(got["station"]), src


def test_the_tab_name_in_russian():
    from workbench import i18n
    i18n.load("ru")
    try:
        assert i18n.tr("8  Location") == "8  Локализация"
    finally:
        i18n.load("en")
