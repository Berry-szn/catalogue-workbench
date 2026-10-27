"""VT/LP event types: the frequency index, the fitted boundary, and no split forced on one group."""

import numpy as np
import pandas as pd
from obspy import Stream, Trace, UTCDateTime

from workbench import event_types as ET

T0 = UTCDateTime("2024-07-30T00:00:00").timestamp


def _wavelet(f_hz, t_pick, sr=100.0, station="S1", seed=0):
    rng = np.random.default_rng(seed)
    n = int(60 * sr)
    t = np.arange(n) / sr
    x = 0.01 * rng.standard_normal(n)
    after = t >= (t_pick - T0)
    tau = t[after] - (t_pick - T0)
    x[after] += np.exp(-tau / 1.5) * np.sin(2 * np.pi * f_hz * tau)
    return Trace(x.astype(np.float32), header={"station": station, "channel": "HHZ", "sampling_rate": sr,
                                                "starttime": UTCDateTime(T0)})


def test_the_index_tells_high_from_low_frequency():
    s = ET.TypeSettings()
    assert ET.fi_of_trace(_wavelet(12.0, T0 + 20), T0 + 20, s) > 0.3
    assert ET.fi_of_trace(_wavelet(1.5, T0 + 20), T0 + 20, s) < -0.3
    assert np.isnan(ET.fi_of_trace(_wavelet(12.0, T0 + 20, sr=30.0), T0 + 20, s)), "high band above Nyquist"


def test_two_groups_are_found_and_one_is_not_split():
    rng = np.random.default_rng(1)
    two = np.r_[rng.normal(-1.0, 0.2, 40), rng.normal(0.6, 0.25, 40)]
    fit = ET.fit_groups(two)
    assert fit["two_groups"] and -1.0 < fit["boundary_fi"] < 0.6
    assert ET.fit_groups(two) == fit, "deterministic: a rerun gives the same answer"
    one = ET.fit_groups(rng.normal(0.0, 0.3, 80))
    assert not one["two_groups"] and "boundary_fi" not in one


def test_labels_and_no_labels():
    rng = np.random.default_rng(2)
    fit = ET.fit_groups(np.r_[rng.normal(-1.0, 0.15, 40), rng.normal(0.6, 0.15, 40)])
    kinds, probs = ET.classify([-1.0, 0.6, fit["boundary_fi"], np.nan], fit, 0.9)
    assert kinds == ["LP", "VT", "unclear", None]
    assert ET.classify([0.1, 0.2], {"two_groups": False}) == ([None, None], [None, None])


class _View:
    """Stands in for the plan's reader: a high-frequency event at 20 s, a low-frequency one at 40 s."""
    def read(self, t0, t1, stations):
        st = Stream()
        for sta in stations:
            f = 12.0 if t0 < T0 + 30 else 1.5
            st += _wavelet(f, T0 + (20 if f > 5 else 40), station=sta, seed=hash(sta) % 100)
        return st


def test_a_list_of_events_through_the_reader():
    events = pd.DataFrame({"event_id": ["A", "B"]})
    picks = pd.DataFrame({"event_id": ["A", "A", "B", "B"], "station": ["S1", "S2", "S1", "S2"], "phase": "P",
                          "epoch": [T0 + 20, T0 + 20.3, T0 + 40, T0 + 40.2]})
    t = ET.event_fi(_View(), events, picks).set_index("event_id")
    assert t.loc["A", "fi"] > 0 > t.loc["B", "fi"] and t.loc["A", "stations"] == 2


def test_too_few_events_or_an_outlier_give_no_types():
    rng = np.random.default_rng(3)
    few = ET.fit_groups(np.r_[rng.normal(0.2, 0.2, 5), [2.0]])          # the real case: 6 events, one far out
    assert not few["two_groups"] and "two groups need at least 30" in few["reason"]
    outlier = ET.fit_groups(np.r_[rng.normal(0.0, 0.2, 60), [3.0, 3.1]], min_events=30, min_group_events=5)
    assert not outlier["two_groups"], outlier


def test_the_tool_appears_only_when_switched_on(tmp_path, monkeypatch):
    import os
    from types import SimpleNamespace
    import pytest
    monkeypatch.setenv("CATALOGUE_WORKBENCH_HOME", str(tmp_path / "home"))
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench import features as FT
    from workbench.gui.main_window import MainWindow
    win = MainWindow()
    assert not any("Event types" in a.text() for a in win.tools_menu.actions())
    FT.save({"event_types": True})
    win.apply_features()
    assert [a.text() for a in win.tools_menu.actions()] == ["Event types (VT/LP)..."]
    win.project = SimpleNamespace(dir=tmp_path)
    dlg = win.open_event_types()
    assert "No catalogue yet" in dlg.status.text() and dlg.settings() == ET.TypeSettings()
    dlg.lo1.setValue(15.0)
    dlg.picker.addItem("X")
    dlg.start()
    assert "low band must lie below the high band" in dlg.status.text()
    win.project = None
    win.close()
    app.processEvents()
