"""Project > Compare with manual picks: score the pickers against an analyst's picks, and measure the margins."""

import os
from datetime import datetime

import pandas as pd
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QTextBrowser, QVBoxLayout, QWidget)

from . import workers
from .common import hint, show_error


class BenchmarkDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.main = window
        self.results = None
        self.setWindowTitle("Compare with manual picks")
        self.resize(1000, 760)
        lay = QVBoxLayout(self)
        lay.addWidget(hint("Scores each picker against picks made by hand: precision and recall at several tolerances, "
                           "the timing differences, which manual events were found, and the margins measured on this "
                           "network. Reads .ssd and .pks event files, a .dat catalogue, or a CSV with station, phase "
                           "and time."))
        form = QFormLayout()
        row = QHBoxLayout()
        self.paths = QLineEdit()
        b1 = QPushButton("Choose a folder...")
        b2 = QPushButton("Choose files...")
        b1.clicked.connect(self._folder)
        b2.clicked.connect(self._files)
        row.addWidget(self.paths, 1)
        row.addWidget(b1)
        row.addWidget(b2)
        form.addRow("Manual picks", self._w(row))
        self.source = QComboBox()
        ev = window.events_page
        for i in range(ev.source.count()):
            self.source.addItem(ev.source.itemText(i), ev.source.itemData(i))
        self.source.currentIndexChanged.connect(self._pickers)
        form.addRow("Picks", self.source)
        self.picker_row = QHBoxLayout()
        self.boxes = {}
        form.addRow("Pickers", self._w(self.picker_row))
        self.tols = QLineEdit("0.1, 0.5, 1.0")
        form.addRow("Tolerances (s)", self.tols)
        lay.addLayout(form)
        row = QHBoxLayout()
        self.run_btn = QPushButton("Compare")
        self.run_btn.clicked.connect(self.start)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        row.addWidget(self.run_btn)
        row.addWidget(self.status, 1)
        lay.addLayout(row)
        self.report = QTextBrowser()
        lay.addWidget(self.report, 1)
        row = QHBoxLayout()
        self.margin_of = QComboBox()
        self.margin_kind = QComboBox()
        self.margin_kind.addItem("empirical 95th percentile of pair differences", "empirical")
        self.margin_kind.addItem("Gaussian, 1.96 x sqrt 2 x robust sigma", "gaussian")
        self.apply_to = QComboBox()
        self.apply_to.addItem("for this picker only", "picker")
        self.apply_to.addItem("for every picker", "all")
        self.use_btn = QPushButton("Use these measured margins...")
        self.use_btn.setEnabled(False)
        self.use_btn.clicked.connect(self.use_margins)
        row.addWidget(QLabel("Margins of"))
        row.addWidget(self.margin_of)
        row.addWidget(self.margin_kind, 1)
        row.addWidget(self.apply_to)
        row.addWidget(self.use_btn)
        lay.addLayout(row)
        self._pickers()

    @staticmethod
    def _w(layout):
        w = QWidget()
        layout.setContentsMargins(0, 0, 0, 0)
        w.setLayout(layout)
        return w

    def _folder(self):
        d = QFileDialog.getExistingDirectory(self, "Folder of manual picks")
        if d:
            self.paths.setText(d)

    def _files(self):
        f, _ = QFileDialog.getOpenFileNames(self, "Manual pick files")
        if f:
            self.paths.setText(" ; ".join(f))

    def _pickers(self, *_):
        for b in self.boxes.values():
            self.picker_row.removeWidget(b)
            b.setParent(None)
        self.boxes = {}
        path = self.source.currentData()
        if path and os.path.exists(path):
            for m in sorted(pd.read_csv(path, usecols=["model"])["model"].dropna().unique()):
                cb = QCheckBox(m)
                cb.setChecked(True)
                self.picker_row.addWidget(cb)
                self.boxes[m] = cb

    def start(self):
        from ..associate import load_picks
        from ..benchmark import run_benchmark
        paths = [p.strip() for p in self.paths.text().split(";") if p.strip()]
        pickers = [m for m, b in self.boxes.items() if b.isChecked()]
        if not paths or not pickers or self.main.busy():
            self.status.setText("Choose the manual picks and at least one picker.")
            return
        try:
            tols = tuple(sorted(float(x) for x in self.tols.text().replace(";", ",").split(",") if x.strip()))
        except ValueError:
            self.status.setText("Tolerances are numbers in seconds, separated by commas.")
            return
        ev = self.main.events_page
        s, _ = ev.resolved()
        coords, (model, mname) = dict(ev.coords), ev.current_model()
        path = self.source.currentData()
        out = self.main.project.dir / "05_catalogue" / "benchmark" / datetime.now().strftime("manual_%Y%m%d_%H%M%S")

        def job(progress, stop):
            progress("Reading the picks")
            res, manual, notes = run_benchmark(out, paths, load_picks(path), s, coords, model, pickers, tols, progress,
                                               pick_path=path, model_name=mname)
            return res, manual, out

        worker = workers.TaskWorker(job)
        worker.progress.connect(lambda t: self.status.setText(str(t)))
        self.run_btn.setEnabled(False)
        self.main.run_worker(worker, self._done, self._failed)

    def _done(self, result):
        self.results, manual, out = result
        self.manual_events = len(manual)
        self.run_btn.setEnabled(True)
        self.report.setMarkdown((out / "README.md").read_text(encoding="utf-8"))
        self.status.setText(f"Done. Every table is in {out}.")
        self.margin_of.clear()
        for m in self.results:
            self.margin_of.addItem(m)
        self.use_btn.setEnabled(bool(self.results))

    def _failed(self, text):
        self.run_btn.setEnabled(True)
        show_error(self, "The comparison failed", text, self.main.folders())

    def use_margins(self):
        m = self.margin_of.currentText()
        kind = self.margin_kind.currentData()
        mg = self.results[m]["margins"]
        e_p, e_sp = mg[f"e_p_{kind}"], mg[f"e_sp_{kind}"]
        if e_p is None or e_sp is None:
            QMessageBox.information(self, "Not enough pairs", "Too few matched picks to measure both margins.")
            return
        ev = self.main.events_page
        source = (f"measured from {self.manual_events} manual events for {m}, {kind} "
                  f"({'95th percentile of the difference between two stations' if kind == 'empirical' else '1.96 x sqrt 2 x robust sigma'}), "
                  f"picks matched within {mg['tolerance_s']:g} s, {datetime.now():%Y-%m-%d}")
        only = self.apply_to.currentData() == "picker"
        ans = QMessageBox.question(
            self, "Use the measured margins?",
            f"{'For ' + m + ' only' if only else 'For every picker'}:\nP margin: {ev.e_p.value():.2f} s now, {e_p:.2f} s "
            f"measured.\nS minus P margin: {ev.e_sp.value():.2f} s now, {e_sp:.2f} s measured.\n\nSource: {source}.\n\n"
            f"Every limit is derived again from these; build the events again to apply them.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ans != QMessageBox.Yes:
            return
        if only:
            pm = dict(getattr(ev.settings, "picker_margins", None) or {})
            pm[m] = [float(e_p), float(e_sp), source]
            ev.settings.picker_margins = pm
        else:
            ev.e_p.setValue(float(e_p))
            ev.e_sp.setValue(float(e_sp))
            ev.settings.margin_source = source
        self.main.project.settings["events"] = ev.settings.to_json()
        self.main.project.save()
        ev._show_picker_margins()
        self.status.setText(f"Margins set {'for ' + m if only else 'for every picker'}: P {e_p:.2f} s, S minus P "
                            f"{e_sp:.2f} s. Build the events again to apply them.")
