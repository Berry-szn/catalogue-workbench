"""Waveforms for looking at: any window of the prepared data, filtered for display, with picks.

Filtering here is for the eye only. Picking never sees it. The default band of
2 to 20 Hz is the one the notebooks use for their pick figures.
"""

from dataclasses import dataclass

import numpy as np

from .picking import STEP, prepared_units


@dataclass
class Filter:
    kind: str = "bandpass"     # bandpass, highpass, lowpass, none
    freqmin: float = 2.0
    freqmax: float = 20.0
    corners: int = 4

    def describe(self):
        if self.kind == "bandpass":
            return f"band-pass {self.freqmin:g} to {self.freqmax:g} Hz"
        if self.kind == "highpass":
            return f"high-pass above {self.freqmin:g} Hz"
        if self.kind == "lowpass":
            return f"low-pass below {self.freqmax:g} Hz"
        return "unfiltered"


def best_chunk(project):
    """The prepared set that reads a short window fastest: smallest files first."""
    for chunk in ("30min", "hour", "day", "direct"):
        if prepared_units(project, chunk):
            return chunk
    return None


def load(project, t0, t1, stations=None, channels=None, chunk=None, pad=5.0):
    from obspy import Stream
    from .picking import read_prepared
    chunk = chunk or best_chunk(project)
    if chunk is None:
        return Stream(), None
    st = Stream()
    if True:
        part = read_prepared(project, chunk, t0 - pad, t1 + pad, stations)
        for tr in part:
            if stations is not None and tr.stats.station not in stations:
                continue
            if channels and tr.stats.channel[-1] not in channels:
                continue
            st.append(tr)
    if len(st):
        st.merge(method=1, fill_value=None)
    return st, chunk


def process(st, flt, t0, t1):
    from obspy import UTCDateTime
    st = st.copy().split()
    st.detrend("demean")
    if flt.kind != "none":
        st.taper(max_percentage=0.05, max_length=5.0)
        for tr in st:
            nyq = 0.5 * tr.stats.sampling_rate
            if flt.kind == "bandpass":
                tr.filter("bandpass", freqmin=flt.freqmin, freqmax=min(flt.freqmax, 0.95 * nyq),
                          corners=flt.corners, zerophase=True)
            elif flt.kind == "highpass":
                tr.filter("highpass", freq=flt.freqmin, corners=flt.corners, zerophase=True)
            elif flt.kind == "lowpass":
                tr.filter("lowpass", freq=min(flt.freqmax, 0.95 * nyq), corners=flt.corners, zerophase=True)
    st.trim(UTCDateTime(t0), UTCDateTime(t1))
    return st


def section(st, picks=None, order="P arrival", coords=None, centre=None):
    """Rows to draw: [(label, station, times, normalised data, picks on that row)].

    order: 'P arrival' (stations with an event P first, by its time), 'distance'
    (from the event, when it is located), or 'station' (alphabetical).
    """
    rows = []
    by_sta = {}
    for tr in st:
        by_sta.setdefault((tr.stats.station, tr.stats.channel), []).append(tr)
    p_time = {}
    if picks is not None and len(picks):
        for r in picks.itertuples(index=False):
            if r.phase == "P":
                p_time[r.station] = min(p_time.get(r.station, np.inf), r.epoch)

    def key(item):
        sta, cha = item[0]
        if order == "P arrival":
            return (p_time.get(sta, np.inf), sta, cha)
        if order == "distance" and coords is not None and centre is not None and sta in coords:
            la, lo = coords[sta]
            d = np.hypot((la - centre[0]) * 111.195, (lo - centre[1]) * 111.195 * np.cos(np.radians(centre[0])))
            return (d, sta, cha)
        return (np.inf if order == "distance" else 0, sta, cha)

    for (sta, cha), trs in sorted(by_sta.items(), key=key):
        peak = max((np.nanmax(np.abs(np.ma.filled(t.data.astype(float), np.nan))) for t in trs if t.stats.npts),
                   default=0.0)
        pieces = []
        for t in trs:
            data = np.ma.filled(t.data.astype(float), np.nan)
            times = t.stats.starttime.timestamp + np.arange(t.stats.npts) / t.stats.sampling_rate
            pieces.append((times, data / peak if peak > 0 else data))
        mine = picks[picks["station"] == sta] if picks is not None and len(picks) else None
        rows.append((f"{sta} {cha}", sta, pieces, mine))
    return rows


def spectrogram_data(tr, nfft=256):
    from scipy.signal import spectrogram
    data = np.nan_to_num(np.ma.filled(tr.data.astype(float), 0.0))
    f, t, sxx = spectrogram(data, fs=tr.stats.sampling_rate, nperseg=nfft, noverlap=nfft * 3 // 4)
    return f, tr.stats.starttime.timestamp + t, 10 * np.log10(sxx + 1e-20)


__all__ = ["Filter", "load", "process", "section", "spectrogram_data", "best_chunk", "STEP"]
