"""Project > Station terms and velocity model: measured from located manual events."""

import os
from datetime import datetime

import pandas as pd
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QTextBrowser, QVBoxLayout, QWidget)

from . import workers
from .common import hint, show_error


class CalibrationDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.main = window
        self.outcome = None
        self.setWindowTitle("Station terms and velocity model")
        self.resize(960, 720)
        lay = QVBoxLayout(self)
        lay.addWidget(hint("From events located by hand: each station's consistent delay, which stations take part in "
                           "breaks of the P limit and whether those picks agree with the analyst, and variants of the "
                           "velocity model scored by relocating every event. Nothing is changed unless you choose it."))
        form = QFormLayout()
        row = QHBoxLayout()
        self.paths = QLineEdit()
        b = QPushButton("Choose a folder...")
        b.clicked.connect(self._folder)
        row.addWidget(self.paths, 1)
        row.addWidget(b)
        w = QWidget()
        row.setContentsMargins(0, 0, 0, 0)
        w.setLayout(row)
        form.addRow("Located manual events", w)
        self.source = QComboBox()
        ev = window.events_page
        for i in range(ev.source.count()):
            self.source.addItem(ev.source.itemText(i), ev.source.itemData(i))
        self.source.currentIndexChanged.connect(self._pickers)
        self.picker = QComboBox()
        form.addRow("Picks, for the P-limit diagnosis", self.source)
        form.addRow("Picker", self.picker)
        from ..calibration import SearchRanges
        d = SearchRanges()
        self.r_top = QLineEdit(", ".join(f"{v:g}" for v in d.top_factor))
        self.r_k = QLineEdit(", ".join(f"{v:g}" for v in d.vpvs))
        self.r_all = QLineEdit(", ".join(f"{v:g}" for v in d.all_factor))
        form.addRow("Search: top layer x (from, to, step)", self.r_top)
        form.addRow("Search: Vp/Vs (from, to, step)", self.r_k)
        form.addRow("Search: all speeds x (from, to, step)", self.r_all)
        lay.addLayout(form)
        row = QHBoxLayout()
        self.run_btn = QPushButton("Measure")
        self.run_btn.clicked.connect(self.start)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        row.addWidget(self.run_btn)
        row.addWidget(self.status, 1)
        lay.addLayout(row)
        self.report = QTextBrowser()
        lay.addWidget(self.report, 1)
        self.use_btn = QPushButton("Use the suggested model...")
        self.use_btn.setEnabled(False)
        self.use_btn.clicked.connect(self.use_model)
        lay.addWidget(self.use_btn)
        self._pickers()

    def _folder(self):
        d = QFileDialog.getExistingDirectory(self, "Folder of located manual events")
        if d:
            self.paths.setText(d)

    def _pickers(self, *_):
        self.picker.clear()
        self.picker.addItem("None", None)
        path = self.source.currentData()
        if path and os.path.exists(path):
            for m in sorted(pd.read_csv(path, usecols=["model"])["model"].dropna().unique()):
                self.picker.addItem(m, m)

    def start(self):
        from ..associate import load_picks
        from ..calibration import run_calibration
        paths = [p.strip() for p in self.paths.text().split(";") if p.strip()]
        if not paths or self.main.busy():
            self.status.setText("Choose the located manual events.")
            return
        ev = self.main.events_page
        s, _ = ev.resolved()
        coords, (model, mname) = dict(ev.coords), ev.current_model()
        path, picker = self.source.currentData(), self.picker.currentData()
        from ..calibration import SearchRanges
        try:
            trio = [tuple(float(x) for x in w.text().replace(";", ",").split(",")) for w in (self.r_top, self.r_k, self.r_all)]
            assert all(len(t) == 3 and t[0] <= t[1] and t[2] > 0 for t in trio)
        except (ValueError, AssertionError):
            self.status.setText("Each search range is three numbers: from, to, step.")
            return
        ranges = SearchRanges(top_factor=trio[0], vpvs=trio[1], all_factor=trio[2])
        out = self.main.project.dir / "05_catalogue" / "calibration" / datetime.now().strftime("run_%Y%m%d_%H%M%S")

        def job(progress, stop):
            picks = load_picks(path) if (picker and path) else None
            return (run_calibration(out, paths, coords, s, model, mname, picks, picker, ranges=ranges, progress=progress),
                    out, mname)

        worker = workers.TaskWorker(job)
        worker.progress.connect(lambda t: self.status.setText(str(t)))
        self.run_btn.setEnabled(False)
        self.main.run_worker(worker, self._done, self._failed)

    def _done(self, result):
        self.outcome, out, self.model_name = result
        self.run_btn.setEnabled(True)
        self.report.setMarkdown((out / "README.md").read_text(encoding="utf-8"))
        self.status.setText(f"Done. Every table is in {out}.")
        self.use_btn.setEnabled(True)

    def _failed(self, text):
        self.run_btn.setEnabled(True)
        show_error(self, "The measurement failed", text, self.main.folders())

    def use_model(self):
        r = self.outcome
        b = r["best"]
        label = (f"{self.model_name}, calibrated: top layer x{b['top']:g}, Vp/Vs "
                 f"{b['k'] if b['k'] else 'as before'}, all speeds x{b['scale']:g}")
        warn = ("\n\nThe best variant is at the edge of the searched range for " + "; ".join(r["edges"]) +
                ". The best may lie beyond it.") if r["edges"] else ""
        ans = QMessageBox.question(
            self, "Use the suggested model?",
            f"Misfit per pick: {r['misfit_model']:.4f} with {self.model_name}, {r['misfit_best']:.4f} with the variant."
            f"{warn}\n\nEvery limit is derived again from the new model; build the events again to apply it.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ans != QMessageBox.Yes:
            return
        ev = self.main.events_page
        ev._set_model(label, r["best_model"])
        ev._fill_model()
        self.status.setText(f"Model set: {label}. Build the events again to apply it.")
