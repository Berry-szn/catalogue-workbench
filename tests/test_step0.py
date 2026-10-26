"""Step 0 of the review: honest labels, one S minus P formula, the Pick banner, the chance wording."""

import os

import pandas as pd
import pytest

from test_pipeline import SLOW, synthetic
from workbench.associate import AssocSettings, coords_from, run_all
from workbench.derive import REFERENCE, REFERENCE_NAME, resolve, sp_slowness

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def test_the_two_s_minus_p_bounds():
    ratio, strict = sp_slowness(3.0, 5.0, 8.0), sp_slowness(3.0, 5.0, 8.0, "strict")
    assert ratio == pytest.approx(1 / 3 - 1 / 8) and strict == pytest.approx(1 / 3 + 1 / 5)
    assert strict > ratio > (1 / 3 - 1 / 5), "ratio is looser than the constant-Vp/Vs bound, strict looser still"


def test_strict_mode_is_labelled_and_never_drops_more(tmp_path):
    path, st, truth = synthetic(tmp_path, n_ev=10, far_every=3)
    co = coords_from(st)
    dropped = {}
    for mode in ("ratio", "strict"):
        s, lines = resolve(AssocSettings(window_mode="array", sp_limit=mode, **SLOW), REFERENCE, REFERENCE_NAME, co)
        assert any(("any velocity structure" if mode == "strict" else "Vp/Vs is constant") in ln for ln in lines)
        out = tmp_path / mode
        run_all(path, str(out / "ev"), s, coords=co, catalogue_dir=str(out / "cat"), stations_df=st,
                inputs={"derived": lines}, vmodel=REFERENCE)
        summ = pd.read_csv(out / "cat" / "summary.csv").iloc[0]
        dropped[mode] = int(summ["S_picks_dropped_by_SP_test"])
        assert "picks_per_station_per_day_mean" in summ.index
        readme = (out / "cat" / "README.md").read_text(encoding="utf-8")
        assert "## What the checks assume" in readme and "S minus P column cannot fail" in readme
        assert "The P column cannot fail" not in readme, "Enforce the P limit is off here"
    assert dropped["strict"] <= dropped["ratio"]


def test_minimum_picks_line_only_when_it_decides_nothing():
    co = {"A": (52.5, 158.2, 0.0), "B": (52.6, 158.5, 0.0)}
    _, lines = resolve(AssocSettings(window_mode="array", min_sta=3, min_phases=3), REFERENCE, REFERENCE_NAME, co)
    assert any(ln.startswith("Minimum picks (3) is not above") for ln in lines)
    _, lines = resolve(AssocSettings(window_mode="array", min_sta=3, min_phases=5), REFERENCE, REFERENCE_NAME, co)
    assert not any(ln.startswith("Minimum picks") for ln in lines)


@pytest.fixture(scope="module")
def win():
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    w = MainWindow()
    w._keep_app = app
    yield w
    w.close()


def test_the_pick_banner_follows_the_run(win):
    pk = win.pick_page
    pk._partial = lambda: "Stopped part-way: 27 of 1,608 hours picked."
    pk._running = True
    pk._on_progress({"total": 1608, "n": 71, "hour": "2026-08-03-22", "picks": 118, "left": 57600, "skipped": 0})
    assert pk.headline.text().startswith("Picking: hour 71 of 1,608")
    pk.show_results()
    assert "Stopped part-way" not in pk.headline.text(), "a refresh during the run must not show the old state"
    pk._running = False
    pk.show_results()
    assert pk.headline.text().startswith("Stopped part-way"), "after the run, the state on disk is shown again"


def test_the_chance_text_below_one_chance_event(win):
    ev = win.events_page
    ev._record_chance = lambda m, r: None
    ev._chance_done(("PhaseNet", {"observed": 92, "null": [0, 1, 0, 0, 0, 0, 0, 1, 0, 0], "null_mean": 0.2,
                                  "ratio": 460.0, "rough": None, "seed": 42}))
    t = ev.chance_text.text()
    assert "0.2 on average over 10 shifts" in t and "times" not in t and "seed 42" in t
