"""Exports for other locators, from a picker's checked catalogue (05_catalogue/catalogues/PICKER).

NonLinLoc   every event's picks in NLLOC_OBS format; Gaussian pick errors sigma_P and sigma_S from the margins
            (hypocentre.pick_sigmas: S never more precise than P), so NonLinLoc uses the uncertainty measured here.
HypoDD      phase.dat and station.dat for ph2dt. HypoDD starts from a location, so only events the hypocentre
            check found one source for are written, from that origin; picks the check removed are left out. A table
            maps HypoDD's numeric ids back to the event ids. Pick weights are the picker's confidence.
"""

import os

import numpy as np
import re

import pandas as pd


def _removed(text):
    """{(station, phase)} from hypo_picks_removed: "STA P (+1.23 s); STA2 S (-0.80 s)"."""
    return {(m.group(1), m.group(2)) for m in re.finditer(r"(\S+) ([PS]) \(", str(text or ""))}


def export(catalogue_dir, picker, coords, sigma_p, sigma_s, out_dir=None, nonlinloc=True, hypodd=True, nll_model=None,
           nll_scale=1.0, nll_zmax=120.0, nll_half_km=200.0):
    folder = os.path.join(catalogue_dir, "catalogues", picker)
    ev = pd.read_csv(os.path.join(folder, f"events_{picker}.csv"), dtype={"event_id": str})
    pk = pd.read_csv(os.path.join(folder, f"picks_{picker}_ALL.dat"), dtype={"event_id": str})
    pk["t"] = pd.to_datetime(pk["arrival_UTC"], utc=True, format="mixed")
    out = out_dir or os.path.join(catalogue_dir, "exports", picker)
    os.makedirs(out, exist_ok=True)

    # NonLinLoc: every event
    lines = []
    for eid, g in pk.groupby("event_id", sort=True):
        for r in g.itertuples(index=False):
            err = sigma_p if r.phase == "P" else sigma_s
            sec = r.t.second + r.t.microsecond / 1e6
            lines.append(f"{r.station:<6} ?    ?    ? {r.phase:<6} ? {r.t:%Y%m%d} {r.t:%H%M} {sec:7.4f} GAU "
                         f"{err:9.2e} -1.00e+00 -1.00e+00 -1.00e+00 1")
        lines.append("")
    if nonlinloc:
        with open(os.path.join(out, "nlloc_obs.txt"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))
        if nll_model is not None and coords:
            nonlinloc_control(out, coords, nll_model, nll_scale, nll_zmax, nll_half_km)

    # HypoDD: events with one source, from that origin, without the picks the check removed
    ok = ev[ev["hypo_check"].fillna("").str.startswith("consistent") & ev["hypo_lat"].notna()] if "hypo_check" in ev else ev.iloc[0:0]
    if "hypo_check" not in ev:
        why_none = ("no hypocentre check in this catalogue (switched off, or built by an earlier version): build the "
                    "events again with the check on")
    elif len(ev) and ev["hypo_check"].fillna("").str.startswith("not run").all():
        why_none = "the hypocentre check was switched off: build the events again with it on"
    elif not len(ok):
        why_none = "no event passed the hypocentre check"
    else:
        why_none = ""
    phase, ids, n_picks = [], [], 0
    for k, e in enumerate(ok.itertuples(index=False), start=1):
        t0 = pd.Timestamp(e.hypo_origin_UTC, tz="UTC")
        drop = _removed(getattr(e, "hypo_picks_removed", ""))
        g = pk[(pk["event_id"] == e.event_id) & ~pk.apply(lambda r: (r.station, r.phase) in drop, axis=1)]
        sec = t0.second + t0.microsecond / 1e6
        phase.append(f"# {t0.year:4d} {t0.month:2d} {t0.day:2d} {t0.hour:2d} {t0.minute:2d} {sec:5.2f} "
                     f"{e.hypo_lat:9.4f} {e.hypo_lon:10.4f} {e.hypo_depth_km:7.2f} {0.0:5.2f} {0.0:5.2f} {0.0:5.2f} "
                     f"{float(e.hypo_rms_s or 0):5.2f} {k:9d}")
        for r in g.itertuples(index=False):
            tt = (r.t - t0).total_seconds()
            phase.append(f"{r.station:<7} {tt:8.3f} {float(r.confidence):6.3f} {r.phase}")
            n_picks += 1
        ids.append({"hypodd_id": k, "event_id": e.event_id})
    if hypodd:
        with open(os.path.join(out, "hypodd_phase.dat"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(phase) + ("\n" if phase else ""))
        pd.DataFrame(ids, columns=["hypodd_id", "event_id"]).to_csv(os.path.join(out, "hypodd_ids.csv"), index=False)
        with open(os.path.join(out, "hypodd_station.dat"), "w", encoding="utf-8") as fh:
            for sta in sorted(set(pk["station"])):
                if sta in coords:
                    lat, lon, elev_km = coords[sta]
                    fh.write(f"{sta:<7} {lat:9.4f} {lon:10.4f} {elev_km * 1000.0:7.0f}\n")
    summary = {"picker": picker, "events_nonlinloc": int(pk["event_id"].nunique()), "picks_nonlinloc": int(len(pk)),
               "events_hypodd": len(ids), "picks_hypodd": n_picks, "sigma_p_s": round(sigma_p, 3),
               "sigma_s_s": round(sigma_s, 3), "folder": out, "hypodd_none_because": why_none}
    notes = [f"# Exports for {picker}", ""]
    if nonlinloc:
        notes.append(f"- nlloc_obs.txt: {summary['events_nonlinloc']} events, {summary['picks_nonlinloc']} picks, "
                     f"NLLOC_OBS format, Gaussian errors {sigma_p:.3f} s (P) and {sigma_s:.3f} s (S) from the margins.")
    if hypodd:
        notes.append(f"- hypodd_phase.dat, hypodd_station.dat: {len(ids)} events that the hypocentre check found one "
                     f"source for, from that origin and position, {n_picks} picks, without the picks the check removed;"
                     f" weights are the picker's confidence. hypodd_ids.csv maps HypoDD ids to event ids. Station "
                     f"elevations are in metres." + (f" No events: {why_none}." if why_none else ""))
    if nonlinloc or hypodd:
        with open(os.path.join(out, "README.md"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(notes) + "\n")
    return summary


def export_pks(catalogue_dir, picker, coords, trace_ids=None, band="HH", out_dir=None):
    """One .pks pick file per event (#T and #G lines, Windows line ends), so an analyst can open and correct the
    picks in a program that reads this format, and the corrected files can be read back with Compare with manual
    picks.
    Not held by the catalogue, so written as stated: polarity ?, quality e, level 0, weight 1, channel band + Z for P
    and + E for S, and the network and location from the pick run's trace ids (XX and 00 without them). Display-filter
    filter notes in brackets are left out. Elevations are in metres."""
    folder = os.path.join(catalogue_dir, "catalogues", picker)
    pk = pd.read_csv(os.path.join(folder, f"picks_{picker}_ALL.dat"), dtype={"event_id": str})
    pk["t"] = pd.to_datetime(pk["arrival_UTC"], utc=True, format="mixed").dt.round("100us")
    out = out_dir or os.path.join(catalogue_dir, "exports", picker, "pks")
    os.makedirs(out, exist_ok=True)
    codes = {}
    for tid in (trace_ids or []):
        parts = str(tid).split(".")
        if len(parts) >= 3 and parts[1] not in codes:
            codes[parts[1]] = (parts[0] or "XX", parts[2] or "00")
    n = 0
    for eid, g in pk.groupby("event_id", sort=True):
        lines = []
        for r in g.sort_values("t").itertuples(index=False):
            net, loc = codes.get(r.station, ("XX", "00"))
            cha = band + ("Z" if r.phase == "P" else "E")
            digits = f"{r.t:%Y%m%d%H%M%S}{r.t.microsecond // 100:04d}"
            base = f"{r.station} {loc}-{cha} {net} {r.phase} ? e {digits} 0 1"
            lines.append(f"#T{base}!")
            if r.station in coords:
                lat, lon, elev_km = coords[r.station]
                lines.append(f"#G{base} {lat:.4f} {lon:.4f} {elev_km * 1000.0:.0f}!")
        with open(os.path.join(out, f"{eid}.pks"), "w", encoding="utf-8", newline="") as fh:
            fh.write("\r\n".join(lines) + "\r\n")
        n += 1
    with open(os.path.join(out, "README.txt"), "w", encoding="utf-8") as fh:
        fh.write(f"{n} events of {picker}, one .pks pick file each, for correction by an analyst. Written as stated where the "
                 f"catalogue holds no value: polarity ?, quality e, level 0, weight 1, channel {band}Z for P and "
                 f"{band}E for S. Read the corrected files back with Project > Compare with manual picks.\n")
    return {"picker": picker, "events_pks": n, "folder": out}


def nonlinloc_control(out, coords, model, scale=1.0, zmax=120.0, half_km=200.0, obs="nlloc_obs.txt"):
    """Ready-to-run NonLinLoc files beside the picks: the velocity model (scaled as on the Locate page) as LAYER
    lines, every station with its elevation as GTSRCE lines, and grids sized to the network and the depth range.
    Two control files (travel times are computed once per phase) and a run script for Windows and for Linux."""
    import math
    lat0 = float(np.mean([v[0] for v in coords.values()]))
    lon0 = float(np.mean([v[1] for v in coords.values()]))
    elev_km = [float(v[2]) / 1000.0 if len(v) > 2 and v[2] == v[2] else 0.0 for v in coords.values()]
    zmin = -float(math.ceil(max(elev_km + [0.0]) + 1.0))           # above the highest station
    dx = 1.0 if half_km <= 150 else 2.0
    nz = int(math.ceil((zmax - zmin) / dx)) + 1
    array_km = max(math.hypot((v[0] - lat0) * 111.195, (v[1] - lon0) * 111.195 * math.cos(math.radians(lat0)))
                   for v in coords.values())
    ny_tt = int(math.ceil((half_km * math.sqrt(2) + array_km + 10.0) / dx)) + 1
    n_loc = int(2 * half_km / dx) + 1
    depths, vp, vs = list(model["depth"]), list(model["vp"]), list(model["vs"])
    layers = []
    if zmin < float(depths[0]):
        layers.append((zmin, vp[0], vs[0]))
    layers += list(zip(depths, vp, vs))
    head = [f"# NonLinLoc control file written by Catalogue Workbench. Velocities scaled by {scale:g}.",
            "CONTROL 1 54321", f"TRANS SIMPLE {lat0:.5f} {lon0:.5f} 0.0",
            "VGOUT ./model/layer", "VGTYPE P", "VGTYPE S",
            f"VGGRID 2 {ny_tt} {nz} 0.0 0.0 {zmin:.1f} {dx:.1f} {dx:.1f} {dx:.1f} SLOW_LEN"]
    head += [f"LAYER {d:8.2f} {p * scale:6.3f} 0.00 {s_ * scale:6.3f} 0.00 2.70 0.00" for d, p, s_ in layers]
    stations = []
    for code in sorted(coords):
        v = coords[code]
        e = float(v[2]) / 1000.0 if len(v) > 2 and v[2] == v[2] else 0.0
        stations.append(f"GTSRCE {code:<6} LATLON {v[0]:.5f} {v[1]:.5f} 0.0 {e:.3f}")
    tail = ["GTMODE GRID2D ANGLES_NO", *stations, "GT_PLFD 1.0e-3 0",
            "LOCSIG Catalogue Workbench", "LOCCOM Picks and pick errors from Catalogue Workbench",
            f"LOCFILES ./{obs} NLLOC_OBS ./time/layer ./loc/located", "LOCHYPOUT SAVE_NLLOC_ALL",
            "LOCSEARCH OCT 10 10 4 0.01 20000 5000 0 1",
            f"LOCGRID {n_loc} {n_loc} {nz} {-half_km:.1f} {-half_km:.1f} {zmin:.1f} {dx:.1f} {dx:.1f} {dx:.1f} "
            f"PROB_DENSITY SAVE",
            "LOCMETH EDT_OT_WT 9999.0 4 -1 -1 -1 -1 -1 1", "LOCGAU 0.2 0.0", "LOCGAU2 0.01 0.05 2.0",
            "LOCPHASEID P P p Pg Pn", "LOCPHASEID S S s Sg Sn", "LOCQUAL2ERR 0.1 0.5 1.0 2.0 99999.9",
            "LOCANGLES ANGLES_NO 5"]
    for ph in ("P", "S"):
        with open(os.path.join(out, f"nlloc_control_{ph}.in"), "w", encoding="utf-8") as fh:
            fh.write("\n".join(head + [f"GTFILES ./model/layer ./time/layer {ph}"] + tail) + "\n")
    steps = ["Vel2Grid nlloc_control_P.in", "Grid2Time nlloc_control_P.in", "Grid2Time nlloc_control_S.in",
             "NLLoc nlloc_control_P.in"]
    with open(os.path.join(out, "run_nonlinloc.sh"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("#!/bin/sh\n# Run NonLinLoc on these picks. Needs Vel2Grid, Grid2Time and NLLoc on the PATH.\n"
                 "set -e\ncd \"$(dirname \"$0\")\"\nmkdir -p model time loc\n" + "\n".join(steps) + "\n")
    with open(os.path.join(out, "run_nonlinloc.bat"), "w", encoding="utf-8", newline="\r\n") as fh:
        fh.write("@echo off\nrem Run NonLinLoc on these picks. Needs Vel2Grid, Grid2Time and NLLoc on the PATH.\n"
                 "cd /d %~dp0\nif not exist model mkdir model\nif not exist time mkdir time\n"
                 "if not exist loc mkdir loc\n" + "\n".join(steps) + "\n")
    return {"grid_km": dx, "half_km": half_km, "zmin": zmin, "zmax": zmax, "layers": len(layers),
            "stations": len(coords)}
