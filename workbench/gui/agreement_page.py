"""Agreement across pickers: the user chooses which pickers count, how many must agree and whether one
must be among them. No score and no ranking: the evidence is shown as columns for the user to read."""

import os

import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QListWidget,
                               QProgressBar, QPushButton, QScrollArea, QSplitter, QTableWidget, QTableWidgetItem,
                               QTabWidget, QVBoxLayout, QWidget)

from . import workers
from .common import dspin, hint, ispin, remember_controls, restore_controls, show_error


def _fill(table, df, pct=False):
    table.clear()
    table.setRowCount(len(df.index))
    table.setColumnCount(len(df.columns))
    table.setHorizontalHeaderLabels([str(c) for c in df.columns])
    table.setVerticalHeaderLabels([str(i) for i in df.index])
    for i in range(len(df.index)):
        for j in range(len(df.columns)):
            v = df.iloc[i, j]
            if isinstance(v, float) and pct:
                text = "" if v != v else f"{100 * v:.0f}%"
            else:
                text = "" if (isinstance(v, float) and v != v) or v is None else str(v)
            table.setItem(i, j, QTableWidgetItem(text))
    table.resizeColumnsToContents()


class AgreementPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.main = window
        self.project = None
        self.boxes = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 8)
        lay.addWidget(hint("Compare the pickers' events: which earthquakes several pickers found, which only one did, "
                           "and how much of the disagreement is calibration. Two events are the same earthquake when "
                           "they share P picks at two or more stations, each within the merge-duplicates tolerance."))
        split = QSplitter(Qt.Horizontal)
        lay.addWidget(split, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        left = QWidget()
        ll = QVBoxLayout(left)
        self.pick_box = QGroupBox("Pickers that count")
        self.pick_lay = QVBoxLayout(self.pick_box)
        ll.addWidget(self.pick_box)
        box = QGroupBox("Consensus")
        form = QFormLayout(box)
        self.n_min = ispin(2, 10, 2)          # agreement needs two; every arrival once is the merge
        self.must = QComboBox()
        self.mode = QComboBox()
        self.mode.addItem("Earthquakes confirmed by N pickers", "events")
        self.mode.addItem("Picks confirmed by N pickers, then re-associated", "picks")
        self.target = dspin(0, 10000, 0.0, 10, 1, " picks per station per day")
        self.target.setSpecialValueText("the lowest native rate of the ticked pickers")
        self.panels = ispin(0, 50, 10)
        form.addRow("Found by at least", self.n_min)
        form.addRow("Must include", self.must)
        form.addRow("Mode", self.mode)
        form.addRow("", hint("Earthquakes: each picker's own grouping is kept and the version seen on the most "
                             "stations is written, its picks only. Picks: arrivals several pickers agree on, "
                             "grouped again."))
        form.addRow("Rate-matched at", self.target)
        form.addRow("", hint("Each picker's threshold is raised until all make the same number of picks per station "
                             "per day, and agreement is measured again. The target is a choice, not derived; the gap "
                             "between native and rate-matched agreement is how much of the disagreement is "
                             "calibration."))
        form.addRow("Waveform panels per picker", self.panels)
        ll.addWidget(box)
        row = QHBoxLayout()
        self.run_btn = QPushButton("Compare the pickers")
        self.run_btn.clicked.connect(self.start)
        row.addWidget(self.run_btn)
        row.addStretch(1)
        ll.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        ll.addWidget(self.progress)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        ll.addWidget(self.note)
        from .benchmark_dialog import ComparePanel
        self.compare = ComparePanel(window)
        mbox = QGroupBox("Against manual picks")
        QVBoxLayout(mbox).addWidget(self.compare.controls)
        ll.addWidget(mbox)
        self.merge_note = QLabel("")
        self.merge_note.setWordWrap(True)
        self.merge_note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        ll.addWidget(self.merge_note)
        ll.addStretch(1)
        scroll.setWidget(left)
        split.addWidget(scroll)
        self.tabs = QTabWidget()
        self.counts = QTableWidget()
        self.overlap = QTableWidget()
        self.overlap_m = QTableWidget()
        self.evidence = QTableWidget()
        ov = QWidget()
        ovl = QVBoxLayout(ov)
        ovl.addWidget(QLabel("At each picker's own threshold: row = whose events, column = who also found them"))
        ovl.addWidget(self.overlap)
        self.matched_label = QLabel("Rate-matched")
        ovl.addWidget(self.matched_label)
        ovl.addWidget(self.overlap_m)
        figs = QWidget()
        fl = QHBoxLayout(figs)
        self.fig_list = QListWidget()
        self.fig_list.setMaximumWidth(280)
        self.fig_view = QLabel("")
        self.fig_view.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        fscroll = QScrollArea()
        fscroll.setWidgetResizable(True)
        fscroll.setWidget(self.fig_view)
        fl.addWidget(self.fig_list)
        fl.addWidget(fscroll, 1)
        self.fig_list.currentRowChanged.connect(self._show_fig)
        self.tabs.addTab(self.counts, "Found by how many")
        self.tabs.addTab(ov, "Overlap")
        self.tabs.addTab(self.evidence, "Evidence per picker")
        self.tabs.addTab(figs, "Figures")
        self.tabs.addTab(self.compare.results_tabs, "Against manual picks")
        split.addWidget(self.tabs)
        split.setSizes([420, 900])
        remember_controls(self, "agreement", {"n_min": self.n_min, "must": self.must, "mode": self.mode,
                                              "target": self.target, "panels": self.panels})

    # -------------------------------------------------------------- context
    def set_context(self, project, stations):
        self.project = project
        self.refresh()

    def _models(self):
        path = self.main.events_page.source.currentData() if self.main.events_page.source.count() else None
        if not path or not os.path.exists(path):
            return [], None
        try:
            return sorted(pd.read_csv(path, usecols=["model"])["model"].dropna().unique()), path
        except Exception:
            return [], path

    def show_merge(self):
        """What a merge written by Build events did: arrivals, who saw them, and events and stations per event
        against each merged picker on its own. Read from the catalogue files, never recomputed."""
        import json
        import pandas as pd
        cats = self.project.dir / "05_catalogue" / "catalogues" if self.project is not None else None
        parts = []
        for folder in sorted(cats.glob("MERGED_*")) if cats is not None and cats.exists() else []:
            try:
                rep = json.loads((folder / "merge_report.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            from ..merge import report_text
            rows = []
            for name in list(rep["picks_per_picker"]) + [folder.name]:
                f = cats / name / f"picks_{name}_ALL.dat"
                try:
                    p = pd.read_csv(f, dtype={"event_id": str}, usecols=["event_id", "station"])
                    per = p.groupby("event_id")["station"].nunique()
                    rows.append(f"<tr><td>{'<b>merged</b>' if name == folder.name else name}</td>"
                                f"<td align='right'>{len(per):,}</td><td align='right'>{per.median():.0f}</td></tr>")
                except (OSError, ValueError):
                    rows.append(f"<tr><td>{name}</td><td colspan='2'>not built in this run</td></tr>")
            parts.append(f"<b>{folder.name}</b><br>{report_text(rep)}<br>"
                         "<table cellpadding='3'><tr><th align='left'>Catalogue</th><th>Events</th>"
                         "<th>Median stations per event</th></tr>" + "".join(rows) + "</table>")
        self.merge_note.setText(("<br><b>Merged catalogues</b> (built on the Events page)<br>" + "<br>".join(parts))
                                if parts else "")

    def refresh(self):
        if self.project is None:
            return
        self.show_merge()
        self.compare.refresh()
        models, _ = self._models()
        saved = (self.project.settings.get("agreement") or {}).get("ticked")
        for b in self.boxes.values():
            self.pick_lay.removeWidget(b)
            b.setParent(None)
        self.boxes = {}
        for m in models:
            cb = QCheckBox(m)
            cb.setChecked(saved is None or m in saved)
            cb.toggled.connect(self._ticked)
            self.pick_lay.addWidget(cb)
            self.boxes[m] = cb
        self.must.blockSignals(True)
        self.must.clear()
        self.must.addItem("No picker required")
        for m in models:
            self.must.addItem(m)
        self.must.blockSignals(False)
        restore_controls(self)
        self.n_min.setMaximum(max(len(models), 1))
        self.run_btn.setEnabled(len(models) >= 2 and not self.main.busy())
        if len(models) < 2:
            self.note.setText("Run at least two pickers on the Pick page to compare them.")

    def _ticked(self, *_):
        if self.project is None:
            return
        st = dict(self.project.settings.get("agreement") or {})
        st["ticked"] = [m for m, b in self.boxes.items() if b.isChecked()]
        self.project.settings["agreement"] = st
        self.project.save()

    # -------------------------------------------------------------- run
    def start(self):
        from ..agreement import analyse
        from ..agreement_out import write
        from ..associate import load_picks
        models, path = self._models()
        ticked = [m for m, b in self.boxes.items() if b.isChecked()]
        if len(ticked) < 2 or self.main.busy():
            self.note.setText("Tick at least two pickers.")
            return
        n_min = min(self.n_min.value(), len(ticked))
        must = self.must.currentText() if self.must.currentIndex() > 0 else None
        if must and must not in ticked:
            self.note.setText(f"{must} must be included but is not ticked.")
            return
        s, _ = self.main.events_page.resolved()
        coords = dict(self.main.events_page.coords)
        mode, target, panels, p = self.mode.currentData(), (self.target.value() or None), self.panels.value(), self.project
        offset = float((p.settings.get("catalogue_view") or {}).get("utc_offset", 0) or 0)

        def job(progress, stop):
            progress("Grouping each picker's picks and matching events")
            from ..associate import drop_stations
            df = drop_stations(load_picks(path), self.main.events_page.settings)
            r = analyse(df, s, ticked, n_min, mode=mode, must=must, coords=coords or None, rate_target=target,
                        utc_offset_h=offset)
            out = write(p, r, s, panels, progress=progress)
            return r, out

        worker = workers.TaskWorker(job)
        worker.progress.connect(lambda t: self.note.setText(str(t)))
        self.progress.setRange(0, 0)
        self.run_btn.setEnabled(False)
        self.main.run_worker(worker, self._done, self._failed)

    def _done(self, result):
        r, out = result
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        self.run_btn.setEnabled(True)
        ticked = r["ticked"]
        counts = pd.DataFrame({"native": r["counts"], "rate-matched": r["matched_counts"]})
        counts.index = [f"found by {k} of {len(ticked)}" for k in counts.index]
        _fill(self.counts, counts)
        _fill(self.overlap, r["overlap_all"], pct=True)
        _fill(self.overlap_m, r["matched_overlap_all"], pct=True)
        self.matched_label.setText(f"Rate-matched at {r['rate_target']:.1f} picks per station per day, the same rows "
                                   f"and columns; thresholds: " +
                                   ", ".join(f"{k} {v[1]:g}" for k, v in r["rate_info"].items()))
        _fill(self.evidence, r["evidence"].set_index("picker"))
        self.figures = out["figures"]
        self.fig_list.clear()
        for f in self.figures:
            self.fig_list.addItem(os.path.relpath(f, self.project.dir / "05_catalogue"))
        if self.figures:
            self.fig_list.setCurrentRow(0)
        uniq = ", ".join(f"{k} {len(v)}" for k, v in r["unique"].items())
        self.note.setText(f"{len(r['consensus']):,} earthquakes in the consensus {out['name']}. Found by one picker "
                          f"only: {uniq}. Files in {out['folder']}; the consensus and each picker's unique events are "
                          f"listed on the Waveforms page.")
        self.main.catalogues_changed()

    def _show_fig(self, row):
        if 0 <= row < len(getattr(self, "figures", [])):
            pix = QPixmap(self.figures[row])
            self.fig_view.setPixmap(pix.scaledToWidth(min(pix.width(), 1100), Qt.SmoothTransformation))

    def _failed(self, text):
        self.progress.setRange(0, 1)
        self.run_btn.setEnabled(True)
        show_error(self, "The comparison failed", text, self.main.folders())
