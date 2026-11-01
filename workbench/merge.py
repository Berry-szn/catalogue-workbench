"""Merged picks: every arrival that any of the chosen pickers saw, each arrival once.

Not a consensus: a pick needs no second picker, so the merged catalogue sees more stations per event and more
events, false picks of every picker included; compare it with each picker on its own, and with the chance test.
Two picks of the same station and phase within the duplicate tolerance (the Events page's "Merge duplicates
within", the tolerance that already makes one picker's repeated picks one) are one arrival. The pick kept comes from
the pickers measured against manual picks first, the more accurate first (the P error for P, the S minus P error
for S), then the higher confidence; with the rule "confidence", the higher confidence only. Confidences of different pickers are not on one scale, which is why measured
accuracy comes first. Every kept pick records its picker and the picks it was chosen over."""

import bisect
from collections import Counter, defaultdict

import pandas as pd

RULES = {"accuracy": "pickers measured against manual picks first, the more accurate first, then the higher confidence",
         "confidence": "the higher confidence"}


def measured_errors(s, names):
    """{picker: {"P": error, "S": error}} for the pickers whose margins were measured against manual picks."""
    out = {}
    for m in names:
        v = (getattr(s, "picker_margins", None) or {}).get(m)
        if v and len(v) >= 3 and "measured" in str(v[2]).lower():
            out[m] = {"P": float(v[0]), "S": float(v[1])}
    return out


def _preference(model, phase, conf, rule, errors):
    """Sort key, smallest first: under "accuracy", a picker's measured error for the phase (unmeasured last), then
    the higher confidence; under "confidence", the higher confidence only."""
    if rule == "accuracy":
        e = errors.get(model, {}).get("P" if phase == "P" else "S")
        return (0 if e is not None else 1, e if e is not None else 0.0, -conf)
    return (0, 0.0, -conf)


def merge_picks(picks, tol, rule="accuracy", errors=None):
    """picks: one row per pick with model, station, phase, epoch, confidence. Every arrival once: the picks of a
    station and phase are taken in order of preference, and each is kept unless a kept pick lies within tol of it
    (non-maximum suppression), so no two kept picks of a station and phase are within tol, and each kept pick is
    preferred to every pick it replaced. Returns (index of the kept rows, where each kept pick came from, report)."""
    errors = errors or {}
    keep, src = [], []
    decided, seen_by = Counter(), Counter()
    for (sta, ph), g in picks.groupby(["station", "phase"], sort=True):
        t, m, c, idx = g["epoch"].values, g["model"].values, g["confidence"].values, g.index.values
        order = sorted(range(len(g)), key=lambda x: (_preference(m[x], ph, c[x], rule, errors), t[x]))
        kept_here, replaced = [], defaultdict(list)
        times, owners, rank = [], [], {}       # kept picks in time order: only the neighbours can be within tol,
        for x in order:                        # since kept picks are more than tol apart (time grows as n log n)
            j = bisect.bisect_left(times, t[x])
            near = [owners[i] for i in (j - 1, j) if 0 <= i < len(times) and abs(times[i] - t[x]) <= tol]
            if near:                           # the nearest; on a tie, the one kept first (as before)
                replaced[min(near, key=lambda k: (abs(t[k] - t[x]), rank[k]))].append(x)
            else:
                rank[x] = len(kept_here)
                kept_here.append(x)
                times.insert(j, t[x])
                owners.insert(j, x)
        for k in kept_here:
            others = replaced[k]
            who = sorted({m[k]} | {m[x] for x in others})
            seen_by["+".join(who)] += 1
            if not others:
                why = "only pick of this arrival"
            elif rule == "accuracy" and m[k] in errors and any(m[x] != m[k] and
                                                             _preference(m[x], ph, c[x], rule, errors)[:2] !=
                                                             _preference(m[k], ph, c[k], rule, errors)[:2] for x in others):
                why = "measured more accurate (" + ", ".join(
                    f"{w} {errors[w]['P' if ph == 'P' else 'S']:.2f} s" if w in errors else f"{w} not measured"
                    for w in who) + ")"
            else:
                missing = [w for w in who if w not in errors]
                why = "higher confidence" + (f" (accuracy not measured for {', '.join(missing)})"
                                             if rule == "accuracy" and missing and len(who) > 1 else "")
            decided[why.split(" (")[0]] += 1
            keep.append(idx[k])
            src.append({"station": sta, "phase": ph, "epoch": float(t[k]), "picker": m[k], "confidence": float(c[k]),
                        "seen_by": "+".join(who), "chosen_because": why,
                        "chosen_over": "; ".join(f"{m[x]} {t[x] - t[k]:+.2f} s ({c[x]:.2f})" for x in others)})
    sources = pd.DataFrame(src)
    per = picks.groupby("model").size().to_dict()
    report = {"rule": RULES.get(rule, rule), "tolerance_s": tol, "picks_in": int(len(picks)), "arrivals": len(keep),
              "picks_per_picker": {k: int(v) for k, v in per.items()},
              "arrivals_seen_by": dict(seen_by.most_common()),
              "kept_from": {k: int(v) for k, v in (sources["picker"].value_counts().items() if len(sources) else [])},
              "decided_by": dict(decided), "measured": sorted(errors)}
    return keep, sources, report


def report_text(rep):
    """The merge in words, for the run card and the Agreement page."""
    seen = ", ".join(f"{k}: {v:,}" for k, v in rep["arrivals_seen_by"].items())
    kept = ", ".join(f"{k} {v:,}" for k, v in rep["kept_from"].items())
    dec = ", ".join(f"{k} {v:,}" for k, v in rep["decided_by"].items())
    return (f"{rep['picks_in']:,} picks became {rep['arrivals']:,} arrivals (same station and phase within "
            f"{rep['tolerance_s']:g} s are one arrival). Seen by: {seen}. Kept from: {kept}. Where two pickers saw "
            f"the same arrival, the pick kept is from {rep['rule']}; decided by: {dec}.")


def by_picker_margins(s, names):
    """The merged catalogue's margins: the largest of the merged pickers' measured margins (its picks come from
    all of them), or the shared margins when none was measured."""
    e = measured_errors(s, names)
    if not e:
        return None
    return [max(v["P"] for v in e.values()), max(v["S"] for v in e.values()),
            f"the largest margins of the merged pickers ({', '.join(sorted(e))}), measured against manual picks"]


def picks_for(df, name, s):
    """The picks behind a catalogue name: one picker's, or for MERGED_a+b the merge of a's and b's picks exactly as
    Build events makes it (same tolerance, rule and measured accuracies), so a chance test judges the catalogue that
    was built."""
    if not str(name).startswith("MERGED_"):
        return df[df["model"] == name]
    names, rule = parse_merge_label(name)
    if not str(name).endswith("_confidence"):
        rule = s.merge_rule if str(name) == merge_label(names, s.merge_rule) else rule
    sel = df[df["model"].isin(names)]
    keep, _, _ = merge_picks(sel, s.dedup_s, rule, measured_errors(s, names))
    return df.loc[keep].assign(model=name)


def merge_label(names, rule="accuracy"):
    """The catalogue name of a merge: its pickers, and its rule when it is not the default."""
    return "MERGED_" + "+".join(names) + ("_confidence" if rule == "confidence" else "")


def parse_merge_label(label):
    """(pickers, rule) from a merged catalogue's name."""
    body = str(label)[len("MERGED_"):]
    rule = "accuracy"
    if body.endswith("_confidence"):
        body, rule = body[: -len("_confidence")], "confidence"
    return body.split("+"), rule
