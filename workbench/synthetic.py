"""Synthetic picks with a known answer, for measuring every later step.

Events are placed around the array in a 1D layered model and timed with the same first arrivals the array check
uses (direct ray and head waves, array_check.first_arrival). Real picks get Gaussian errors whose sizes come from
the margins (sigma_P = e_P / (1.96 sqrt 2); the S minus P scatter at one station is e_SP / (1.96 sqrt 2)); some are
missed at stated rates. Noise picks arrive at a stated rate per station per day, and optional coherent bursts put
picks on many stations at once with no moveout, as wind or tremor would. Every pick carries its truth: the event it
belongs to, -1 for noise, -2 for a coherent burst.

Nothing here is tuned to one network: the source region is the array's own extent times a stated factor, depths
come from the model's crust, and every choice is a field of SyntheticSpec, written to spec.json with the seed.
"""

import json
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from .array_check import crust_depths, first_arrival, local_xy

NOISE, COHERENT = -1, -2


@dataclass
class SyntheticSpec:
    days: float = 3.0
    events_per_day: float = 20.0
    start: str = "2026-01-01T00:00:00"
    region_factor: float = 1.0          # sources within this many array radii of the centre
    outside_share: float = 0.0          # share of events placed beyond that, out to outside_max_factor radii
    outside_max_factor: float = 3.0
    depth_max_km: float = 0.0           # 0: down to the model's Moho (first layer at moho_vp)
    moho_vp: float = 7.6
    e_p: float = 0.47                   # margins the pick errors are derived from
    e_sp: float = 1.51
    detect_p: float = 0.9               # chance each station has a P pick of a real event
    detect_s: float = 0.7
    noise_per_station_day: float = 50.0
    noise_s_share: float = 0.5
    bursts_per_day: float = 0.0         # coherent noise
    burst_station_share: float = 0.6
    burst_spread_s: float = 2.0
    confidence_real: tuple = (0.5, 1.0)
    confidence_noise: tuple = (0.3, 0.6)
    picker: str = "Synthetic"
    seed: int = 1

    def sigmas(self):
        """sigma_P, sigma_S from the margins, as hypocentre.pick_sigmas (S never more precise than P)."""
        from .hypocentre import pick_sigmas
        if self.e_p == 0 and self.e_sp == 0:
            return 0.0, 0.0
        return pick_sigmas(self.e_p, self.e_sp)


def _times(model, model_s, D, z):
    return first_arrival(model, max(D, 1e-3), z)[0], first_arrival(model_s, max(D, 1e-3), z)[0]


def generate(stations, model, spec=None):
    """stations: {code: (lat, lon, elev)}. Returns (picks with a truth column, truth events)."""
    spec = spec or SyntheticSpec()
    rng = np.random.default_rng(spec.seed)
    xy = local_xy(stations)
    codes = sorted(xy)
    lat0 = float(np.mean([v[0] for v in stations.values()]))
    lon0 = float(np.mean([v[1] for v in stations.values()]))
    radius = max(float(np.hypot(*xy[c])) for c in codes) or 1.0
    zmax = spec.depth_max_km or max(crust_depths(model, spec.moho_vp)[-1], 1.0)
    model_s = {"depth": model["depth"], "vp": model["vs"], "vs": model["vs"]}
    sig_p, sig_s = spec.sigmas()
    t_start = pd.Timestamp(spec.start, tz="UTC").timestamp()
    span = spec.days * 86400.0

    n_ev = rng.poisson(spec.events_per_day * spec.days)
    events, rows = [], []
    for k in range(n_ev):
        outside = rng.random() < spec.outside_share
        r_in = spec.region_factor * radius
        r = (np.sqrt(rng.uniform(r_in ** 2, (spec.outside_max_factor * r_in) ** 2)) if outside
             else r_in * np.sqrt(rng.random()))
        az = rng.uniform(0, 2 * np.pi)
        x, y, z = r * np.sin(az), r * np.cos(az), rng.uniform(0.0, zmax)
        t0 = t_start + rng.uniform(0, span)
        events.append({"event_id": k, "origin": t0, "x_km": x, "y_km": y, "depth_km": z, "outside": bool(outside),
                       "lat": lat0 + y / 111.195, "lon": lon0 + x / (111.195 * np.cos(np.radians(lat0)))})
        for c in codes:
            D = float(np.hypot(xy[c][0] - x, xy[c][1] - y))
            tp, ts = _times(model, model_s, D, z)
            if rng.random() < spec.detect_p:
                rows.append((c, "P", t0 + tp + rng.normal(0, sig_p), rng.uniform(*spec.confidence_real), k))
            if rng.random() < spec.detect_s:
                rows.append((c, "S", t0 + ts + rng.normal(0, sig_s), rng.uniform(*spec.confidence_real), k))
    for c in codes:
        for _ in range(rng.poisson(spec.noise_per_station_day * spec.days)):
            ph = "S" if rng.random() < spec.noise_s_share else "P"
            rows.append((c, ph, t_start + rng.uniform(0, span), rng.uniform(*spec.confidence_noise), NOISE))
    for _ in range(rng.poisson(spec.bursts_per_day * spec.days)):
        tb = t_start + rng.uniform(0, span)
        for c in codes:
            if rng.random() < spec.burst_station_share:
                rows.append((c, "P", tb + rng.uniform(0, spec.burst_spread_s), rng.uniform(*spec.confidence_noise),
                             COHERENT))
    picks = pd.DataFrame(rows, columns=["station", "phase", "epoch", "confidence", "truth"])
    picks = picks.sort_values("epoch").reset_index(drop=True)
    picks.insert(0, "model", spec.picker)
    picks.insert(2, "trace_id", "SY." + picks["station"] + ".")
    picks["time_UTC"] = pd.to_datetime(picks["epoch"], unit="s", utc=True).dt.strftime("%Y-%m-%dT%H:%M:%S.%f")
    return picks, pd.DataFrame(events)


def write(folder, picks, events, spec, stations, model):
    """picks.csv in the application's pick format, the truth beside it, and spec.json to repeat it exactly."""
    from pathlib import Path
    out = Path(folder)
    out.mkdir(parents=True, exist_ok=True)
    picks[["model", "station", "trace_id", "phase", "time_UTC", "confidence"]].to_csv(out / "all_picks.csv", index=False)
    picks.to_csv(out / "truth_picks.csv", index=False)
    events.to_csv(out / "truth_events.csv", index=False)
    (out / "spec.json").write_text(json.dumps({"spec": asdict(spec), "stations": stations, "model": model}, indent=1))
    return out


def evaluate(events, truth_picks, min_stations=3):
    """Score grouped events against the truth. An event is a true detection when most of its picks belong to one
    real event not already matched; otherwise it is false. Recall is over the real events that had picks at
    min_stations stations or more, the ones any grouping could find."""
    # Picks are matched to the truth to the millisecond: times pass through text with microsecond digits, and a
    # millisecond is far below any pick error.
    key = {(r.station, r.phase, round(r.epoch, 3)): r.truth for r in truth_picks.itertuples(index=False)}
    matched, tp, fp, purity = set(), 0, 0, []
    for e in events:
        labels = [key.get((sta, ph, round(t, 3)), NOISE) for sta, ph, t, _ in e["_picks"]]
        real = [x for x in labels if x >= 0]
        best = max(set(real), key=real.count) if real else None
        if best is not None and real.count(best) / len(labels) >= 0.5 and best not in matched:
            matched.add(best)
            tp += 1
            purity.append(real.count(best) / len(labels))
        else:
            fp += 1
    real_picks = truth_picks[(truth_picks["truth"] >= 0) & (truth_picks["phase"] == "P")]
    findable = set(real_picks.groupby("truth")["station"].nunique().loc[lambda s: s >= min_stations].index)
    fn = len(findable - matched)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = len(matched & findable) / len(findable) if findable else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"detected": len(events), "true": tp, "false": fp, "missed": fn, "findable": len(findable),
            "precision": precision, "recall": recall, "f1": f1, "false_share": fp / len(events) if events else 0.0,
            "pick_purity": float(np.mean(purity)) if purity else 0.0}
