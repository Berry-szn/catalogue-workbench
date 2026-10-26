"""Small datasets with real signal for the Stage 2 and Stage 3 tests. Synthetic."""

import numpy as np
from obspy import Trace, UTCDateTime

from make_synthetic import write

DAY = 86400


def sine_trace(net, sta, loc, cha, rate, start, seconds, freq=3.0, phase=0.0, amp=1000.0):
    start = UTCDateTime(start)
    n = int(round(seconds * rate))
    t = start.timestamp + np.arange(n) / rate
    tr = Trace(np.round(amp * np.sin(2 * np.pi * freq * (t - 1.786e9) + phase)).astype(np.int32))
    tr.stats.network, tr.stats.station, tr.stats.location = net, sta, loc
    tr.stats.channel, tr.stats.sampling_rate, tr.stats.starttime = cha, rate, start
    return tr


def expected(t, freq=3.0, phase=0.0, amp=1000.0):
    return amp * np.sin(2 * np.pi * freq * (t - 1.786e9) + phase)


def build(root):
    """Scout SCA (125 Hz, interleaved, starts 4 ms after midnight) for 2026-08-10,
    KBGS KBA (200 Hz EHZ, two-hour files that start 0.3 s before midnight of their named day),
    DataCube BJE (p0 p1 p2, 100 Hz) for 2026-08-10 and 2026-08-11."""
    data = root / "raw"
    d0 = UTCDateTime("2026-08-10")
    write(data / "SCA" / "SCA_20260810.mseed",
          [sine_trace("XX", "SCA", "", c, 125.0, d0 + 0.004, DAY, phase=k)
           for k, c in enumerate(("HH1", "HH2", "HHZ"))], interleave=True)
    for d in (d0, d0 + DAY):
        name = f"{d.strftime('%Y-%m-%d')}.YY.KBA.02.EHZ"
        write(data / "KBA" / name, [sine_trace("YY", "KBA", "02", "EHZ", 200.0, d - 0.3, 7200)])
        for k in range(3):
            write(data / "BJE" / f"c0BJE{d.strftime('%y%m%d%H%M%S')}.pri{k}",
                  [sine_trace("", "BJE", "", f"p{k}", 100.0, d, DAY, phase=k)])
    return data


def event_traces(sta, start, seconds, every=300, rate=100.0, seed=0, channels=("HHZ", "HHN", "HHE")):
    """Noise with a P and an S arrival every `every` seconds: P strongest on Z, S on the horizontals."""
    rng = np.random.default_rng(seed)
    n = int(seconds * rate)
    k = np.arange(400)
    wavelet = np.exp(-k / 60.0) * np.sin(2 * np.pi * 8 * k / rate)
    out = []
    for cha in channels:
        x = rng.normal(0, 20, n)
        p_amp, s_amp = (800, 300) if cha.endswith("Z") else (200, 1000)
        for t0 in range(every, int(seconds) - 30, every):
            for t, amp in ((t0, p_amp), (t0 + 6, s_amp)):
                i = int(t * rate)
                x[i:i + 400] += amp * wavelet
        tr = Trace(np.round(x).astype(np.int32))
        tr.stats.network, tr.stats.station, tr.stats.channel = "XX", sta, cha
        tr.stats.sampling_rate, tr.stats.starttime = rate, UTCDateTime(start)
        out.append(tr)
    return out


def build_events(root, stations=("EVA", "EVB", "EVC"), hours=2):
    data = root / "raw"
    for i, sta in enumerate(stations):
        write(data / sta / f"{sta}_20260810.mseed",
              event_traces(sta, "2026-08-10T06:00:00", hours * 3600, seed=i))
    return data


def build_located(root, n_sta=8, hours=1, every=240, seed=3):
    """Stations with coordinates and events whose arrivals follow straight-ray travel times.

    Returns (data folder, station file). P at 2.78 km/s, S at 1.80 km/s, close to the Gorely
    shallow model, so PyOcto should place the events near where they were made."""
    rng = np.random.default_rng(seed)
    data = root / "raw"
    lat0, lon0 = 52.6, 158.3
    lats = lat0 + rng.uniform(-0.12, 0.12, n_sta)
    lons = lon0 + rng.uniform(-0.2, 0.2, n_sta)
    names = [f"ST{i:02d}" for i in range(n_sta)]
    rate, seconds = 100.0, hours * 3600
    start = UTCDateTime("2026-08-10T06:00:00")
    n = int(seconds * rate)
    k = np.arange(400)
    wavelet = np.exp(-k / 60.0) * np.sin(2 * np.pi * 8 * k / rate)
    events = []
    for t0 in range(every, seconds - 60, every):
        events.append((t0, lat0 + rng.uniform(-0.06, 0.06), lon0 + rng.uniform(-0.1, 0.1), rng.uniform(2, 7)))
    for i, sta in enumerate(names):
        traces = []
        for cha in ("HHZ", "HHN", "HHE"):
            x = rng.normal(0, 15, n)
            for t0, la, lo, z in events:
                dx = (lons[i] - lo) * 111.2 * np.cos(np.radians(lat0))
                dy = (lats[i] - la) * 111.2
                d = np.sqrt(dx * dx + dy * dy + z * z)
                for t, amp in ((t0 + d / 2.78, 800 if cha == "HHZ" else 200), (t0 + d / 1.80, 300 if cha == "HHZ" else 1000)):
                    j = int(t * rate)
                    if 0 <= j < n - 400:
                        x[j:j + 400] += amp * wavelet
            tr = Trace(np.round(x).astype(np.int32))
            tr.stats.network, tr.stats.station, tr.stats.channel = "XX", sta, cha
            tr.stats.sampling_rate, tr.stats.starttime = rate, start
            traces.append(tr)
        write(data / sta / f"{sta}_20260810.mseed", traces)
    lines = [f"{lo:.6f}\t{la:.6f}\t100.0\t{s}" for s, la, lo in zip(names, lats, lons)]
    station_file = root / "stations.dat"
    station_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return data, station_file, [(start.timestamp + t0, la, lo, z) for t0, la, lo, z in events]
