"""Stage 4, Events: picks into events with the notebooks' associator."""

import glob
import os

import numpy as np
import pandas as pd
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QProgressBar, QPushButton, QScrollArea, QSpinBox, QSplitter,
                               QTableWidget,
                               QVBoxLayout, QWidget)
from PySide6.QtCore import Qt

from ..associate import (CLASS_PRESETS, AssocSettings, chance_test, coords_from, load_picks,
                         read_catalogue, run_all)
from . import workers
from .common import MUTED, FigurePane, dspin, fill_table, hint, ispin, style_axes, TYPE_COLOURS, show_error


def pick_runs(project):
    """[(label, path to all_picks.csv)] for every pick run on disk, newest first (combined runs refreshed first)."""
    from ..picking import refresh_combined
    refresh_combined(project)
    out = []
    for f in sorted(glob.glob(str(project.dir / "02_picks" / "*" / "all_picks.csv")),
                    key=os.path.getmtime, reverse=True):
        out.append((os.path.basename(os.path.dirname(f)), f))
    return out


class EventsPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.main = window
        self.project = None
        self.settings = AssocSettings()
        self.coords = {}
        self.stations_df = None
        self._filling = False
        self._build()

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 8)
        self.header = hint("")
        lay.addWidget(self.header)
        split = QSplitter(Qt.Horizontal)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 8, 0)
        def section(title, add=True):
            g = QGroupBox(title)
            f = QFormLayout(g)
            if add:
                ll.addWidget(g)
            return g, f

        # 1 Picks
        _, form = section("1  Picks")
        self.source = QComboBox()
        self.combine_btn = QPushButton("Combine runs...")
        self.combine_btn.setToolTip("Pickers from several finished runs together, without picking again")
        self.combine_btn.clicked.connect(self.combine_runs)
        srow = QHBoxLayout()
        srow.addWidget(self.source, 1)
        srow.addWidget(self.combine_btn)
        form.addRow("Picks", srow)
        self.picker_row = QWidget()
        self.picker_lay = QHBoxLayout(self.picker_row)
        self.picker_lay.setContentsMargins(0, 0, 0, 0)
        self.picker_boxes = {}
        form.addRow("Build events for", self.picker_row)
        from PySide6.QtWidgets import QListWidget
        self.station_list = QListWidget()
        self.station_list.setMaximumHeight(110)
        self.station_list.setFlow(QListWidget.LeftToRight)
        self.station_list.setWrapping(True)
        self.station_list.itemChanged.connect(self._edited)
        self.station_note = QLabel("")
        self.station_note.setWordWrap(True)
        form.addRow("Stations in the events", self.station_list)
        form.addRow("", self.station_note)
        self.dedup = dspin(0, 10, 1.0, 0.1, 1, " s")
        self.mode = QComboBox()
        self.mode.addItem("From the station geometry", "array")
        self.mode.addItem("Fixed", "fixed")
        self.coinc = dspin(1, 120, 15.0, 1, 1, " s")
        self.model = QComboBox()
        self.model_btn = QPushButton("Load a model file...")
        self.vp_rep = dspin(0, 9, 0.0, 0.05, 2, " km/s")
        self.vs_rep = dspin(0, 6, 0.0, 0.05, 2, " km/s")
        for w in (self.vp_rep, self.vs_rep):
            w.setSpecialValueText("from the model")
        self.pairwise = QCheckBox("Enforce the P limit while grouping (otherwise flag only)")
        self.geometry_note = QLabel("")
        self.geometry_note.setWordWrap(True)
        self.swin = dspin(0, 600, 0.0, 1, 1, " s")
        self.swin.setSpecialValueText("derived")
        self.min_sta = ispin(2, 50, 3)
        self.min_ph = ispin(2, 100, 3)
        self.min_s = ispin(0, 50, 1)
        # 2 Velocity model
        _, form = section("2  Velocity model")
        mrow = QHBoxLayout()
        mrow.addWidget(self.model, 1)
        mrow.addWidget(self.model_btn)
        form.addRow("Velocity model", mrow)
        form.addRow("Representative Vp", self.vp_rep)
        form.addRow("Representative Vs", self.vs_rep)
        self.rep_depth = dspin(0, 200, 0.0, 1, 1, " km")
        self.rep_depth.setSpecialValueText("the whole crust")
        form.addRow("Average the crust down to", self.rep_depth)
        form.addRow("", hint("Representative velocities turn S minus P into distance and widen the S search. Averaging "
                             "the whole crust suits deep or regional events; shallow local events sample only the top "
                             "few kilometres, so give that depth, or state the velocities."))
        # 3 Grouping
        _, form = section("3  Grouping picks into events")
        form.addRow("Merge duplicates within", self.dedup)
        form.addRow("Event window", self.mode)
        form.addRow("Fixed window", self.coinc)
        form.addRow("", self.pairwise)
        self.sp_test = QCheckBox("Drop an S pick whose S minus P no single source could give")
        form.addRow("", self.sp_test)
        self.sp_mode = QComboBox()
        self.sp_mode.addItem("Constant Vp/Vs: d x (1/slowest S - 1/fastest P)", "ratio")
        self.sp_mode.addItem("Any velocity structure: d x (1/slowest S + 1/slowest P)", "strict")
        form.addRow("S minus P limit", self.sp_mode)
        form.addRow("", self.geometry_note)
        form.addRow("", hint("Two stations d km apart see one earthquake's P at most d / slowest P speed "
                             "apart, wherever it is. The furthest pair sets the window. With the pair check, a "
                             "pick no single source could explain is left to start the next event, so two "
                             "earthquakes inside one window are split."))
        form.addRow("Look for S up to", self.swin)
        form.addRow("", hint("Derived unless a value is typed: the largest class boundary plus the most S minus P "
                             "can vary across the array, plus the S minus P margin. See the lines above."))
        form.addRow("Minimum stations", self.min_sta)
        form.addRow("Minimum picks", self.min_ph)
        form.addRow("Minimum S picks", self.min_s)
        self.preset = QComboBox()
        self.preset.addItems(list(CLASS_PRESETS))
        self.preset.addItem("Custom")
        form.addRow("Event types", self.preset)
        self.classes = QLineEdit()
        form.addRow("", self.classes)
        form.addRow("", hint("Name and upper S minus P limit in seconds, the last with no limit, e.g. "
                             "local 5, regional 25, far"))
        # 5 Catalogues to write: each in its own box, ticked in its title (placed after the checks, below)
        self.each_box, ef = section("5  Catalogues to write", add=False)
        ef.addRow("", hint("Each picker ticked under Build events for gets its own catalogue, always. The boxes "
                           "below add more; each is written only when its title is ticked."))
        self.write_hq, hf = section("High-quality subset (HQ)", add=False)
        self.hq_types = QLineEdit()
        self.hq_sta = ispin(2, 50, 4)
        self.hq_ph = ispin(2, 100, 5)
        self.hq_pairs = ispin(0, 50, 3)
        self.hq_pconf = dspin(0.0, 1.0, 0.5, 0.05, 2)
        self.hq_geo = QCheckBox("HQ events must pass both geometric limits")
        hf.addRow("Types", self.hq_types)
        hf.addRow("Minimum stations", self.hq_sta)
        hf.addRow("Minimum picks", self.hq_ph)
        hf.addRow("Stations with P and S", self.hq_pairs)
        hf.addRow("Mean P confidence", self.hq_pconf)
        hf.addRow("", self.hq_geo)
        self.write_cons, cf = section("Consensus: arrivals that pickers agree on", add=False)
        self.cons_row = QWidget()
        self.cons_lay = QHBoxLayout(self.cons_row)
        self.cons_lay.setContentsMargins(0, 0, 0, 0)
        self.cons_boxes = {}
        self.cons_min = QSpinBox()
        self.cons_min.setRange(2, 2)
        self.cons_min.setPrefix("confirmed by at least ")
        self.cons_min.valueChanged.connect(self._edited)
        self.match = dspin(0.1, 10, 2.0, 0.1, 1, " s")
        cf.addRow("Pickers", self.cons_row)
        cf.addRow("", self.cons_min)
        cf.addRow("Agree within", self.match)
        self.more_cons, self.add_cons_btn, self.del_cons_btn = self._more_row(cf, "Add this consensus",
                                                                              self._add_cons, self._del_cons)
        cf.addRow("", hint("A pick goes into the consensus when at least that many of the ticked pickers have a pick "
                           "at the same station and phase within the matching tolerance; its time comes from the "
                           "first ticked picker, in the order shown, that has it."))
        self.write_merged, mf = section("Merge: every arrival any ticked picker saw, once", add=False)
        self.merge_row = QWidget()
        self.merge_lay = QHBoxLayout(self.merge_row)
        self.merge_lay.setContentsMargins(0, 0, 0, 0)
        self.merge_boxes = {}
        self.merge_rule = QComboBox()
        self.merge_rule.addItem("Measured accuracy first, then the higher confidence", "accuracy")
        self.merge_rule.addItem("The higher confidence only", "confidence")
        self.merge_rule.currentIndexChanged.connect(self._edited)
        mf.addRow("Pickers", self.merge_row)
        mf.addRow("Rule", self.merge_rule)
        self.more_merges, self.add_merge_btn, self.del_merge_btn = self._more_row(mf, "Add this merge",
                                                                                  self._add_merge, self._del_merge)
        mf.addRow("", hint("Every arrival any ticked picker saw, each once, merged before grouping, so events are "
                           "seen on more stations; false picks of every picker come too, so compare it with each "
                           "picker and with the chance test. Two picks of one station and phase within Merge "
                           "duplicates within are one arrival; the pick kept is from the pickers measured against "
                           "manual picks first, the more accurate first, then the higher confidence. Each kept pick's "
                           "picker is recorded in merge_sources.csv."))
        for g in (self.write_hq, self.write_cons, self.write_merged):
            g.setCheckable(True)
            g.toggled.connect(self._edited)
            ef.addRow(g)

        gbox = QGroupBox("4  Checks on every event")
        gl = QFormLayout(gbox)
        self.e_p = dspin(0, 5, 0.47, 0.01, 2, " s")
        self.e_sp = dspin(0, 10, 1.51, 0.01, 2, " s")
        gl.addRow("Margin, P limit", self.e_p)
        gl.addRow("Margin, S minus P limit", self.e_sp)
        self.pm_label = hint("")
        self.pm_clear = QPushButton("Use these margins for every picker")
        self.pm_clear.clicked.connect(self._clear_picker_margins)
        gl.addRow("", self.pm_label)
        gl.addRow("", self.pm_clear)
        self.arr_min = ispin(4, 50, 4)
        self.arr_conf = dspin(0.5, 0.999, 0.99, 0.01, 3)
        self.arr_ratio = dspin(0.01, 1.0, 0.125, 0.005, 3)
        self.moho = dspin(5.0, 9.0, 7.6, 0.1, 2, " km/s")
        gl.addRow("Array check: stations at least", self.arr_min)
        gl.addRow("Array check: confidence", self.arr_conf)
        gl.addRow("Array check: too near when a/(8D) is above", self.arr_ratio)
        gl.addRow("Search sources down to the first layer at", self.moho)
        self.wad_min = ispin(3, 50, 3)
        self.wad_conf = dspin(0.5, 0.999, 0.99, 0.01, 3)
        self.wad_margin = dspin(0.0, 1.0, 0.0, 0.01, 2)
        gl.addRow("Wadati check: stations with P and S at least", self.wad_min)
        gl.addRow("Wadati check: confidence", self.wad_conf)
        gl.addRow("Wadati check: Vp/Vs margin either side of the model", self.wad_margin)
        self.hypo_mode = QComboBox()
        self.hypo_mode.addItem("Flag events that no single source fits", "flag")
        self.hypo_mode.addItem("Remove events that no single source fits, and misfitting picks", "remove")
        self.hypo_mode.addItem("Off: not run", "off")
        self.hypo_conf = dspin(0.5, 0.999, 0.99, 0.01, 3)
        gl.addRow("Hypocentre check", self.hypo_mode)
        gl.addRow("Hypocentre check: confidence", self.hypo_conf)
        gl.addRow("", hint("The Wadati check fits S minus P against P time for each event: one source in constant "
                           "Vp/Vs gives a straight line whose slope is Vp/Vs - 1 and which meets zero at the origin "
                           "time. Picks grouped by chance have no reason to line up. Needs no location."))
        gl.addRow("", hint("The array check fits a plane wave to each event's P picks and compares its apparent velocity "
                           "with the model's first P from the distance S minus P implies. Curvature across the recording "
                           "stations is added to the scatter it allows; 0.125 means the source must be at least one "
                           "recorded width away. Stated choices, shown in the run card."))
        gl.addRow("", hint("For any two stations d km apart: their P picks differ by at most d / slowest P speed + "
                           "margin, and their S minus P times by at most the S minus P limit chosen below + margin. "
                           "Speeds come from the velocity model (slowest P is set above). The margins start at 0.47 and "
                           "1.51 s, from a comparison with manual picks on another network; measure your own with "
                           "Project > Compare with manual picks. The run card states where they came from."))
        ll.addWidget(gbox)
        ll.addWidget(self.each_box)
        # Optional feature: station terms. Hidden, and never applied, unless switched on.
        self.terms_box = QGroupBox("Station terms (optional feature)")
        tl = QFormLayout(self.terms_box)
        trow = QHBoxLayout()
        self.terms_path = QLineEdit()
        self.terms_path.setReadOnly(True)
        self.terms_path.setPlaceholderText("none: picks are used as observed")
        tb = QPushButton("Choose...")
        tb.clicked.connect(self._choose_terms)
        tc = QPushButton("Clear")
        tc.clicked.connect(lambda: self._set_terms(""))
        for w in (self.terms_path, tb, tc):
            trow.addWidget(w)
        tw = QWidget()
        trow.setContentsMargins(0, 0, 0, 0)
        tw.setLayout(trow)
        tl.addRow("station_terms.csv", tw)
        tl.addRow("", hint("From Project > Station terms and velocity model. Only significant terms are applied; grouping "
                           "and the checks use corrected times, the catalogue files keep the observed times."))
        ll.addWidget(self.terms_box)
        self.apply_features()
        self.blocks = QCheckBox("Also write the blocks version of each file (a blank row between events)")
        ll.addWidget(self.blocks)
        cbox = QGroupBox("Are they more than chance?")
        cl = QFormLayout(cbox)
        self.chance_model = QComboBox()
        cl.addRow("Picks of", self.chance_model)
        self.chance_btn = QPushButton("Run the chance test")
        self.chance_btn.clicked.connect(self.start_chance)
        cl.addRow("", self.chance_btn)
        self.chance_text = QLabel("")
        self.chance_text.setWordWrap(True)
        cl.addRow("", self.chance_text)
        cl.addRow("", hint("Each station's picks are shifted by its own whole number of days, keeping the "
                           "time-of-day pattern of noise, and grouped again with the same settings, ten times. "
                           "Real earthquakes cannot survive the shift; chance coincidences can. Needs three or "
                           "more days of picks. " +
                           "It is an estimate: it undercounts false events from noise that is coherent across "
                           "stations (wind, tremor), and overcounts a little because real picks are shifted too."))
        ll.addWidget(cbox)
        vbox = QGroupBox("Check the array against located events")
        vl = QFormLayout(vbox)
        self.val_model = QComboBox()
        vl.addRow("Events of", self.val_model)
        self.val_btn = QPushButton("Choose a catalogue of located events...")
        self.val_btn.clicked.connect(self.start_validation)
        vl.addRow("", self.val_btn)
        self.val_text = QLabel("")
        self.val_text.setWordWrap(True)
        vl.addRow("", self.val_text)
        vl.addRow("", hint("A CSV with origin time, latitude, longitude and depth, for example a regional catalogue. Each "
                           "located event is matched to one of these by its predicted first arrival; the direction and "
                           "apparent velocity it should have had are compared with the plane fit. If genuine located "
                           "events fail the array check, the check is wrong."))
        ll.addWidget(vbox)
        row = QHBoxLayout()
        self.run_btn = QPushButton("Build events")
        self.run_btn.clicked.connect(self.start)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.main.stop_worker)
        row.addWidget(self.run_btn)
        row.addWidget(self.stop_btn)
        row.addStretch(1)
        ll.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(10)
        self.progress_text = QLabel("")
        self.progress_text.setWordWrap(True)
        ll.addWidget(self.progress)
        ll.addWidget(self.progress_text)
        ll.addStretch(1)
        scroll.setWidget(left)
        split.addWidget(scroll)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.checks_text = QLabel("")
        self.checks_text.setWordWrap(True)
        self.summary = QLabel("No events built yet.")
        f = self.summary.font()
        f.setPointSizeF(f.pointSizeF() * 1.2)
        f.setBold(True)
        self.summary.setFont(f)
        self.summary.setWordWrap(True)
        rl.addWidget(self.summary)
        rl.addWidget(self.checks_text)
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.itemSelectionChanged.connect(self._draw_sp)
        rl.addWidget(self.table, 1)
        self.sp = FigurePane(toolbar=False, figsize=(7, 3))
        rl.addWidget(self.sp, 1)
        split.addWidget(right)
        split.setSizes([520, 900])
        lay.addWidget(split, 1)

        for w in (self.dedup, self.coinc, self.swin, self.match, self.vp_rep, self.vs_rep, self.rep_depth):
            w.valueChanged.connect(self._edited)
        for w in (self.min_sta, self.min_ph, self.min_s, self.hq_sta, self.hq_ph, self.hq_pairs, self.hq_pconf,
                  self.e_p, self.e_sp, self.arr_min, self.arr_conf, self.arr_ratio, self.moho, self.wad_min,
                  self.wad_conf, self.wad_margin, self.hypo_conf):
            w.valueChanged.connect(self._edited)
        self.hq_geo.toggled.connect(self._edited)
        self.sp_test.toggled.connect(self._edited)
        self.sp_mode.currentIndexChanged.connect(self._edited)
        self.hypo_mode.currentIndexChanged.connect(self._edited)
        self.blocks.toggled.connect(self._edited)
        self.classes.editingFinished.connect(self._edited)
        self.model.currentIndexChanged.connect(self._model_chosen)
        self.model_btn.clicked.connect(self._load_model)
        self.mode.currentIndexChanged.connect(self._edited)
        self.pairwise.toggled.connect(self._edited)
        self.source.currentIndexChanged.connect(self._source_changed)
        self.hq_types.editingFinished.connect(self._edited)
        self.preset.currentTextChanged.connect(self._preset)

    # -------------------------------------------------------------- settings

    def set_context(self, project, stations):
        self.stations_df = stations
        if project is not self.project:
            saved = project.settings.get("events")
            self.settings = AssocSettings.from_json(saved)
            if not saved:
                self.settings.window_mode = "array"
        self.project = project
        self.coords = coords_from(stations)
        self.refresh()

    def _source_changed(self, *_):
        if self._filling:
            return
        self.chance_model.clear()
        self.val_model.clear()
        for b in self.picker_boxes.values():
            self.picker_lay.removeWidget(b)
            b.setParent(None)
        self.picker_boxes = {}
        for b in self.cons_boxes.values():
            self.cons_lay.removeWidget(b)
            b.setParent(None)
        self.cons_boxes = {}
        for b in self.merge_boxes.values():
            self.merge_lay.removeWidget(b)
            b.setParent(None)
        self.merge_boxes = {}
        path = self.source.currentData()
        if path:
            try:
                for m in sorted(pd.read_csv(path, usecols=["model"])["model"].dropna().unique()):
                    self.chance_model.addItem(m, m)
                    self.val_model.addItem(m, m)
                    cb = QCheckBox(m)
                    cb.setChecked(not self.settings.pickers or m in self.settings.pickers)
                    cb.toggled.connect(self._edited)
                    self.picker_lay.addWidget(cb)
                    self.picker_boxes[m] = cb
                    cc = QCheckBox(m)
                    cc.setChecked(self._in_consensus(m))
                    cc.toggled.connect(self._edited)
                    self.cons_lay.addWidget(cc)
                    self.cons_boxes[m] = cc
                    mc = QCheckBox(m)
                    mc.setChecked(not self.settings.merged_pickers or m in self.settings.merged_pickers)
                    mc.toggled.connect(self._edited)
                    self.merge_lay.addWidget(mc)
                    self.merge_boxes[m] = mc
            except Exception as exc:                    # say why the picker boxes are empty, never silently
                self.main.statusBar().showMessage(f"The pickers of {path} could not be read: {exc}", 15000)
        self._sync_chance_merge()
        self._fill_stations()
        self._show_more()
        self._show_geometry()

    def _sync_chance_merge(self):
        """The chance test offers the merged catalogue while Merged is ticked, for the pickers ticked to merge."""
        keep = self.chance_model.currentData()           # the user's choice survives this rebuild
        self.chance_model.blockSignals(True)
        for i in reversed(range(self.chance_model.count())):
            if str(self.chance_model.itemData(i)).startswith("MERGED_"):
                self.chance_model.removeItem(i)
        names = [m for m, b in self.merge_boxes.items() if b.isChecked()]
        if self.write_merged.isChecked() and len(names) >= 2:
            self.chance_model.addItem("Merged: " + "+".join(names), "MERGED_" + "+".join(names))
        i = self.chance_model.findData(keep)
        if i >= 0:
            self.chance_model.setCurrentIndex(i)
        self.chance_model.blockSignals(False)

    # -------------------------------------------------------------- several merges and consensus catalogues

    def _more_row(self, form, add_text, add, remove):
        from PySide6.QtWidgets import QListWidget
        lst = QListWidget()
        lst.setMaximumHeight(70)
        b_add, b_del = QPushButton(add_text), QPushButton("Remove")
        b_add.clicked.connect(add)
        b_del.clicked.connect(remove)
        row = QHBoxLayout()
        row.addWidget(b_add)
        row.addWidget(b_del)
        row.addStretch(1)
        form.addRow("Also write", lst)
        form.addRow("", row)
        form.addRow("", hint("Set the pickers above, then Add: each added combination is written as its own catalogue "
                             "as well, named by what it contains."))
        return lst, b_add, b_del

    @staticmethod
    def _cons_label(c, default_within):
        n = len(c["pickers"])
        w = float(c.get("within", default_within))
        return (f"CONSENSUS_{int(c['min'])}of{n}_{'+'.join(c['pickers'])}"
                + (f"_within{w:g}s" if w != AssocSettings().match_s else ""))

    def _show_more(self):
        from ..merge import merge_label
        self.more_merges.clear()
        for c in self.settings.extra_merges or []:
            self.more_merges.addItem(merge_label(c["pickers"], c.get("rule", "accuracy")))
        self.more_cons.clear()
        for c in self.settings.extra_consensus or []:
            self.more_cons.addItem(self._cons_label(c, self.settings.match_s))

    def _add_merge(self):
        names = [m for m, b in self.merge_boxes.items() if b.isChecked()]
        if len(names) < 2:
            return None
        c = {"pickers": names, "rule": self.merge_rule.currentData() or "accuracy"}
        if c not in (self.settings.extra_merges or []):
            self.settings.extra_merges = list(self.settings.extra_merges or []) + [c]
        self._show_more()
        self._edited()
        return c

    def _del_merge(self):
        i = self.more_merges.currentRow()
        if i >= 0:
            self.settings.extra_merges = [c for k, c in enumerate(self.settings.extra_merges) if k != i]
            self._show_more()
            self._edited()

    def _add_cons(self):
        names = [m for m, b in self.cons_boxes.items() if b.isChecked()]
        if len(names) < 2:
            return None
        c = {"pickers": names, "min": min(self.cons_min.value(), len(names)), "within": float(self.match.value())}
        if c not in (self.settings.extra_consensus or []):
            self.settings.extra_consensus = list(self.settings.extra_consensus or []) + [c]
        self._show_more()
        self._edited()
        return c

    def _del_cons(self):
        i = self.more_cons.currentRow()
        if i >= 0:
            self.settings.extra_consensus = [c for k, c in enumerate(self.settings.extra_consensus) if k != i]
            self._show_more()
            self._edited()

    # -------------------------------------------------------------- combined pick runs

    def combine_runs(self):
        """Choose finished runs to use together; the combined run then appears in Picks on every page."""
        from PySide6.QtCore import Qt as _Qt
        from PySide6.QtWidgets import QDialog, QDialogButtonBox, QListWidget, QListWidgetItem, QVBoxLayout
        from ..picking import combine_runs
        if self.project is None:
            return None
        runs = [lab for lab, _ in pick_runs(self.project) if not lab.startswith(("Combined_", "Joined_"))]
        dlg = QDialog(self)
        dlg.setWindowTitle("Combine runs")
        lay = QVBoxLayout(dlg)
        lay.addWidget(hint("Tick two or more finished runs. Their pickers are used together, without picking again; "
                           "the runs are not changed. A picker in more than one run is numbered in the later ones."))
        lst = QListWidget()
        for r in runs:
            it = QListWidgetItem(r)
            it.setFlags(it.flags() | _Qt.ItemIsUserCheckable)
            it.setCheckState(_Qt.Unchecked)
            lst.addItem(it)
        lay.addWidget(lst)
        from PySide6.QtWidgets import QComboBox as _QComboBox
        mode = _QComboBox()
        mode.addItem("A picker in several runs: keep them apart, numbered (to compare them)", False)
        mode.addItem("A picker in several runs: join them as one picker (runs covering different days)", True)
        lay.addWidget(mode)
        lay.addWidget(hint("Joining cuts every part to the highest of their thresholds, so all days are alike; a day "
                           "covered by two runs is taken from the run listed first."))
        self._combine_mode = mode
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        self._combine_dialog = dlg
        if dlg.exec() != QDialog.Accepted:
            return None
        chosen = [lst.item(i).text() for i in range(lst.count()) if lst.item(i).checkState() == _Qt.Checked]
        if len(chosen) < 2:
            self.main.statusBar().showMessage("Tick at least two runs to combine.", 10000)
            return None
        path = combine_runs(self.project, chosen, join=bool(mode.currentData()))
        self.refresh()
        i = self.source.findData(str(path))
        if i >= 0:
            self.source.setCurrentIndex(i)
        self.main.picks_changed()
        return path

    def _all_picked_stations(self):
        """Every station with picks in the chosen run (stations left out on the Prepare page were never picked)."""
        path = self.source.currentData()
        if path:
            if getattr(self, "_stations_cache", (None, None))[0] == path:
                return set(self._stations_cache[1])
            try:
                got = set(pd.read_csv(path, usecols=["station"], dtype=str)["station"].dropna().unique())
            except Exception:
                return None
            self._stations_cache = (path, got)
            return set(got)
        return None

    def _picked_stations(self):
        """The stations used in the events: those with picks, minus those left out in section 1."""
        got = self._all_picked_stations()
        if got is None:
            return None
        return got - set(getattr(self.settings, "exclude_stations", None) or [])

    def _fill_stations(self):
        from PySide6.QtCore import Qt as _Qt
        from PySide6.QtWidgets import QListWidgetItem
        allst = sorted(self._all_picked_stations() or [])
        left_out = set(getattr(self.settings, "exclude_stations", None) or [])
        self.station_list.blockSignals(True)
        self.station_list.clear()
        for st in allst:
            it = QListWidgetItem(st)
            it.setFlags(it.flags() | _Qt.ItemIsUserCheckable)
            it.setCheckState(_Qt.Unchecked if st in left_out else _Qt.Checked)
            self.station_list.addItem(it)
        self.station_list.blockSignals(False)
        self._station_summary()

    def _station_summary(self):
        allst = [self.station_list.item(i).text() for i in range(self.station_list.count())]
        out = [s for s in allst if s in set(getattr(self.settings, "exclude_stations", None) or [])]
        self.station_note.setText(
            (f"{len(allst) - len(out)} of {len(allst)} stations used"
             + (f"; left out: {', '.join(out)}." if out else ".")
             + " The picks themselves are not changed.") if allst else "")

    def current_model(self):
        from ..locate import LocateSettings
        ls = LocateSettings.from_json(self.project.settings.get("locate")) if self.project else LocateSettings()
        return ls.model, ls.model_name

    def resolved(self):
        """The settings with every value derived from the geometry and the model, and the lines saying how."""
        from .. import features as FT
        from ..derive import resolve
        model, name = self.current_model()
        s = self.settings
        if s.station_terms_file and not FT.enabled("station_terms"):
            s = type(s).from_json(s.to_json())        # switched off: never applied, whatever was chosen before
            s.station_terms_file = ""
        return resolve(s, model, name, self.coords or None, self._picked_stations())

    def _in_consensus(self, m):
        """Ticked for the consensus: the saved choice, or as before, EQTransformer and PhaseNet."""
        if self.settings.consensus_pickers:
            return m in self.settings.consensus_pickers
        return (m.startswith("EQT") or m.startswith("PhaseNet")) and "-own-" not in m

    def apply_features(self):
        from .. import features as FT
        self.terms_box.setVisible(FT.enabled("station_terms"))

    def _choose_terms(self):
        path, _ = QFileDialog.getOpenFileName(self, "station_terms.csv", "", "CSV (*.csv)")
        if path:
            self._set_terms(path)

    def _set_terms(self, path):
        if path:
            from ..associate import load_station_terms
            try:
                load_station_terms(path)
            except Exception as exc:
                QMessageBox.warning(self, "Not a station terms file", f"{exc}")
                return
        self.settings.station_terms_file = path
        self.terms_path.setText(path)
        if self.project is not None:
            self.project.settings["events"] = self.settings.to_json()
            self.project.save()

    def _show_geometry(self):
        if self.project is None:
            return
        r, lines = self.resolved()
        import html as _html
        self.geometry_note.setTextFormat(Qt.RichText)
        self.geometry_note.setText("<br>".join(
            f"<span style='color:#A61B1B'><b>{_html.escape(ln)}</b></span>" if ln.startswith("WARNING")
            else f"<span style='color:#5B6670'>{_html.escape(ln)}</span>" for ln in lines))
        win = "a window set by the station geometry" if r.window_mode == "array" else f"a fixed {r.coinc_s:g} s window"
        self.header.setText(
            f"Picks become events: P picks from at least {r.min_sta} stations inside {win} make an event; each "
            f"station's first S is looked for up to {r.s_window_s:.1f} s after its P, and an S whose S minus P no "
            f"single source could give is dropped. Events are typed by the median S minus P. The catalogues go "
            f"to 05_catalogue in the results folder. Every number here comes from "
            f"the lines under Settings.")


    def _fill_model(self):
        from ..locate import VELOCITY_PRESETS
        model, name = self.current_model()
        self.model.blockSignals(True)
        self.model.clear()
        for k in VELOCITY_PRESETS:
            self.model.addItem(k)
        if name not in VELOCITY_PRESETS:
            self.model.addItem(name or "Custom")
        self.model.setCurrentText(name if name else "Custom")
        self.model.blockSignals(False)

    def _set_model(self, name, table):
        from ..locate import LocateSettings
        ls = LocateSettings.from_json(self.project.settings.get("locate"))
        ls.model_name, ls.model = name, table
        self.project.settings["locate"] = ls.to_json()
        self.project.save()
        lp = getattr(self.main, "locate_page", None)
        if lp is not None and lp.project is self.project:
            lp.settings.model_name, lp.settings.model = name, table
            lp.refresh()
        self._show_geometry()

    def _model_chosen(self, *_):
        from ..locate import VELOCITY_PRESETS, preset_table
        if self._filling or self.project is None:
            return
        name = self.model.currentText()
        if name in VELOCITY_PRESETS:
            self._set_model(name, preset_table(name))

    def _load_model(self):
        from ..locate import read_model_file
        if self.project is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "A velocity model: depth, Vp and Vs per line",
                                              str(self.project.data_dir.parent), "Text files (*.txt *.csv *.dat *.mod);;All files (*)")
        if not path:
            return
        try:
            table = read_model_file(path)
        except Exception as exc:
            show_error(self, "The model could not be read", str(exc), self.main.folders())
            return
        self._set_model(f"From {os.path.basename(path)}", table)
        self._fill_model()

    def refresh(self):
        if self.project is None:
            return
        self._filling = True
        s = self.settings
        cur = self.source.currentData()
        self.source.clear()
        for label, path in pick_runs(self.project):
            self.source.addItem(label, path)
        if cur:
            i = self.source.findData(cur)
            if i >= 0:
                self.source.setCurrentIndex(i)
        self.dedup.setValue(s.dedup_s)
        self.mode.setCurrentIndex(max(0, self.mode.findData(s.window_mode)))
        self.coinc.setValue(s.coinc_s)
        self.coinc.setEnabled(s.window_mode == "fixed")
        self._fill_model()
        self.vp_rep.setValue(s.vp_rep or 0.0)
        self.vs_rep.setValue(s.vs_rep or 0.0)
        self.rep_depth.setValue(s.rep_depth_km or 0.0)
        self.pairwise.setChecked(s.pairwise)
        self.swin.setValue(s.s_window_s or 0.0)
        self.min_sta.setValue(s.min_sta)
        self.min_ph.setValue(s.min_phases)
        self.min_s.setValue(s.min_s)
        self.classes.setText(self._classes_text(s.classes))
        match = next((k for k, v in CLASS_PRESETS.items() if v == s.classes), "Custom")
        self.preset.setCurrentText(match)
        self.match.setValue(s.match_s)
        self.hq_types.setText(", ".join(s.hq_types))
        self.hq_sta.setValue(s.hq_min_stations)
        self.hq_ph.setValue(s.hq_min_phases)
        self.hq_pairs.setValue(s.hq_min_pairs)
        self.hq_pconf.setValue(s.hq_min_p_conf)
        self.hq_geo.setChecked(s.hq_geometric)
        self.e_p.setValue(s.e_p)
        self.e_sp.setValue(s.e_sp)
        self.blocks.setChecked(s.blocks)
        self.sp_test.setChecked(s.sp_pair_test)
        self.sp_mode.setCurrentIndex(max(self.sp_mode.findData(s.sp_limit), 0))
        self._show_picker_margins()
        self.write_hq.setChecked(s.write_hq)
        self.write_cons.setChecked(s.write_consensus)
        self.write_merged.setChecked(s.write_merged)
        self.merge_rule.setCurrentIndex(max(self.merge_rule.findData(s.merge_rule), 0))
        self.cons_min.setRange(2, max(2, len(s.consensus_pickers) or 2))
        self.cons_min.setValue(s.consensus_min)
        self.terms_path.setText(getattr(s, "station_terms_file", "") or "")
        self.arr_min.setValue(s.array_min_stations)
        self.arr_conf.setValue(s.array_confidence)
        self.arr_ratio.setValue(s.array_curvature_ratio)
        self.moho.setValue(s.moho_vp)
        self.wad_min.setValue(s.wadati_min_stations)
        self.wad_conf.setValue(s.wadati_confidence)
        self.wad_margin.setValue(s.wadati_k_margin)
        self.hypo_mode.setCurrentIndex(max(self.hypo_mode.findData(s.hypo_filter), 0))
        self.hypo_conf.setValue(s.hypo_confidence)
        self._filling = False
        self._source_changed()
        self.show_results()
        self.run_btn.setEnabled(self.source.count() > 0 and not self.main.busy())
        self.chance_btn.setEnabled(self.source.count() > 0 and not self.main.busy())
        if not self.source.count():
            self.progress_text.setText("Pick first, in Stage 3.")

    @staticmethod
    def _classes_text(classes):
        return ", ".join(f"{n} {lim:g}" if lim is not None else n for n, lim in classes)

    @staticmethod
    def _parse_classes(text):
        out = []
        for part in text.split(","):
            bits = part.split()
            if not bits:
                continue
            if len(bits) == 1:
                out.append([bits[0], None])
            else:
                out.append([" ".join(bits[:-1]), float(bits[-1])])
        if not out or out[-1][1] is not None:
            raise ValueError("the last type needs no limit")
        return out

    def _preset(self, name):
        if self._filling or name == "Custom":
            return
        self.settings.classes = [list(x) for x in CLASS_PRESETS[name]]
        self._filling = True
        self.classes.setText(self._classes_text(self.settings.classes))
        self._filling = False
        self._edited()

    def _edited(self, *_):
        if self._filling or self.project is None:
            return
        s = self.settings
        s.dedup_s, s.coinc_s, s.s_window_s = self.dedup.value(), self.coinc.value(), self.swin.value()
        s.window_mode = self.mode.currentData() or "array"
        self.coinc.setEnabled(s.window_mode == "fixed")
        s.pairwise = self.pairwise.isChecked()
        s.vp_rep, s.vs_rep, s.rep_depth_km = self.vp_rep.value(), self.vs_rep.value(), self.rep_depth.value()
        s.min_sta, s.min_phases, s.min_s = self.min_sta.value(), self.min_ph.value(), self.min_s.value()
        try:
            s.classes = self._parse_classes(self.classes.text())
            self.classes.setStyleSheet("")
        except ValueError:
            self.classes.setStyleSheet("color: #A61B1B")
        s.match_s = self.match.value()
        s.hq_types = [t.strip() for t in self.hq_types.text().split(",") if t.strip()]
        s.hq_min_stations, s.hq_min_phases = self.hq_sta.value(), self.hq_ph.value()
        s.hq_min_pairs, s.hq_min_p_conf, s.hq_geometric = self.hq_pairs.value(), self.hq_pconf.value(), self.hq_geo.isChecked()
        if (round(s.e_p, 4), round(s.e_sp, 4)) != (round(self.e_p.value(), 4), round(self.e_sp.value(), 4)):
            s.margin_source = "typed on the Events page"
        s.e_p, s.e_sp = self.e_p.value(), self.e_sp.value()
        s.blocks = self.blocks.isChecked()
        s.sp_pair_test = self.sp_test.isChecked()
        s.sp_limit = self.sp_mode.currentData() or "ratio"
        s.array_min_stations, s.array_confidence = self.arr_min.value(), self.arr_conf.value()
        s.array_curvature_ratio, s.moho_vp = self.arr_ratio.value(), self.moho.value()
        s.wadati_min_stations, s.wadati_confidence = self.wad_min.value(), self.wad_conf.value()
        s.wadati_k_margin = self.wad_margin.value()
        s.hypo_filter = self.hypo_mode.currentData() or "flag"
        s.hypo_confidence = self.hypo_conf.value()
        s.write_hq, s.write_consensus = self.write_hq.isChecked(), self.write_cons.isChecked()
        s.write_merged, s.merge_rule = self.write_merged.isChecked(), self.merge_rule.currentData() or "accuracy"
        if self.station_list.count():
            from PySide6.QtCore import Qt as _Qt
            s.exclude_stations = sorted(self.station_list.item(i).text() for i in range(self.station_list.count())
                                        if self.station_list.item(i).checkState() != _Qt.Checked)
            self._station_summary()
        if self.merge_boxes:
            chosen = [m for m, b in self.merge_boxes.items() if b.isChecked()]
            s.merged_pickers = [] if len(chosen) == len(self.merge_boxes) else chosen
        self._sync_chance_merge()
        if self.cons_boxes:
            s.consensus_pickers = [m for m, b in self.cons_boxes.items() if b.isChecked()]
            self.cons_min.blockSignals(True)
            self.cons_min.setRange(2, max(2, len(s.consensus_pickers)))
            self.cons_min.blockSignals(False)
        s.consensus_min = self.cons_min.value()
        if self.picker_boxes:
            chosen = [m for m, b in self.picker_boxes.items() if b.isChecked()]
            s.pickers = [] if len(chosen) == len(self.picker_boxes) else chosen
        self.project.settings["events"] = s.to_json()
        self.project.save()
        self._show_geometry()

    # -------------------------------------------------------------- run

    def start(self):
        if self.main.busy() or not self.source.count():
            return
        self._edited()
        path = self.source.currentData()
        out = str(self.project.dir / "03_events")
        s, derived = self.resolved()
        if s.s_window_warning:
            ans = QMessageBox.question(self, "Is the S search right?", s.s_window_warning + "\n\nBuild events anyway?",
                                       QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ans != QMessageBox.Yes:
                self.swin.setFocus()
                return
        if s.reference_warning:
            ans = QMessageBox.question(self, "Is this the right velocity model?",
                                       s.reference_warning + "\n\nBuild events with ak135 anyway?",
                                       QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ans != QMessageBox.Yes:
                self.model.setFocus()
                return
        p, coords, stations = self.project, dict(self.coords), self.stations_df
        cat_dir = self.project.dir / "05_catalogue"
        vmodel = self.current_model()[0]
        inputs = {"data": str(p.data_dir), "stations": p.settings.get("station_file") or "",
                  "window": "from the furthest station pair" if s.window_mode == "array" else f"fixed {s.coinc_s:g} s",
                  "derived": derived}

        def job(progress, stop):
            tiers = run_all(path, out, s, progress=progress, stop=stop, coords=coords, catalogue_dir=cat_dir,
                            stations_df=stations, inputs=inputs, vmodel=vmodel)
            p.snapshot("events", {"event_settings": s.to_json(), "picks": path,
                                  "tiers": [{k: v for k, v in t.items()} for t in tiers]})
            return tiers

        worker = workers.TaskWorker(job)
        worker.progress.connect(self._on_progress)
        self.progress.setRange(0, 0)
        self.run_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.main.run_worker(worker, self._finished, self._failed)

    def start_chance(self):
        if self.main.busy() or not self.source.count() or not self.chance_model.count():
            return
        self._edited()
        path, model = self.source.currentData(), self.chance_model.currentData()
        s, coords = self.resolved()[0], dict(self.coords)

        model_table = self.current_model()[0]

        def job(progress, stop):
            from ..associate import settings_for
            from ..associate import drop_stations
            from ..merge import picks_for
            df = drop_stations(load_picks(path), s)
            sm = settings_for(s, model, coords, model_table, set(df["station"]))[0]
            return model, chance_test(picks_for(df, model, s), sm, coords=coords, progress=progress, stop=stop)

        worker = workers.TaskWorker(job)
        worker.progress.connect(self._on_progress)
        self.progress.setRange(0, 0)
        self.chance_text.setText("Shifting and regrouping, ten times...")
        self.run_btn.setEnabled(False)
        self.chance_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.main.run_worker(worker, self._chance_done, self._failed)

    def start_validation(self):
        from ..array_check import read_reference, validate
        from ..associate import events_from_catalogue, read_catalogue
        if self.main.busy() or self.project is None or not self.val_model.count():
            return
        model_name = self.val_model.currentData()
        dat = self.project.dir / "05_catalogue" / "catalogues" / model_name / f"picks_{model_name}_ALL.dat"
        if not dat.exists():
            self.val_text.setText(f"Build events for {model_name} first.")
            return
        ref_path, _ = QFileDialog.getOpenFileName(self, "A catalogue of located events (CSV)",
                                                  str(self.project.data_dir.parent), "CSV files (*.csv *.txt);;All files (*)")
        if not ref_path:
            return
        s, _ = self.resolved()
        coords, vmodel, out = dict(self.coords), self.current_model()[0], self.project.dir / "05_catalogue"

        def job(progress, stop):
            progress("Matching the located events")
            events = events_from_catalogue(read_catalogue(str(dat)), s)
            table, summary = validate(events, read_reference(ref_path), coords, s, vmodel)
            table.to_csv(out / f"array_validation_{model_name}.csv", index=False)
            return summary, str(out / f"array_validation_{model_name}.csv")

        worker = workers.TaskWorker(job)
        worker.progress.connect(self._on_progress)
        self.val_text.setText("Matching...")
        self.main.run_worker(worker, self._validated, self._failed)

    def _validated(self, result):
        sm, path = result
        if not sm["matched"]:
            self.val_text.setText(f"None of the {sm['reference_events']} located events matched an event in time. "
                                  f"Check that the catalogue covers the same days.")
            return
        o, u = sm.get("outside_array") or {}, sm.get("under_array") or {}
        if o:
            self.val_text.setText(
                f"{sm['matched']} of {sm['reference_events']} located events matched. Beyond the array's width "
                f"({sm['array_width_km']} km): {o['matched']} events, median difference in direction "
                f"{o['median_angular_difference_deg']} degrees, {100 * (o['share_passing'] or 0):.0f} per cent of the "
                f"{o['judged']} judged pass. Under the array: {u.get('matched', 0)} events, where a plane wave has no "
                f"direction to measure. Every event is in {path}.")
            return
        self.val_text.setText(
            f"{sm['matched']} of {sm['reference_events']} located events matched. Median difference in direction "
            f"{sm['median_angular_difference_deg']} degrees; the model's apparent velocity for the known distance lies "
            f"in the measured range for {100 * (sm['share_v_in_range'] or 0):.0f} per cent; of {sm['judged_by_the_array_check']} "
            f"judged, {100 * (sm['share_passing'] or 0):.0f} per cent pass the array check. Every event is in {path}.")

    def _record_chance(self, model, r):
        """Write the result where the run card's readers will find it: 05_catalogue/chance_test_PICKER.csv."""
        try:
            out = self.project.dir / "05_catalogue"
            out.mkdir(parents=True, exist_ok=True)
            pd.DataFrame([{"picker": model, "events_observed": r["observed"], "by_chance_mean": r["null_mean"],
                           "by_chance_each_shift": " ".join(str(x) for x in r["null"]), "ratio": r["ratio"],
                           "shifts": len(r["null"]), "random_seed": r.get("seed")}]).to_csv(
                out / f"chance_test_{model}.csv", index=False)
        except OSError:
            pass

    def _chance_done(self, result):
        model, r = result
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        self.stop_btn.setEnabled(False)
        self.run_btn.setEnabled(True)
        self.chance_btn.setEnabled(True)
        if r.get("note"):
            self.chance_text.setText(f"{model}: {r['observed']:,} events. {r['note']}")
            self.chance_text.setStyleSheet("color: #A61B1B")
            return
        if not r["null"]:
            self.chance_text.setText(f"{model}: stopped before any shuffle finished.")
            return
        lo, hi = min(r["null"]), max(r["null"])
        self._record_chance(model, r)
        rough = f" The rough formula gives {r['rough']:,.0f}." if r.get("rough") is not None else ""
        rough = f" {len(r['null'])} shifts, random seed {r.get('seed')}." + rough
        if r["null_mean"] == 0:
            self.chance_text.setText(f"{model}: {r['observed']:,} events observed and not one arose by chance in "
                                     f"{len(r['null'])} shuffles. These are not coincidences.{rough}")
            self.chance_text.setStyleSheet("")
            self.progress_text.setText("")
            return
        verdict = ("Well above three times: the catalogue is mostly real." if r["ratio"] and r["ratio"] >= 3 else
                   "Close to one: most of these events are coincidence." if r["ratio"] and r["ratio"] < 1.5 else
                   "Some real events, many coincidences: tighten the settings and look at the waveforms.")
        excess = r["observed"] - r["null_mean"]
        if r["null_mean"] < 1:
            # Fewer than one chance event per shift: a ratio would be huge and mean little, so give the counts.
            self.chance_text.setText(f"{model}: {r['observed']:,} events observed; by chance {r['null_mean']:.1f} on "
                                     f"average over {len(r['null'])} shifts (range {lo:,} to {hi:,}; the most in any one "
                                     f"shift was {hi:,}). Far above chance.{rough}")
            self.chance_text.setStyleSheet("")
            self.progress_text.setText("")
            return
        self.chance_text.setText(f"{model}: {r['observed']:,} events observed, {r['null_mean']:,.0f} by chance "
                                 f"(range {lo:,} to {hi:,}), so about {max(excess, 0):,.0f} more than chance, "
                                 f"{r['ratio']:.1f} times. {verdict}{rough}")
        self.chance_text.setStyleSheet("")
        self.progress_text.setText("")

    def _on_progress(self, text):
        self.progress_text.setText(str(text))

    def _record_history(self):
        """One row per picker in the picker history; a failure here never affects the build."""
        try:
            from .. import history
            path = self.source.currentData()
            cat = self.project.dir / "05_catalogue"
            if path and (cat / "summary.csv").exists():
                history.record(self.project.dir, str(cat), path)
        except Exception as exc:                      # recorded in the log, not shown as an error
            import logging
            logging.getLogger(__name__).warning("picker history not recorded: %s", exc)

    def _finished(self, tiers):
        self._record_history()
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        self.stop_btn.setEnabled(False)
        self.run_btn.setEnabled(True)
        note = next((t["agreement"] for t in tiers if "agreement" in t), "")
        where = self.project.dir / "05_catalogue"
        self.progress_text.setText(f"Done. The catalogues, event tables, high-quality subset and run card are in "
                                   f"{where}. " + note)
        self.show_results()
        self.main.catalogues_changed()

    def _failed(self, text):
        self.progress.setRange(0, 1)
        self.stop_btn.setEnabled(False)
        self.run_btn.setEnabled(True)
        self.chance_btn.setEnabled(True)
        show_error(self, "Building events failed", text, self.main.folders())

    # -------------------------------------------------------------- results

    def _show_picker_margins(self):
        pm = getattr(self.settings, "picker_margins", None) or {}
        self.pm_label.setText("Own margins: " + "; ".join(f"{m} P {v[0]:g} s, S minus P {v[1]:g} s" for m, v in sorted(pm.items()))
                              + ". The margins above are for the other pickers." if pm else "")
        self.pm_label.setVisible(bool(pm))
        self.pm_clear.setVisible(bool(pm))

    def _clear_picker_margins(self):
        self.settings.picker_margins = {}
        self.project.settings["events"] = self.settings.to_json()
        self.project.save()
        self._show_picker_margins()

    def _show_checks(self):
        """One line per picker: what the checks on every event found, from the catalogue's summary.csv."""
        path = self.project.dir / "05_catalogue" / "summary.csv" if self.project else None
        if not path or not path.exists():
            self.checks_text.setText("")
            return
        def val(r, k):
            """A value of the summary, or None when the column is missing (a catalogue from an earlier version)
            or the cell is empty."""
            v = r.get(k)
            return None if v is None or v != v else v
        rows, old = [], False
        try:
            for r in pd.read_csv(path).to_dict("records"):
                bits = []
                if val(r, "hypo_off_ALL"):
                    bits.append("hypocentre: switched off")
                elif val(r, "hypo_tested_ALL") == 0 and (val(r, "hypo_too_few_ALL") or 0) > 0:
                    bits.append(f"hypocentre: none tested ({int(val(r, 'hypo_too_few_ALL'))} events with too few "
                                f"stations with coordinates; see the warning under Settings)")
                elif val(r, "hypo_tested_ALL") is not None:
                    bits.append(f"hypocentre: {int(val(r, 'hypo_tested_ALL'))} tested, "
                                f"{100 * (val(r, 'share_hypo_no_single_source_ALL') or 0):.0f} per cent fit no single source")
                if val(r, "wadati_judged_ALL") is not None:
                    bits.append(f"Wadati: {int(val(r, 'wadati_judged_ALL'))} judged, "
                                f"{100 * (val(r, 'share_wadati_inconsistent_ALL') or 0):.0f} per cent off the line")
                if val(r, "share_violating_P_ALL") is not None:
                    bits.append(f"P limit broken by {100 * val(r, 'share_violating_P_ALL'):.0f} per cent")
                old = old or "hypo_tested_ALL" not in r
                rows.append(f"<b>{r.get('picker', '')}</b>: " + ("; ".join(bits) or "no checks recorded"))
        except Exception as exc:                    # a summary that cannot be read never breaks the page
            import logging
            logging.getLogger(__name__).warning("checks summary not shown: %s", exc)
            self.checks_text.setText("")
            return
        self.checks_text.setText("Checks on every event (05_catalogue/summary.csv; each event's verdicts are in its "
                                 "events file):<br>" + "<br>".join(rows) +
                                 ("<br>No hypocentre check in this catalogue: it was switched off, or the catalogue "
                                  "was built by an earlier version (build the events again)." if old else ""))

    def show_results(self):
        self._show_checks()
        path = self.project.dir / "03_events" / "tiers_summary.csv" if self.project else None
        if not path or not path.exists():
            self.summary.setText("No events built yet.")
            fill_table(self.table, [], [("name", "Catalogue", None)])
            self.sp.blank("Build events to see the S minus P times.")
            return
        df = pd.read_csv(path)
        type_cols = [c for c in df.columns if c.startswith("n_")]
        rows = df.fillna(0).to_dict("records")
        cols = [("name", "Catalogue", None), ("events", "Events", "{:,.0f}"), ("picks", "Picks", "{:,.0f}")]
        cols += [(c, c[2:].capitalize(), "{:,.0f}") for c in type_cols]
        fill_table(self.table, rows, cols)
        raw = df[df["name"].str.endswith("_RAW")]
        self.summary.setText("; ".join(f"{r['name'][:-4]}: {int(r['events']):,} events" for _, r in raw.iterrows())
                             or "Built.")
        if self.table.rowCount():
            self.table.selectRow(0)

    def _draw_sp(self):
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows or self.project is None:
            return
        name = self.table.item(rows[0].row(), 0).text()
        f = self.project.dir / "03_events" / f"events_{name}.csv"
        if not f.exists():
            return
        ev = pd.read_csv(f)
        fig = self.sp.figure
        fig.clear()
        ax = fig.add_subplot(111)
        sp = pd.to_numeric(ev["nearest_SP_s"], errors="coerce").dropna()
        if len(sp):
            bins = np.linspace(0, max(30, float(sp.quantile(0.99))), 60)
            for t, g in ev.groupby("type"):
                v = pd.to_numeric(g["nearest_SP_s"], errors="coerce").dropna()
                ax.hist(v, bins=bins, alpha=0.75, label=f"{t} ({len(g):,})", color=TYPE_COLOURS.get(t, "#555"))
            for _, lim in self.settings.classes:
                if lim is not None:
                    ax.axvline(lim, color="#1D2730", lw=0.8, ls="--")
            ax.set_xlabel("median S minus P over the stations with P and S (s)", fontsize=8)
            ax.set_ylabel("events", fontsize=8)
            ax.legend(fontsize=8)
        style_axes(ax)
        ax.set_title(name, fontsize=9, loc="left", color="#6B7680")
        fig.tight_layout()
        self.sp.canvas.draw_idle()
        self.sp.note.setText("Dashed lines: the type boundaries.")
        self.sp.note.setStyleSheet(MUTED)


__all__ = ["EventsPage", "pick_runs", "read_catalogue"]
