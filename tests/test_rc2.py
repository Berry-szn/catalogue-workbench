"""1.0.0rc2: margins per picker, an honest run card, the margin curve, offline weights, the checks on screen."""

import os
from types import SimpleNamespace

import pandas as pd
import pytest

from test_pipeline import _ring
from workbench import synthetic as SY
from workbench.associate import AssocSettings, coords_from, run_all, settings_for
from workbench.derive import REFERENCE, REFERENCE_NAME, resolve


def _two_pickers(tmp_path):
    st = _ring(25.0, 8)
    co = coords_from(st)
    picks, truth = SY.generate(co, REFERENCE, SY.SyntheticSpec(days=1, noise_per_station_day=20, seed=31))
    both = pd.concat([picks.assign(model="A"), picks.assign(model="B")], ignore_index=True)
    path = tmp_path / "all_picks.csv"
    both[["model", "station", "trace_id", "phase", "time_UTC", "confidence"]].to_csv(path, index=False)
    return st, co, path, set(picks.station)


def _run(tmp_path, name, s, co, st, path, stations):
    r, lines = resolve(s, REFERENCE, REFERENCE_NAME, co, stations)
    out = tmp_path / name
    run_all(str(path), str(out / "ev"), r, coords=co, catalogue_dir=str(out / "cat"), stations_df=st,
            inputs={"derived": lines}, vmodel=REFERENCE)
    summ = pd.read_csv(out / "cat" / "summary.csv").set_index("picker")
    return r, summ, (out / "cat" / "README.md").read_text(encoding="utf-8")


def test_margins_for_one_picker_leave_the_others_alone(tmp_path):
    st, co, path, stations = _two_pickers(tmp_path)
    plain, s_plain, _ = _run(tmp_path, "plain", AssocSettings(window_mode="array"), co, st, path, stations)
    own = AssocSettings(window_mode="array", picker_margins={"B": [0.15, 0.30, "measured for B"]})
    r, s_own, readme = _run(tmp_path, "own", own, co, st, path, stations)
    assert s_own.loc["A", "events"] == s_plain.loc["A", "events"], "picker A runs exactly as before"
    assert bool(s_own.loc["B", "accounted"]) and bool(s_own.loc["A", "accounted"])
    sb, lines = settings_for(r, "B", co, REFERENCE, stations)
    assert (sb.e_p, sb.e_sp) == (0.15, 0.30) and sb.margin_source == "measured for B"
    assert settings_for(r, "A", co, REFERENCE, stations)[0] is r
    assert "## Margins per picker" in readme and "B: e_P 0.15 s, e_SP 0.3 s (measured for B)" in readme
    assert any(ln.startswith("Event window") and "0.15" in ln for ln in lines), "the window is derived again"


def test_the_run_card_speaks_for_this_array(tmp_path):
    st, co, path, stations = _two_pickers(tmp_path)
    _, _, readme = _run(tmp_path, "strict", AssocSettings(window_mode="array", sp_limit="strict"), co, st, path, stations)
    assert "d (1/Vs_min + 1/Vp_min) + e_SP (any velocity structure)" in readme
    assert "42 km" not in readme and "Across this array (" in readme


def test_the_margin_curve_is_written(tmp_path):
    from workbench import benchmark as B
    from test_benchmark import _auto, _manual
    man = _manual(n_ev=30, n_sta=6)
    table, _ = B.compare_picks(man, _auto(man, sigma=0.1), window_s=3.0, residual_window=2.0)
    curve = B.margins_curve(table, 0.1, 2.0)
    assert len(curve) == 20 and curve["tolerance_s"].iloc[-1] == pytest.approx(2.0)
    assert curve["e_p_empirical"].iloc[-1] == pytest.approx(curve["e_p_empirical"].iloc[5], rel=0.1), \
        "with no wrong picks the margin levels off once the tolerance passes the tail"


def test_the_weights_folder(monkeypatch, tmp_path):
    from workbench.picking import weights_folder
    monkeypatch.delenv("SEISBENCH_CACHE_ROOT", raising=False)
    assert weights_folder().name == ".seisbench"
    monkeypatch.setenv("SEISBENCH_CACHE_ROOT", str(tmp_path))
    assert weights_folder() == tmp_path


def test_the_checks_appear_on_the_events_page(tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    win = MainWindow()
    ev = win.events_page
    (tmp_path / "05_catalogue").mkdir()
    pd.DataFrame([{"picker": "PhaseNet", "hypo_tested_ALL": 84, "share_hypo_no_single_source_ALL": 0.05,
                   "wadati_judged_ALL": 6, "share_wadati_inconsistent_ALL": 1.0, "share_violating_P_ALL": 0.41}]
                 ).to_csv(tmp_path / "05_catalogue" / "summary.csv", index=False)
    ev.project = SimpleNamespace(dir=tmp_path)
    ev._show_checks()
    t = ev.checks_text.text()
    assert "PhaseNet" in t and "84 tested" in t and "P limit broken by 41 per cent" in t
    assert any("Picker weights" in a.text() for a in win.menuBar().actions()[-1].menu().actions())
    win.close()
    app.processEvents()


def test_calibration_ranges_from_the_command_line(tmp_path):
    from test_calibration import BASE, _manual_from, _write_located_csv
    from workbench.cli import main
    st = _ring(20.0, 8)
    st.to_csv(tmp_path / "stations.csv", index=False)
    _write_located_csv(tmp_path / "located.csv", _manual_from(BASE, coords_from(st), days=0.15))
    assert main(["calibrate", "--manual", str(tmp_path / "located.csv"), "--stations", str(tmp_path / "stations.csv"),
                 "--model", "ak135", "--out", str(tmp_path / "cal"), "--top-range", "0.9,1.1,0.1",
                 "--vpvs-range", "1.73,1.73,0.05", "--scale-range", "1.0,1.0,0.02", "--rounds", "1"]) == 0
    assert "top layer (0.9, 1.1, 0.1)" in (tmp_path / "cal" / "README.md").read_text(encoding="utf-8")
