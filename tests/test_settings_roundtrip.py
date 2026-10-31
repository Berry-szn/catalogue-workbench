"""1.0.8 audit: every settings page gives back exactly the settings it was given, the defaults (where 0 means
"derived") and unusual typed values alike. A box that cannot show a value silently changes it; this test finds that."""

import os
from types import SimpleNamespace

import pytest


def _qt():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    return QtWidgets, QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _differences(a, b):
    return {k: (a[k], b.get(k)) for k in a if k in b and a[k] != b[k]}


@pytest.mark.parametrize("values", [{}, {"lat_half": 4.5, "lon_half": 7.4, "local_radius_km": 25.0,
                                         "regional_max_km": 180.0, "zmax": 200.0, "scale": 1.04, "p_min": 0.35}])
def test_the_locate_page_keeps_every_setting(tmp_path, values):
    QtWidgets, app = _qt()
    from workbench.gui.main_window import MainWindow
    from workbench.locate import LocateSettings
    win = MainWindow()
    lp = win.locate_page
    want = LocateSettings.from_json({**LocateSettings().to_json(), **values})
    import pandas as pd
    project = SimpleNamespace(dir=tmp_path, settings={"locate": want.to_json()}, save=lambda: None)
    stations = pd.DataFrame({"station": ["A", "B", "C"], "lat": [52.4, 52.5, 52.6], "lon": [158.1, 158.2, 158.3],
                             "elev_m": [0.0, 0.0, 0.0]})
    lp.set_context(project, stations)                  # how the program opens a project
    lp._edited()
    got = LocateSettings.from_json(lp.project.settings.get("locate") or lp.settings.to_json()).to_json()
    diff = {k: v for k, v in _differences(want.to_json(), got).items() if k not in ("source", "source_by_user", "method")}
    assert not diff, diff
    lp.project = None
    win.close()
    app.processEvents()


@pytest.mark.parametrize("values", [{}, {"p_threshold": 0.45, "s_threshold": 0.4}])
def test_the_pick_page_keeps_every_setting(tmp_path, values):
    QtWidgets, app = _qt()
    from workbench.gui.main_window import MainWindow
    from workbench.picking import PickSettings
    win = MainWindow()
    pp = win.pick_page
    want = PickSettings.from_json({**PickSettings().to_json(), **values})
    project = SimpleNamespace(dir=tmp_path, settings={"picking": want.to_json()}, save=lambda: None)
    pp.set_stage1(project, None)
    pp._edited()
    got = PickSettings.from_json(project.settings.get("picking") or pp.settings.to_json()).to_json()
    diff = {k: v for k, v in _differences(want.to_json(), got).items() if k not in ("prepared", "days", "first_day",
                                                                                     "last_day", "models")}
    assert not diff, diff
    w, g = PickSettings.from_json(want.to_json()), PickSettings.from_json(got)     # the pickers, by what they do
    assert w.tag == g.tag, "the same run: no finished hour is affected"
    assert [m["model"] for m in w.models] == [m["model"] for m in g.models]
    pp.project = None
    win.close()
    app.processEvents()


def test_the_events_page_keeps_its_defaults(tmp_path):
    QtWidgets, app = _qt()
    from workbench.associate import AssocSettings
    from workbench.gui.main_window import MainWindow
    win = MainWindow()
    ev = win.events_page
    want = AssocSettings()
    ev.project = SimpleNamespace(dir=tmp_path, settings={}, save=lambda: None)
    ev.settings = AssocSettings.from_json(want.to_json())
    ev.refresh()
    ev._edited()
    diff = _differences(want.to_json(), ev.settings.to_json())
    assert not diff, diff
    ev.project = None
    win.close()
    app.processEvents()


def test_an_uneven_search_area_is_said_plainly():
    import pandas as pd
    from workbench.locate import LocateSettings, area_problems
    st = pd.DataFrame({"station": ["A", "B"], "lat": [52.4, 52.6], "lon": [158.1, 158.3]})
    bad = LocateSettings.from_json({**LocateSettings().to_json(), "lat_half": 4.5, "lon_half": 0.1})
    good = LocateSettings.from_json({**LocateSettings().to_json(), "lat_half": 4.5, "lon_half": 7.4})
    assert area_problems(st, bad) and "500 km north and south but 7 km east and west" in area_problems(st, bad)[0]
    assert area_problems(st, good) == [] and area_problems(st, LocateSettings()) == []
