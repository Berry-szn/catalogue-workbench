"""Stage 5, Locate: PyOcto association and location, Koulakov's way.

From mendeleev_ml_picking (section 8 onwards) and Mendeleev_Stage2_Location_Notebook:

- A 1D velocity model (depth, Vp, Vs) becomes a PyOcto travel-time table with
  delta 1 km, 600 km across and to the model depth, tolerance 2 s.
- The search area is the network centre plus or minus 4 degrees of latitude and
  5 of longitude, depth 0 to 120 km, 300 s before the first pick.
- An event needs 8 picks, 3 P, 3 S and 3 stations with both.
- Picks below a confidence of 0.5 are left out.
- Picks are associated month by month, a busy month capped at its 40,000 most
  confident picks, so memory never fills.
- Events within 30 km of the network keep their solved depth; regional events are
  fixed at 10 km, because a small network cannot resolve their depth.
- Model choice, his rule: scale the model by 0.92 to 1.08, locate with each, keep
  the scale with the lowest mean pick residual.

Files, in 04_located/:
    events_PYOCTO_<source>_located.csv   one row per located event
    assignments_PYOCTO_<source>.csv      every pick PyOcto used, with its residual
    catalogue_PYOCTO_<source>.csv        the picks in the notebooks' catalogue format
"""

import hashlib
import json
import math
import os
import tempfile
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from .associate import CAT_COLUMNS, fmt, load_picks, read_catalogue

VELOCITY_PRESETS = {
    "ak135 crust and upper mantle (global reference, Kennett et al. 1995)": {
        "depth": [0.0, 20.0, 35.0, 77.5, 120.0],
        "vp": [5.80, 6.50, 8.04, 8.045, 8.05],
        "vs": [3.46, 3.85, 4.48, 4.49, 4.50],
        "note": "A neutral global reference, the default until a model for the network is chosen. Volcanic "
                "and sedimentary near-surface layers are much slower than this.",
    },
    "Gorely shallow plus standard crust and mantle (approximate)": {
        "depth": [0.0, 4.0, 15.0, 30.0, 40.0, 70.0, 120.0],
        "vp": [2.71, 2.83, 4.50, 6.00, 7.00, 7.90, 8.10],
        "vs": [1.75, 1.84, 2.60, 3.45, 4.00, 4.45, 4.55],
        "note": "Gorely to 4 km (Kuznetsov and Koulakov 2017); deeper values are generic filler. A "
                "stand-in until a regional model arrives."},
    "Gorely-Mutnovsky local (Kuznetsov and Koulakov 2017)": {
        "depth": [0.0, 4.0, 30.0], "vp": [2.71, 2.83, 5.10], "vs": [1.75, 1.84, 3.19],
        "note": "Published local model. Best for events under the network; not for regional events."},
    "Gorely to 30 km plus deep filler (Stage 2 interim)": {
        "depth": [0.0, 4.0, 30.0, 40.0, 70.0, 120.0],
        "vp": [2.71, 2.83, 5.10, 7.00, 7.90, 8.10],
        "vs": [1.75, 1.84, 3.19, 4.00, 4.45, 4.55],
        "note": "Gorely to 30 km from Table 1 of the paper; below that generic filler."},
    "Avacha, from avacha.gdg (Vp/Vs 1.73)": {
        "depth": [0.0, 1.0, 3.0, 5.0, 8.0, 11.0, 14.0, 18.0, 25.0, 40.0],
        "vp": [3.4, 3.8, 4.0, 4.5, 5.5, 6.1, 6.4, 7.0, 7.4, 7.8],
        "vs": [round(v / 1.73, 2) for v in [3.4, 3.8, 4.0, 4.5, 5.5, 6.1, 6.4, 7.0, 7.4, 7.8]],
        "note": "Derived from the avacha.gdg travel-time curve, Vs = Vp / 1.73."},
}
DEFAULT_PRESET = next(iter(VELOCITY_PRESETS))


def preset_table(name):
    p = VELOCITY_PRESETS[name]
    return {"depth": list(p["depth"]), "vp": list(p["vp"]), "vs": list(p["vs"])}


@dataclass
class LocateSettings:
    source: str = ""
    source_by_user: bool = False      # False: start from the picker the Pick page judged most credible
    method: str = "pyocto"            # pyocto, positions, lotos or export (Locate page)
    p_min: float = 0.5
    model_name: str = DEFAULT_PRESET
    model: dict = field(default_factory=lambda: preset_table(DEFAULT_PRESET))
    scale: float = 1.0
    lat_half: float = 0.0            # 0: derived from the array and the class boundaries
    lon_half: float = 0.0
    zmax: float = 120.0
    time_before: float = 300.0
    n_picks: int = 8
    n_p_picks: int = 3
    n_s_picks: int = 3
    n_p_and_s_picks: int = 3
    local_radius_km: float = 0.0     # 0: the local class boundary at the representative speeds
    regional_fixed_depth_km: float = 10.0
    regional_max_km: float = 0.0     # 0: the largest finite class boundary at the representative speeds
    max_per_month: int = 40000
    tolerance_s: float = 2.0
    derived_version: int = 1         # projects saved before 0.6.5 held fixed Kamchatka-sized values

    @classmethod
    def from_json(cls, d):
        d = dict(d or {})
        if "derived_version" not in d:                       # the old fixed defaults become derived
            for k, old in (("lat_half", 4.0), ("lon_half", 5.0), ("local_radius_km", 30.0), ("regional_max_km", 200.0)):
                if d.get(k) == old:
                    d[k] = 0.0
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def to_json(self):
        return asdict(self)


def model_frame(settings, scale=None):
    m = settings.model
    df = pd.DataFrame({"depth": [float(x) for x in m["depth"]], "vp": [float(x) for x in m["vp"]],
                       "vs": [float(x) for x in m["vs"]]}).sort_values("depth").reset_index(drop=True)
    k = settings.scale if scale is None else scale
    df["vp"] *= k
    df["vs"] *= k
    return df


def check_model(settings):
    """Problems with the velocity table, in words. Empty when it is usable."""
    out = []
    try:
        df = model_frame(settings)
    except Exception:
        return ["Every cell of the velocity table must be a number."]
    if not len(df):
        return ["The velocity table is empty."]
    if df["depth"].iloc[0] != 0:
        out.append("The first layer must start at depth 0.")
    if (df[["vp", "vs"]] <= 0).any().any():
        out.append("Velocities must be above zero.")
    if (df["vs"] >= df["vp"]).any():
        out.append("Vs must be lower than Vp in every layer.")
    if df["depth"].duplicated().any():
        out.append("Two layers start at the same depth.")
    return out


def read_model_file(path):
    """A text or CSV file of depth, Vp and optionally Vs. Vs = Vp / 1.73 when absent."""
    rows = []
    for line in open(path, encoding="utf-8", errors="replace"):
        parts = line.replace(",", " ").replace(";", " ").replace("\t", " ").split()
        try:
            vals = [float(x) for x in parts]
        except ValueError:
            continue
        if len(vals) >= 2:
            rows.append(vals[:3])
    if not rows:
        raise ValueError("no rows of numbers found")
    return {"depth": [r[0] for r in rows], "vp": [r[1] for r in rows],
            "vs": [r[2] if len(r) > 2 else round(r[1] / 1.73, 3) for r in rows]}


def build_vmodel(settings, cache_dir, scale=None):
    import pyocto
    df = model_frame(settings, scale)
    key = hashlib.sha1(json.dumps([df.round(6).to_dict("list"), settings.zmax, settings.tolerance_s],
                                  sort_keys=True).encode()).hexdigest()[:12]
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, f"vmodel_{key}")
    if not os.path.exists(path):
        tmp = os.path.join(tempfile.mkdtemp(), "vmodel")
        pyocto.VelocityModel1D.create_model(df[["depth", "vp", "vs"]], delta=1.0, xdist=600.0,
                                            zdist=settings.zmax, path=tmp)
        os.replace(tmp, path)
    return pyocto.VelocityModel1D(path, tolerance=settings.tolerance_s)


def station_frame(stations):
    df = stations[np.isfinite(stations["lat"]) & np.isfinite(stations["lon"])].copy()
    df["elevation"] = df["elev"].fillna(0.0) if "elev" in df else 0.0
    return pd.DataFrame({"id": df["station"].values, "latitude": df["lat"].values,
                         "longitude": df["lon"].values, "elevation": df["elevation"].values})


def dist_km(lat0, lon0, la, lo):
    a1, o1, a2, o2 = map(np.radians, [lat0, lon0, np.asarray(la, float), np.asarray(lo, float)])
    d = np.sin((a2 - a1) / 2) ** 2 + np.cos(a1) * np.cos(a2) * np.sin((o2 - o1) / 2) ** 2
    return 2 * 6371.0 * np.arcsin(np.sqrt(d))


def load_source_picks(project, source):
    """source: 'picks:<path to all_picks.csv>|<model>', 'merged:<path>|<model+model>' or 'catalogue:<path>'."""
    from .associate import AssocSettings, drop_stations
    ev_s = AssocSettings.from_json((project.settings.get("events") if project is not None else None) or {})
    kind, _, rest = source.partition(":")
    if kind == "merged":
        # The merge exactly as Build events makes it, with the Events page's tolerance, rule and measured accuracies
        from .associate import AssocSettings
        from .merge import picks_for
        path, _, names = rest.rpartition("|")
        ev = AssocSettings.from_json((project.settings.get("events") if project is not None else None) or {})
        df = picks_for(drop_stations(load_picks(path), ev), "MERGED_" + names, ev)
        return pd.DataFrame({"station": df["station"].values, "phase": df["phase"].values,
                             "time": df["epoch"].values, "probability": df["confidence"].values})
    if kind == "picks":
        path, _, model = rest.rpartition("|")
        df = drop_stations(load_picks(path), ev_s)
        df = df[df["model"] == model]
        return pd.DataFrame({"station": df["station"].values, "phase": df["phase"].values,
                             "time": df["epoch"].values, "probability": df["confidence"].values})
    cat = read_catalogue(rest)
    return pd.DataFrame({"station": cat["station"].values, "phase": cat["phase"].str.upper().values,
                         "time": cat["epoch"].values,
                         "probability": cat["confidence"].values if "confidence" in cat else 0.7})


def source_label(source):
    kind, _, rest = source.partition(":")
    if kind == "picks":
        return rest.rpartition("|")[2]
    if kind == "merged":
        return "MERGED_" + rest.rpartition("|")[2]
    base = os.path.basename(rest)
    return base.replace("catalogue_", "").replace("_blocks", "").replace(".csv", "")


def run_pyocto(picks, stations, vmodel, s, zlim=None):
    import pyocto
    lat_c, lon_c = stations["latitude"].mean(), stations["longitude"].mean()
    a = pyocto.OctoAssociator.from_area(
        lat=(lat_c - s.lat_half, lat_c + s.lat_half), lon=(lon_c - s.lon_half, lon_c + s.lon_half),
        zlim=zlim or (0, s.zmax), velocity_model=vmodel, time_before=s.time_before,
        n_picks=s.n_picks, n_p_picks=s.n_p_picks, n_s_picks=s.n_s_picks,
        n_p_and_s_picks=s.n_p_and_s_picks, n_threads=1)
    a.transform_stations(stations)
    ev, asg = a.associate(picks, stations)
    if len(ev):
        ev = a.transform_events(ev)
    return ev, asg


def prepare_picks(raw, stations, s):
    have = set(stations["id"])
    missing = sorted(set(raw["station"]) - have)
    picks = raw[raw["station"].isin(have) & (raw["probability"] >= s.p_min)
                & raw["phase"].isin(["P", "S"])].reset_index(drop=True)
    picks["month"] = pd.to_datetime(picks["time"], unit="s").dt.strftime("%Y-%m")
    return picks, missing


def associate_monthly(picks, stations, vmodel, s, progress=None, stop=None, months=None):
    months = months or sorted(picks["month"].unique())
    ev_parts, asg_parts, notes = [], [], []
    offset = 0
    for i, mo in enumerate(months, 1):
        if stop and stop.is_set():
            notes.append("stopped before every month was done")
            break
        sub = picks[picks["month"] == mo]
        raw_n = len(sub)
        if len(sub) > s.max_per_month:
            sub = sub.nlargest(s.max_per_month, "probability")
            notes.append(f"{mo}: {raw_n:,} picks capped to the {s.max_per_month:,} most confident")
        if progress:
            progress(f"Month {i} of {len(months)} ({mo}): {len(sub):,} picks")
        sub = sub.sort_values("time").reset_index(drop=True)
        ev, asg = run_pyocto(sub[["station", "phase", "time", "probability"]], stations, vmodel, s)
        if len(ev):
            ev = ev.copy()
            asg = asg.copy()
            ev["idx"] = ev["idx"] + offset
            asg["event_idx"] = asg["event_idx"] + offset
            offset = int(ev["idx"].max()) + 1
            ev_parts.append(ev)
            asg_parts.append(asg)
    ev = pd.concat(ev_parts, ignore_index=True) if ev_parts else pd.DataFrame()
    asg = pd.concat(asg_parts, ignore_index=True) if asg_parts else pd.DataFrame()
    return ev, asg, notes


def finalize(ev, stations, s):
    if not len(ev):
        return ev
    ev = ev.copy()
    lat_c, lon_c = stations["latitude"].mean(), stations["longitude"].mean()
    ev["dist_km"] = np.round(dist_km(lat_c, lon_c, ev["latitude"], ev["longitude"]), 1)
    ev["is_local"] = ev["dist_km"] <= s.local_radius_km
    ev["depth_final"] = ev["depth"].where(ev["is_local"], s.regional_fixed_depth_km)
    ev["depth_type"] = np.where(ev["is_local"], "solved (local)",
                                f"fixed {s.regional_fixed_depth_km:g} km (regional)")
    ev["class"] = np.where(ev["is_local"], "local",
                           np.where(ev["dist_km"] <= s.regional_max_km, "regional", "far"))
    ev["time_UTC"] = [fmt(t) for t in ev["time"]]
    ev["event_id"] = [pd.Timestamp(t, unit="s").strftime("%Y%m%dT%H%M%S") for t in ev["time"]]
    dup = ev.groupby("event_id").cumcount()
    ev["event_id"] = [e if d == 0 else f"{e}_{d + 1}" for e, d in zip(ev["event_id"], dup)]
    return ev


def write_outputs(ev, asg, label, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    keep = [c for c in ["event_id", "idx", "time_UTC", "latitude", "longitude", "depth", "depth_final",
                        "depth_type", "dist_km", "class", "picks"] if c in ev.columns]
    ev[keep].to_csv(os.path.join(out_dir, f"events_PYOCTO_{label}_located.csv"), index=False)
    asg.to_csv(os.path.join(out_dir, f"assignments_PYOCTO_{label}.csv"), index=False)
    ids = dict(zip(ev["idx"], ev["event_id"]))
    origin = dict(zip(ev["idx"], ev["time_UTC"]))
    cls = dict(zip(ev["idx"], ev["class"]))
    rows, blk = [], []
    for idx, g in asg.sort_values(["event_idx", "time"]).groupby("event_idx"):
        if idx not in ids:
            continue
        for r in g.itertuples(index=False):
            row = {"event_id": ids[idx], "origin_UTC": origin[idx], "station": r.station,
                   "phase": r.phase, "phase_index": 1 if r.phase == "P" else 2,
                   "arrival_UTC": fmt(r.time), "confidence": round(float(r.probability), 2),
                   "type": cls[idx]}
            rows.append(row)
            blk.append(row)
        blk.append({c: "" for c in CAT_COLUMNS})
    pd.DataFrame(rows, columns=CAT_COLUMNS).to_csv(os.path.join(out_dir, f"catalogue_PYOCTO_{label}.csv"), index=False)
    pd.DataFrame(blk, columns=CAT_COLUMNS).to_csv(os.path.join(out_dir, f"catalogue_PYOCTO_{label}_blocks.csv"), index=False)


def area_problems(stations_df, s):
    """A warning when the typed search area is very uneven in kilometres (events would be squeezed into a strip)."""
    if not (s.lat_half > 0 and s.lon_half > 0) or stations_df is None or not len(stations_df):
        return []
    lat = stations_df["lat"].astype(float)
    lat_c = float(lat[np.isfinite(lat)].mean()) if np.isfinite(lat).any() else 0.0
    ns_km = s.lat_half * 111.195
    ew_km = s.lon_half * 111.195 * np.cos(np.radians(lat_c))
    if max(ns_km, ew_km) > 3 * max(min(ns_km, ew_km), 1e-6):
        return [f"The search area is {ns_km:.0f} km north and south but {ew_km:.0f} km east and west: events are "
                f"squeezed into a strip. Leave both at derived, or give similar distances."]
    return []


def effective(project, stations_df, s):
    """Fill the settings left at 0 from the array and the Events page's classes and velocities.
    Returns (settings, lines saying what was derived and how)."""
    from dataclasses import replace
    from .associate import AssocSettings, coords_from
    from .derive import resolve
    if all(v > 0 for v in (s.lat_half, s.lon_half, s.local_radius_km, s.regional_max_km)):
        return s, []
    co = coords_from(stations_df)
    if not co:
        raise RuntimeError("Derived search limits need station coordinates. Choose a station file on the Open page.")
    ev = AssocSettings.from_json(project.settings.get("events") or {})
    r, _ = resolve(ev, s.model, s.model_name, co)
    lat_c = float(np.mean([v[0] for v in co.values()]))
    lon_c = float(np.mean([v[1] for v in co.values()]))
    array_km = max(float(dist_km(lat_c, lon_c, v[0], v[1])) for v in co.values())
    finite = [lim for _, lim in r.classes if lim is not None]
    reach = max(finite) * r.km_per_s if finite else array_km
    local = finite[0] * r.km_per_s if finite else array_km
    area = reach + array_km
    out, lines = replace(s), []
    if s.local_radius_km <= 0:
        out.local_radius_km = round(local, 1)
        lines.append(f"Local within {local:.1f} km: the first class boundary {finite[0] if finite else 0:g} s of "
                     f"S minus P x {r.km_per_s:.2f} km/s.")
    if s.regional_max_km <= 0:
        out.regional_max_km = round(reach, 1)
        lines.append(f"Regional within {reach:.1f} km: the largest class boundary at {r.km_per_s:.2f} km/s.")
    if s.lat_half <= 0 or s.lon_half <= 0:
        if s.lat_half <= 0:
            out.lat_half = round(area / 111.195, 3)
        if s.lon_half <= 0:
            out.lon_half = round(area / (111.195 * np.cos(np.radians(lat_c))), 3)
        lines.append(f"Search area: {reach:.1f} km reach + {array_km:.1f} km array = {area:.1f} km either side "
                     f"({out.lat_half:g} degrees of latitude, {out.lon_half:g} of longitude).")
    return out, lines


def locate(project, stations_df, s, progress=None, stop=None):
    s, derived = effective(project, stations_df, s)
    if derived:
        (project.dir / "04_located").mkdir(parents=True, exist_ok=True)
        (project.dir / "04_located" / "derived_limits.txt").write_text("\n".join(derived) + "\n", encoding="utf-8")
        if progress:
            progress(" ".join(derived))
    stations = station_frame(stations_df)
    if len(stations) < 3:
        raise RuntimeError("PyOcto needs coordinates for at least three stations. Choose a station "
                           "file on the Open page.")
    problems = check_model(s)
    if problems:
        raise RuntimeError(" ".join(problems))
    raw = load_source_picks(project, s.source)
    picks, missing = prepare_picks(raw, stations, s)
    if not len(picks):
        raise RuntimeError("No picks are left after the confidence cut and the station match.")
    if progress:
        progress("Building the travel-time table")
    vm = build_vmodel(s, str(project.dir / "04_located" / "vmodels"))
    ev, asg, notes = associate_monthly(picks, stations, vm, s, progress, stop)
    ev = finalize(ev, stations, s)
    label = source_label(s.source)
    out_dir = str(project.dir / "04_located")
    if len(ev):
        write_outputs(ev, asg, label, out_dir)
    project.snapshot("locate", {"locate_settings": s.to_json(), "events": len(ev), "notes": notes})
    res = float(asg["residual"].abs().mean()) if len(asg) and "residual" in asg else float("nan")
    return {"events": ev, "assignments": asg, "label": label, "notes": notes, "missing": missing,
            "picks_used": len(picks), "mean_residual": res,
            "local": int(ev["is_local"].sum()) if len(ev) else 0,
            "regional": int((~ev["is_local"]).sum()) if len(ev) else 0}


def choose_scale(project, stations_df, s, scales=(0.92, 0.96, 1.00, 1.04, 1.08), months=1,
                 progress=None, stop=None):
    s, _ = effective(project, stations_df, s)
    """Koulakov's rule: the scale with the lowest mean residual (most picks breaks ties)."""
    stations = station_frame(stations_df)
    raw = load_source_picks(project, s.source)
    picks, _ = prepare_picks(raw, stations, s)
    use = sorted(picks["month"].unique())[:months]
    rows = []
    for k in scales:
        if stop and stop.is_set():
            break
        if progress:
            progress(f"Trying the model scaled by {k:.2f}")
        vm = build_vmodel(s, str(project.dir / "04_located" / "vmodels"), scale=k * s.scale)
        ev, asg, _ = associate_monthly(picks, stations, vm, s, None, stop, months=use)
        res = float(asg["residual"].abs().mean()) if len(asg) else math.nan
        rows.append({"scale": k, "events": len(ev), "picks": len(asg), "mean_residual": res})
    table = pd.DataFrame(rows)
    ok = table.dropna(subset=["mean_residual"])
    best = None
    if len(ok):
        best = float(ok.sort_values(["mean_residual", "picks"], ascending=[True, False]).iloc[0]["scale"])
    return table, best, use
