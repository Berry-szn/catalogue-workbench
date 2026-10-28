"""Optional features: hidden unless switched on in Settings > Optional features, remembered on this computer
(features.json in the .catalogue_workbench folder of the home folder, or CATALOGUE_WORKBENCH_HOME)."""

import json
import os
from pathlib import Path

# key: (title, what it does and where it appears)
FEATURES = {
    "directions": ("Directions: a rose diagram of back azimuths",
                   "Where the earthquakes beyond the array come from, per picker, from the array check's plane-wave fit. "
                   "Adds Tools > Directions."),
    "station_terms": ("Apply station terms",
                      "Correct each pick by its station's significant term from a Station terms and velocity model run "
                      "before grouping and checking; the catalogue files keep the observed times. Adds a Station terms "
                      "box to the Events page."),
    "own_weights": ("Own picker weights",
                    "Pick with your own PhaseNet or EQTransformer weights, saved with SeisBench's model.save(), "
                    "alongside the published ones. Adds a box to the Pick page."),
    "snr": ("Signal-to-noise per pick",
            "For every pick of a run, the band-passed amplitude after the pick over the amplitude before it, from the "
            "same data the pickers saw: an independent look at the picks. Adds Tools > Signal-to-noise."),
    "event_types": ("Event types (VT/LP)",
                    "The frequency index of every event, and VT, LP or unclear only where the events form two groups; "
                    "the boundary is fitted to the data. Adds Tools > Event types."),
    "run_report": ("Run report",
                   "The whole project in one HTML file with its pictures, read from the project's own files, to open "
                   "in any browser, e-mail or print. Adds Tools > Run report."),
}


def home():
    root = os.environ.get("CATALOGUE_WORKBENCH_HOME")
    return Path(root) if root else Path.home() / ".catalogue_workbench"


def load():
    try:
        data = json.loads((home() / "features.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {k: bool(data.get(k, False)) for k in FEATURES}


def save(state):
    home().mkdir(parents=True, exist_ok=True)
    (home() / "features.json").write_text(json.dumps({k: bool(state.get(k, False)) for k in FEATURES}, indent=1),
                                          encoding="utf-8")


def enabled(key):
    return load().get(key, False)


# ---------------------------------------------------------------- the start page's background (appearance only)

BACKGROUNDS = {"night": ("Volcano at night", "volcano_night.jpg"), "day": ("Volcano by day", "volcano_day.jpg"),
               "none": ("None", None)}
MAX_VISIBILITY = 60                    # per cent: above this, text over the dark photo is hard to read


def background_file(key):
    name = BACKGROUNDS.get(key, ("", None))[1]
    if not name:
        return None
    p = Path(__file__).resolve().parent / "gui" / "backgrounds" / name
    return p if p.exists() else None


def load_appearance():
    try:
        data = json.loads((home() / "appearance.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    key = data.get("background", "night")
    if key not in BACKGROUNDS or (key != "none" and background_file(key) is None):
        key = "night" if background_file("night") else "none"
    vis = int(min(max(int(data.get("visibility", 25)), 0), MAX_VISIBILITY))
    lang = data.get("language", "en")
    return {"background": key, "visibility": vis, "language": lang if lang in ("en", "ru") else "en"}


def save_appearance(a):
    home().mkdir(parents=True, exist_ok=True)
    clean = {"background": a.get("background", "none"),
             "visibility": int(min(max(int(a.get("visibility", 25)), 0), MAX_VISIBILITY)),
             "language": a.get("language", load_appearance().get("language", "en"))}
    (home() / "appearance.json").write_text(json.dumps(clean, indent=1), encoding="utf-8")
    return clean


def plugins():
    """Add-ons: Python files in the plugins folder of this computer's settings (CATALOGUE_WORKBENCH_HOME/plugins).
    Each defines TITLE and add_to(window, menu), which adds its entries to the Tools menu. Only files the user put
    there are loaded. Returns [(module or None, file name, error text)]: an add-on that fails is reported, never
    allowed to stop the program."""
    import importlib.util
    import traceback
    folder = home() / "plugins"
    out = []
    if not folder.is_dir():
        return out
    for f in sorted(folder.glob("*.py")):
        try:
            spec = importlib.util.spec_from_file_location(f"workbench_plugin_{f.stem}", f)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            if not callable(getattr(mod, "add_to", None)):
                raise AttributeError("no add_to(window, menu)")
            out.append((mod, f.name, ""))
        except Exception:
            out.append((None, f.name, traceback.format_exc(limit=3)))
    return out
