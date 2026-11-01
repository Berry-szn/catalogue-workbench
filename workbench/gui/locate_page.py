"""Stage 5, Locate: PyOcto association and location."""

import glob
import os

import numpy as np
import pandas as pd
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                               QHeaderView,
                               QLabel, QMessageBox, QProgressBar, QPushButton, QScrollArea, QSplitter,
                               QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from ..locate import (VELOCITY_PRESETS, LocateSettings, check_model, choose_scale, locate, preset_table,
                      read_model_file)
from . import workers
from .common import MUTED, TYPE_COLOURS, FigurePane, dspin, fill_table, hint, ispin, style_axes, show_error
from .events_page import pick_runs


def sources(project):
    out = []
    for label, path in pick_runs(project):
        try:
            models = sorted(pd.read_csv(path, usecols=["model"])["model"].dropna().unique())
        except Exception:
            models = []
        for m in models:
            out.append((f"{m} picks ({label})", f"picks:{path}|{m}"))
        if len(models) >= 2:                            # every picker's arrivals once, merged as on the Events page
            out.append((f"Merged picks, {'+'.join(models)} ({label})", f"merged:{path}|{'+'.join(models)}"))
    # Raw picks only: PyOcto groups the picks itself. Our events are located by the other methods on this page.
    return out


RANK = {"usual": 0, "plausible": 0, "high": 1, "very high": 2, "not credible": 2}   # older files: former names


def best_picker(project):
    """(source, why) for the picker with the lowest pick-rate class in the newest run: usual before high before
    very high, then the lower pick rate. (None, "") when nothing can be judged."""
    from ..picking import summarise_days
    runs = pick_runs(project)
    if not runs:
        return None, ""
    label, path = max(runs, key=lambda r: os.path.getmtime(r[1]))
    rates = os.path.join(os.path.dirname(path), "rates_per_day.csv")
    try:
        _, heads = summarise_days(pd.read_csv(rates).to_dict("records"))
    except Exception:
        return None, ""
    judged = [(RANK.get(h["label"], 3), h["median"], m, h) for m, h in heads.items() if h.get("median") is not None]
    if not judged:
        return None, ""
    _, _, m, h = min(judged, key=lambda x: (x[0], x[1]))
    rate = f"{h['median']:,.0f} picks per station per day"
    if h["label"] in ("very high", "not credible"):
        why = (f"Starting with {m}, although its {rate} is very high on the Pick page: inspect its picks on the "
               f"Waveforms page before using any location.")
    elif len(judged) == 1:
        why = f"Starting with {m}, the only picker in the newest run: {rate}, {h['label']}."
    else:
        why = (f"Starting with {m}, the picker with the lowest pick-rate class on the Pick page: {rate}, {h['label']}. "
               f"Choose another to compare.")
    return f"picks:{path}|{m}", why


METHODS = (("pyocto", "PyOcto: group the picks and locate them here"),
           ("positions", "Positions from Build events (no new run)"),
           ("lotos", "READ_autopick or LOTOS: the catalogue files"),
           ("export", "NonLinLoc, HypoDD or .pks: export the files"))
NOTES = (("pyocto", "Locates events with PyOcto, using the velocity model below. PyOcto groups the picks into events "
                    "itself, independently of the Events page. Local events keep their depth; regional events are "
                    "fixed at 10 km. Results go to 04_located and appear on the Waveforms and Catalogue pages."),
         ("positions", "Every event got a position from the hypocentre check when the events were built. Nothing is "
                       "run and nothing is written."),
         ("lotos", "The catalogue for READ_autopick and LOTOS is written when you build the events. Open those "
                   "programs and point them to these files."),
         ("export", "Writes the input files of NonLinLoc and HypoDD, or one .pks pick file per event."))


class LocatePage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.main = window
        self.project = None
        self.stations = None
        self.settings = LocateSettings()
        self._filling = False
        self._build()

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 8)
        lay.addWidget(hint("Choose how to locate. Nothing here changes the event catalogue: it is only read."))
        split = QSplitter(Qt.Horizontal)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        left = QWidget()
        outer = QVBoxLayout(left)
        mbox = QGroupBox("Method")
        ml = QVBoxLayout(mbox)
        self.method = QComboBox()
        for key, label in METHODS:
            self.method.addItem(label, key)
        self.method.currentIndexChanged.connect(self._method_chosen)
        self.method_note = hint("")
        ml.addWidget(self.method)
        ml.addWidget(self.method_note)
        outer.addWidget(mbox)
        self.pyocto_panel = QWidget()
        ll = QVBoxLayout(self.pyocto_panel)
        ll.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.pyocto_panel)
        self.positions_panel = QGroupBox("Catalogue")
        pf = QFormLayout(self.positions_panel)
        self.pos_cat = QComboBox()
        self.pos_cat.currentIndexChanged.connect(lambda *_: self.show_results())
        pf.addRow("Events of", self.pos_cat)
        outer.addWidget(self.positions_panel)
        self.files_panel = QGroupBox("Files for READ_autopick and LOTOS")
        fl = QVBoxLayout(self.files_panel)
        self.files_text = QLabel("")
        self.files_text.setWordWrap(True)
        self.files_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        fb = QPushButton("Show the folder")
        fb.clicked.connect(self._show_catalogue_folder)
        fl.addWidget(self.files_text)
        fl.addWidget(fb, 0, Qt.AlignLeft)
        outer.addWidget(self.files_panel)
        self.export_box = QGroupBox("Export")
        self.export_lay = QVBoxLayout(self.export_box)
        self.export_widget = None
        outer.addWidget(self.export_box)
        outer.addStretch(1)
        box = QGroupBox("What to locate")
        form = QFormLayout(box)
        self.source = QComboBox()
        form.addRow("Picks", self.source)
        self.source_note = hint("")
        form.addRow("", self.source_note)
        self.source.activated.connect(self._source_chosen)
        self.p_min = dspin(0.0, 0.99, 0.5, 0.05)
        form.addRow("Minimum confidence", self.p_min)
        form.addRow("", hint("Picks below this confidence are left out, so PyOcto sees thousands of picks, not hundreds of thousands."))
        self.stations_note = QLabel("")
        self.stations_note.setWordWrap(True)
        form.addRow("Stations", self.stations_note)
        ll.addWidget(box)

        vbox = QGroupBox("Velocity model")
        vl = QVBoxLayout(vbox)
        self.preset = QComboBox()
        self.preset.addItems(list(VELOCITY_PRESETS))
        self.preset.addItem("Custom")
        vl.addWidget(self.preset)
        self.preset_note = hint("")
        vl.addWidget(self.preset_note)
        self.vtable = QTableWidget(0, 3)
        self.vtable.setHorizontalHeaderLabels(["Top of layer (km)", "Vp (km/s)", "Vs (km/s)"])
        self.vtable.verticalHeader().setVisible(False)
        self.vtable.setMinimumHeight(200)
        self.vtable.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        vl.addWidget(self.vtable)
        row = QHBoxLayout()
        for text, slot in (("Add layer", self._add_layer), ("Remove layer", self._remove_layer),
                           ("Load from file...", self._load_model)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        vl.addLayout(row)
        self.scale = dspin(0.5, 1.5, 1.0, 0.01, 3)
        sl = QHBoxLayout()
        sl.addWidget(QLabel("Scale all velocities by"))
        sl.addWidget(self.scale)
        sl.addStretch(1)
        vl.addLayout(sl)
        self.model_problems = QLabel("")
        self.model_problems.setStyleSheet("color: #A61B1B")
        self.model_problems.setWordWrap(True)
        vl.addWidget(self.model_problems)
        ll.addWidget(vbox)

        abox = QGroupBox("Search and rules")
        af = QFormLayout(abox)
        self.lat_half = dspin(0.0, 20, 0.0, 0.5, 2, " degrees")
        self.lon_half = dspin(0.0, 20, 0.0, 0.5, 2, " degrees")
        self.zmax = dspin(5, 700, 120, 5, 0, " km")
        self.tbefore = dspin(10, 1200, 300, 10, 0, " s")
        self.n_picks = ispin(3, 100, 8)
        self.n_p = ispin(0, 50, 3)
        self.n_s = ispin(0, 50, 3)
        self.n_ps = ispin(0, 50, 3)
        self.local_r = dspin(0, 500, 0, 5, 1, " km")
        for w in (self.lat_half, self.lon_half, self.local_r):
            w.setSpecialValueText("derived")
        self.fixed_z = dspin(0, 100, 10, 1, 1, " km")
        self.reg_max = dspin(0, 5000, 0, 10, 0, " km")      # 0 shows "derived", like the area boxes
        self.reg_max.setSpecialValueText("derived")
        self.cap = ispin(1000, 1000000, 40000)
        for label, w in (("Area, latitude either side", self.lat_half), ("Area, longitude either side", self.lon_half),
                         ("Maximum depth", self.zmax), ("Time before first pick", self.tbefore),
                         ("Minimum picks", self.n_picks), ("Minimum P picks", self.n_p),
                         ("Minimum S picks", self.n_s), ("Stations with P and S", self.n_ps),
                         ("Local within", self.local_r), ("Regional depth fixed at", self.fixed_z),
                         ("Regional up to", self.reg_max), ("Picks per month, at most", self.cap)):
            af.addRow(label, w)
        ll.addWidget(abox)
        row = QHBoxLayout()
        self.scale_btn = QPushButton("Choose the scale")
        self.scale_btn.setToolTip("Locate the first month with the model scaled by 0.92 to "
                                  "1.08 and keep the scale with the lowest mean residual.")
        self.scale_btn.clicked.connect(self.start_scale)
        self.run_btn = QPushButton("Locate")
        self.run_btn.clicked.connect(self.start)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.main.stop_worker)
        for b in (self.scale_btn, self.run_btn, self.stop_btn):
            row.addWidget(b)
        row.addStretch(1)
        ll.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(10)
        self.progress_text = QLabel("")
        self.progress_text.setWordWrap(True)
        ll.addWidget(self.progress)
        ll.addWidget(self.progress_text)
        scroll.setWidget(left)
        split.addWidget(scroll)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.summary = QLabel("Nothing located yet.")
        f = self.summary.font()
        f.setPointSizeF(f.pointSizeF() * 1.2)
        f.setBold(True)
        self.summary.setFont(f)
        self.summary.setWordWrap(True)
        rl.addWidget(self.summary)
        self.tabs = QTabWidget()
        self.map = FigurePane()
        self.tabs.addTab(self.map, "Map and depth")
        self.scale_table = QTableWidget()
        self.scale_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.scale_table.verticalHeader().setVisible(False)
        self.tabs.addTab(self.scale_table, "Model scale")
        rl.addWidget(self.tabs, 1)
        split.addWidget(right)
        split.setSizes([560, 860])
        lay.addWidget(split, 1)

        self.preset.currentTextChanged.connect(self._preset)
        self.vtable.itemChanged.connect(self._model_edited)
        for w in (self.p_min, self.scale, self.lat_half, self.lon_half, self.zmax, self.tbefore,
                  self.local_r, self.fixed_z, self.reg_max):
            w.valueChanged.connect(self._edited)
        for w in (self.n_picks, self.n_p, self.n_s, self.n_ps, self.cap):
            w.valueChanged.connect(self._edited)
        self.source.currentIndexChanged.connect(self._edited)

    # -------------------------------------------------------------- context

    def set_context(self, project, stations):
        if project is not self.project:
            self.settings = LocateSettings.from_json(project.settings.get("locate"))
        self.project, self.stations = project, stations
        self.refresh()

    def _source_chosen(self, _index):
        """The user picked from the list: keep their choice from now on."""
        self.settings.source_by_user = True
        self.source_note.setText("")
        self._edited()

    def refresh(self):
        if self.project is None:
            return
        self._filling = True
        s = self.settings
        self.source.clear()
        for label, src in sources(self.project):
            self.source.addItem(label, src)
        i = self.source.findData(s.source)
        if i >= 0 and s.source_by_user:
            self.source.setCurrentIndex(i)
            self.source_note.setText("")
        else:
            src, why = best_picker(self.project)
            j = self.source.findData(src) if src else -1
            if j >= 0:
                self.source.setCurrentIndex(j)
                s.source = src
            self.source_note.setText(why)
        i = self.method.findData(s.method)
        self.method.setCurrentIndex(max(i, 0))
        self._fill_catalogues()
        self.p_min.setValue(s.p_min)
        self.preset.setCurrentText(s.model_name if s.model_name in VELOCITY_PRESETS else "Custom")
        self._fill_model(s.model)
        self.scale.setValue(s.scale)
        for w, v in ((self.lat_half, s.lat_half), (self.lon_half, s.lon_half), (self.zmax, s.zmax),
                     (self.tbefore, s.time_before), (self.n_picks, s.n_picks), (self.n_p, s.n_p_picks),
                     (self.n_s, s.n_s_picks), (self.n_ps, s.n_p_and_s_picks), (self.local_r, s.local_radius_km),
                     (self.fixed_z, s.regional_fixed_depth_km), (self.reg_max, s.regional_max_km),
                     (self.cap, s.max_per_month)):
            w.setValue(v)
        self.preset_note.setText(VELOCITY_PRESETS.get(s.model_name, {}).get("note", "Your own model."))
        n = 0 if self.stations is None else int(np.isfinite(self.stations["lat"]).sum())
        self.stations_note.setText(f"{n} stations with coordinates, from the station file on the Open page."
                                   if n else "No station coordinates. Choose a station file on the Open page.")
        self.stations_note.setStyleSheet("" if n >= 3 else "color: #A61B1B")
        self._filling = False
        self._edited()
        self.show_results()

    def _fill_model(self, m):
        was_filling, self._filling = self._filling, True   # put back as found, never switched off early
        self.vtable.setRowCount(len(m["depth"]))
        for i, (d, vp, vs) in enumerate(zip(m["depth"], m["vp"], m["vs"])):
            for j, v in enumerate((d, vp, vs)):
                self.vtable.setItem(i, j, QTableWidgetItem(f"{float(v):g}"))
        self._filling = was_filling

    def _read_model(self):
        out = {"depth": [], "vp": [], "vs": []}
        for i in range(self.vtable.rowCount()):
            vals = []
            for j in range(3):
                it = self.vtable.item(i, j)
                vals.append(float(it.text()) if it and it.text().strip() else float("nan"))
            for k, v in zip(("depth", "vp", "vs"), vals):
                out[k].append(v)
        return out

    def _preset(self, name):
        if self._filling or name == "Custom":
            return
        self.settings.model_name = name
        self.settings.model = preset_table(name)
        self._fill_model(self.settings.model)
        self.preset_note.setText(VELOCITY_PRESETS[name]["note"])
        self._edited()

    def _model_edited(self, *_):
        if self._filling:
            return
        was_filling, self._filling = self._filling, True   # put back as found, never switched off early
        self.preset.setCurrentText("Custom")
        self._filling = was_filling
        self.settings.model_name = "Custom"
        self.preset_note.setText("Your own model.")
        self._edited()

    def _add_layer(self):
        r = self.vtable.rowCount()
        self.vtable.insertRow(r)
        self._model_edited()

    def _remove_layer(self):
        r = self.vtable.currentRow()
        if r >= 0:
            self.vtable.removeRow(r)
            self._model_edited()

    def _load_model(self):
        path, _ = QFileDialog.getOpenFileName(self, "A velocity model: depth, Vp and Vs per line",
                                              str(self.project.data_dir.parent), "Text (*.txt *.csv *.dat *.mod);;All (*)")
        if not path:
            return
        try:
            m = read_model_file(path)
        except Exception as exc:
            QMessageBox.warning(self, "Could not read the model", str(exc))
            return
        self._fill_model(m)
        self._model_edited()
        self.preset_note.setText(f"From {os.path.basename(path)}. Where a line has no Vs, Vs = Vp / 1.73.")

    def _edited(self, *_):
        if self._filling or self.project is None:
            return
        s = self.settings
        s.source = self.source.currentData() or ""
        s.p_min, s.scale = self.p_min.value(), self.scale.value()
        s.model = self._read_model()
        s.lat_half, s.lon_half, s.zmax = self.lat_half.value(), self.lon_half.value(), self.zmax.value()
        s.time_before = self.tbefore.value()
        s.n_picks, s.n_p_picks, s.n_s_picks, s.n_p_and_s_picks = (self.n_picks.value(), self.n_p.value(),
                                                                   self.n_s.value(), self.n_ps.value())
        s.local_radius_km, s.regional_fixed_depth_km = self.local_r.value(), self.fixed_z.value()
        s.regional_max_km, s.max_per_month = self.reg_max.value(), self.cap.value()
        from ..locate import area_problems
        problems = check_model(s) + area_problems(self.stations, s)
        self.model_problems.setText(" ".join(problems))
        self.project.settings["locate"] = s.to_json()
        self.project.save()
        ok = (not problems and bool(s.source) and self.stations is not None
              and int(np.isfinite(self.stations["lat"]).sum()) >= 3 and not self.main.busy())
        self.run_btn.setEnabled(ok)
        self.scale_btn.setEnabled(ok)

    # -------------------------------------------------------------- run

    def _run(self, job, done):
        worker = workers.TaskWorker(job)
        worker.progress.connect(self._on_progress)
        self.progress.setRange(0, 0)
        self.run_btn.setEnabled(False)
        self.scale_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.main.run_worker(worker, done, self._failed)

    def _ready(self):
        if self.stations is None or int(np.isfinite(self.stations["lat"]).sum()) < 3:
            QMessageBox.information(self, "Station coordinates needed", "PyOcto needs coordinates for at least "
                                    "three stations. Choose a station file on the Open page.")
            return False
        if not self.settings.source:
            QMessageBox.information(self, "Nothing to locate", "Pick in Stage 3 first.")
            return False
        return not self.main.busy()

    def start(self):
        if not self._ready():
            return
        self._edited()
        p, st, s = self.project, self.stations.copy(), LocateSettings.from_json(self.settings.to_json())
        self._run(lambda progress, stop: locate(p, st, s, progress, stop), self._finished)

    def start_scale(self):
        if not self._ready():
            return
        self._edited()
        p, st, s = self.project, self.stations.copy(), LocateSettings.from_json(self.settings.to_json())
        self._run(lambda progress, stop: choose_scale(p, st, s, progress=progress, stop=stop), self._scaled)

    def _on_progress(self, text):
        self.progress_text.setText(str(text))

    def _end(self):
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        self.stop_btn.setEnabled(False)
        self._edited()

    def _finished(self, r):
        self._end()
        notes = (" " + "; ".join(r["notes"])) if r["notes"] else ""
        miss = (f" Picks on {len(r['missing'])} stations without coordinates were left out: "
                f"{', '.join(r['missing'][:12])}.") if r["missing"] else ""
        if not len(r["events"]):
            s = self.settings
            self.progress_text.setText(
                f"No events met PyOcto's rules: at least {s.n_picks} picks, {s.n_p_picks} P, {s.n_s_picks} S and "
                f"{s.n_p_and_s_picks} stations with both, from {r['picks_used']:,} picks at confidence "
                f"{s.p_min:g} or more. A sparse network or a strict confidence cut usually explains it; try "
                f"another picker, a lower minimum confidence, or days when more stations recorded.{miss}")
        else:
            self.progress_text.setText(f"Done. {r['picks_used']:,} picks used, mean pick residual "
                                       f"{r['mean_residual']:.3f} s.{notes}{miss}")
        self.show_results()
        self.main.catalogues_changed()

    def _scaled(self, result):
        self._end()
        table, best, months = result
        fill_table(self.scale_table, table.to_dict("records"),
                   [("scale", "Scale", "{:.2f}"), ("events", "Events", "{:,.0f}"), ("picks", "Picks used", "{:,.0f}"),
                    ("mean_residual", "Mean residual (s)", "{:.3f}")])
        self.tabs.setCurrentIndex(1)
        if best is not None:
            row = table[table["scale"] == best].iloc[0]
            n_ev = int(row["events"])
            edge = best in (table["scale"].min(), table["scale"].max())
            if n_ev < 10 or edge:
                why = []
                if n_ev < 10:
                    why.append(f"it rests on {n_ev} event{'s' if n_ev != 1 else ''}, too few to choose a model by")
                if edge:
                    why.append(f"{best:.2f} is the edge of the range tried, so the best scale may lie beyond it")
                self.progress_text.setText(f"Lowest mean residual at {best:.2f} on {', '.join(months)}, but the scale "
                                           f"was left at {self.settings.scale:g}: " + "; and ".join(why) + ". Set it "
                                           "by hand if you have reason to, or try again on more data.")
            else:
                new = round(best * self.settings.scale, 3)
                self.scale.setValue(new)
                self.progress_text.setText(f"Lowest mean residual at {best:.2f} on {', '.join(months)}, from {n_ev} "
                                           f"events; the scale is now {new:g}. Press Locate to use it for every "
                                           f"month.")
        else:
            self.progress_text.setText("No events were located with any scale; check the picks and settings.")

    def _failed(self, text):
        self._end()
        show_error(self, "PyOcto failed", text, self.main.folders())

    # -------------------------------------------------------------- results

    def _method_chosen(self, *_):
        key = self.method.currentData()
        self.method_note.setText(dict(NOTES).get(key, ""))
        self.pyocto_panel.setVisible(key == "pyocto")
        self.positions_panel.setVisible(key == "positions")
        self.files_panel.setVisible(key == "lotos")
        self.export_box.setVisible(key == "export")
        if key == "export" and self.project is not None:
            if self.export_widget is not None:
                self.export_widget.setParent(None)
            from .export_dialog import ExportPanel
            self.export_widget = ExportPanel(self.main)
            self.export_lay.addWidget(self.export_widget)
        if not self._filling:
            # Only the method is saved: choosing it never touches the velocity model the Events page shares.
            self.settings.method = key
            if self.project is not None:
                self.project.settings["locate"] = {**(self.project.settings.get("locate") or {}), "method": key}
                self.project.save()
            self.show_results()

    def _catalogue_dir(self):
        return self.project.dir / "05_catalogue" / "catalogues"

    def _fill_catalogues(self):
        """The catalogues written by Build events, for the positions and the file list."""
        keep = self.pos_cat.currentText()
        self.pos_cat.blockSignals(True)
        self.pos_cat.clear()
        d = self._catalogue_dir() if self.project is not None else None
        names = sorted(x.name for x in d.glob("*") if x.is_dir()) if d is not None and d.exists() else []
        self.pos_cat.addItems(names)
        if keep in names:
            self.pos_cat.setCurrentText(keep)
        self.pos_cat.blockSignals(False)
        lines = []
        for n in names:
            files = sorted(f.name for f in (d / n).glob("*.dat"))
            try:
                count = len(pd.read_csv(d / n / f"events_{n}.csv", usecols=["event_id"]))
            except (OSError, ValueError):
                count = 0
            lines.append(f"<b>{n}</b>: {count:,} events; " + ", ".join(files))
        self.files_text.setText(("Written by Build events, one folder per catalogue, in " + str(d) + ":<br>" +
                                 "<br>".join(lines)) if lines else "No catalogue yet: build the events first.")

    def _show_catalogue_folder(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        if self.project is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._catalogue_dir())))

    def show_positions(self):
        """The positions the hypocentre check gave each event when the events were built: read, never written."""
        name = self.pos_cat.currentText()
        if not name:
            self.summary.setText("No catalogue yet.")
            self.map.blank("Build the events first.")
            return
        ev = pd.read_csv(self._catalogue_dir() / name / f"events_{name}.csv", dtype={"event_id": str})
        if "hypo_lat" not in ev:
            self.summary.setText(f"{name}: no positions.")
            self.map.blank("No hypocentre check in this catalogue (switched off, or built by an earlier version): "
                           "build the events again with the check on for positions.")
            return
        if "hypo_check" in ev and len(ev) and ev["hypo_check"].fillna("").str.startswith("not run").all():
            self.summary.setText(f"{name}: no positions.")
            self.map.blank("The hypocentre check was switched off for this catalogue: build the events again with "
                           "it on for positions.")
            return
        has = ev[ev["hypo_lat"].notna()]
        fits = has["hypo_check"].fillna("").str.startswith("consistent") if "hypo_check" in has else has["hypo_lat"].notna()
        self.summary.setText(f"{name}: {len(has):,} of {len(ev):,} events have a position; {int(fits.sum()):,} fit "
                             f"one source.")
        fig = self.map.figure
        fig.clear()
        ax, ax2 = fig.subplots(1, 2, gridspec_kw={"width_ratios": [1.3, 1]})
        for sub, colour, label in ((has[~fits], "#B8C0C8", f"fit no single source ({int((~fits).sum()):,})"),
                                   (has[fits], TYPE_COLOURS["local"], f"fit one source ({int(fits.sum()):,})")):
            if len(sub):
                ax.scatter(sub["hypo_lon"], sub["hypo_lat"], s=16, c=colour, edgecolors="none", label=label)
                ax2.scatter(sub["hypo_lon"], sub["hypo_depth_km"], s=16, c=colour, edgecolors="none")
        if self.stations is not None:
            ok = self.stations[np.isfinite(self.stations["lat"])]
            ax.scatter(ok["lon"], ok["lat"], marker="^", s=40, c="#1D2730", label="stations")
        ax.set_xlabel("Longitude", fontsize=8)
        ax.set_ylabel("Latitude", fontsize=8)
        ax.legend(fontsize=7, loc="best")
        lat_m = float(np.nanmedian(has["hypo_lat"])) if len(has) else 0
        ax.set_aspect(1 / max(np.cos(np.radians(lat_m)), 0.05), adjustable="datalim")
        ax2.invert_yaxis()
        ax2.set_xlabel("Longitude", fontsize=8)
        ax2.set_ylabel("Depth (km)", fontsize=8)
        for a in (ax, ax2):
            style_axes(a)
        fig.tight_layout()
        self.map.canvas.draw_idle()
        self.map.note.setText("Grid-search positions from the hypocentre check, in the Events page's velocity model: "
                              "suited to maps and to finding outliers; not final locations.")
        self.map.note.setStyleSheet(MUTED)

    def show_results(self):
        if self.project is None:
            return
        key = self.method.currentData()
        if key == "positions":
            return self.show_positions()
        if key in ("lotos", "export"):
            self.summary.setText("These programs run outside the app." if key == "lotos" else
                                 "Choose what to export, then press Export.")
            self.map.blank("Nothing to draw for this method.")
            return
        files = sorted(glob.glob(str(self.project.dir / "04_located" / "events_PYOCTO_*_located.csv")),
                       key=os.path.getmtime, reverse=True)
        if not files:
            self.summary.setText("Nothing located yet.")
            self.map.blank("Locate to see the events here.")
            return
        ev = pd.read_csv(files[0])
        label = os.path.basename(files[0])[len("events_PYOCTO_"):-len("_located.csv")]
        counts = ev["class"].value_counts().to_dict() if "class" in ev else {}
        self.summary.setText(f"{label}: {len(ev):,} located events, " +
                             ", ".join(f"{v:,} {k}" for k, v in counts.items()))
        fig = self.map.figure
        fig.clear()
        ax, ax2 = fig.subplots(1, 2, gridspec_kw={"width_ratios": [1.3, 1]})
        for t in ("far", "regional", "intermediate", "local"):
            sub = ev[ev["class"] == t] if "class" in ev else ev.iloc[:0]
            if len(sub):
                ax.scatter(sub["longitude"], sub["latitude"], s=10 if t != "local" else 22,
                           c=TYPE_COLOURS.get(t, "#555"), alpha=0.75, label=f"{t} ({len(sub):,})",
                           edgecolors="none")
        if self.stations is not None:
            ok = self.stations[np.isfinite(self.stations["lat"])]
            ax.scatter(ok["lon"], ok["lat"], marker="^", s=40, c="#1D2730", label="stations")
        ax.set_xlabel("Longitude", fontsize=8)
        ax.set_ylabel("Latitude", fontsize=8)
        ax.legend(fontsize=7, loc="best")
        lat_m = float(np.nanmedian(ev["latitude"])) if len(ev) else 0
        ax.set_aspect(1 / max(np.cos(np.radians(lat_m)), 0.05), adjustable="datalim")
        style_axes(ax)
        loc = ev[ev["class"] == "local"] if "class" in ev else ev
        if len(loc):
            ax2.scatter(loc["dist_km"], loc["depth"], s=18, c=TYPE_COLOURS["local"], edgecolors="none")
            ax2.invert_yaxis()
        ax2.set_xlabel("Distance from the network (km)", fontsize=8)
        ax2.set_ylabel("Depth (km)", fontsize=8)
        ax2.set_title("Local events, solved depth", fontsize=9, color="#6B7680", loc="left")
        style_axes(ax2)
        fig.tight_layout()
        self.map.canvas.draw_idle()
        self.map.note.setText("Regional events are drawn at their epicentres; their depth is fixed, so they are "
                              "left out of the depth section.")
        self.map.note.setStyleSheet(MUTED)
