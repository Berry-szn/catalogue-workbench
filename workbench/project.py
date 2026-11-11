"""The project: settings, decisions on flags, and everything written to the results folder.

Nothing is ever written inside the data folder.
"""

import csv
import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import __version__

PROJECT_VERSION = 1


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def software_versions():
    versions = {"python": sys.version.split()[0], "platform": platform.platform(),
                "workbench": __version__}
    for name in ("obspy", "numpy", "pandas", "matplotlib", "PySide6"):
        try:
            versions[name] = __import__(name).__version__
        except Exception:
            versions[name] = "not installed"
    return versions


def workbench_dir_for(data_dir):
    data_dir = Path(data_dir).resolve()
    if data_dir.parent == data_dir:
        raise ValueError("The data folder is a drive root, so there is nowhere beside it to put "
                         "_workbench. Move the data into a folder first.")
    return data_dir.parent / "_workbench"


def suggested_output_for(data_dir):
    """Where results go unless the user says otherwise: a folder beside the data, named after it.
    A project already kept in the older _workbench place for this data is offered instead,
    so earlier work is not lost."""
    data_dir = Path(data_dir).resolve()
    legacy = data_dir.parent / "_workbench"
    pj = legacy / "project.json"
    if pj.exists():
        try:
            if Path(json.loads(pj.read_text(encoding="utf-8")).get("data_folder", "")).resolve() == data_dir:
                return legacy
        except Exception:
            pass
    if data_dir.parent == data_dir:
        return Path.home() / "Catalogue Workbench" / "analysis"
    return data_dir.parent / f"{data_dir.name}_analysis"


def data_folder_problem(data_dir, out_dir):
    """Why a folder cannot be a project's data folder given its results folder (the same folder, or one inside the
    other); empty when it can be."""
    data_dir, out_dir = Path(data_dir).resolve(), Path(out_dir).resolve()
    if data_dir == out_dir:
        return "it is the results folder itself"
    if out_dir in data_dir.parents:
        return "it is inside the results folder"
    if data_dir in out_dir.parents:
        return "the results folder is inside it"
    return ""


def check_output_folder(data_dir, out_dir):
    """Problems with a results folder, in words; empty when it can be used."""
    data_dir, out_dir = Path(data_dir).resolve(), Path(out_dir).resolve()
    if out_dir == data_dir:
        return (f"The data folder and the results folder are the same folder ({out_dir}). For a project opened before, "
                "its record of the data folder is wrong: open it from Recent projects on the start page to repair it.")
    if data_dir in out_dir.parents:
        return "The results folder cannot be inside the data folder: nothing is ever written there."
    pj = out_dir / "project.json"
    if pj.exists():
        other = None
        for f in (pj, pj.with_name("project.json.bak")):          # a crash may have broken the file
            try:
                other = Path(json.loads(f.read_text(encoding="utf-8")).get("data_folder", ""))
                break
            except Exception:
                continue
        if other is None:
            return "That folder holds a project file that cannot be read, and no good copy of it."
        if other.resolve() != data_dir and other.is_dir():
            return f"That folder already holds the project for {other}. Choose another folder."
    return ""


def project_data_folder(out_dir):
    """The data folder recorded in a results folder's project.json."""
    pj = Path(out_dir) / "project.json"
    if not pj.exists():
        raise ValueError(f"{out_dir} holds no project.json, so it is not a Catalogue Workbench results folder.")
    return Path(json.loads(pj.read_text(encoding="utf-8")).get("data_folder", ""))


class Project:
    def __init__(self, data_dir, out_dir=None):
        self.data_dir = Path(data_dir).resolve()
        self.dir = Path(out_dir).resolve() if out_dir else workbench_dir_for(self.data_dir)
        self.logs = self.dir / "logs"
        self.file = self.dir / "project.json"
        self.settings = {
            "version": PROJECT_VERSION, "data_folder": str(self.data_dir),
            "station_file": None, "station_columns": None,
            "skip_folders": [], "skip_prefixed": True,
            "excluded_stations": {}, "excluded_files": {},
            "coordinate_corrections": {}, "decisions": {},
            "created": now_iso(), "updated": now_iso(),
        }

    # -------------------------------------------------------------- files

    @classmethod
    def open(cls, data_dir, out_dir=None, results_only=False):
        """results_only: the data folder is not here (another computer, a drive not connected). The project opens from
        its results folder; pages that read the waveforms are off until the data folder is chosen."""
        p = cls(data_dir, out_dir)
        p.results_only = bool(results_only)
        if out_dir and not p.results_only:
            problem = check_output_folder(p.data_dir, p.dir)
            if problem:
                raise ValueError(problem)
        p.dir.mkdir(parents=True, exist_ok=True)
        p.logs.mkdir(exist_ok=True)
        for sub in ("01_prepared", "02_picks", "03_figures"):
            (p.dir / sub).mkdir(exist_ok=True)
        if p.file.exists():
            try:
                saved = json.loads(p.file.read_text(encoding="utf-8"))
            except Exception:
                bak = p.file.with_name("project.json.bak")
                saved = json.loads(bak.read_text(encoding="utf-8"))   # a crash broke the file: the last good copy
                p.restored_from_backup = True
            saved_dir = Path(saved.get("data_folder", ""))
            if saved_dir.resolve() != p.data_dir and saved_dir.is_dir():
                raise ValueError(f"{p.file} belongs to {saved_dir}, not to {p.data_dir}. "
                                 f"Choose a different results folder for this data.")
            p.settings.update(saved)
            p.settings["data_folder"] = str(p.data_dir)
        p.save()
        return p

    def reachable(self):
        """Both folders still there (an external drive can be unplugged mid-session); results only: the results folder."""
        return self.dir.is_dir() and (getattr(self, "results_only", False) or self.data_dir.is_dir())

    def save(self):
        """Write project.json. Returns False, without raising, when the results folder cannot be
        reached: the window says so and pauses, and the settings are written once it is back."""
        from .safeio import write_text
        self.settings["updated"] = now_iso()
        if not self.dir.is_dir():
            return False
        text = json.dumps(self.settings, indent=2)
        if self.file.exists():
            try:
                old = self.file.read_text(encoding="utf-8")
                json.loads(old)                         # keep the last good copy, never a broken one
                write_text(str(self.file) + ".bak", old)
            except Exception:
                pass
        write_text(self.file, text)
        return True

    # -------------------------------------------------------------- settings

    @property
    def skip_folders(self):
        return list(self.settings["skip_folders"])

    @property
    def skip_prefixed(self):
        return bool(self.settings["skip_prefixed"])

    def set_skip(self, folders, prefixed):
        self.settings["skip_folders"] = sorted(set(folders))
        self.settings["skip_prefixed"] = bool(prefixed)
        self.save()

    def set_station_file(self, path, columns):
        self.settings["station_file"] = str(path) if path else None
        self.settings["station_columns"] = columns
        self.save()

    # -------------------------------------------------------------- decisions

    def decision(self, key):
        return self.settings["decisions"].get(key)

    def decide(self, flag, status, reason="", action=""):
        self.settings["decisions"][flag.key] = {
            "status": status, "reason": reason, "action": action,
            "signature": flag.signature, "at": now_iso(),
            "check": flag.check, "title": flag.title, "severity": flag.severity,
            "scope": flag.scope, "summary": flag.summary, "message": flag.message,
            "n_files": len(flag.files),
        }
        self.save()

    def exclude_files(self, flag, files, reason):
        for f in files:
            self.settings["excluded_files"][f] = {"reason": reason, "flag": flag.key,
                                                  "at": now_iso()}
        n = len(files)
        self.decide(flag, "resolved", reason, f"excluded {n:,} file{'s' if n != 1 else ''}")

    def exclude_station(self, flag, station, reason):
        self.settings["excluded_stations"][station] = {"reason": reason, "flag": flag.key,
                                                       "at": now_iso()}
        self.decide(flag, "resolved", reason, f"excluded station {station}")

    def correct_coordinate(self, flag, station, lat, lon, was_lat, was_lon, reason):
        self.settings["coordinate_corrections"][station] = {
            "lat": lat, "lon": lon, "was_lat": was_lat, "was_lon": was_lon,
            "reason": reason, "flag": flag.key, "at": now_iso()}
        self.decide(flag, "resolved", reason,
                    f"corrected to {lat:.6g}, {lon:.6g} (was {was_lat}, {was_lon})")

    def reopen(self, key):
        """Undo a decision, and any exclusion or correction made with it."""
        self.settings["decisions"].pop(key, None)
        for bucket in ("excluded_files", "excluded_stations", "coordinate_corrections"):
            items = self.settings[bucket]
            for k in [k for k, v in items.items() if v.get("flag") == key]:
                items.pop(k)
        self.save()

    # -------------------------------------------------------------- outputs

    def write_flags(self, rows):
        path = self.dir / "inventory_flags.csv"
        cols = ["key", "check", "title", "severity", "scope", "status", "summary", "message",
                "detail", "n_files", "files", "decision_reason", "decision_action", "decided_at"]
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            for r in rows:
                w.writerow({c: r.get(c, "") for c in cols})

    def write_stations(self, table):
        cols = ["station", "network", "lat", "lon", "elev", "lat_raw", "lon_raw",
                "install_ts", "corrected", "in_station_file", "channels", "rates"]
        if table is None or not len(table):
            return
        out = table[[c for c in cols if c in table.columns]].copy()
        out.to_csv(self.dir / "stations.csv", index=False)

    def write_errors(self, unreadable, walk_errors):
        """Replace the inventory's rows in errors.csv, keeping other stages' rows."""
        rows = [r for r in self._error_rows() if r["stage"] != "inventory"]
        stamp = now_iso()
        rows += [{"when": stamp, "stage": "inventory", "path": r.path, "error": r.error}
                 for r in unreadable.itertuples(index=False)]
        rows += [{"when": stamp, "stage": "inventory", "path": "", "error": e} for e in walk_errors]
        self._write_error_rows(rows)

    def log_errors(self, stage, errors):
        """Add rows to errors.csv. errors: dicts with path and error."""
        stamp = now_iso()
        rows = self._error_rows() + [{"when": stamp, "stage": stage, "path": e.get("path", ""),
                                      "error": e.get("error", "")} for e in errors]
        self._write_error_rows(rows)

    def _error_rows(self):
        path = self.logs / "errors.csv"
        if not path.exists():
            return []
        with open(path, newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))

    def _write_error_rows(self, rows):
        with open(self.logs / "errors.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["when", "stage", "path", "error"])
            w.writeheader()
            w.writerows(rows)

    def snapshot(self, kind, extra):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        snap = {"kind": kind, "at": now_iso(), "software": software_versions(),
                "settings": self.settings, **extra}
        path = self.logs / f"run_{stamp}_{kind}.json"
        path.write_text(json.dumps(snap, indent=2, default=str), encoding="utf-8")
        return path
