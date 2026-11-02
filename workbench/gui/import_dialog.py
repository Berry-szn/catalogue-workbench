"""Import picks: choose which pickers to import, at which threshold and under which name."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHeaderView,
                               QLabel, QLineEdit, QTableWidget, QTableWidgetItem, QVBoxLayout)

from ..importer import FIELDS, REQUIRED
from .common import hint

SUGGEST = {"EQTransformer": "EQT", "VolPick_PhaseNet": "VolPick-PhaseNet", "VolPick_EQTransformer": "VolPick-EQT",
           "VolPick_EQT": "VolPick-EQT", "VolPickPhaseNet": "VolPick-PhaseNet"}     # the names this program uses
FIELD_LABELS = {"station": "Station", "phase": "Phase (P or S)", "time": "Pick time (UTC)", "prob": "Probability",
                "picker": "Picker name", "network": "Network"}


class ColumnDialog(QDialog):
    """Match the file's columns to what the program needs, when they are not recognised by name."""

    def __init__(self, parent, header, mapping):
        super().__init__(parent)
        self.setWindowTitle("Columns of the pick file")
        lay = QVBoxLayout(self)
        lay.addWidget(hint("Choose which column holds each item. Station, phase and pick time are needed; without a "
                           "probability every pick is kept, and without a picker name the file name is used."))
        form = QFormLayout()
        self.boxes = {}
        for f in FIELDS:
            cb = QComboBox()
            cb.addItem("(none)", "")
            for h in header:
                cb.addItem(str(h), h)
            i = cb.findData(mapping.get(f, ""))
            cb.setCurrentIndex(max(i, 0))
            self.boxes[f] = cb
            form.addRow(FIELD_LABELS[f], cb)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.note = QLabel("")
        self.note.setStyleSheet("color: #A61B1B;")
        lay.addWidget(self.note)

    def mapping(self):
        return {f: cb.currentData() for f, cb in self.boxes.items() if cb.currentData()}

    def _ok(self):
        missing = [FIELD_LABELS[f] for f in REQUIRED if f not in self.mapping()]
        if missing:
            self.note.setText("Still needed: " + ", ".join(missing) + ".")
            return
        self.accept()


class ImportDialog(QDialog):
    """One row per picker found in the files."""

    COLS = ["Import", "Picker in the file", "Name here", "Threshold", "Picks", "Lowest probability", "Days with picks"]

    def __init__(self, parent, files, stats, run_name):
        super().__init__(parent)
        self.setWindowTitle("Import picks")
        self.resize(900, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(hint(f"{len(files)} file(s). Tick the pickers to import and set each one's threshold: picks below "
                           "it are left out. A new name lets a picker match the same picker in another run (for "
                           "example EQTransformer as EQT)."))
        self.table = QTableWidget(len(stats), len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().setVisible(False)
        self.rows = {}
        for i, (name, s) in enumerate(sorted(stats.items())):
            tick = QCheckBox()
            tick.setChecked(True)
            new = QLineEdit(SUGGEST.get(str(name), str(name)))
            thr = QDoubleSpinBox()
            thr.setDecimals(2)
            thr.setRange(0.0, 1.0)
            thr.setSingleStep(0.05)
            thr.setValue(round(s["min_prob"] or 0.0, 2))
            days = sorted(s["days"])
            self.table.setCellWidget(i, 0, tick)
            self.table.setItem(i, 1, QTableWidgetItem(str(name)))
            self.table.setCellWidget(i, 2, new)
            self.table.setCellWidget(i, 3, thr)
            self.table.setItem(i, 4, QTableWidgetItem(f"{s['picks']:,} ({s['P']:,} P, {s['S']:,} S)"))
            self.table.setItem(i, 5, QTableWidgetItem(f"{s['min_prob']:.2f}" if s["min_prob"] is not None else "none"))
            self.table.setItem(i, 6, QTableWidgetItem(f"{days[0]} to {days[-1]} ({len(days)})" if days else "none"))
            for c in (1, 4, 5, 6):
                self.table.item(i, c).setFlags(Qt.ItemIsEnabled)
            self.rows[name] = (tick, new, thr)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        lay.addWidget(self.table, 1)
        form = QFormLayout()
        self.run_name = QLineEdit(run_name)
        form.addRow("Name of the new run", self.run_name)
        lay.addLayout(form)
        lay.addWidget(hint("A day counts as covered for a picker when it has at least one pick on it; the days are "
                           "recorded in the run's import.json and README."))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Import")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.note = QLabel("")
        self.note.setStyleSheet("color: #A61B1B;")
        lay.addWidget(self.note)

    def choices(self):
        """{picker in the file: (name here, threshold)} for the ticked pickers."""
        return {orig: (new.text().strip() or orig, float(thr.value()))
                for orig, (tick, new, thr) in self.rows.items() if tick.isChecked()}

    def _ok(self):
        ch = self.choices()
        names = [v[0] for v in ch.values()]
        bad = [n for n in names if "+" in n]
        if not ch:
            self.note.setText("Tick at least one picker.")
        elif len(set(names)) != len(names):
            self.note.setText("Two pickers have the same name here; give each its own.")
        elif bad:
            self.note.setText("A picker name cannot contain '+': " + ", ".join(bad) + ".")
        elif not self.run_name.text().strip() or any(c in self.run_name.text() for c in '\\/:*?"<>|'):
            self.note.setText("Give the run a name without \\ / : * ? \" < > |.")
        else:
            self.accept()
