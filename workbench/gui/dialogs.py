"""Small dialogs used by the main window."""

import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QTableWidget, QTableWidgetItem,
    QVBoxLayout,
)

from ..coords import REQUIRED, ROLE_LABELS, ROLES
from ..scan import ALWAYS_SKIP


def _buttons(dialog, ok_text):
    box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    box.button(QDialogButtonBox.Ok).setText(ok_text)
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    return box


def _wrap(text):
    label = QLabel(text)
    label.setWordWrap(True)
    return label


class ReasonDialog(QDialog):
    """Ask for a reason. OK stays disabled until one is written."""

    def __init__(self, parent, title, prompt, ok_text, default=""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.addWidget(_wrap(prompt))
        self.text = QPlainTextEdit(default)
        self.text.setFixedHeight(80)
        lay.addWidget(self.text)
        self.box = _buttons(self, ok_text)
        lay.addWidget(self.box)
        self.text.textChanged.connect(self._check)
        self._check()

    def _check(self):
        self.box.button(QDialogButtonBox.Ok).setEnabled(bool(self.reason))

    @property
    def reason(self):
        return self.text.toPlainText().strip()


class CoordinateDialog(QDialog):
    def __init__(self, parent, station, lat_raw, lon_raw, lat=None, lon=None, note=""):
        super().__init__(parent)
        self.setWindowTitle(f"Correct the coordinate of {station}")
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        lay.addWidget(_wrap(f"The station file says latitude {lat_raw or '(blank)'}, "
                            f"longitude {lon_raw or '(blank)'}. The file itself is not "
                            f"changed; the correction is kept in project.json and written to "
                            f"stations.csv in the results folder."))
        if note:
            lay.addWidget(_wrap(note))
        form = QFormLayout()
        self.lat = QLineEdit("" if lat is None else f"{lat:.8g}")
        self.lon = QLineEdit("" if lon is None else f"{lon:.8g}")
        self.why = QLineEdit("Missing decimal point in the station file" if lat is not None else "")
        form.addRow("Latitude", self.lat)
        form.addRow("Longitude", self.lon)
        form.addRow("Reason", self.why)
        lay.addLayout(form)
        self.problem = QLabel("")
        self.problem.setStyleSheet("color: #A61B1B")
        lay.addWidget(self.problem)
        self.box = _buttons(self, "Save correction")
        lay.addWidget(self.box)
        for w in (self.lat, self.lon, self.why):
            w.textChanged.connect(self._check)
        self._check()

    def values(self):
        try:
            return float(self.lat.text()), float(self.lon.text())
        except ValueError:
            return None

    def _check(self):
        v = self.values()
        msg = ""
        if v is None:
            msg = "Enter both values as decimal degrees."
        elif abs(v[0]) > 90 or abs(v[1]) > 180:
            msg = "Latitude must be within -90 to 90 and longitude within -180 to 180."
        elif not self.why.text().strip():
            msg = "Write a reason. It is kept with the correction."
        self.problem.setText(msg)
        self.box.button(QDialogButtonBox.Ok).setEnabled(not msg)

    @property
    def reason(self):
        return self.why.text().strip()


class FoldersDialog(QDialog):
    """Choose which top-level folders are source data."""

    def __init__(self, parent, data_dir, skip_folders, skip_prefixed):
        super().__init__(parent)
        self.setWindowTitle("Folders to read")
        self.setMinimumSize(460, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(_wrap("Ticked folders are read as source data. Untick anything that is "
                            "not raw data, such as merged or processed output. A folder with "
                            "the same name deeper down is skipped too."))
        self.prefixed = QCheckBox("Skip every folder whose name starts with _ or .")
        self.prefixed.setChecked(skip_prefixed)
        lay.addWidget(self.prefixed)
        self.list = QListWidget()
        self.skip_folders = set(skip_folders)
        for e in sorted(os.scandir(data_dir), key=lambda e: e.name):
            if e.is_dir():
                self.list.addItem(QListWidgetItem(e.name))
        lay.addWidget(self.list)
        lay.addWidget(_buttons(self, "Save and rebuild"))
        self.prefixed.toggled.connect(self._refresh)
        self._refresh()

    def _refresh(self):
        rule = self.prefixed.isChecked()
        for i in range(self.list.count()):
            item = self.list.item(i)
            name = item.text()
            locked = name in ALWAYS_SKIP or (rule and name[:1] in ("_", "."))
            if locked:
                item.setFlags(Qt.ItemIsUserCheckable)
                item.setCheckState(Qt.Unchecked)
                item.setToolTip("Never source data" if name in ALWAYS_SKIP
                                else "Skipped by the rule above")
            else:
                item.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                item.setCheckState(Qt.Unchecked if name in self.skip_folders else Qt.Checked)
                item.setToolTip("")

    def result_settings(self):
        rule = self.prefixed.isChecked()
        skip = set()
        for i in range(self.list.count()):
            item = self.list.item(i)
            name = item.text()
            if name in ALWAYS_SKIP or (rule and name[:1] in ("_", ".")):
                continue
            if item.checkState() == Qt.Unchecked:
                skip.add(name)
        return sorted(skip), rule


class ColumnsDialog(QDialog):
    """Say which column of the station file holds what."""

    def __init__(self, parent, path, header, rows, mapping):
        super().__init__(parent)
        self.setWindowTitle("Columns in the station file")
        self.setMinimumSize(640, 460)
        lay = QVBoxLayout(self)
        lay.addWidget(_wrap(f"{Path(path).name}: say which column holds what. Station code, "
                            f"latitude and longitude are needed; elevation and install date "
                            f"are optional. Values are shown exactly as written."))
        form = QFormLayout()
        self.combos = {}
        for role in ROLES:
            c = QComboBox()
            c.addItem("(none)" if role not in REQUIRED else "(choose)", None)
            for i, h in enumerate(header):
                c.addItem(f"{i + 1}: {h}", i)
            if mapping.get(role) is not None:
                c.setCurrentIndex(mapping[role] + 1)
            c.currentIndexChanged.connect(self._check)
            form.addRow(ROLE_LABELS[role], c)
            self.combos[role] = c
        lay.addLayout(form)
        table = QTableWidget(min(len(rows), 12), len(header))
        table.setHorizontalHeaderLabels(header)
        for r, row in enumerate(rows[:12]):
            for c, v in enumerate(row[:len(header)]):
                table.setItem(r, c, QTableWidgetItem(v))
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        lay.addWidget(table)
        self.box = _buttons(self, "Use these columns")
        lay.addWidget(self.box)
        self._check()

    def mapping(self):
        return {role: c.currentData() for role, c in self.combos.items()
                if c.currentData() is not None}

    def _check(self):
        m = self.mapping()
        ok = all(m.get(r) is not None for r in REQUIRED) and len(set(m.values())) == len(m)
        self.box.button(QDialogButtonBox.Ok).setEnabled(ok)
