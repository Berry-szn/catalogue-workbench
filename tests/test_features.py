"""Optional features: off unless switched on; the first of them, the rose diagram of directions."""

import os
from types import SimpleNamespace

import pandas as pd
import pytest

from workbench import directions as DI
from workbench import features as FT


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CATALOGUE_WORKBENCH_HOME", str(tmp_path / "home"))
    return tmp_path


def test_off_until_switched_on_and_remembered(home):
    assert not any(FT.load().values())
    FT.save({"directions": True})
    assert FT.enabled("directions") and FT.load()["directions"]


def _catalogue(root):
    d = root / "05_catalogue" / "catalogues" / "PhaseNet"
    d.mkdir(parents=True)
    pd.DataFrame({"event_id": ["1", "2", "3", "4"], "backazimuth_deg": [350.0, 10.0, 200.0, None],
                  "array_check": ["consistent", "consistent", "crosses the array too slowly", "too few stations"]}
                 ).to_csv(d / "events_PhaseNet.csv", index=False)
    return root / "05_catalogue"


def test_directions_average_round_north_and_count_flags(home):
    cat = _catalogue(home)
    png, summary = DI.make(str(cat), 15)
    r = summary[0]
    assert os.path.exists(png) and (r["passing"], r["flagged"]) == (2, 1)
    assert r["mean_direction_deg"] is None, "two events cannot show a preferred direction"
    mean, _ = DI.circular([350.0, 10.0])
    assert min(mean, 360 - mean) < 0.5, "350 and 10 degrees average to north, not 180"


def test_the_tools_menu_appears_only_when_switched_on(home):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    win = MainWindow()
    assert not win.tools_menu.menuAction().isVisible()
    FT.save({"directions": True})
    win.apply_features()
    assert win.tools_menu.menuAction().isVisible()
    assert [a.text() for a in win.tools_menu.actions()] == ["Directions (rose diagram)..."]
    _catalogue(home)
    win.project = SimpleNamespace(dir=home)
    dlg = win.open_directions()
    dlg.draw()
    assert "2 pass the array check, 1 flagged" in dlg.text.text() and dlg.folder_btn.isEnabled()
    win.project = None
    win.close()
    app.processEvents()


def test_the_rayleigh_test_tells_a_direction_from_none():
    import numpy as np
    rng = np.random.default_rng(0)
    assert DI.rayleigh(rng.uniform(0, 360, 200)) > 0.05, "uniform directions: no preferred direction"
    assert DI.rayleigh(rng.normal(120, 15, 30) % 360) < 0.001, "a cluster: a preferred direction"


def test_signal_to_noise_appears_only_when_switched_on(home):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    win = MainWindow()
    assert not any("Signal-to-noise" in a.text() for a in win.tools_menu.actions())
    FT.save({"snr": True})
    win.apply_features()
    assert [a.text() for a in win.tools_menu.actions()] == ["Signal-to-noise per pick..."]
    win.project = SimpleNamespace(dir=home)
    dlg = win.open_snr()
    assert dlg.f1.value() == 1.0 and dlg.f2.value() == 20.0
    win.project = None
    win.close()
    app.processEvents()
