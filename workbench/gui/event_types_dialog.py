"""Tools > Event types (VT/LP): the frequency index of every event, and types only where the data show two groups."""

import os

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout)

from . import workers
from .common import hint, show_error


def _spin(lo, hi, val, step=0.5, suffix=" Hz"):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setSingleStep(step)
    s.setValue(val)
    s.setSuffix(suffix)
    return s


class EventTypesDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        from ..event_types import TypeSettings
        self.main = window
        self.folder = None
        self.setWindowTitle("Event types (VT/LP)")
        self.resize(820, 640)
        d = TypeSettings()
        lay = QVBoxLayout(self)
        lay.addWidget(hint("The frequency index of every event (Buurman and West 2010): high-band over low-band "
                           "spectral amplitude on the vertical, after each P pick, median over stations. VT events are "
                           "rich in high frequencies, LP events are not. The boundary is fitted to your events; if they "
                           "do not form two groups, no types are given. The default bands are those used at Augustine "
                           "volcano; change them to suit your volcano."))
        form = QFormLayout()
        self.picker = QComboBox()
        cat = window.project.dir / "05_catalogue" / "catalogues"
        for p in sorted(x.name for x in cat.glob("*") if x.is_dir()) if cat.exists() else []:
            self.picker.addItem(p)
        form.addRow("Picker", self.picker)
        self.lo1, self.lo2 = _spin(0.1, 50, d.low_hz[0]), _spin(0.1, 50, d.low_hz[1])
        self.hi1, self.hi2 = _spin(0.1, 50, d.high_hz[0]), _spin(0.1, 50, d.high_hz[1])
        for label, a, b in (("Low band", self.lo1, self.lo2), ("High band", self.hi1, self.hi2)):
            row = QHBoxLayout()
            row.addWidget(a)
            row.addWidget(QLabel("to"))
            row.addWidget(b)
            row.addStretch(1)
            form.addRow(label, row)
        self.before = _spin(0.0, 5.0, d.before_s, 0.1, " s before P")
        self.window_s = _spin(1.0, 60.0, d.window_s, 0.5, " s long")
        self.conf = _spin(0.5, 0.999, d.confidence, 0.01, "")
        form.addRow("Window starts", self.before)
        form.addRow("Window", self.window_s)
        form.addRow("Probability to name a type", self.conf)
        self.min_n = _spin(6, 10000, d.min_events, 1, " events at least, for two groups")
        self.min_n.setDecimals(0)
        self.min_g = _spin(1, 1000, d.min_group_events, 1, " events at least in each group")
        self.min_g.setDecimals(0)
        form.addRow("Two groups need", self.min_n)
        form.addRow("", self.min_g)
        lay.addLayout(form)
        row = QHBoxLayout()
        self.run_btn = QPushButton("Run")
        self.run_btn.clicked.connect(self.start)
        self.folder_btn = QPushButton("Show the folder")
        self.folder_btn.setEnabled(False)
        self.folder_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.folder)))
        self.status = QLabel("" if self.picker.count() else "No catalogue yet: build the events first.")
        self.status.setWordWrap(True)
        row.addWidget(self.run_btn)
        row.addWidget(self.folder_btn)
        row.addWidget(self.status, 1)
        lay.addLayout(row)
        self.picture = QLabel()
        self.picture.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.picture, 1)

    def settings(self):
        from ..event_types import TypeSettings
        return TypeSettings(low_hz=(self.lo1.value(), self.lo2.value()), high_hz=(self.hi1.value(), self.hi2.value()),
                            before_s=self.before.value(), window_s=self.window_s.value(), confidence=self.conf.value(),
                            min_events=int(self.min_n.value()), min_group_events=self.min_g.value())

    def start(self):
        from ..event_types import run
        s = self.settings()
        if not (s.low_hz[0] < s.low_hz[1] < s.high_hz[0] < s.high_hz[1]):
            self.status.setText("The low band must lie below the high band, each from a lower to a higher frequency.")
            return
        if not self.picker.count() or self.main.busy():
            return
        project, picker = self.main.project, self.picker.currentText()
        cat = str(project.dir / "05_catalogue")

        def job(progress, stop):
            return run(project, cat, picker, s, progress, stop)

        worker = workers.TaskWorker(job)
        worker.progress.connect(lambda t: self.status.setText(str(t)))
        self.run_btn.setEnabled(False)
        self.main.run_worker(worker, self._done, self._failed)

    def _done(self, result):
        table, fit, self.folder = result
        self.run_btn.setEnabled(True)
        self.folder_btn.setEnabled(True)
        self.picture.setPixmap(QPixmap(os.path.join(self.folder, "frequency_index.png")))
        n = int(table["fi"].notna().sum())
        if fit.get("two_groups"):
            c = table["type"].value_counts()
            self.status.setText(f"{n} events with a frequency index form two groups; boundary {fit['boundary_fi']:g}. "
                                f"VT {int(c.get('VT', 0))}, LP {int(c.get('LP', 0))}, unclear {int(c.get('unclear', 0))}.")
        else:
            self.status.setText(f"{n} events with a frequency index; " + (fit.get("reason") or
                                "one group fits them better than two, so no types are given."))

    def _failed(self, text):
        self.run_btn.setEnabled(True)
        show_error(self, "Event types failed", text, self.main.folders())
