"""Stage 6, Catalogue."""

import os

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QLabel,
                               QMessageBox, QPushButton, QTableWidget, QTabWidget, QVBoxLayout, QWidget)

from .. import catalogue as C
from . import workers
from .common import TYPE_COLOURS, FigurePane, dspin, fill_table, hint, ispin, style_axes, show_error, remember_controls, restore_controls

EVENT_COLS = [("event_id", "Event", None), ("time_UTC", "Origin (UTC)", None), ("origin_UTC", "First arrival", None),
              ("type", "Type", None), ("latitude", "Latitude", "{:.4f}"), ("longitude", "Longitude", "{:.4f}"),
              ("depth", "Depth (km)", "{:.1f}"), ("depth_type", "Depth", None), ("dist_km", "Distance (km)", "{:.1f}"),
              ("n_stations", "Stations", "{:.0f}"), ("n_phases", "Picks", "{:.0f}"),
              ("nearest_SP_s", "S-P (s)", "{:.2f}")]


class CataloguePage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.main = window
        self.project = None
        self.stations = None
        self.cat = None
        self.shown_events = None
        self.external = []
        self.geo = None
        self._build()

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 8)
        top = QHBoxLayout()
        top.addWidget(QLabel("Catalogue"))
        self.choice = QComboBox()
        self.choice.setMinimumWidth(380)
        top.addWidget(self.choice, 1)
        b = QPushButton("Open a catalogue file...")
        b.setToolTip("A pick catalogue (event, station, phase and time), such as picks.dat or catalogue_*.csv")
        b.clicked.connect(self._open_external)
        top.addWidget(b)
        lay.addLayout(top)
        filt = QHBoxLayout()
        self.type_boxes = {}
        self.type_row = QHBoxLayout()
        filt.addLayout(self.type_row)
        filt.addSpacing(20)
        filt.addWidget(QLabel("Stations at least"))
        self.min_sta = ispin(0, 100, 0)
        filt.addWidget(self.min_sta)
        filt.addWidget(QLabel("Picks at least"))
        self.min_ph = ispin(0, 200, 0)
        filt.addWidget(self.min_ph)
        filt.addStretch(1)
        self.wave_btn = QPushButton("Show waveforms of the selected event")
        self.wave_btn.clicked.connect(self._waveforms)
        filt.addWidget(self.wave_btn)
        lay.addLayout(filt)
        self.summary = QLabel("")
        f = self.summary.font()
        f.setPointSizeF(f.pointSizeF() * 1.15)
        f.setBold(True)
        self.summary.setFont(f)
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)

        self.tabs = QTabWidget()
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.doubleClicked.connect(lambda *_: self._waveforms())
        self.tabs.addTab(self.table, "Events")
        self.map = FigurePane()
        self.tabs.addTab(self.map, "Map")
        self.depth_pane = FigurePane()
        self.tabs.addTab(self.depth_pane, "Depth")
        self.daily = FigurePane()
        self.tabs.addTab(self.daily, "Events per day")
        hours = QWidget()
        hl = QVBoxLayout(hours)
        hl.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(QLabel("Local time is UTC plus"))
        self.utc_off = ispin(-12, 14, 0, " h")
        row.addWidget(self.utc_off)
        row.addStretch(1)
        hl.addLayout(row)
        self.hours = FigurePane(toolbar=False)
        hl.addWidget(self.hours, 1)
        self.tabs.addTab(hours, "Hour of day")
        self.sp = FigurePane()
        self.tabs.addTab(self.sp, "S minus P")

        geo = QWidget()
        gl = QVBoxLayout(geo)
        gl.addWidget(hint("For one source and two stations a distance d apart, P arrivals cannot differ by more "
                          "than d / Vp_min, and S minus P times by more than d x (1/Vs_min - 1/Vp_max), each plus "
                          "a margin. An event that breaks either is consistent with two earthquakes grouped as one, or with a mispick. The "
                          "velocities and margins are the ones set on the Events page, so this check and the flags "
                          "in the event table agree."))
        row = QHBoxLayout()
        self.geo_settings = QLabel("")
        row.addWidget(self.geo_settings)
        gb = QPushButton("Run the check")
        gb.clicked.connect(self._geo)
        row.addWidget(gb)
        self.geo_only_bad = QCheckBox("Show only events that fail")
        self.geo_only_bad.setChecked(True)
        self.geo_only_bad.toggled.connect(self._show_geo)
        row.addWidget(self.geo_only_bad)
        row.addStretch(1)
        gl.addLayout(row)
        self.geo_summary = QLabel("")
        self.geo_summary.setWordWrap(True)
        gl.addWidget(self.geo_summary)
        self.geo_table = QTableWidget()
        self.geo_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.geo_table.verticalHeader().setVisible(False)
        gl.addWidget(self.geo_table, 1)
        self.tabs.addTab(geo, "Geometric check")

        cmp = QWidget()
        cl = QVBoxLayout(cmp)
        cl.addWidget(hint("Match events with another catalogue by origin time, for example a manual "
                          "catalogue or a regional one. Located events can also be required to lie close."))
        row = QHBoxLayout()
        self.other = QComboBox()
        row.addWidget(QLabel("Compare with"))
        row.addWidget(self.other, 1)
        row.addWidget(QLabel("within"))
        self.cmp_win = dspin(0.5, 600, 20, 1, 1, " s")
        row.addWidget(self.cmp_win)
        cb = QPushButton("Compare")
        cb.clicked.connect(self._compare)
        row.addWidget(cb)
        cl.addLayout(row)
        self.cmp_summary = QLabel("")
        self.cmp_summary.setWordWrap(True)
        cl.addWidget(self.cmp_summary)
        self.cmp_table = QTableWidget()
        self.cmp_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.cmp_table.verticalHeader().setVisible(False)
        cl.addWidget(self.cmp_table, 1)
        self.tabs.addTab(cmp, "Compare")

        exp = QWidget()
        el = QVBoxLayout(exp)
        el.addWidget(hint("Exports the events shown, after the filters above, to 05_catalogue in the results folder: an "
                          "events table, the picks as a table and in blocks, and QuakeML with "
                          "origins, picks and arrivals."))
        row = QHBoxLayout()
        for text, slot in (("Export CSV", self._export_csv), ("Export QuakeML", self._export_qml),
                           ("Show the folder", self._reveal)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        row.addStretch(1)
        el.addLayout(row)
        self.exp_note = QLabel("")
        self.exp_note.setWordWrap(True)
        el.addWidget(self.exp_note)
        el.addStretch(1)
        self.tabs.addTab(exp, "Export")
        lay.addWidget(self.tabs, 1)

        self.choice.currentIndexChanged.connect(self._load)
        self.min_sta.valueChanged.connect(self._apply)
        self.min_ph.valueChanged.connect(self._apply)
        self.utc_off.valueChanged.connect(self._draw_hours)

    # -------------------------------------------------------------- loading

    def set_context(self, project, stations):
        changed = project is not self.project
        self.project, self.stations = project, stations
        if changed:
            self.external = []
            if not hasattr(self, "_remembered"):
                remember_controls(self, "catalogue_view", {
                    "min_stations": self.min_sta, "min_picks": self.min_ph, "utc_offset": self.utc_off,
                    "only_failing": self.geo_only_bad, "match_window": self.cmp_win, "catalogue": self.choice})
            restore_controls(self)
        self.refresh()

    def refresh(self):
        if self.project is None:
            return
        cur = self.choice.currentText() or (self.project.settings.get("catalogue_view") or {}).get("catalogue", "")
        before = {self.choice.itemText(i) for i in range(self.choice.count())}
        self.choice.blockSignals(True)
        self.choice.clear()
        self.other.clear()
        for label, kind, ev, pk in C.available(self.project):
            self.choice.addItem(label, (label, kind, ev, pk))
            self.other.addItem(label, ("internal", (label, kind, ev, pk)))
        for path in self.external:
            self.choice.addItem(f"File: {os.path.basename(path)}", ("external", path))
            self.other.addItem(f"File: {os.path.basename(path)}", ("external", path))
        new = [self.choice.itemText(i) for i in range(self.choice.count())
               if self.choice.itemText(i) not in before] if before else []
        i = self.choice.findText(new[0]) if new else self.choice.findText(cur)   # show what was just made
        self.choice.setCurrentIndex(i if i >= 0 else 0)
        self.choice.blockSignals(False)
        self._load()

    def _open_external(self):
        start = str(self.project.data_dir.parent) if self.project else ""
        path, _ = QFileDialog.getOpenFileName(self, "A catalogue in the pick format (picks.dat, catalogue_*.csv)",
                                              start, "Catalogues (*.csv *.dat *.txt);;All files (*)")
        if path and path not in self.external:
            self.external.append(path)
            self.refresh()
            self.choice.setCurrentIndex(self.choice.findText(f"File: {os.path.basename(path)}"))

    def _load(self, *_):
        data = self.choice.currentData()
        self.cat, self.geo = None, None
        if not data:
            self.summary.setText("No catalogue yet. Build events in Stage 4 or locate them in Stage 5, or open "
                                 "a catalogue file.")
            fill_table(self.table, [], EVENT_COLS[:1])
            return
        try:
            self.cat = C.load_external(data[1]) if data[0] == "external" else C.load(*data)
        except Exception as exc:
            self.summary.setText(f"Could not read this catalogue: {exc}")
            return
        for b in self.type_boxes.values():
            self.type_row.removeWidget(b)
            b.hide()
            b.setParent(None)
            b.deleteLater()
        self.type_boxes = {}
        for t in sorted(self.cat.events["type"].dropna().astype(str).unique()):
            b = QCheckBox(t)
            b.setChecked(True)
            b.toggled.connect(self._apply)
            self.type_row.addWidget(b)
            self.type_boxes[t] = b
        self.geo_summary.setText("")
        fill_table(self.geo_table, [], [("event_id", "Event", None)])
        self._apply()

    def _apply(self, *_):
        if self.cat is None:
            return
        types = [t for t, b in self.type_boxes.items() if b.isChecked()]
        ev = C.filtered(self.cat, types=types, min_stations=self.min_sta.value(), min_phases=self.min_ph.value())
        self.shown_events = ev
        counts = ev["type"].value_counts().to_dict() if len(ev) else {}
        span = ""
        if len(ev):
            span = f", {C.fmt(ev['time'].min())[:10]} to {C.fmt(ev['time'].max())[:10]}"
        self.summary.setText(f"{self.cat.name}: {len(ev):,} events" + (" (" + ", ".join(
            f"{v:,} {k}" for k, v in counts.items()) + ")" if counts else "") + span)
        fill_table(self.table, ev.head(20000).to_dict("records"), [c for c in EVENT_COLS if c[0] in ev.columns],
                   "type", TYPE_COLOURS)
        if len(ev) > 20000:
            self.summary.setText(self.summary.text() + ". The table shows the first 20,000; exports include all.")
        self._draw_map()
        self._draw_depth()
        self._draw_daily()
        self._draw_hours()
        self._draw_sp()
        self._show_geo()

    # -------------------------------------------------------------- figures

    def _draw_map(self):
        ev = self.shown_events
        fig = self.map.figure
        fig.clear()
        ax = fig.add_subplot(111)
        located = self.cat.located and len(ev) and ev["latitude"].notna().any()
        if located:
            for t in ("far", "regional", "intermediate", "local"):
                sub = ev[ev["type"] == t]
                if len(sub):
                    ax.scatter(sub["longitude"], sub["latitude"], s=12 if t != "local" else 22,
                               c=TYPE_COLOURS.get(t, "#555"), alpha=0.75, edgecolors="none", label=f"{t} ({len(sub):,})")
        if self.stations is not None:
            ok = self.stations[np.isfinite(self.stations["lat"])]
            ax.scatter(ok["lon"], ok["lat"], marker="^", s=40, c="#1D2730", label="stations")
            for r in ok.itertuples(index=False):
                ax.annotate(r.station, (r.lon, r.lat), xytext=(3, 3), textcoords="offset points", fontsize=6,
                            color="#3A4650")
        ax.legend(fontsize=7)
        ax.set_xlabel("Longitude", fontsize=8)
        ax.set_ylabel("Latitude", fontsize=8)
        style_axes(ax)
        fig.tight_layout()
        self.map.canvas.draw_idle()
        self.map.note.setText("" if located else "These events are not located, so only the stations are shown. "
                              "Locate them in Stage 5.")

    def _draw_depth(self):
        ev = self.shown_events
        fig = self.depth_pane.figure
        fig.clear()
        if not (self.cat.located and len(ev)):
            self.depth_pane.blank("Depths come from Stage 5, Locate.")
            return
        ax1, ax2 = fig.subplots(1, 2, sharey=True)
        loc = ev[ev["depth_type"].astype(str).str.startswith("solved")]
        for ax, x, lab in ((ax1, "longitude", "Longitude"), (ax2, "latitude", "Latitude")):
            ax.scatter(loc[x], loc["depth"], s=14, c=TYPE_COLOURS["local"], edgecolors="none")
            ax.set_xlabel(lab, fontsize=8)
            style_axes(ax)
        ax1.set_ylabel("Depth (km)", fontsize=8)
        ax1.invert_yaxis()
        fig.tight_layout()
        self.depth_pane.canvas.draw_idle()
        self.depth_pane.note.setText(f"{len(loc):,} events with a solved depth. Regional events, fixed in depth, are left out.")

    def _draw_daily(self):
        ev = self.shown_events
        fig = self.daily.figure
        fig.clear()
        ax = fig.add_subplot(111)
        d = C.per_day(ev)
        if len(d):
            ax.bar(d.index, d.values, width=0.9, color="#1E5F74")
        ax.set_ylabel("events per day", fontsize=8)
        style_axes(ax)
        fig.autofmt_xdate()
        fig.tight_layout()
        self.daily.canvas.draw_idle()

    def _draw_hours(self, *_):
        if self.shown_events is None:
            return
        h = C.hour_of_day(self.shown_events, self.utc_off.value())
        fig = self.hours.figure
        fig.clear()
        ax = fig.add_subplot(111)
        ax.bar(range(24), h, color="#1E5F74")
        if h.sum():
            ax.axhline(h.mean(), color="#A61B1B", lw=0.8, ls="--")
        ax.set_xticks(range(0, 24, 2))
        ax.set_xlabel("hour of the day, local time", fontsize=8)
        ax.set_ylabel("events", fontsize=8)
        style_axes(ax)
        fig.tight_layout()
        self.hours.canvas.draw_idle()
        if h.sum():
            day = h[8:18].mean() / max(h.mean(), 1e-9)
            self.hours.note.setText(f"Working hours (08 to 18) hold {day:.2f} times the average rate. Natural "
                                    f"seismicity stays near 1; much more suggests people or machines.")

    def _draw_sp(self):
        sp = C.sp_times(self.cat.picks[self.cat.picks["event_id"].isin(set(self.shown_events["event_id"]))])
        fig = self.sp.figure
        fig.clear()
        ax = fig.add_subplot(111)
        if len(sp):
            ax.hist(sp.values, bins=np.linspace(0, max(30, float(sp.quantile(0.99))), 70), color="#1E5F74")
        ax.set_xlabel("S minus P per station (s)", fontsize=8)
        ax.set_ylabel("station picks", fontsize=8)
        style_axes(ax)
        fig.tight_layout()
        self.sp.canvas.draw_idle()

    # -------------------------------------------------------------- checks

    def _geo(self):
        if self.cat is None or self.stations is None or self.main.busy():
            if self.stations is None:
                QMessageBox.information(self, "No stations", "Choose a station file on the Open page first.")
            return
        from ..associate import AssocSettings, coords_from
        from ..derive import resolve
        from ..locate import LocateSettings
        ls = LocateSettings.from_json(self.project.settings.get("locate"))
        es = resolve(AssocSettings.from_json(self.project.settings.get("events")), ls.model, ls.model_name,
                     coords_from(self.stations))[0]
        vals = (es.vp_min, es.vs_min, es.vp_max, es.e_p, es.e_sp, es.sp_limit)
        cat = C.Catalogue(self.cat.name, self.shown_events, self.cat.picks, self.cat.located, self.cat.path)
        st = self.stations.copy()

        def job(progress, stop):
            return C.geometric_check(cat, st, *vals), vals

        self.geo_summary.setText("Checking every pair of stations in every event...")
        self.main.run_worker(workers.TaskWorker(job), self._geo_done, self._failed)

    def _geo_done(self, result):
        self.geo, (vp_min, vs_min, vp_max, e_p, e_sp, _sp_limit) = result
        g = self.geo
        if not len(g):
            self.geo_summary.setText("No event has two stations with coordinates.")
            return
        bad = int((~g["consistent"]).sum())
        self.geo_summary.setText(f"{bad:,} of {len(g):,} events ({100 * bad / len(g):.1f}%) break the test, with "
                                 f"Vp_min {vp_min:g}, Vs_min {vs_min:g} and Vp_max {vp_max:g} km/s and margins of "
                                 f"{e_p:g} s (P) and {e_sp:g} s (S minus P), from the Events page. Open one in the "
                                 f"waveforms to see why.")
        self._show_geo()

    def _show_geo(self, *_):
        if self.geo is None or not len(self.geo):
            return
        g = self.geo[~self.geo["consistent"]] if self.geo_only_bad.isChecked() else self.geo
        fill_table(self.geo_table, g.head(20000).to_dict("records"),
                   [("event_id", "Event", None), ("station_pairs", "Station pairs", "{:,.0f}"),
                    ("pairs_failing", "Pairs failing", "{:,.0f}"), ("worst_P_excess_s", "Worst P excess (s)", "{:.2f}"),
                    ("worst_SP_excess_s", "Worst S-P excess (s)", "{:.2f}"), ("consistent", "Consistent", None)])

    def _compare(self):
        data = self.other.currentData()
        if self.cat is None or not data:
            return
        try:
            other = C.load_external(data[1]) if data[0] == "external" else C.load(*data[1])
        except Exception as exc:
            QMessageBox.warning(self, "Could not read that catalogue", str(exc))
            return
        mine = C.Catalogue(self.cat.name, self.shown_events, self.cat.picks, self.cat.located, self.cat.path)
        r = C.compare(mine, other, window_s=self.cmp_win.value())
        pct = 100 * r["n_matched"] / max(r["n_other"], 1)
        self.cmp_summary.setText(f"{r['n_matched']:,} matched within {self.cmp_win.value():g} s. Of the other "
                                 f"catalogue's {r['n_other']:,} events, {pct:.1f}% were found; {r['only_other']:,} were "
                                 f"missed. {r['only_mine']:,} of these {r['n_mine']:,} events have no match there.")
        fill_table(self.cmp_table, r["matched"].head(20000).to_dict("records"),
                   [("event_id", "Event", None), ("other_event_id", "Other event", None), ("dt_s", "Time apart (s)", "{:.2f}"),
                    ("type", "Type", None), ("other_type", "Other type", None)])

    # -------------------------------------------------------------- export

    def _out_dir(self):
        return str(self.project.dir / "05_catalogue")

    def _name(self):
        safe = "".join(ch if ch.isalnum() else "_" for ch in self.cat.name).strip("_")
        return safe[:60]

    def _export_csv(self):
        if self.cat is None:
            return
        paths = C.export_csv(self.cat, self.shown_events, self._out_dir(), self._name())
        self.exp_note.setText(f"Written {len(self.shown_events):,} events to: " + "; ".join(os.path.basename(p) for p in paths))

    def _export_qml(self):
        if self.cat is None:
            return
        net = (self.project.settings.get("prepare") or {}).get("network", "")
        path = os.path.join(self._out_dir(), f"{self._name()}.xml")
        os.makedirs(self._out_dir(), exist_ok=True)
        try:
            C.export_quakeml(self.cat, self.shown_events, path, network=net)
        except Exception as exc:
            QMessageBox.warning(self, "QuakeML export failed", str(exc))
            return
        self.exp_note.setText(f"Written {len(self.shown_events):,} events to {os.path.basename(path)}.")

    def _reveal(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        os.makedirs(self._out_dir(), exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(self._out_dir()))

    def _failed(self, text):
        show_error(self, "The check failed", text, self.main.folders())

    # -------------------------------------------------------------- to the waveforms

    def _waveforms(self):
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if self.cat is None or not rows:
            QMessageBox.information(self, "Choose an event", "Select an event in the Events table first.")
            return
        eid = self.table.item(rows[0].row(), 0).text()
        order = list(self.shown_events["event_id"])
        self.main.show_event(self.cat, eid, order)


__all__ = ["CataloguePage", "Qt"]
