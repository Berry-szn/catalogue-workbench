"""Pieces every page uses."""

import math
import os

os.environ.setdefault("QT_API", "pyside6")

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QBrush, QColor  # noqa: E402
from PySide6.QtWidgets import (QDoubleSpinBox, QHeaderView, QLabel, QSpinBox, QTableWidgetItem,  # noqa: E402
                               QVBoxLayout, QWidget)

MUTED = "color: #6B7680"
RED = "color: #A61B1B"
INK = "#1D2730"
VERDICT_COLOURS = {"usual": "#1E5F74", "very high": "#A61B1B", "plausible": "#1E5F74", "high": "#8A6A00", "not credible": "#A61B1B",
                   "too little data": "#6B7680"}
TYPE_COLOURS = {"local": "#A61B1B", "intermediate": "#B4530B", "regional": "#1E5F74",
                "far": "#6B7680", "unknown": "#9AA3AB"}


def hint(text):
    lbl = QLabel(text)
    lbl.setStyleSheet(MUTED)
    lbl.setWordWrap(True)
    return lbl


def dspin(lo, hi, value, step=0.1, decimals=2, suffix=""):
    w = QDoubleSpinBox()
    w.setRange(lo, hi)
    w.setDecimals(decimals)
    w.setSingleStep(step)
    w.setValue(value)
    if suffix:
        w.setSuffix(suffix)
    return w


def ispin(lo, hi, value, suffix=""):
    w = QSpinBox()
    w.setRange(lo, hi)
    w.setValue(value)
    if suffix:
        w.setSuffix(suffix)
    return w


class SortItem(QTableWidgetItem):
    def __lt__(self, other):
        a, b = self.data(Qt.UserRole), other.data(Qt.UserRole)
        if a is not None and b is not None:
            try:
                return float(a) < float(b)
            except (TypeError, ValueError):
                pass
        return super().__lt__(other)


def fill_table(table, rows, columns, colour_col=None, colours=None):
    """rows: list of dicts; columns: [(key, header, format or None)]."""
    table.setSortingEnabled(False)
    table.clear()
    table.setColumnCount(len(columns))
    table.setHorizontalHeaderLabels([c[1] for c in columns])
    table.setRowCount(len(rows))
    for i, r in enumerate(rows):
        for j, (key, _, f) in enumerate(columns):
            v = r.get(key, "")
            num = isinstance(v, (int, float)) and not isinstance(v, bool)
            if num and isinstance(v, float) and math.isnan(v):
                text, num = "", False
            elif f and num:
                text = f.format(v)
            else:
                text = str(v)
            item = SortItem(text)
            if num:
                item.setData(Qt.UserRole, float(v))
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if colour_col and key == colour_col and colours and str(v) in colours:
                item.setForeground(QBrush(QColor(colours[str(v)])))
            table.setItem(i, j, item)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
    table.setSortingEnabled(True)


class FigurePane(QWidget):
    def __init__(self, toolbar=True, figsize=(8, 5)):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.figure = Figure(figsize=figsize, dpi=100, facecolor="white")
        self.canvas = FigureCanvasQTAgg(self.figure)
        if toolbar:
            lay.addWidget(NavigationToolbar2QT(self.canvas, self))
        lay.addWidget(self.canvas, 1)
        self.note = QLabel("")
        self.note.setStyleSheet(MUTED)
        self.note.setWordWrap(True)
        lay.addWidget(self.note)

    def blank(self, text):
        self.figure.clear()
        ax = self.figure.add_subplot(111)
        ax.axis("off")
        ax.text(0.5, 0.5, text, ha="center", va="center", color="#6B7680", transform=ax.transAxes, wrap=True)
        self.canvas.draw_idle()


def style_axes(ax):
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#C9D0D5")
    ax.tick_params(colors="#6B7680", labelsize=8)


def explain_error(text, folders=()):
    """(title, plain words) for an error text, so nobody has to read a traceback.
    folders: the project's data and results folders, checked for being reachable now."""
    from pathlib import Path as _P
    missing = [f for f in folders if f and not _P(f).is_dir()]
    last = [ln for ln in str(text).strip().splitlines() if ln.strip()][-1:] or [""]
    last = last[0].strip()
    if missing:
        where = ", ".join(str(m) for m in missing)
        return ("A folder cannot be reached",
                f"{where} cannot be reached now. If it is on an external or network drive, check that it is "
                f"connected. Nothing finished is lost: Prepare and Pick start again from the last file they "
                f"completed. The work continues once the folder is back.")
    if "No space left" in last or "Errno 28" in last:
        return ("The disk is full", "The disk the results go to is full. Free some space, or choose a results "
                                    "folder on another disk, and run the step again: it resumes.")
    if "MemoryError" in last or "not enough memory" in last.lower() or "out of memory" in last.lower():
        return ("Not enough memory", "The computer ran out of memory, even picking one station at a time. Close "
                                     "other programs, or run fewer pickers at once (PhaseNO and VolPick "
                                     "EQTransformer use the most), and press the button again: finished work is "
                                     "kept and not repeated.")
    if "PermissionError" in last or "Errno 13" in last:
        return ("Not allowed to write there", "Windows refused to write to the results folder. Another program "
                                              "may have a file open there, or the folder is read-only.")
    return ("Something went wrong", last or "An unexpected error.")


def show_error(parent, title, text, folders=()):
    """One error dialog in plain words, the technical text under Show Details."""
    from PySide6.QtWidgets import QMessageBox
    head, words = explain_error(text, folders)
    if head == "Something went wrong" and title:
        head = title
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Warning)
    box.setWindowTitle(head)
    box.setText(words)
    box.setDetailedText(str(text))
    box.setStandardButtons(QMessageBox.Ok)
    box.exec()


def _control_value(w):
    from PySide6.QtWidgets import QCheckBox, QComboBox
    if isinstance(w, QComboBox):
        return w.currentText()
    if isinstance(w, QCheckBox):
        return w.isChecked()
    return w.value()


def _set_control(w, v):
    from PySide6.QtWidgets import QCheckBox, QComboBox
    if isinstance(w, QComboBox):
        i = w.findText(str(v))
        if i >= 0:
            w.setCurrentIndex(i)
    elif isinstance(w, QCheckBox):
        w.setChecked(bool(v))
    else:
        w.setValue(v)


def remember_controls(page, key, controls):
    """Write these controls to the project file the moment any of them changes, under settings[key]."""
    from PySide6.QtWidgets import QCheckBox, QComboBox
    page._remembered = (key, dict(controls))
    for w in controls.values():
        sig = w.currentIndexChanged if isinstance(w, QComboBox) else (w.toggled if isinstance(w, QCheckBox)
                                                                    else w.valueChanged)
        sig.connect(lambda *_, p=page: save_controls(p))


def save_controls(page):
    proj = getattr(page, "project", None)
    if proj is None or getattr(page, "_restoring", False) or not hasattr(page, "_remembered"):
        return
    key, controls = page._remembered
    proj.settings[key] = {n: _control_value(w) for n, w in controls.items()}
    proj.save()


def restore_controls(page):
    proj = getattr(page, "project", None)
    if proj is None or not hasattr(page, "_remembered"):
        return
    key, controls = page._remembered
    saved = proj.settings.get(key) or {}
    page._restoring = True
    try:
        for n, w in controls.items():
            if n in saved:
                _set_control(w, saved[n])
    finally:
        page._restoring = False
