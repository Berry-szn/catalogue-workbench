"""The Wadati check for each event. It needs no location.

For a source at origin time t0 in a medium where Vp/Vs = k is constant, P and S follow the same rays and
T_S = k T_P, so at every station

    t_S - t_P = (k - 1) (t_P - t0).

A straight-line fit of S minus P against P time over the stations with both phases gives the slope k - 1 and the
origin time t0. Picks grouped by chance have no reason to fall on one such line.

Every number comes from somewhere stated:
  pick scatter    sigma_P = e_P / (1.96 sqrt 2) and the S minus P scatter e_SP / (1.96 sqrt 2), from the margins;
                  the P error enters the fit through the slope, sigma^2 = sigma_SP^2 + (b sigma_P)^2
  Vp/Vs range     the model's own layers, widened by the setting wadati_k_margin (0 by default)
  judged          only when the slope's 95 per cent range excludes 0, so the data can show that S minus P grows
                  with P time; otherwise the event is reported as not judged, never flagged
  scatter test    chi-squared at wadati_confidence (0.99 by default), n - 2 degrees of freedom
"""

import numpy as np
import pandas as pd

COLUMNS = ["wadati_k", "wadati_k_95", "wadati_t0_UTC", "wadati_rms_s", "wadati_stations", "wadati_check"]


def k_range(model):
    """The lowest and highest Vp/Vs among the model's layers."""
    k = np.asarray(model["vp"], float) / np.asarray(model["vs"], float)
    return float(k.min()), float(k.max())


def _line(x, y):
    """Least-squares line y = a + b x."""
    xm = x.mean()
    sxx = float(((x - xm) ** 2).sum())
    if sxx <= 0:
        return None
    b = float(((x - xm) * (y - y.mean())).sum() / sxx)
    return float(y.mean() - b * xm), b, sxx


def deleted_residuals(x, y):
    """Each point's misfit to the line fitted without it. A point far from the others along the line pulls the
    ordinary fit towards itself and hides its own error; its deleted residual cannot."""
    out = np.full(len(x), np.nan)
    for i in range(len(x)):
        keep = np.arange(len(x)) != i
        f = _line(x[keep], y[keep]) if keep.sum() >= 2 else None
        if f:
            out[i] = y[i] - (f[0] + f[1] * x[i])
    return out


def check_event(e, s, k_lo, k_hi, _without=None):
    out = _check(e, s, k_lo, k_hi, _without)
    if _without is None and out.get("_flagged"):
        # Name the station most out of line, by its deleted residual, and say whether the event is consistent
        # without it: then it is one bad pick, to fix, not a false event, to discard.
        sta, r = out["_culprit"]
        again = _check(e, s, k_lo, k_hi, sta)
        tail = f"most out of line: {sta}, {r:+.2f} s from the line through the other stations"
        if again["wadati_check"] == "consistent":
            tail += f"; consistent without {sta}'s picks"
        out["wadati_check"] = out["wadati_check"] + "; " + tail
    out.pop("_flagged", None)
    out.pop("_culprit", None)
    return out


def _check(e, s, k_lo, k_hi, without=None):
    from scipy.stats import chi2
    P = {sta: t for sta, ph, t, _ in e["_picks"] if ph == "P" and sta != without}
    S = {sta: t for sta, ph, t, _ in e["_picks"] if ph == "S" and sta != without}
    both = sorted(sta for sta in P if sta in S)
    n_min = max(int(getattr(s, "wadati_min_stations", 3)), 3)
    out = {"wadati_k": None, "wadati_k_95": None, "wadati_t0_UTC": None, "wadati_rms_s": None,
           "wadati_stations": len(both), "wadati_check": f"too few stations with P and S ({n_min} needed)"}
    if len(both) < n_min:
        return out
    sig_p = s.e_p / (1.96 * np.sqrt(2.0))
    sig_sp = s.e_sp / (1.96 * np.sqrt(2.0))
    x = np.array([P[c] for c in both])
    y = np.array([S[c] - P[c] for c in both])
    x0 = float(x.min())
    xs = x - x0
    f = _line(xs, y)
    if f is None:
        out["wadati_check"] = "not judged: the P picks are simultaneous, so there is no line to fit"
        return out
    a, b, sxx = f
    sig = float(np.hypot(sig_sp, b * sig_p))
    half = 1.96 * sig / np.sqrt(sxx)
    res = y - (a + b * xs)
    k = 1.0 + b
    out.update({"wadati_k": round(k, 3), "wadati_k_95": f"{k - half:.2f} to {k + half:.2f}",
                "wadati_rms_s": round(float(np.sqrt(np.mean(res ** 2))), 3)})
    if b > 0:
        out["wadati_t0_UTC"] = pd.Timestamp(x0 - a / b, unit="s", tz="UTC").strftime("%Y-%m-%dT%H:%M:%S.%f")[:-4]
    dres = deleted_residuals(xs, y) if len(both) > 2 else np.full(len(both), np.nan)
    worst = int(np.nanargmax(np.abs(dres))) if np.isfinite(dres).any() else int(np.argmax(np.abs(res)))
    culprit = (both[worst], float(dres[worst]) if np.isfinite(dres[worst]) else float(res[worst]))
    if b + half < 0:
        out.update({"wadati_check": f"S minus P shrinks as P arrives later (Vp/Vs {k:.2f}), which no single source "
                                    f"gives", "_flagged": True, "_culprit": culprit})
        return out
    if b - half <= 0:
        out["wadati_check"] = (f"not judged: the P picks span only {xs.max():.2f} s, too little to tell that S minus P "
                               f"grows with distance")
        return out
    problems = []
    m = float(getattr(s, "wadati_k_margin", 0.0))
    if k + half < k_lo - m or k - half > k_hi + m:
        band = f"{k_lo - m:.2f} to {k_hi + m:.2f}" if (m or k_lo != k_hi) else f"{k_lo:.2f}"
        problems.append(f"Vp/Vs {k:.2f} (95 per cent {k - half:.2f} to {k + half:.2f}) is outside the model's {band}")
    conf = float(getattr(s, "wadati_confidence", 0.99))
    dof = len(both) - 2
    if dof > 0 and float((res ** 2).sum()) / sig ** 2 > chi2.ppf(conf, dof):
        problems.append(f"S minus P scatters {out['wadati_rms_s']:.2f} s about one Wadati line, more than pick error "
                        f"allows ({100 * conf:.0f} per cent test)")
    if problems:
        out.update({"wadati_check": "; ".join(problems), "_flagged": True, "_culprit": culprit})
        return out
    out["wadati_check"] = "consistent"
    return out
