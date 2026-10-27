"""Command line: the same engine as the window, with no window.

    catalogue-workbench events PICKS --stations FILE --model NAME_OR_FILE --out DIR
    catalogue-workbench compare PICKS --manual PATH --stations FILE --model NAME_OR_FILE --out DIR
    catalogue-workbench calibrate --manual PATH --stations FILE --model NAME_OR_FILE --out DIR
    catalogue-workbench synthetic --stations FILE --model NAME_OR_FILE --out DIR
    catalogue-workbench models
    catalogue-workbench selftest

Settings are the window's defaults unless a JSON file of them is given with --settings (the "events" block of a
project.json works as it is). Every run writes the same run card as the window.
"""

import argparse
import json
import os
import sys

from . import __version__


def _model(text):
    """A built-in model by (part of) its name, or a model file."""
    from .locate import VELOCITY_PRESETS, preset_table, read_model_file
    if os.path.isfile(text):
        return read_model_file(text), os.path.basename(text)
    hits = [k for k in VELOCITY_PRESETS if text.lower() in k.lower()]
    if len(hits) != 1:
        raise SystemExit(f"Model {text!r}: " + ("no built-in model matches" if not hits else
                         "several match: " + "; ".join(hits)) + ". Run `catalogue-workbench models` to list them, "
                         "or give a model file (depth, Vp, Vs per line).")
    return preset_table(hits[0]), hits[0]


def _stations(path):
    from .associate import coords_from
    from .coords import load_stations
    df = load_stations(path)[0]
    return df, coords_from(df)


def _settings(args):
    from .associate import AssocSettings
    s = AssocSettings(window_mode="array")
    if getattr(args, "settings", None):
        with open(args.settings, encoding="utf-8") as fh:
            data = json.load(fh)
        s = AssocSettings.from_json(data.get("events", data))
    if getattr(args, "min_stations", None):
        s.min_sta = args.min_stations
    if getattr(args, "min_picks", None):
        s.min_phases = args.min_picks
    if getattr(args, "min_s", None) is not None:
        s.min_s = args.min_s
    if getattr(args, "margins", None):
        s.e_p, s.e_sp = args.margins
        s.margin_source = "given on the command line"
    if getattr(args, "station_terms", None):
        s.station_terms_file = args.station_terms
    if getattr(args, "classes", None):
        cls = []
        for part in args.classes.split(","):
            name, _, lim = part.partition("=")
            cls.append([name.strip(), float(lim) if lim.strip() else None])
        s.classes = cls
    return s


def cmd_events(args):
    import pandas as pd
    from .associate import run_all
    from .derive import resolve
    model, name = _model(args.model)
    st, co = _stations(args.stations)
    s = _settings(args)
    picks_st = set(pd.read_csv(args.picks, usecols=["station"])["station"])
    s, lines = resolve(s, model, name, co, picks_st)
    for ln in lines:
        print(ln)
    run_all(args.picks, os.path.join(args.out, "events"), s, coords=co, catalogue_dir=os.path.join(args.out, "catalogue"),
            stations_df=st, inputs={"derived": lines, "pick file": args.picks, "velocity model": name},
            vmodel=model, progress=lambda t: print(t) if args.verbose else None)
    print(f"Written to {args.out}")


def cmd_compare(args):
    from .associate import load_picks
    from .benchmark import run_benchmark
    from .derive import resolve
    model, name = _model(args.model)
    st, co = _stations(args.stations)
    picks = load_picks(args.picks)
    s, _ = resolve(_settings(args), model, name, co, set(picks["station"]))
    tols = tuple(float(x) for x in args.tolerances.split(","))
    res, manual, _ = run_benchmark(args.out, args.manual, picks, s, co, model, args.pickers, tols,
                                   progress=print if args.verbose else None, pick_path=args.picks, model_name=name)
    for m, r in res.items():
        sc = r["scores"].set_index("tolerance_s")
        t = 0.5 if 0.5 in sc.index else sc.index[0]
        print(f"{m}: precision {sc.loc[t, 'precision']:.2f}, recall {sc.loc[t, 'recall']:.2f} at {t:g} s; "
              f"manual events found {r['events']['found']} of {r['events']['manual_events']}")
    print(f"Written to {args.out}")


def cmd_calibrate(args):
    from .associate import load_picks
    from .calibration import run_calibration
    from .derive import resolve
    model, name = _model(args.model)
    st, co = _stations(args.stations)
    picks = load_picks(args.picks) if args.picks else None
    s, _ = resolve(_settings(args), model, name, co, set(picks["station"]) if picks is not None else None)
    from .calibration import SearchRanges
    d = SearchRanges()
    trio = lambda text, default: tuple(float(x) for x in text.split(",")) if text else default
    ranges = SearchRanges(top_factor=trio(args.top_range, d.top_factor), vpvs=trio(args.vpvs_range, d.vpvs),
                          all_factor=trio(args.scale_range, d.all_factor), rounds=args.rounds)
    r = run_calibration(args.out, args.manual, co, s, model, name, picks, args.picker, ranges=ranges,
                        progress=print if args.verbose else None)
    print(f"{r['used']} located events used, {len(r['left_out'])} left out; misfit per pick {r['misfit_model']:.4f} "
          f"with the model, {r['misfit_best']:.4f} with the best variant" + (" (at a range edge)" if r["edges"] else ""))
    print(f"Written to {args.out}")


def cmd_synthetic(args):
    from . import synthetic as SY
    model, name = _model(args.model)
    _, co = _stations(args.stations)
    spec = SY.SyntheticSpec(days=args.days, events_per_day=args.events_per_day, noise_per_station_day=args.noise,
                            bursts_per_day=args.bursts, seed=args.seed)
    picks, truth = SY.generate(co, model, spec)
    SY.write(args.out, picks, truth, spec, co, model)
    print(f"{len(truth)} events, {len(picks):,} picks written to {args.out}")


def cmd_models(args):
    from .locate import VELOCITY_PRESETS
    for k in VELOCITY_PRESETS:
        print(k)


def cmd_selftest(args):
    from .selftest import run
    ok = run(pick=not args.no_pick)
    return 0 if ok in (None, True) else 1


def build_parser():
    p = argparse.ArgumentParser(prog="catalogue-workbench", description="From picks to a checked earthquake catalogue.")
    p.add_argument("--version", action="version", version=f"Catalogue Workbench {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    def common(q, picks=True):
        if picks:
            q.add_argument("picks", help="pick file (all_picks.csv: model, station, phase, time_UTC, confidence)")
        q.add_argument("--stations", required=True, help="station file (CSV, LOTOS .dat, or similar)")
        q.add_argument("--model", required=True, help="built-in velocity model (part of its name) or a model file")
        q.add_argument("--out", required=True, help="results folder")
        q.add_argument("--settings", help="JSON of settings, for example the events block of a project.json")
        q.add_argument("--margins", nargs=2, type=float, metavar=("E_P", "E_SP"), help="P and S minus P margins (s)")
        q.add_argument("-v", "--verbose", action="store_true")

    q = sub.add_parser("events", help="group picks into events and write the catalogue with its run card")
    common(q)
    q.add_argument("--min-stations", type=int)
    q.add_argument("--min-picks", type=int)
    q.add_argument("--min-s", type=int)
    q.add_argument("--classes", help="for example local=2.5,intermediate=10,regional")
    q.add_argument("--station-terms", help="station_terms.csv from `calibrate`: correct picks by significant terms")
    q.set_defaults(func=cmd_events)
    q = sub.add_parser("compare", help="score pickers against manual picks (.ssd or .pks event files, .dat or CSV)")
    common(q)
    q.add_argument("--manual", nargs="+", required=True, help="folders or files of manual picks")
    q.add_argument("--pickers", nargs="*", help="pickers to score (default: all in the pick file)")
    q.add_argument("--tolerances", default="0.1,0.5,1.0")
    q.set_defaults(func=cmd_compare)
    q = sub.add_parser("calibrate", help="station terms and velocity model from located manual events")
    common(q, picks=False)
    q.add_argument("--manual", nargs="+", required=True)
    q.add_argument("--picks", help="pick file, for the P-limit diagnosis")
    q.add_argument("--picker", help="picker in the pick file, for the P-limit diagnosis")
    q.add_argument("--top-range", help="top-layer factor: from,to,step (default 0.6,1.2,0.05)")
    q.add_argument("--vpvs-range", help="Vp/Vs: from,to,step (default 1.6,2.0,0.05)")
    q.add_argument("--scale-range", help="all-speeds factor: from,to,step (default 0.9,1.1,0.02)")
    q.add_argument("--rounds", type=int, default=2)
    q.set_defaults(func=cmd_calibrate)
    q = sub.add_parser("synthetic", help="synthetic picks with a known answer, for testing")
    common(q, picks=False)
    q.add_argument("--days", type=float, default=3.0)
    q.add_argument("--events-per-day", type=float, default=20.0)
    q.add_argument("--noise", type=float, default=50.0, help="noise picks per station per day")
    q.add_argument("--bursts", type=float, default=0.0, help="coherent noise bursts per day")
    q.add_argument("--seed", type=int, default=1)
    q.set_defaults(func=cmd_synthetic)
    q = sub.add_parser("models", help="list the built-in velocity models")
    q.set_defaults(func=cmd_models)
    q = sub.add_parser("selftest", help="check the installation")
    q.add_argument("--no-pick", action="store_true", help="skip the picking check (no PyTorch)")
    q.set_defaults(func=cmd_selftest)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        code = args.func(args)
    except BrokenPipeError:                 # output piped into head or similar: stop quietly
        try:
            sys.stdout = open(os.devnull, "w")
        except OSError:
            pass
        return 0
    return code or 0


if __name__ == "__main__":
    sys.exit(main())
