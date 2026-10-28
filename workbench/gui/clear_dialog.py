"""Project > Clear results: move chosen results into _cleared/<date and time> in the results folder. Nothing is
deleted here; the moved folders can be put back or deleted by hand."""

import shutil
from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from .common import hint


def _size(p):
    p = Path(p)
    if p.is_file():
        return p.stat().st_size
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) if p.exists() else 0


def _mb(n):
    return f"{n / 1e6:,.1f} MB" if n >= 1e5 else f"{n / 1e3:,.0f} kB"


def choices(project_dir):
    """[(label, [paths])] of what can be cleared, each with what it would move."""
    d = Path(project_dir)
    out = []
    for run in sorted((d / "02_picks").glob("*")) if (d / "02_picks").exists() else []:
        if run.is_dir():
            out.append((f"Pick run {run.name}", [run]))
    cat = d / "05_catalogue"
    events = [d / "03_events"] + ([p for p in cat.iterdir() if p.name not in ("previous",)] if cat.exists() else [])
    events = [p for p in events if p.exists()]
    if events:
        out.append(("Events and catalogues (03_events, 05_catalogue)", events))
    if (cat / "previous").exists():
        out.append(("Earlier runs kept in 05_catalogue/previous", [cat / "previous"]))
    if (d / "04_located").exists():
        out.append(("Located events (04_located)", [d / "04_located"]))
    return out


def clear(project_dir, paths):
    """Move paths (inside project_dir) to _cleared/<date and time>, keeping their place in the folder."""
    d = Path(project_dir)
    dest = d / "_cleared" / datetime.now().strftime("%Y-%m-%d_%H%M%S")
    for p in paths:
        p = Path(p)
        target = dest / p.relative_to(d)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), str(target))
    return dest


class ClearDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.main = window
        self.setWindowTitle("Clear results")
        self.resize(560, 360)
        lay = QVBoxLayout(self)
        lay.addWidget(hint("Tick what to clear. It is moved to _cleared in the results folder, not deleted, so it can "
                           "be put back; delete it there when you are sure. Pick runs that are cleared are picked "
                           "again from the start."))
        self.boxes = []
        for label, paths in choices(window.project.dir):
            cb = QCheckBox(f"{label}  ({_mb(sum(_size(p) for p in paths))})")
            cb.toggled.connect(self._ready)
            lay.addWidget(cb)
            self.boxes.append((cb, paths))
        if not self.boxes:
            lay.addWidget(QLabel("There are no results to clear."))
        row = QHBoxLayout()
        self.go = QPushButton("Move to _cleared")
        self.go.clicked.connect(self.run)
        row.addWidget(self.go)
        row.addStretch(1)
        lay.addLayout(row)
        self.report = QLabel("")
        self.report.setWordWrap(True)
        lay.addWidget(self.report, 1)
        self._ready()

    def _ready(self, *_):
        self.go.setEnabled(any(cb.isChecked() for cb, _ in self.boxes) and not self.main.busy())

    def run(self):
        paths = [p for cb, ps in self.boxes if cb.isChecked() for p in ps]
        dest = clear(self.main.project.dir, paths)
        self.report.setText(f"Moved to {dest}.")
        for cb, _ in self.boxes:
            cb.setEnabled(False)
        self.go.setEnabled(False)
        self.main.picks_changed()
        return dest
