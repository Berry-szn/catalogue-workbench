"""Self-test: all three stages on a small dataset made on the spot.

    python -m workbench.selftest
    CatalogueWorkbench.exe --selftest

Run it on the demo laptop before the demo, and after every build of the exe. It
checks that the pieces a broken install or a broken build usually loses are
there: ObsPy's MiniSEED plugin, the compiled reader, the Qt-free engine of each
stage, PyTorch, SeisBench and the PhaseNet weights. The data is synthetic; this
proves the software is installed correctly, not that it is right on real data.
"""

import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

import numpy as np


def _events(net, sta, loc, chans, rate, start, seconds, every=300, seed=0):
    from obspy import Trace, UTCDateTime
    rng = np.random.default_rng(seed)
    n = int(seconds * rate)
    k = np.arange(int(4 * rate))
    wavelet = np.exp(-k / (0.6 * rate)) * np.sin(2 * np.pi * 8 * k / rate)
    out = []
    for cha in chans:
        x = rng.normal(0, 20, n)
        vertical = cha.endswith("Z") or cha.endswith("0")
        p_amp, s_amp = (800, 300) if vertical else (200, 1000)
        for t0 in range(every, int(seconds) - 30, every):
            for t, amp in ((t0, p_amp), (t0 + 6, s_amp)):
                i = int(t * rate)
                x[i:i + len(k)] += amp * wavelet
        tr = Trace(np.round(x).astype(np.int32))
        tr.stats.network, tr.stats.station, tr.stats.location = net, sta, loc
        tr.stats.channel, tr.stats.sampling_rate = cha, rate
        tr.stats.starttime = UTCDateTime(start)
        out.append(tr)
    return out


def _build(data):
    from obspy import Stream
    start = "2026-08-10T06:00:00"
    (data / "SCO").mkdir(parents=True)
    Stream(_events("XX", "SCO", "", ("HH1", "HH2", "HHZ"), 125.0, start, 3600, seed=1)).write(
        str(data / "SCO" / "SCO_20260810.mseed"), format="MSEED", encoding="STEIM2", reclen=4096)
    (data / "KBG").mkdir()
    for tr in _events("YY", "KBG", "02", ("EHZ", "EHN", "EHE"), 200.0, start, 3600, seed=2):
        tr.write(str(data / "KBG" / f"2026-08-10.YY.KBG.02.{tr.stats.channel}"), format="MSEED",
                 encoding="STEIM2", reclen=4096)
    (data / "CUB").mkdir()
    for k, tr in enumerate(_events("", "CUB", "", ("p0", "p1", "p2"), 100.0, start, 3600, seed=3)):
        tr.write(str(data / "CUB" / f"c0CUB260810060000.pri{k}"), format="MSEED",
                 encoding="STEIM2", reclen=4096)


def _locate_check():
    """PyOcto with a pyrocko travel-time table on a few geometric synthetic events."""
    import pandas as pd
    from .locate import LocateSettings, associate_monthly, build_vmodel, finalize, preset_table, prepare_picks
    rng = np.random.default_rng(2)
    lat0, lon0 = 52.6, 158.3
    st = pd.DataFrame({"id": [f"T{i:02d}" for i in range(10)], "latitude": lat0 + rng.uniform(-0.12, 0.12, 10),
                       "longitude": lon0 + rng.uniform(-0.2, 0.2, 10), "elevation": 0.0})
    rows = []
    for k in range(5):
        t0, la, lo, z = 1786300000.0 + 600 * k, lat0 + rng.uniform(-.05, .05), lon0 + rng.uniform(-.08, .08), 4.0
        for s in st.itertuples():
            d = np.sqrt(((s.longitude - lo) * 111.2 * np.cos(np.radians(lat0))) ** 2 + ((s.latitude - la) * 111.2) ** 2 + z * z)
            rows += [(s.id, "P", t0 + d / 2.78, 0.9), (s.id, "S", t0 + d / 1.80, 0.9)]
    picks = pd.DataFrame(rows, columns=["station", "phase", "time", "probability"])
    gorely = "Gorely shallow plus standard crust and mantle (approximate)"   # the speeds these synthetics use
    s = LocateSettings(model_name=gorely, model=preset_table(gorely))
    p, _ = prepare_picks(picks, st, s)
    vm = build_vmodel(s, tempfile.mkdtemp())
    ev, asg, _ = associate_monthly(p, st, vm, s)
    ev = finalize(ev, st, s)
    return len(ev) >= 4, f"{len(ev)} of 5 synthetic events located"


def _language_switch_check():
    """A window switched to Russian exactly as Settings > Language does, then everything put back: the language the
    program runs in and the language saved on this computer."""
    name = "Language switch in a running window"
    try:
        from PySide6.QtCore import QThread
        from PySide6.QtWidgets import QApplication
        app0 = QApplication.instance()
        if app0 is not None and QThread.currentThread() is not app0.thread():
            return None                         # windows can only be built on the main thread
        from . import features as FT
        from . import i18n
        app = QApplication.instance() or QApplication(sys.argv[:1])
        saved, was = FT.load_appearance(), i18n.language()
        from .gui.app import reload_window
        from .gui.main_window import MainWindow
        old = MainWindow()
        try:
            FT.save_appearance({**saved, "language": "ru"})
            new = reload_window(old)
            app.processEvents()
            menus = [a.text() for a in new.menuBar().actions()]
            ok = "&Проект" in menus and "&Справка" in menus
            new.close()
            app.processEvents()
            return name, ok, "menus read " + ", ".join(m.replace("&", "") for m in menus)
        finally:
            FT.save_appearance(saved)
            i18n.load(was)
    except Exception as exc:
        return name, False, f"{type(exc).__name__}: {exc}"


def run(out=print, pick=True):
    """Returns (all_passed, report text)."""
    lines = []

    def say(text):
        lines.append(text)
        try:
            out(text)
        except UnicodeEncodeError:              # a console that cannot show the text (Cyrillic on Windows); the
            out(text.encode("ascii", "replace").decode("ascii"))   # report file keeps it as it is

    results = []

    def check(name, ok, detail=""):
        results.append(ok)
        say(f"{'PASS' if ok else 'FAIL'}  {name}" + (f": {detail}" if detail else ""))

    say("Catalogue Workbench self-test")
    major, minor = sys.version_info[:2]
    frozen = getattr(sys, "frozen", False)
    check("Python version", (major, minor) < (3, 14),
          f"{sys.version.split()[0]}{' (packaged)' if frozen else ''}"
          + ("" if (major, minor) == (3, 11) else ", the workbench is specified for 3.11"))
    from . import i18n
    was = i18n.language()
    try:
        i18n.load("ru")
        got = i18n.tr("Build events")
        check("Russian interface table", got == "Собрать события",
              f"{len(i18n._table)} entries; 'Build events' reads '{got}'")
    except Exception as exc:
        check("Russian interface table", False, f"{type(exc).__name__}: {exc}")
    finally:
        i18n.load(was)                          # the running interface keeps its language
    res = _language_switch_check()
    if res is None:
        say("SKIP  Language switch in a running window: windows can only be built on the main thread; the "
            "self-test run from the command line checks it")
    else:
        check(*res)
    tmp = Path(tempfile.mkdtemp(prefix="workbench_selftest_"))
    try:
        from obspy import read
        data = tmp / "raw"
        _build(data)
        st = read(str(data / "SCO" / "SCO_20260810.mseed"), format="MSEED", headonly=True)
        check("ObsPy MiniSEED reader", len(st) == 3, f"{len(st)} channels read back")

        from .checks import run_checks
        from .project import Project
        from .scan import build_inventory
        t = time.monotonic()
        project = Project.open(data)
        built = build_inventory(data, project.dir)
        inv = built["inventory"]
        check("Stage 1 inventory", inv["station"].nunique() == 3 and not len(built["unreadable"]),
              f"{built['files_listed']} files, {inv['station'].nunique()} stations, "
              f"{time.monotonic() - t:.1f} s")
        flags, ctx = run_checks(inv, built["unreadable"], None)
        raised = {f.check for f in flags}
        check("Stage 1 guardrails", {6, 8} <= raised,
              f"raised checks {sorted(raised)}; expected at least 6 (mixed rates) and 8 (p0 p1 p2)")

        from .prepare import PrepareRun, PrepareSettings, auto_mapping
        t = time.monotonic()
        s = PrepareSettings(network="ZZ", chunk="30min", write_files=True)
        s.mapping = auto_mapping(inv)
        res = PrepareRun(project, inv, s, ctx["span"], {}).run()
        files = sorted((project.dir / "01_prepared" / "30min").rglob("*.mseed"))
        prepared = read(str(files[0])) if files else []
        cub = sorted(tr.stats.channel for tr in prepared if tr.stats.station == "CUB")
        rates = {tr.stats.sampling_rate for tr in prepared}
        check("Stage 2 prepare", len(files) == 2 and cub == ["HHE", "HHN", "HHZ"] and rates == {100.0},
              f"{len(files)} files with data, CUB as {', '.join(cub)}, rates {sorted(rates)}, "
              f"peak memory {res['peak_memory_bytes'] / 1024 ** 3:.2f} GB, "
              f"{time.monotonic() - t:.1f} s")

        from .picking import PickRun, PickSettings, device_info, device_text, load_model
        info = device_info()
        check("PyTorch", info["torch"] is not None, device_text(info))
        if pick and info["torch"] is not None:
            ps = PickSettings(models=[{"model": "PhaseNet", "weights": "original"}], prepared="30min",
                              date_from="2026-08-10", date_to="2026-08-10")
            t = time.monotonic()
            try:
                model = load_model("PhaseNet", "original")
            except Exception as exc:
                check("PhaseNet weights", False, str(exc))
            else:
                check("PhaseNet weights", True, f"loaded in {time.monotonic() - t:.1f} s")
                t = time.monotonic()
                r = PickRun(project, ps, cache={("PhaseNet", "original", "auto"): model}).run()
                expected = 3 * 2 * 11
                check("Stage 3 pick", r["picks"] >= 0.9 * expected,
                      f"{r['picks']} picks for {expected} synthetic arrivals, {time.monotonic() - t:.1f} s")
                from .associate import AssocSettings, run_all
                tiers = run_all(r["master"], str(project.dir / "03_events"), AssocSettings())
                raw = next(x for x in tiers if x["name"].endswith("_RAW"))
                check("Stage 4 events", raw["events"] >= 10, f"{raw['events']} events from 11 synthetic ones")
        check("Stage 5 locate (PyOcto, pyrocko)", *_locate_check())
    except Exception:
        check("Self-test ran to the end", False, traceback.format_exc())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    ok = all(results)
    say("All checks passed." if ok else "Some checks failed. See above.")
    return ok, "\n".join(lines)


def main():
    ok, _ = run()
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
