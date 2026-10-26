"""Stage 2, Prepare."""

import csv
from datetime import date, datetime, timezone

from .common import show_error
from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QDoubleSpinBox, QFileDialog, QFormLayout,
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
    QDialog,
)

from ..checks import fmt_size
from ..prepare import (CHUNK_LABELS, PrepareRun, PrepareSettings, auto_mapping, merge_mapping,
                       validate)
from ..review import DISMISSED
from . import workers

MUTED = "color: #6B7680"
RED = "color: #A61B1B"


def _hint(text):
    lbl = QLabel(text)
    lbl.setStyleSheet(MUTED)
    lbl.setWordWrap(True)
    return lbl


def _fmt_s(s):
    s = int(round(s))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min {s % 60:02d} s"
    return f"{s // 3600} h {(s % 3600) // 60:02d} min"


class ReportDialog(QDialog):
    def __init__(self, parent, title, text):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(900, 520)
        lay = QVBoxLayout(self)
        box = QPlainTextEdit(text)
        box.setReadOnly(True)
        f = box.font()
        f.setFamily("Consolas")
        f.setStyleHint(f.StyleHint.Monospace)
        box.setFont(f)
        lay.addWidget(box)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        lay.addWidget(close, 0, Qt.AlignRight)


class PreparePage(QWidget):
    MAP_COLS = ["Station", "Location", "Channel", "Rate (Hz)", "Keep", "Output station",
                "Output channel", "Note"]
    UNIT_COLS = [("unit", "Unit"), ("file", "File"), ("traces", "Traces"),
                 ("stations", "Stations"), ("channels", "Channels"), ("bytes", "Size"),
                 ("channel_hours", "Channel-hours"), ("took_s", "Took (s)"),
                 ("dropped", "Dropped"), ("incomplete", "Fewer than 3 components"),
                 ("errors", "Errors")]

    def __init__(self, window):
        super().__init__()
        self.main = window
        self.project = None
        self.inv = None
        self.ctx = None
        self.cuts = {}
        self.may = False
        self.settings = PrepareSettings()
        self._filling = False
        self._build()

    # -------------------------------------------------------------- layout

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 8)
        self.banner = QLabel("")
        self.banner.setWordWrap(True)
        f = self.banner.font()
        f.setPointSizeF(f.pointSizeF() * 1.1)
        self.banner.setFont(f)
        lay.addWidget(self.banner)

        split = QSplitter(Qt.Vertical)
        top = QWidget()
        tl = QHBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)

        box = QGroupBox("Settings")
        form = QFormLayout(box)
        self.chunk = QComboBox()
        for k, v in CHUNK_LABELS.items():
            if k != "direct":                           # a reading mode, not a file size
                self.chunk.addItem(v, k)
        self.write_files = QCheckBox("Write prepared MiniSEED files (only if other software needs them)")
        form.addRow("Files", self.write_files)
        form.addRow("", _hint("Off: nothing is copied. Prepare records its plan, and Pick and Waveforms read the raw "
                              "files through it, doing the band selection, relabelling, pre-install cut and "
                              "resampling in memory. On: the prepared data is also written, in the chunk below."))
        form.addRow("Output chunk", self.chunk)
        form.addRow("", _hint("Daily, hourly or 30 minutes. Some software cannot handle daily files."))
        self.rate = QDoubleSpinBox()
        self.rate.setRange(1, 1000)
        self.rate.setDecimals(1)
        self.rate.setSuffix(" Hz")
        form.addRow("Target sample rate", self.rate)
        form.addRow("", _hint("The pickers were trained at 100 Hz."))
        self.network = QLineEdit()
        self.network.setMaxLength(2)
        self.network.setPlaceholderText("for example XX")
        form.addRow("Network code", self.network)
        self.network_hint = _hint("Written into every trace.")
        form.addRow("", self.network_hint)
        dates = QHBoxLayout()
        self.full = QCheckBox("Full range")
        self.date_from, self.date_to = QDateEdit(), QDateEdit()
        for d in (self.date_from, self.date_to):
            d.setCalendarPopup(True)
            d.setDisplayFormat("yyyy-MM-dd")
        dates.addWidget(self.full)
        dates.addWidget(self.date_from)
        dates.addWidget(QLabel("to"))
        dates.addWidget(self.date_to)
        dates.addStretch(1)
        form.addRow("Date range", dates)
        form.addRow("", _hint("Restrict to the clean window."))
        self.pre = QCheckBox("Remove pre-install data")
        form.addRow("", self.pre)
        self.pre_hint = _hint("")
        form.addRow("", self.pre_hint)
        tl.addWidget(box, 2)

        mbox = QGroupBox("Band selection and channel mapping")
        ml = QVBoxLayout(mbox)
        ml.addWidget(_hint("One band per station, by the preference order HH, BH, SH, EH, HN. "
                           "Non-standard codes such as p0, p1 and p2 need an output code. Edit "
                           "Keep, Output station and Output channel directly."))
        self.map = QTableWidget()
        self.map.setColumnCount(len(self.MAP_COLS))
        self.map.setHorizontalHeaderLabels(self.MAP_COLS)
        self.map.verticalHeader().setVisible(False)
        self.map.itemChanged.connect(self._map_edited)
        ml.addWidget(self.map, 1)
        row = QHBoxLayout()
        reset = QPushButton("Reset to automatic")
        reset.clicked.connect(self._reset_mapping)
        row.addWidget(reset)
        row.addStretch(1)
        ml.addLayout(row)
        tl.addWidget(mbox, 3)
        split.addWidget(top)

        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(0, 0, 0, 0)
        self.problems = QLabel("")
        self.problems.setWordWrap(True)
        bl.addWidget(self.problems)
        run = QHBoxLayout()
        self.run_btn = QPushButton("Prepare")
        self.run_btn.clicked.connect(self.start)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(10)
        self.progress_text = QLabel("")
        run.addWidget(self.run_btn)
        run.addWidget(self.stop_btn)
        run.addWidget(self.progress, 1)
        run.addWidget(self.progress_text, 2)
        bl.addLayout(run)
        self.units = QTableWidget()
        self.units.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.units.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.units.verticalHeader().setVisible(False)
        bl.addWidget(self.units, 1)
        row = QHBoxLayout()
        self.summary = QLabel("")
        self.summary.setStyleSheet(MUTED)
        self.summary.setWordWrap(True)
        cmp_btn = QPushButton("Compare the selected unit with a reference file...")
        cmp_btn.clicked.connect(self.compare)
        open_btn = QPushButton("Show prepared files")
        open_btn.clicked.connect(self._reveal)
        row.addWidget(self.summary, 1)
        row.addWidget(open_btn)
        row.addWidget(cmp_btn)
        bl.addLayout(row)
        split.addWidget(bottom)
        split.setSizes([380, 420])
        lay.addWidget(split, 1)

        self.chunk.currentIndexChanged.connect(self._form_edited)
        self.write_files.toggled.connect(self._form_edited)
        self.rate.valueChanged.connect(self._form_edited)
        self.network.textEdited.connect(self._network_edited)
        self.full.toggled.connect(self._form_edited)
        self.date_from.dateChanged.connect(self._form_edited)
        self.date_to.dateChanged.connect(self._form_edited)
        self.pre.toggled.connect(self._form_edited)

    # -------------------------------------------------------------- context from Stage 1

    def set_stage1(self, project, inventory, ctx, items, may_continue, gate_text):
        self.project, self.inv, self.ctx, self.may = project, inventory, ctx, may_continue
        self.cuts = {}
        for it in items:
            if it.check == 3 and it.raised and it.status != DISMISSED and it.flag.extra:
                self.cuts[it.scope] = it.flag.extra["cut_ts"]
        saved = project.settings.get("prepare")
        self.settings = PrepareSettings.from_json(saved) if saved else PrepareSettings()
        self.settings.mapping = merge_mapping(self.settings.mapping, inventory)
        codes = []
        if inventory is not None and len(inventory):
            codes = sorted({str(c).strip() for c in inventory["network"] if str(c).strip()})
        if not self.settings.network and len(codes) == 1:
            self.settings.network = codes[0]
        if len(codes) == 1:
            self.network_hint.setText(f"Written into every trace. {codes[0]} is the network code in the data; "
                                      f"change it if the output should carry another.")
        elif codes:
            self.network_hint.setText(f"Written into every trace. The data carries {len(codes)} network codes "
                                      f"({', '.join(codes[:6])}), so one has to be chosen.")
        if self.may:
            self.banner.setText("Stage 1 is complete. Check the settings and the mapping, then "
                                "press Prepare.")
            self.banner.setStyleSheet("")
        else:
            self.banner.setText(gate_text if gate_text.startswith("No MiniSEED") else
                                "Stage 2 waits until every flag on the Open page has a decision. " + gate_text)
            self.banner.setStyleSheet(RED)
        self._fill()
        self._save()
        self.load_units()

    def _fill(self):
        self._filling = True
        s = self.settings
        self.chunk.setCurrentIndex(max(0, self.chunk.findData(s.chunk)))
        self.write_files.setChecked(s.write_files)
        self.chunk.setEnabled(s.write_files)
        self.rate.setValue(s.target_rate)
        self.network.setText(s.network)
        span = self.ctx["span"] if self.ctx else None
        if span:
            a = datetime.fromtimestamp(span[0], tz=timezone.utc).date()
            b = datetime.fromtimestamp(span[1] - 1, tz=timezone.utc).date()
            for d in (self.date_from, self.date_to):
                d.setDateRange(QDate(a.year, a.month, a.day), QDate(b.year, b.month, b.day))
            fa = date.fromisoformat(s.date_from) if s.date_from else a
            fb = date.fromisoformat(s.date_to) if s.date_to else b
            self.date_from.setDate(QDate(fa.year, fa.month, fa.day))
            self.date_to.setDate(QDate(fb.year, fb.month, fb.day))
        self.full.setChecked(not (s.date_from or s.date_to))
        self.date_from.setEnabled(not self.full.isChecked())
        self.date_to.setEnabled(not self.full.isChecked())
        self.pre.setChecked(s.remove_pre_install)
        if self.cuts:
            self.pre_hint.setText("Uses the flags from Stage 1: data before installation is cut "
                                  "at " + ", ".join(sorted(self.cuts)) + ".")
        else:
            self.pre_hint.setText("Uses the flags from Stage 1, which found no pre-install data "
                                  "to remove.")
        self.map.setRowCount(len(s.mapping))
        for i, r in enumerate(s.mapping):
            cells = [r.station, r.location or "(blank)", r.channel, f"{r.rate:g}"]
            for c, v in enumerate(cells):
                item = QTableWidgetItem(v)
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
                self.map.setItem(i, c, item)
            keep = QTableWidgetItem("")
            keep.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            keep.setCheckState(Qt.Checked if r.keep else Qt.Unchecked)
            self.map.setItem(i, 4, keep)
            for c, v in ((5, r.out_station), (6, r.out_channel)):
                item = QTableWidgetItem(v)
                item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable)
                self.map.setItem(i, c, item)
            note = QTableWidgetItem(r.note)
            note.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            if "Non-standard" in r.note or "DataCube" in r.note:
                note.setForeground(QBrush(QColor("#8A6A00")))
            self.map.setItem(i, 7, note)
            self._shade_row(i, r.keep)
        hdr = self.map.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.ResizeToContents)
        hdr.setStretchLastSection(True)
        self._filling = False
        self._validate()

    def _shade_row(self, i, keep):
        colour = QColor("#1D2730") if keep else QColor("#9AA3AB")
        for c in (0, 1, 2, 3, 5, 6):
            it = self.map.item(i, c)
            if it:
                it.setForeground(QBrush(colour))

    # -------------------------------------------------------------- edits

    def _network_edited(self, text):
        up = text.upper()
        if up != text:
            pos = self.network.cursorPosition()
            self.network.setText(up)
            self.network.setCursorPosition(pos)
        self._form_edited()

    def _form_edited(self, *_):
        if self._filling:
            return
        s = self.settings
        s.chunk = self.chunk.currentData()
        s.write_files = self.write_files.isChecked()
        self.chunk.setEnabled(s.write_files)
        s.target_rate = float(self.rate.value())
        s.network = self.network.text().strip().upper()
        full = self.full.isChecked()
        self.date_from.setEnabled(not full)
        self.date_to.setEnabled(not full)
        s.date_from = "" if full else self.date_from.date().toString("yyyy-MM-dd")
        s.date_to = "" if full else self.date_to.date().toString("yyyy-MM-dd")
        s.remove_pre_install = self.pre.isChecked()
        self._save()
        self._validate()
        self.load_units()

    def _map_edited(self, item):
        if self._filling:
            return
        r = self.settings.mapping[item.row()]
        c = item.column()
        if c == 4:
            r.keep = item.checkState() == Qt.Checked
            self._shade_row(item.row(), r.keep)
        elif c == 5:
            r.out_station = item.text().strip().upper()
        elif c == 6:
            r.out_channel = item.text().strip().upper()
        if c in (5, 6) and item.text() != item.text().strip().upper():
            self._filling = True
            item.setText(item.text().strip().upper())
            self._filling = False
        self._save()
        self._validate()

    def _reset_mapping(self):
        self.settings.mapping = auto_mapping(self.inv)
        self._fill()
        self._save()

    def _save(self):
        if self.project is not None:
            self.project.settings["prepare"] = self.settings.to_json()
            self.project.save()

    def _validate(self):
        errors, notes = validate(self.settings)
        lines = [f"<span style='color:#A61B1B'>{e}</span>" for e in errors]
        lines += [f"<span style='color:#6B7680'>{n}</span>" for n in notes]
        self.problems.setText("<br>".join(lines))
        busy = self.main.busy()
        self.run_btn.setEnabled(self.may and not errors and not busy and self.inv is not None)
        return errors

    # -------------------------------------------------------------- run

    def start(self):
        if self._validate() or not self.may:
            return
        if self.main.busy():
            QMessageBox.information(self, "A job is running", "Wait for the current job to finish.")
            return
        p, inv, s, span, cuts = self.project, self.inv, self.settings, self.ctx["span"], dict(self.cuts)

        def job(progress, stop):
            return PrepareRun(p, inv, s, span, cuts, progress=progress, stop=stop).run()

        worker = workers.TaskWorker(job)
        worker.progress.connect(self._on_progress)
        self.progress.setRange(0, 0)
        self.progress_text.setText("Planning")
        self.run_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._last_unit = None
        self.main.run_worker(worker, self._finished, self._failed)

    def stop(self):
        self.main.stop_worker()
        self.stop_btn.setEnabled(False)
        self.progress_text.setText("Stopping after the hour in progress. The unit in progress "
                                   "is discarded; finished units are kept.")

    def _on_progress(self, info):
        n, total = info["n"], info["total"]
        frac = (n - 1 + info["window"] / info["windows"])
        self.progress.setRange(0, 1000)
        self.progress.setValue(int(1000 * frac / max(total, 1)))
        el = info["elapsed"]
        left = el / frac * (total - frac) if frac > 0 else 0
        skipped = f" {info['skipped']} already done." if info["skipped"] else ""
        self.progress_text.setText(
            f"Unit {n} of {total} ({info['unit']}), hour {info['window']} of {info['windows']}. "
            f"{_fmt_s(el)} so far, about {_fmt_s(left)} left. Peak memory "
            f"{info['peak'] / 1024 ** 3:.1f} GB.{skipped}")
        if info["unit"] != self._last_unit:
            self._last_unit = info["unit"]
            self.load_units()

    def _finished(self, result):
        self.stop_btn.setEnabled(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        verb = "Stopped" if result["stopped"] else "Finished"
        if result.get("mode") == "direct":
            self.progress_text.setText(
                f"Planned {result['units_planned']} days in {_fmt_s(result['took_s'])}. Nothing was copied: Pick and "
                f"Waveforms read the raw files through this plan. units.csv and dropped.csv record what is kept and "
                f"what is left out.")
            self.load_units()
            self._validate()
            self.main.prepared_changed()
            return
        self.progress_text.setText(
            f"{verb}. {result['units_written']} units written, "
            f"{result['units_skipped_as_done']} already done, in {_fmt_s(result['took_s'])}. "
            f"Peak memory {result['peak_memory_bytes'] / 1024 ** 3:.1f} GB."
            + (f" {result['errors']} errors, see logs/errors.csv." if result["errors"] else ""))
        self.load_units()
        self._validate()
        self.main.prepared_changed()

    def _failed(self, text):
        self.stop_btn.setEnabled(False)
        self.progress.setRange(0, 1)
        self.progress_text.setText("The run failed. Finished units are kept.")
        self._validate()
        show_error(self, "Prepare failed", text, self.main.folders())

    # -------------------------------------------------------------- results

    def out_name(self):
        return self.settings.chunk if self.settings.write_files else "direct"

    def load_units(self):
        self.units.clear()
        self.units.setColumnCount(len(self.UNIT_COLS))
        self.units.setHorizontalHeaderLabels([c[1] for c in self.UNIT_COLS])
        if self.project is None:
            return
        path = self.project.dir / "01_prepared" / self.out_name() / "units.csv"
        rows = []
        if path.exists():
            with open(path, newline="", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
        self.units.setRowCount(len(rows))
        total = 0
        for i, r in enumerate(rows):
            for c, (k, _) in enumerate(self.UNIT_COLS):
                v = r.get(k, "")
                if k == "bytes":
                    total += int(v or 0)
                    v = fmt_size(int(v or 0))
                item = QTableWidgetItem(str(v))
                if k not in ("unit", "file", "incomplete"):
                    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if (k == "incomplete" and v) or (k in ("errors", "dropped") and v not in ("", "0")):
                    item.setForeground(QBrush(QColor("#A61B1B" if k == "errors" else "#8A6A00")))
                self.units.setItem(i, c, item)
        self.units.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        where = f"01_prepared/{self.out_name()}"
        here = self.project.dir / where if self.project is not None else where
        self.summary.setText(f"{len(rows)} units in {here}, {fmt_size(total)}. "
                             f"Dropped traces are listed in dropped.csv there." if rows else
                             f"Nothing prepared yet at {CHUNK_LABELS[self.settings.chunk].lower()} "
                             f"chunks.")

    def _reveal(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        if self.project:
            d = self.project.dir / "01_prepared" / self.out_name()
            d.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(d)))

    def compare(self):
        if not self.settings.write_files:
            QMessageBox.information(self, "No prepared files", "Nothing was copied, so there is no prepared file to "
                                    "compare. Tick Write prepared MiniSEED files and run Prepare to compare one.")
            return
        rows = self.units.selectionModel().selectedRows() if self.units.selectionModel() else []
        if not rows:
            QMessageBox.information(self, "Choose a unit", "Select a unit in the table first.")
            return
        rel = self.units.item(rows[0].row(), 1).text()
        ours = self.project.dir / "01_prepared" / self.settings.chunk / rel
        ref, _ = QFileDialog.getOpenFileName(self, "Choose the reference file for this unit",
                                             str(self.project.data_dir.parent),
                                             "MiniSEED (*.mseed *.msd *.miniseed);;All files (*)")
        if not ref or self.main.busy():
            return
        from ..compare import compare_files

        def job(progress, stop):
            return compare_files(ours, ref, progress=lambda i, n: progress((i, n)), stop=stop)

        worker = workers.TaskWorker(job)
        worker.progress.connect(workers.on_main(lambda v: self.progress_text.setText(
            f"Comparing, hour {v[0]} of {v[1]}"), self))
        self.progress.setRange(0, 0)
        self.run_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.main.run_worker(worker, self._compared, self._failed)

    def _compared(self, result):
        text, _ = result
        self.stop_btn.setEnabled(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        self.progress_text.setText("Comparison finished.")
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = self.project.logs / f"compare_{stamp}.txt"
        path.write_text(text, encoding="utf-8")
        self._validate()
        ReportDialog(self, "Comparison with the reference", text + f"\n\nSaved to {path}").exec()
