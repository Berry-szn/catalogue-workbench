"""Tools > Signal-to-noise per pick: an independent look at every pick of a run."""

import os

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout)

from . import workers
from .common import hint, show_error


class SNRDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.main = window
        self.folder = None
        self.setWindowTitle("Signal-to-noise per pick")
        self.resize(760, 460)
        lay = QVBoxLayout(self)
        lay.addWidget(hint("For every pick of a run: the RMS amplitude in a window after the pick over the RMS before "
                           "it, band-passed, on the vertical for P and both horizontals for S, from the same data the "
                           "pickers saw. Independent of the picker's confidence. Needs the no-copy plan of Prepare."))
        from ..snr import SNRSettings
        d = SNRSettings()
        form = QFormLayout()
        self.source = QComboBox()
        ev = window.events_page
        for i in range(ev.source.count()):
            self.source.addItem(ev.source.itemText(i), ev.source.itemData(i))
        form.addRow("Picks", self.source)

        def spin(lo, hi, val, step, suffix):
            w = QDoubleSpinBox()
            w.setRange(lo, hi)
            w.setSingleStep(step)
            w.setValue(val)
            w.setSuffix(suffix)
            return w
        self.f1, self.f2 = spin(0.1, 40, d.band_hz[0], 0.5, " Hz"), spin(0.5, 49, d.band_hz[1], 0.5, " Hz")
        row = QHBoxLayout()
        row.addWidget(self.f1)
        row.addWidget(QLabel("to"))
        row.addWidget(self.f2)
        form.addRow("Band", row)
        self.noise, self.signal = spin(0.2, 20, d.noise_s, 0.5, " s"), spin(0.2, 20, d.signal_s, 0.5, " s")
        form.addRow("Window before the pick", self.noise)
        form.addRow("Window after the pick", self.signal)
        lay.addLayout(form)
        row = QHBoxLayout()
        self.run_btn = QPushButton("Measure")
        self.run_btn.clicked.connect(self.start)
        self.folder_btn = QPushButton("Show the folder")
        self.folder_btn.setEnabled(False)
        self.folder_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.folder)))
        self.status = QLabel("")
        self.status.setWordWrap(True)
        row.addWidget(self.run_btn)
        row.addWidget(self.folder_btn)
        row.addWidget(self.status, 1)
        lay.addLayout(row)
        self.text = QLabel("")
        self.text.setWordWrap(True)
        lay.addWidget(self.text, 1)

    def start(self):
        from ..snr import SNRSettings, run
        path = self.source.currentData()
        if not path or not os.path.exists(path) or self.main.busy():
            self.status.setText("Choose a pick run.")
            return
        if self.f1.value() >= self.f2.value():
            self.status.setText("The band's lower edge must be below its upper edge.")
            return
        s = SNRSettings(band_hz=(self.f1.value(), self.f2.value()), noise_s=self.noise.value(), signal_s=self.signal.value())
        project = self.main.project

        def job(progress, stop):
            return run(project, path, s, progress, stop)

        worker = workers.TaskWorker(job)
        worker.progress.connect(lambda t: self.status.setText(str(t)))
        self.run_btn.setEnabled(False)
        self.main.run_worker(worker, self._done, self._failed)

    def _done(self, result):
        by_picker, self.folder = result
        self.run_btn.setEnabled(True)
        self.folder_btn.setEnabled(True)
        self.status.setText(f"Done. Written beside the picks: {self.folder}")
        self.text.setText("<br>".join(
            f"<b>{r['model']} {r['phase']}</b>: {int(r['measured']):,} of {int(r['picks']):,} measured; signal-to-noise "
            f"median {r['snr_median']}, 10th to 90th percentile {r['snr_10th']} to {r['snr_90th']}"
            for r in by_picker.to_dict("records")))

    def _failed(self, text):
        self.run_btn.setEnabled(True)
        show_error(self, "Signal-to-noise failed", text, self.main.folders())
