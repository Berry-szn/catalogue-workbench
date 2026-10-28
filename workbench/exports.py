"""Exports for other locators, from a picker's checked catalogue (05_catalogue/catalogues/PICKER).

NonLinLoc   every event's picks in NLLOC_OBS format; Gaussian pick errors sigma_P and sigma_S from the margins
            (hypocentre.pick_sigmas: S never more precise than P), so NonLinLoc uses the uncertainty measured here.
HypoDD      phase.dat and station.dat for ph2dt. HypoDD starts from a location, so only events the hypocentre
            check found one source for are written, from that origin; picks the check removed are left out. A table
            maps HypoDD's numeric ids back to the event ids. Pick weights are the picker's confidence.
"""

import os
import re

import pandas as pd


def _removed(text):
    """{(station, phase)} from hypo_picks_removed: "STA P (+1.23 s); STA2 S (-0.80 s)"."""
    return {(m.group(1), m.group(2)) for m in re.finditer(r"(\S+) ([PS]) \(", str(text or ""))}


def export(catalogue_dir, picker, coords, sigma_p, sigma_s, out_dir=None, nonlinloc=True, hypodd=True):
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
