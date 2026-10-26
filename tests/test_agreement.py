"""Agreement across pickers on synthetic picks with a known answer."""

import os

import numpy as np
import pandas as pd
import pytest

from test_pipeline import SLOW, synthetic
from workbench.associate import AssocSettings, load_picks
from workbench import agreement as A


@pytest.fixture()
def three(tmp_path):
    path, st, truth = synthetic(tmp_path, n_ev=13, far_every=0, jitter=0.0)
    d = pd.read_csv(path)
    t = pd.to_datetime(d["time_UTC"], format="mixed")
    base = pd.Timestamp(truth[0][0], unit="s")
    d["k"] = ((t - base) / pd.Timedelta(seconds=900)).round().astype(int)
    rng = np.random.default_rng(3)
    stas = sorted(d["station"].unique())
    a = d[d.k <= 9].assign(model="A")
    a["confidence"] = rng.uniform(0.7, 1.0, len(a))
    b = d[(d.k <= 6) | (d.k >= 10)].assign(model="B")
    b["confidence"] = rng.uniform(0.45, 0.65, len(b))
    b = b.assign(time_UTC=(pd.to_datetime(b["time_UTC"], format="mixed")
                           + pd.to_timedelta(rng.uniform(-0.2, 0.2, len(b)), unit="s")).dt.strftime("%Y-%m-%dT%H:%M:%S.%f"))
    c = d[(d.k <= 3) & d.station.isin(stas[:3])].assign(model="C", confidence=0.8)
    gaps = rng.integers(0, 13, 400) * 900 + rng.uniform(300, 800, 400)       # between earthquakes, not on them
    noise_t = base + pd.to_timedelta(gaps, unit="s")
    noise = pd.DataFrame({"model": "B", "station": rng.choice(stas, 400), "phase": "P",
                          "time_UTC": noise_t.strftime("%Y-%m-%dT%H:%M:%S.%f"),
                          "confidence": rng.uniform(0.31, 0.44, 400)})
    allp = pd.concat([a, b, c, noise])[["model", "station", "phase", "time_UTC", "confidence"]]
    allp.to_csv(tmp_path / "all.csv", index=False)
    return load_picks(tmp_path / "all.csv"), st


def test_known_agreement(three):
    picks, st = three
    from workbench.associate import coords_from
    s = AssocSettings(min_s=1, **SLOW)
    r = A.analyse(picks, s, ["A", "B", "C"], 2, coords=coords_from(st))
    assert r["counts"] == {3: 4, 2: 3, 1: 6}, r["counts"]
    ov = r["overlap_all"]
    assert ov.loc["A", "B"] == pytest.approx(0.7) and ov.loc["A", "C"] == pytest.approx(0.4)
    assert ov.loc["C", "A"] == pytest.approx(1.0) and ov.loc["B", "A"] == pytest.approx(0.7), "both directions"
    cons = r["consensus"]
    assert len(cons) == 7 and all(e["kept_from"] == "A" for e in cons), "the version on most stations, then confidence"
    assert {e["agreeing_pickers"] for e in cons} == {"A+B+C", "A+B"}
    assert len(r["unique"]["A"]) == 3 and len(r["unique"]["B"]) == 3 and len(r["unique"]["C"]) == 0
    anchored = A.consensus_events(r["events"], r["groups"], ["A", "B", "C"], 2, must="C")
    assert len(anchored) == 4, "must include C"
    only_ab = A.consensus_events(r["events"], r["groups"], ["A", "B"], 2)
    assert len(only_ab) == 7, "any subset of pickers can be ticked"


def test_one_shared_station_is_not_a_match(three):
    picks, st = three
    ev = A.events_by_picker(picks, AssocSettings(min_s=1, **SLOW), None, {"A", "C"})
    for e in ev["C"]:
        keep = sorted({sta for sta, ph, _, _ in e["_picks"] if ph == "P"})[:1]
        e["_picks"] = [p for p in e["_picks"] if p[0] in keep]
    assert not A.pair_matches(ev["C"], ev["A"], 1.0), "one shared station is too weak"


def test_pick_level_mode_and_rate_matching(three):
    picks, st = three
    s = AssocSettings(min_s=1, **SLOW)
    r = A.analyse(picks, s, ["A", "B", "C"], 2, mode="picks")
    assert len(r["consensus"]) == 7, "picks confirmed by two pickers, re-associated"
    info = r["rate_info"]
    assert info["B"][0] > info["A"][0], "B's noise makes its native rate higher"
    assert info["B"][1] > 0.31 and abs(info["B"][2] - r["rate_target"]) <= 0.1 * r["rate_target"], "raised to the target"
    assert info["A"][2] <= info["A"][0], "never lower than native"
    assert r["rate_target"] == pytest.approx(min(v[0] for v in info.values()), abs=0.1), "default: the lowest native rate"
    assert set(r["evidence"]["picker"]) == {"A", "B", "C"} and "score" not in " ".join(r["evidence"].columns)


def test_files_and_figures(three, tmp_path):
    from workbench.agreement_out import write
    from workbench.associate import coords_from
    from workbench.project import Project
    picks, st = three
    data = tmp_path / "data"
    data.mkdir()
    p = Project.open(data, tmp_path / "results")
    s = AssocSettings(min_s=1, **SLOW)
    from workbench.associate import ensure_resolved
    s = ensure_resolved(s, coords_from(st))
    r = A.analyse(picks, s, ["A", "B", "C"], 2, coords=coords_from(st))
    out = write(p, r, s, panels_per_picker=2)
    root = p.dir / "05_catalogue"
    cons = root / "catalogues" / "CONSENSUS_2of3_A+B+C"
    dat = (cons / "picks_CONSENSUS_2of3_A+B+C_ALL.dat").read_bytes()
    assert dat.count(b"\r\n") == dat.count(b"\n") and len(dat.splitlines()) > 7
    ev = pd.read_csv(cons / "events_CONSENSUS_2of3_A+B+C.csv")
    assert len(ev) == 7 and set(ev["agreeing_pickers"]) == {"A+B+C", "A+B"} and set(ev["picker"]) == {"A"}
    folder = root / "agreement" / "2of3_A+B+C"
    for f in ("agreement.csv", "overlap_matrix.csv", "evidence.csv", "rate_matching.csv", "unique_A.csv", "unique_B.csv"):
        assert (folder / f).exists(), f
    assert "a choice, not derived" in (folder / "rate_matching.csv").read_text()
    names = {os.path.basename(f) for f in out["figures"]}
    assert {"overlap_2of3_A+B+C.png", "events_per_day_per_picker.png", "s_minus_p_per_picker.png",
            "upset_2of3_A+B+C.png"} <= names
    assert (p.dir / "03_events" / "catalogue_CONSENSUS_2of3_A+B+C.csv").exists(), "listed on the Waveforms page"


def test_the_page_in_the_window(three, tmp_path):
    import time
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    picks, st = three
    data = tmp_path / "data"
    data.mkdir()
    st.to_csv(tmp_path / "stations.csv", index=False)
    win = MainWindow()
    win.open_folder(str(data), out=str(tmp_path / "results"), station_file=str(tmp_path / "stations.csv"))
    while win.busy():
        app.processEvents()
        time.sleep(0.02)
    run = win.project.dir / "02_picks" / "A0.3+B0.3+C0.3"
    run.mkdir(parents=True)
    picks[["model", "station", "phase", "time_UTC", "confidence"]].to_csv(run / "all_picks.csv", index=False)
    ev = win.events_page
    ev.refresh()
    ev.settings.min_s = 1
    for k, v in SLOW.items():
        setattr(ev.settings, k, v)
    ag = win.agreement_page
    win.tabs.setCurrentWidget(ag)
    app.processEvents()
    assert sorted(ag.boxes) == ["A", "B", "C"] and ag.run_btn.isEnabled()
    ag.panels.setValue(0)
    ag.start()
    while win.busy():
        app.processEvents()
        time.sleep(0.02)
    for _ in range(10):
        app.processEvents()
    assert ag.counts.rowCount() == 3 and ag.overlap.rowCount() == 3 and ag.fig_list.count() >= 4
    assert "earthquakes in the consensus" in ag.note.text()
    win.close()
