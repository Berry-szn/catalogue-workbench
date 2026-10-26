"""Everything the agreement analysis writes: files in 05_catalogue/agreement/<name>, the consensus catalogue
in the LOTOS / READ_autopick format, catalogues the Waveforms page lists, and figures in images/analysis."""

from collections import defaultdict
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from . import catalogue_out as CO

CAPTION = "Band-pass 2 to 20 Hz for viewing only; the pickers saw demeaned data."


def set_name(r):
    name = f"{r['n_min']}of{len(r['ticked'])}_" + "+".join(r["ticked"])
    if r.get("must"):
        name += f"_must-{r['must']}"
    if r["mode"] == "picks":
        name += "_picks"
    return name


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt


def fig_overlap(r, path):
    plt = _plt()
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.6))
    for ax, key, title in ((axes[0], "overlap_all", "At each picker's own threshold"),
                           (axes[1], "matched_overlap_all",
                            f"At {r['rate_target']:.0f} picks per station per day")):
        m = r[key].astype(float)
        im = ax.imshow(m.values, vmin=0, vmax=1, cmap="viridis")
        ax.set_xticks(range(len(m.columns)), m.columns, rotation=40, ha="right")
        ax.set_yticks(range(len(m.index)), m.index)
        for i in range(len(m.index)):
            for j in range(len(m.columns)):
                v = m.values[i, j]
                if v == v:
                    ax.text(j, i, f"{100 * v:.0f}%", ha="center", va="center", fontsize=9,
                            color="white" if v < 0.6 else "black")
        ax.set_title(title, fontsize=10)
        ax.set_xlabel("also found by")
    axes[0].set_ylabel("events of")
    fig.colorbar(im, ax=axes, shrink=0.8, label="share of the row picker's events")
    fig.suptitle("Overlap between pickers: row = whose events, column = who also found them", fontsize=11)
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def fig_events_per_day(events, path):
    plt = _plt()
    fig, ax = plt.subplots(figsize=(9, 4))
    for p, ev in sorted(events.items()):
        if not ev:
            continue
        days = pd.Series([datetime.fromtimestamp(e["origin"], tz=timezone.utc).date() for e in ev]).value_counts().sort_index()
        ax.plot(pd.to_datetime(days.index), days.values, marker="o", ms=3, label=f"{p} ({len(ev):,})")
    ax.set_yscale("log")
    ax.set_ylabel("events per day")
    ax.set_title("Events per day, every picker on one axis (log scale)", fontsize=11)
    ax.legend(fontsize=8)
    fig.autofmt_xdate()
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def fig_sp(events, classes, path):
    plt = _plt()
    pickers = [p for p in sorted(events) if events[p]]
    fig, axes = plt.subplots(len(pickers), 1, figsize=(8, 1.9 * max(len(pickers), 1)), sharex=True, squeeze=False)
    top = max([lim for _, lim in classes if lim is not None] or [10]) * 1.6
    for ax, p in zip(axes[:, 0], pickers):
        sp = [e.get("sp_median") for e in events[p] if e.get("sp_median") is not None]
        ax.hist(sp, bins=np.linspace(0, top, 60), color="#1E5F74")
        for name, lim in classes:
            if lim is not None:
                ax.axvline(lim, color="#A61B1B", lw=1, ls="--")
        ax.set_ylabel(p, rotation=0, ha="right", fontsize=9)
    axes[-1, 0].set_xlabel("median S minus P (s); dashed: class boundaries " +
                           ", ".join(f"{n} < {lim:g}" for n, lim in classes if lim is not None))
    fig.suptitle("S minus P per picker", fontsize=11)
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def fig_upset(r, path, top=15):
    plt = _plt()
    ticked = r["ticked"]
    combos = defaultdict(int)
    for g in r["groups"]:
        key = tuple(p for p in ticked if p in g)
        if key:
            combos[key] += 1
    items = sorted(combos.items(), key=lambda kv: -kv[1])[:top]
    if not items:
        return
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(max(6, 0.5 * len(items) + 2), 5),
                                   gridspec_kw={"height_ratios": [3, 2]}, sharex=True)
    ax1.bar(range(len(items)), [v for _, v in items], color="#1E5F74")
    for x, (_, v) in enumerate(items):
        ax1.text(x, v, f"{v:,}", ha="center", va="bottom", fontsize=8)
    ax1.set_ylabel("earthquakes")
    for x, (key, _) in enumerate(items):
        ys = [ticked.index(p) for p in key]
        ax2.scatter([x] * len(ticked), range(len(ticked)), color="#D5DBDF", s=40)
        ax2.scatter([x] * len(ys), ys, color="#1D2730", s=40)
        if len(ys) > 1:
            ax2.plot([x, x], [min(ys), max(ys)], color="#1D2730")
    ax2.set_yticks(range(len(ticked)), ticked)
    ax2.set_xticks([])
    fig.suptitle("Which pickers found each earthquake (UpSet)", fontsize=11)
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)


def fig_event_waveforms(project, e, picker, km_per_s, path):
    """One event: traces ordered by P, P red and S blue, labelled; the caption says the filter is for viewing."""
    from . import waveforms as W
    plt = _plt()
    picks = e["_picks"]
    t_first = min(t for _, _, t, _ in picks)
    t0, t1 = t_first - 10, max(t for _, _, t, _ in picks) + 25
    stations = sorted({sta for sta, *_ in picks})
    st, _ = W.load(project, t0, t1, stations=set(stations), channels="Z")
    if not len(st):
        return False
    st = W.process(st, W.Filter("bandpass", 2, 20), t0, t1)
    P = {sta: t for sta, ph, t, _ in picks if ph == "P"}
    S = {sta: t for sta, ph, t, _ in picks if ph == "S"}
    order = sorted(stations, key=lambda s_: P.get(s_, 1e20))
    fig, ax = plt.subplots(figsize=(9, 0.5 * len(order) + 1.8))
    for row, sta in enumerate(order):
        y = len(order) - 1 - row
        for tr in st.select(station=sta):
            d = tr.data.astype(float)
            d = d / (np.abs(d).max() or 1)
            ax.plot(tr.times() + (tr.stats.starttime.timestamp - t0), y + 0.42 * d, lw=0.5, color="#1D2730")
        if sta in P:
            ax.plot([P[sta] - t0] * 2, [y - .45, y + .45], color="#C0392B", lw=1.4)
            ax.text(P[sta] - t0, y + .48, "P", color="#C0392B", fontsize=7, ha="center")
        if sta in S:
            ax.plot([S[sta] - t0] * 2, [y - .45, y + .45], color="#1F6FB2", lw=1.4)
            ax.text(S[sta] - t0, y + .48, "S", color="#1F6FB2", fontsize=7, ha="center")
    ax.set_yticks(range(len(order)), list(reversed(order)), fontsize=8)
    ax.set_xlabel(f"seconds after {datetime.fromtimestamp(t0, tz=timezone.utc).strftime('%Y-%m-%d %H:%M:%S')} UTC\n{CAPTION}",
                  fontsize=8)
    sp = e.get("sp_median")
    dist = f", about {sp * km_per_s:.0f} km" if sp is not None else ""
    ax.set_title(f"{picker} only: {datetime.fromtimestamp(t_first, tz=timezone.utc).strftime('%Y-%m-%d %H:%M:%S')}, "
                 f"{e['n_stations']} stations, S minus P {'' if sp is None else f'{sp:.1f} s'}{dist}", fontsize=10)
    fig.savefig(path, dpi=130, bbox_inches="tight")
    plt.close(fig)
    return True


def write(project, r, s, panels_per_picker=10, progress=None):
    """Write every file and figure; returns {"folder", "figures": [paths], "name"}."""
    from .associate import write_tier
    say = progress or (lambda _t: None)
    name = set_name(r)
    root = project.dir / "05_catalogue"
    folder = root / "agreement" / name
    images = root / "images" / "analysis"
    folder.mkdir(parents=True, exist_ok=True)
    images.mkdir(parents=True, exist_ok=True)
    cons = CO.event_ids(r["consensus"])
    CO.write_set(str(root / "catalogues" / f"CONSENSUS_{name}"), f"picks_CONSENSUS_{name}", cons, s.blocks)
    rows = []
    for e in cons:
        row = CO.event_row(e, e.get("kept_from", ""), {}, {}, s.km_per_s)
        row.update({"agreeing_pickers": e.get("agreeing_pickers", ""), "n_agreeing": e.get("n_agreeing", "")})
        rows.append(row)
    pd.DataFrame(rows).to_csv(root / "catalogues" / f"CONSENSUS_{name}" / f"events_CONSENSUS_{name}.csv", index=False,
                              lineterminator="\r\n")
    pd.DataFrame([{"found_by_this_many": k, "earthquakes_native": v,
                   "earthquakes_rate_matched": r["matched_counts"].get(k, 0)} for k, v in r["counts"].items()]
                 ).to_csv(folder / "agreement.csv", index=False)
    with open(folder / "overlap_matrix.csv", "w", encoding="utf-8", newline="") as fh:
        for key, title in (("overlap_all", "native thresholds, all events"),
                           ("overlap_local", "native thresholds, local events"),
                           ("matched_overlap_all", f"rate-matched at {r['rate_target']:.1f}, all events"),
                           ("matched_overlap_local", f"rate-matched at {r['rate_target']:.1f}, local events")):
            fh.write(f"# {title}: row picker's events also found by the column picker\r\n")
            r[key].round(3).to_csv(fh, lineterminator="\r\n")
    r["evidence"].to_csv(folder / "evidence.csv", index=False)
    pd.DataFrame([{"picker": p, "native_picks_per_station_per_day": v[0], "threshold_for_target": v[1],
                   "matched_picks_per_station_per_day": v[2]} for p, v in r["rate_info"].items()]
                 ).to_csv(folder / "rate_matching.csv", index=False)
    with open(folder / "rate_matching.csv", "a", encoding="utf-8") as fh:
        fh.write(f"# target {r['rate_target']:.1f} picks per station per day: a choice, not derived\n")
    write_tier(cons, f"CONSENSUS_{name}", str(project.dir / "03_events"), s)
    for p, ev in r["unique"].items():
        write_tier(CO.event_ids(list(ev)), f"UNIQUE_{p}_of_{'+'.join(r['ticked'])}", str(project.dir / "03_events"), s)
        pd.DataFrame([{"event_id": e["event_id"], "first_arrival": CO.t2(e["origin"]), "stations": e["n_stations"],
                       "type": e["type"]} for e in ev]).to_csv(folder / f"unique_{p}.csv", index=False)
    say("Drawing the figures")
    figs = []
    for fname, fn in ((f"overlap_{name}.png", lambda pth: fig_overlap(r, pth)),
                      ("events_per_day_per_picker.png", lambda pth: fig_events_per_day(r["events"], pth)),
                      ("s_minus_p_per_picker.png", lambda pth: fig_sp(r["events"], s.classes, pth)),
                      (f"upset_{name}.png", lambda pth: fig_upset(r, pth))):
        fn(str(images / fname))
        if (images / fname).exists():
            figs.append(str(images / fname))
    for p, ev in r["unique"].items():
        out = root / "images" / "waveforms" / "unique" / p
        out.mkdir(parents=True, exist_ok=True)
        biggest = sorted(ev, key=lambda e: -e["n_stations"])[:panels_per_picker]
        for k, e in enumerate(biggest):
            say(f"Waveforms of {p}'s unique events: {k + 1} of {len(biggest)}")
            path = out / f"{e['event_id']}.png"
            try:
                if fig_event_waveforms(project, e, p, s.km_per_s, str(path)):
                    figs.append(str(path))
            except Exception:
                continue
    return {"folder": str(folder), "figures": figs, "name": name}
