"""Stage 6, Catalogue: read any catalogue the earlier stages wrote, check it, compare it, export it.

A catalogue is two tables: events (one row each) and picks (event_id, station,
phase, arrival epoch, confidence). Coincidence tiers (03_events) have no
locations; PyOcto sets (04_located) do.

The checks are the ones the specification asks for:
- pick rate: events and picks per day;
- geometric consistency: for one source, two stations a distance d apart cannot
  differ in P arrival by more than d / Vp_min, nor in S minus P by more than
  d x (1/Vs_min - 1/Vp_max), each plus the pick error. An event breaking either
  is consistent with two earthquakes grouped as one, or a mispick;
- hour of day: real seismicity does not follow the working day, noise often does;
- waveforms with the picks drawn on, in the waveform viewer.
"""

import glob
import os
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .associate import CAT_COLUMNS, fmt, read_catalogue, to_epoch


@dataclass
class Catalogue:
    name: str
    events: pd.DataFrame
    picks: pd.DataFrame
    located: bool
    path: str


def available(project):
    """[(label, kind, events path, picks path)] for every catalogue on disk."""
    out = []
    for f in sorted(glob.glob(str(project.dir / "04_located" / "events_PYOCTO_*_located.csv"))):
        label = os.path.basename(f)[len("events_PYOCTO_"):-len("_located.csv")]
        out.append((f"PyOcto, located: {label}", "located", f,
                    str(project.dir / "04_located" / f"catalogue_PYOCTO_{label}.csv")))
    for f in sorted(glob.glob(str(project.dir / "03_events" / "events_*.csv"))):
        name = os.path.basename(f)[len("events_"):-4]
        out.append((f"Events, not located: {name}", "events", f,
                    str(project.dir / "03_events" / f"catalogue_{name}.csv")))
    return out


def load(label, kind, events_path, picks_path):
    ev = pd.read_csv(events_path, dtype={"event_id": str})
    picks = read_catalogue(picks_path) if os.path.exists(picks_path) else pd.DataFrame(columns=CAT_COLUMNS + ["epoch"])
    if kind == "located":
        ev["time"] = to_epoch(ev["time_UTC"])[0]
        ev["depth"] = ev["depth_final"] if "depth_final" in ev else ev["depth"]
        ev["type"] = ev["class"] if "class" in ev else ""
        counts = picks.groupby("event_id").agg(n_stations=("station", "nunique"), n_phases=("station", "size"))
        ev = ev.join(counts, on="event_id")
    else:
        ev["time"] = to_epoch(ev["origin_UTC"])[0]
        for c in ("latitude", "longitude", "depth", "dist_km", "depth_type"):
            ev[c] = np.nan if c != "depth_type" else ""
    ev = ev.sort_values("time").reset_index(drop=True)
    return Catalogue(label, ev, picks, kind == "located", events_path)


def load_external(path):
    """A catalogue in the notebooks' pick format (picks.dat, catalogue_*.csv), e.g. a manual one."""
    picks = read_catalogue(path)
    ev = picks.groupby("event_id").agg(origin_UTC=("origin_UTC", "first"), type=("type", "first"),
                                       n_stations=("station", "nunique"), n_phases=("station", "size")).reset_index()
    ev["time"] = to_epoch(ev["origin_UTC"])[0]
    for c in ("latitude", "longitude", "depth", "dist_km"):
        ev[c] = np.nan
    return Catalogue(os.path.basename(path), ev.sort_values("time").reset_index(drop=True), picks, False, path)


def filtered(cat, types=None, min_stations=0, min_phases=0, start=None, end=None):
    ev = cat.events
    m = np.ones(len(ev), dtype=bool)
    if types:
        m &= ev["type"].isin(types).values
    if min_stations:
        m &= (ev["n_stations"].fillna(0) >= min_stations).values
    if min_phases:
        m &= (ev["n_phases"].fillna(0) >= min_phases).values
    if start is not None:
        m &= (ev["time"] >= start).values
    if end is not None:
        m &= (ev["time"] < end).values
    return ev[m].reset_index(drop=True)


def per_day(events):
    if not len(events):
        return pd.Series(dtype=int)
    d = pd.to_datetime(events["time"], unit="s").dt.floor("D")
    return d.value_counts().sort_index()


def hour_of_day(events, utc_offset_h=0):
    if not len(events):
        return np.zeros(24, dtype=int)
    h = ((pd.to_datetime(events["time"], unit="s").dt.hour + utc_offset_h) % 24).values
    return np.bincount(h, minlength=24)


def sp_times(picks):
    p = picks[picks["phase"] == "P"].groupby(["event_id", "station"])["epoch"].min()
    s = picks[picks["phase"] == "S"].groupby(["event_id", "station"])["epoch"].min()
    sp = (s - p).dropna()
    return sp[sp > 0]


def geometric_check(cat, stations, vp_min, vs_min, vp_max, e_p=0.47, e_sp=1.51, sp_limit="ratio"):
    """Events whose arrivals no single source could produce. Returns a DataFrame."""
    coords = {r.station: (r.lat, r.lon, (r.elev if r.elev == r.elev else 0.0) / 1000.0)
              for r in stations.itertuples(index=False)
              if r.lat == r.lat and r.lon == r.lon}
    from .derive import sp_slowness
    k_sp = sp_slowness(vs_min, vp_min, vp_max, sp_limit)
    rows = []
    for eid, g in cat.picks.groupby("event_id"):
        P = g[g["phase"] == "P"].groupby("station")["epoch"].min()
        S = g[g["phase"] == "S"].groupby("station")["epoch"].min()
        stas = [s for s in P.index if s in coords]
        worst_p = worst_sp = 0.0
        bad_pairs = 0
        pairs = 0
        for i in range(len(stas)):
            for j in range(i + 1, len(stas)):
                a, b = coords[stas[i]], coords[stas[j]]
                dx = (b[1] - a[1]) * 111.195 * np.cos(np.radians((a[0] + b[0]) / 2))
                dy = (b[0] - a[0]) * 111.195
                d = float(np.sqrt(dx * dx + dy * dy + (b[2] - a[2]) ** 2))
                pairs += 1
                ex_p = abs(P[stas[i]] - P[stas[j]]) - (d / vp_min + e_p)
                worst_p = max(worst_p, ex_p)
                bad = ex_p > 0
                if stas[i] in S.index and stas[j] in S.index:
                    spi, spj = S[stas[i]] - P[stas[i]], S[stas[j]] - P[stas[j]]
                    ex_sp = abs(spi - spj) - (d * k_sp + e_sp)
                    worst_sp = max(worst_sp, ex_sp)
                    bad = bad or ex_sp > 0
                bad_pairs += bad
        if pairs:
            rows.append({"event_id": eid, "station_pairs": pairs, "pairs_failing": bad_pairs,
                         "worst_P_excess_s": round(worst_p, 2), "worst_SP_excess_s": round(worst_sp, 2),
                         "consistent": bad_pairs == 0})
    return pd.DataFrame(rows)


def compare(mine, other, window_s=20.0, max_km=None):
    """Match events by origin time (and distance when both are located)."""
    a = mine.events.reset_index(drop=True)
    b = other.events.reset_index(drop=True)
    bt = b["time"].values
    order = np.argsort(bt)
    bt_sorted = bt[order]
    used = set()
    rows = []
    for i, e in a.iterrows():
        j = np.searchsorted(bt_sorted, e["time"])
        best, best_dt = None, None
        for k in (j - 2, j - 1, j, j + 1, j + 2):
            if 0 <= k < len(bt_sorted):
                idx = order[k]
                dt = abs(bt_sorted[k] - e["time"])
                if dt <= window_s and idx not in used and (best_dt is None or dt < best_dt):
                    if max_km and e["latitude"] == e["latitude"] and b.loc[idx, "latitude"] == b.loc[idx, "latitude"]:
                        dx = (b.loc[idx, "longitude"] - e["longitude"]) * 111.195 * np.cos(np.radians(e["latitude"]))
                        dy = (b.loc[idx, "latitude"] - e["latitude"]) * 111.195
                        if np.hypot(dx, dy) > max_km:
                            continue
                    best, best_dt = idx, dt
        if best is not None:
            used.add(best)
            rows.append({"event_id": e["event_id"], "other_event_id": b.loc[best, "event_id"],
                         "dt_s": round(float(best_dt), 2), "type": e.get("type", ""),
                         "other_type": b.loc[best].get("type", "")})
    matched = pd.DataFrame(rows)
    return {"matched": matched, "n_mine": len(a), "n_other": len(b), "n_matched": len(matched),
            "only_mine": len(a) - len(matched), "only_other": len(b) - len(used)}


def export_csv(cat, events, out_dir, name):
    os.makedirs(out_dir, exist_ok=True)
    keep = set(events["event_id"])
    ev_cols = [c for c in ["event_id", "time_UTC", "origin_UTC", "latitude", "longitude", "depth",
                           "depth_type", "dist_km", "type", "n_stations", "n_phases"] if c in events.columns]
    events[ev_cols].to_csv(os.path.join(out_dir, f"{name}_events.csv"), index=False)
    p = cat.picks[cat.picks["event_id"].isin(keep)]
    p[[c for c in CAT_COLUMNS if c in p.columns]].to_csv(os.path.join(out_dir, f"{name}_picks.csv"), index=False)
    blk = []
    for eid, g in p.groupby("event_id", sort=False):
        blk += g[[c for c in CAT_COLUMNS if c in g.columns]].to_dict("records")
        blk.append({c: "" for c in CAT_COLUMNS})
    pd.DataFrame(blk, columns=CAT_COLUMNS).to_csv(os.path.join(out_dir, f"{name}_picks_blocks.csv"), index=False)
    return [os.path.join(out_dir, f"{name}_{x}") for x in ("events.csv", "picks.csv", "picks_blocks.csv")]


def export_quakeml(cat, events, path, network=""):
    from obspy import UTCDateTime
    from obspy.core.event import (Arrival, Catalog, CreationInfo, Event, Origin, OriginQuality, Pick,
                                  QuantityError, ResourceIdentifier, WaveformStreamID)
    out = Catalog()
    out.creation_info = CreationInfo(agency_id="", author="Catalogue Workbench")
    keep = set(events["event_id"])
    picks = cat.picks[cat.picks["event_id"].isin(keep)]
    by_event = {eid: g for eid, g in picks.groupby("event_id")}
    for e in events.itertuples(index=False):
        ev = Event(resource_id=ResourceIdentifier(f"smi:workbench/event/{e.event_id}"))
        o = Origin(time=UTCDateTime(float(e.time)))
        if getattr(e, "latitude", np.nan) == getattr(e, "latitude", np.nan) and cat.located:
            o.latitude, o.longitude = float(e.latitude), float(e.longitude)
            o.depth = float(e.depth) * 1000.0
            if "fixed" in str(getattr(e, "depth_type", "")):
                o.depth_type = "operator assigned"
                o.depth_errors = QuantityError()
        o.quality = OriginQuality(used_station_count=int(getattr(e, "n_stations", 0) or 0),
                                  used_phase_count=int(getattr(e, "n_phases", 0) or 0))
        for r in by_event.get(e.event_id, pd.DataFrame()).itertuples(index=False):
            pk = Pick(time=UTCDateTime(float(r.epoch)), phase_hint=r.phase,
                      waveform_id=WaveformStreamID(network_code=network, station_code=str(r.station)),
                      evaluation_mode="automatic")
            pk.comments = []
            ev.picks.append(pk)
            o.arrivals.append(Arrival(pick_id=pk.resource_id, phase=r.phase))
        ev.origins.append(o)
        ev.preferred_origin_id = o.resource_id
        ev.event_type = "earthquake"
        out.append(ev)
    out.write(path, format="QUAKEML")
    return path


def model_extremes(model_table):
    vp = [float(x) for x in model_table["vp"]]
    vs = [float(x) for x in model_table["vs"]]
    return min(vp), min(vs), max(vp)


__all__ = ["Catalogue", "available", "load", "load_external", "filtered", "per_day", "hour_of_day",
           "sp_times", "geometric_check", "compare", "export_csv", "export_quakeml", "model_extremes",
           "fmt"]
