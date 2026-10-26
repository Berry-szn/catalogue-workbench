"""Does one hypocentre fit all of an event's picks?

Pairwise limits can all pass while no single source fits (three stations in a line with the middle one late is the
simplest case), so each event is fitted by a grid search in the 1D model:

  travel times   first arrivals in a flat layered model, direct ray and head waves, as in array_check, computed for
                 a whole table of distances at once for each source depth
  search         position and depth on a grid that zooms in on the best node; the region is the reach of the largest
                 finite class boundary at the representative speeds plus the array's own extent (as Locate derives
                 its area), depths from the surface to the model's Moho; the zoom stops when a cell is smaller than one
                 pick error at the slowest P speed, sigma_P x Vp_min, so the resolution is derived too
  origin time    for each node, the weighted mean of (pick time - travel time)
  test           chi-squared of the residuals with sigma_P = e_P / (1.96 sqrt 2) and the S pick scatter from e_SP, at
                 hypo_confidence (0.99 by default), n - 4 degrees of freedom; an event that fails loses its worst pick
                 and is fitted again, until it passes or fewer than Minimum stations keep a P
Stations are taken at the surface of the flat model.
"""

import numpy as np
import pandas as pd

COLUMNS = ["hypo_lat", "hypo_lon", "hypo_depth_km", "hypo_origin_UTC", "hypo_rms_s", "hypo_picks_removed", "hypo_check"]


def pick_sigmas(e_p, e_sp):
    """Single-pick timing errors from the margins: sigma_P = e_P / (1.96 sqrt 2); sigma_SP, the S minus P scatter at
    one station, = e_SP / (1.96 sqrt 2); and with independent errors sigma_S = sqrt(sigma_SP^2 - sigma_P^2). Margins
    measured with a heavy-tailed P error can make that negative, so S picks are taken to be at least as uncertain as
    P picks (S onsets arrive in the P coda): sigma_S >= sigma_P."""
    sig_p = e_p / (1.96 * np.sqrt(2.0))
    sig_sp = e_sp / (1.96 * np.sqrt(2.0))
    return float(sig_p), float(np.sqrt(max(sig_sp ** 2 - sig_p ** 2, sig_p ** 2)))


def _layers(model, key="vp"):
    return np.asarray(model["depth"], float), np.asarray(model[key], float)


def first_arrival_table(model, D, zs, key="vp"):
    """First-arrival times (s) at epicentral distances D (km, array) from a source at depth zs (km)."""
    z, v = _layers(model, key)
    D = np.asarray(D, float)
    m = max(int(np.searchsorted(z, zs, side="right") - 1), 0)
    up = [(k, (z[k + 1] if k < m else zs) - z[k]) for k in range(m + 1)]
    up = [(k, h) for k, h in up if h > 0]
    T = np.full(D.shape, np.inf)
    if up:
        vmax = max(v[k] for k, _ in up)
        theta = np.linspace(0.0, np.pi / 2 * (1 - 1e-7), 6000)        # dense near grazing, where X grows fast
        p = np.sin(theta) / vmax
        X = np.zeros_like(p)
        Tt = np.zeros_like(p)
        for k, h in up:
            c = np.sqrt(1 - (p * v[k]) ** 2)
            X += h * p * v[k] / c
            Tt += h / (v[k] * c)
        ok = D <= X[-1]
        T[ok] = np.interp(D[ok], X, Tt)
    else:
        T = D / v[m]                                                   # a source at the surface: along it
    for j in range(m + 1, len(z)):                                     # head waves along interface j
        if v[j] <= max(v[:j]):
            continue
        p = 1.0 / v[j]
        legs = [(k, z[k + 1] - z[k]) for k in range(j)] + \
               [(k, (z[k + 1] - zs) if k == m else (z[k + 1] - z[k])) for k in range(m, j)]
        eta = [(h, np.sqrt(max(1 / v[k] ** 2 - p ** 2, 0.0)), p * v[k]) for k, h in legs]
        xc = sum(h * s_ / np.sqrt(1 - s_ ** 2) for h, _, s_ in eta)
        th = D * p + sum(h * e for h, e, _ in eta)
        T = np.where(D >= xc, np.minimum(T, th), T)
    return T


class TravelTimes:
    """P and S first-arrival tables over distance and depth, read by bilinear interpolation."""

    def __init__(self, model, d_max, z_max, step):
        self.step = step
        self.d = np.arange(0.0, d_max + 2 * step, step)
        self.z = np.arange(0.0, z_max + step, step)
        ms = {"depth": model["depth"], "vp": model["vs"]}
        self.P = np.array([first_arrival_table(model, self.d, zz) for zz in self.z])
        self.S = np.array([first_arrival_table(ms, self.d, zz) for zz in self.z])

    def __call__(self, D, Z, phase_s):
        """D: (nodes, picks) km; Z: (nodes,) km; phase_s: (picks,) bool."""
        di = np.clip(D / self.step, 0, len(self.d) - 1.000001)
        zi = np.clip(Z / self.step, 0, len(self.z) - 1.000001)[:, None] * np.ones_like(D)
        d0, z0 = di.astype(int), zi.astype(int)
        fd, fz = di - d0, zi - z0
        out = np.empty_like(D)
        for tab, sel in ((self.P, ~phase_s), (self.S, phase_s)):
            if not sel.any():
                continue
            a = tab[z0[:, sel], d0[:, sel]]
            b = tab[z0[:, sel], d0[:, sel] + 1]
            c = tab[z0[:, sel] + 1, d0[:, sel]]
            e = tab[z0[:, sel] + 1, d0[:, sel] + 1]
            f1, f2 = fd[:, sel], fz[:, sel]
            out[:, sel] = (a * (1 - f1) + b * f1) * (1 - f2) + (c * (1 - f1) + e * f1) * f2
        return out


def _misfit(nodes, sx, sy, t, is_s, w, tt):
    D = np.hypot(sx[None, :] - nodes[:, 0:1], sy[None, :] - nodes[:, 1:2])
    r = t[None, :] - tt(D, nodes[:, 2], is_s)
    w2 = w ** 2
    t0 = (r * w2).sum(1) / w2.sum()
    res = r - t0[:, None]
    return ((res * w) ** 2).sum(1), t0, res


def grid_fit(sx, sy, t, is_s, w, tt, half, z_max):
    """Coarse-to-fine search over position and depth; returns (x, y, z, t0, chi2, residuals)."""
    cx, cy, cz, hz = 0.0, 0.0, z_max / 2, z_max / 2
    h = half
    best = None
    while True:
        xs = cx + np.linspace(-h, h, 21)
        ys = cy + np.linspace(-h, h, 21)
        zs = np.clip(cz + np.linspace(-hz, hz, 9), 0, z_max)
        g = np.array(np.meshgrid(xs, ys, zs, indexing="ij")).reshape(3, -1).T
        chi, t0, res = _misfit(g, sx, sy, t, is_s, w, tt)
        k = int(np.argmin(chi))
        best = (g[k, 0], g[k, 1], g[k, 2], t0[k], float(chi[k]), res[k])
        if 2 * h / 20 <= tt.step:
            return best
        cx, cy, cz = best[0], best[1], best[2]
        h, hz = h / 4, max(hz / 4, tt.step)


def fit_event(e, xy, tt, s, half, z_max, lat0, lon0):
    """The verdict for one event: consistent, consistent after removing named picks, or no single source fits."""
    from scipy.stats import chi2
    sig_p, sig_s = pick_sigmas(s.e_p, s.e_sp)
    picks = [(sta, ph, t) for sta, ph, t, _ in e["_picks"] if sta in xy]
    out = {c: None for c in COLUMNS}
    out["hypo_picks_removed"] = ""
    removed = []
    conf = float(getattr(s, "hypo_confidence", 0.99))
    while True:
        n_sta = len({sta for sta, ph, _ in picks if ph == "P"})
        if len(picks) < 5 or n_sta < max(int(s.min_sta), 1):
            out["hypo_check"] = ("too few picks with coordinates to test one source (5 needed)" if not removed else
                                 f"no single source fits these picks: removing {', '.join(removed)} left too few")
            break
        sx = np.array([xy[p[0]][0] for p in picks])
        sy = np.array([xy[p[0]][1] for p in picks])
        t = np.array([p[2] for p in picks])
        t_ref = t.min()
        is_s = np.array([p[1] == "S" for p in picks])
        w = np.where(is_s, 1 / sig_s, 1 / sig_p)
        x, y, z, t0, chi, res = grid_fit(sx, sy, t - t_ref, is_s, w, tt, half, z_max)
        dof = len(picks) - 4
        if chi <= chi2.ppf(conf, dof):
            out.update({"hypo_lat": round(lat0 + y / 111.195, 5),
                        "hypo_lon": round(lon0 + x / (111.195 * np.cos(np.radians(lat0))), 5),
                        "hypo_depth_km": round(float(z), 2),
                        "hypo_origin_UTC": pd.Timestamp(t_ref + t0, unit="s", tz="UTC").strftime("%Y-%m-%dT%H:%M:%S.%f")[:-4],
                        "hypo_rms_s": round(float(np.sqrt(np.mean(res ** 2))), 3)})
            out["hypo_check"] = ("consistent" if not removed else
                                 f"consistent after removing {', '.join(removed)}")
            break
        worst = int(np.argmax(np.abs(res) * w))
        removed.append(f"{picks[worst][0]} {picks[worst][1]} ({res[worst]:+.2f} s)")
        picks.pop(worst)
    out["hypo_picks_removed"] = "; ".join(removed)
    untested = {(sta, ph, round(t, 6)) for sta, ph, t, _ in e["_picks"] if sta not in xy}
    if out["hypo_check"].startswith("no single"):
        e["_hypo_kept"] = None                         # only this verdict can remove an event
    elif out["hypo_check"].startswith("too few") and not removed:
        e["_hypo_kept"] = {(sta, ph, round(t, 6)) for sta, ph, t, _ in e["_picks"]}     # not testable: kept whole
    else:
        e["_hypo_kept"] = {(sta, ph, round(t, 6)) for sta, ph, t in picks} | untested
    return out


def setup(coords, s, model):
    """Travel-time tables and the search region for this array, model and settings. Returns a dict, or None
    without coordinates."""
    from .array_check import crust_depths, local_xy
    if not coords or len(coords) < 2:
        return None
    xy = local_xy(coords)
    lat0 = float(np.mean([v[0] for v in coords.values()]))
    lon0 = float(np.mean([v[1] for v in coords.values()]))
    radius = max(float(np.hypot(*xy[c])) for c in xy)
    finite = [lim for _, lim in s.classes if lim is not None]
    reach = max(finite) * s.km_per_s if finite else radius
    half = reach + radius
    z_max = max(crust_depths(model, getattr(s, "moho_vp", 7.6))[-1], 1.0)
    sig_p = s.e_p / (1.96 * np.sqrt(2.0))
    step = max(sig_p * s.vp_min, (half + radius) / 2000.0)    # one pick error at the slowest P; 2000 cells at most
    tt = TravelTimes(model, d_max=2 * half + 2 * radius, z_max=z_max, step=step)
    return {"xy": xy, "tt": tt, "half": half, "z_max": z_max, "lat0": lat0, "lon0": lon0, "step": step,
            "reach": reach, "radius": radius}


def fit_events(events, ctx, s):
    """Attach the verdict to every event as e['_hypo']."""
    for e in events:
        e["_hypo"] = fit_event(e, ctx["xy"], ctx["tt"], s, ctx["half"], ctx["z_max"], ctx["lat0"], ctx["lon0"])
    return events


def _recompute(e, picks, rows, s):
    """An event's attributes from the picks it keeps, the way the grouping computes them; None below the minima."""
    from .associate import classify
    P = {sta: t for sta, ph, t, _ in picks if ph == "P"}
    S = {sta: t for sta, ph, t, _ in picks if ph == "S"}
    if len(P) < s.min_sta or len(picks) < s.min_phases or len(S) < s.min_s:
        return None
    sps = {sta: S[sta] - P[sta] for sta in P if sta in S}
    med = float(np.median(list(sps.values()))) if sps else None
    near = next((sta for sta in sorted(P, key=P.get) if sta in sps), None)
    out = dict(e)
    out.update({"_picks": picks, "_rows": rows, "origin": min(t for _, _, t, _ in picks), "n_stations": len(P),
                "n_phases": len(picks), "nearest_station": near,
                "sp_min": min(sps.values()) if sps else None, "sp_median": med,
                "sp_max": max(sps.values()) if sps else None, "n_pairs": len(sps), "nearest_SP_s": med,
                "type": classify(med, s.classes)})
    return out


def apply_filter(events, s, reasons=None):
    """With Remove on: drop events no single source fits, and the picks removed from those that pass; every row
    taken out gets its reason, so the accounting still adds up."""
    def note(rows, why):
        if reasons is not None:
            for r in rows:
                if r is not None:
                    reasons[r] = why
    kept = []
    for e in events:
        k = e.get("_hypo_kept")
        rows = e.get("_rows") or [None] * len(e["_picks"])
        if k is None:
            note(rows, "removed: no single source fitted the picks of its event")
            continue
        if len(k) < len(e["_picks"]):
            keep = [(p, r) for p, r in zip(e["_picks"], rows) if (p[0], p[1], round(p[2], 6)) in k]
            note([r for p, r in zip(e["_picks"], rows) if (p[0], p[1], round(p[2], 6)) not in k],
                 "removed: it did not fit the single source that the other picks of its event fit")
            new = _recompute(e, [p for p, _ in keep], [r for _, r in keep], s)
            if new is None:
                note([r for _, r in keep], "removed: once a misfitting pick was taken out, its event fell below "
                                           "the minimum stations, picks or S picks")
                continue
            e = new
        kept.append(e)
    return kept


# ---------------------------------------------------------------- distance from S minus P, as a range

class SPDistance:
    """S minus P inverted with the model's own first arrivals, for every source depth through the crust (the tops
    and middles of the layers above the Moho, as the array check scans). An event's median S minus P gives the
    smallest and largest hypocentral distance the model allows over those depths, instead of one distance from one
    pair of representative speeds. The table reaches as far as the model's own S minus P per km allows for the
    S minus P asked, and grows when asked for more."""

    def __init__(self, model, moho_vp=7.6, step_km=0.25):
        from .array_check import crust_depths
        self.model = model
        self.ms = {"depth": model["depth"], "vp": model["vs"]}
        self.depths = [float(z) for z in crust_depths(model, moho_vp)]
        self.step = step_km
        vp, vs = np.asarray(model["vp"], float), np.asarray(model["vs"], float)
        self.km_per_s_max = float(np.max(vp * vs / (vp - vs)))
        self.d = None
        self._build(10.0)

    def _build(self, d_max):
        self.d = np.arange(0.0, d_max + self.step, self.step)
        self.sp = {z: first_arrival_table(self.ms, self.d, z) - first_arrival_table(self.model, self.d, z)
                   for z in self.depths}

    def _invert(self, sp):
        out = []
        for z, curve in self.sp.items():
            above = np.nonzero(curve >= sp)[0]
            if not len(above) or curve[0] > sp:        # this depth cannot give so small an S minus P
                continue
            k = int(above[0])
            D = float(np.interp(sp, curve[k - 1:k + 1], self.d[k - 1:k + 1])) if k > 0 else 0.0
            out.append(float(np.hypot(D, z)))
        return out

    def range_km(self, sp, delta=0.0):
        """(smallest, largest) hypocentral distance in km for an S minus P of sp +/- delta seconds, over the crust's
        depths, or (None, None)."""
        if sp is None or not np.isfinite(sp) or sp <= 0:
            return None, None
        need = 1.05 * (sp + delta) * self.km_per_s_max
        if need > self.d[-1]:
            self._build(need)
        lo = self._invert(max(sp - delta, 1e-3))
        hi = self._invert(sp + delta)
        both = lo + hi
        return (round(min(both), 1), round(max(both), 1)) if both else (None, None)
