"""Waveforms: look at the data, with the picks on it."""

from datetime import datetime, timezone

import os

import numpy as np
import pandas as pd
from PySide6.QtCore import QDateTime, Qt, QTimeZone
from PySide6.QtWidgets import (QLineEdit, QAbstractItemView, QCheckBox, QComboBox, QDateTimeEdit, QHBoxLayout, QLabel,
                               QSplitter, QTableWidget, QTableWidgetItem,
                               QPushButton, QVBoxLayout, QWidget)

from .. import waveforms as W
from . import workers
from .common import FigurePane, dspin, hint, ispin, remember_controls, restore_controls, show_error, style_axes

P_COLOUR, S_COLOUR = "#C0392B", "#1F6FB2"


class WaveformsPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.main = window
        self.project = None
        self.stations = None
        self.current_event = None
        self.order_ids = []
        self.cat = None
        self.rows = []
        self._build()

    def _build(self):
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Horizontal)
        outer.addWidget(split)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(12, 10, 4, 8)
        head = QLabel("Events")
        head.setStyleSheet("font-weight: 600")
        ll.addWidget(head)
        self.ev_cat = QComboBox()
        self.ev_cat.currentIndexChanged.connect(self._cat_chosen)
        ll.addWidget(self.ev_cat)
        self.ev_type = QComboBox()
        self.ev_type.addItems(["All classes", "local", "intermediate", "regional", "far", "unclassified"])
        self.ev_type.currentIndexChanged.connect(self._fill_events)
        ll.addWidget(self.ev_type)
        self.ev_table = QTableWidget()
        self.ev_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.ev_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.ev_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.ev_table.itemSelectionChanged.connect(self._event_clicked)
        ll.addWidget(self.ev_table, 1)
        self.ev_note = hint("Build events on the Events page; they are listed here.")
        ll.addWidget(self.ev_note)
        split.addWidget(left)
        right = QWidget()
        split.addWidget(right)
        split.setSizes([380, 1100])
        lay = QVBoxLayout(right)
        lay.setContentsMargins(8, 10, 12, 8)
        self.title = QLabel("Choose an event on the left, or a time below.")
        f = self.title.font()
        f.setPointSizeF(f.pointSizeF() * 1.15)
        f.setBold(True)
        self.title.setFont(f)
        self.title.setWordWrap(True)
        lay.addWidget(self.title)
        row = QHBoxLayout()
        self.prev_btn = QPushButton("Previous event")
        self.next_btn = QPushButton("Next event")
        self.prev_btn.clicked.connect(lambda: self._step(-1))
        self.next_btn.clicked.connect(lambda: self._step(1))
        row.addWidget(self.prev_btn)
        row.addWidget(self.next_btn)
        row.addSpacing(16)
        row.addWidget(QLabel("Start (UTC)"))
        self.start = QDateTimeEdit()
        self.start.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.start.setTimeZone(QTimeZone.utc())
        row.addWidget(self.start)
        row.addWidget(QLabel("Length"))
        self.length = dspin(5, 7200, 90, 10, 0, " s")
        row.addWidget(self.length)
        row.addSpacing(16)
        row.addWidget(QLabel("Filter"))
        self.kind = QComboBox()
        self.kind.addItems(["bandpass", "highpass", "lowpass", "none"])
        row.addWidget(self.kind)
        self.fmin = dspin(0.01, 49, 2.0, 0.5, 2, " Hz")
        self.fmax = dspin(0.02, 49.9, 20.0, 1, 2, " Hz")
        row.addWidget(self.fmin)
        row.addWidget(QLabel("to"))
        row.addWidget(self.fmax)
        row.addStretch(1)
        lay.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("Components"))
        self.comps = QComboBox()
        self.comps.addItems(["Vertical only", "All three"])
        row.addWidget(self.comps)
        row.addWidget(QLabel("Order"))
        self.order = QComboBox()
        self.order.addItems(["P arrival", "distance", "station"])
        row.addWidget(self.order)
        row.addWidget(QLabel("Stations at most"))
        self.max_rows = ispin(1, 200, 24)
        row.addWidget(self.max_rows)
        self.only_picked = QCheckBox("Only stations with picks")
        row.addWidget(self.only_picked)
        self.spec = QCheckBox("Spectrogram of the top trace")
        row.addWidget(self.spec)
        self.draw_btn = QPushButton("Draw")
        self.draw_btn.clicked.connect(self.load)
        row.addWidget(self.draw_btn)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(hint("Filters here are only for looking. Picking always uses the unfiltered data. "
                           "Red lines: P picks. Blue lines: S picks. Drag with the zoom tool to look closer."))
        rv = QHBoxLayout()
        rv.addWidget(QLabel("Review"))
        self.reviewer = QLineEdit()
        self.reviewer.setPlaceholderText("Your name (required)")
        self.reviewer.setMaximumWidth(170)
        self.reviewer.editingFinished.connect(self._save_reviewer)
        rv.addWidget(self.reviewer)
        self.rv_btns = {}
        for key, label, tip in (
                ("move", "Move", "Move the selected pick: then click where it should be"),
                ("delete", "Delete", "Delete the selected pick"),
                ("add_P", "Add P", "Add a P pick: then click on a trace"),
                ("add_S", "Add S", "Add an S pick: then click on a trace"),
                ("phase", "P / S", "Change the selected pick from P to S or from S to P"),
                ("reassign", "To event...", "Move the selected pick to another event"),
                ("not_eq", "Not an earthquake", "Mark the whole event as not an earthquake"),
                ("undo", "Undo", "Remove the last edit of this catalogue"),
                ("write", "Write reviewed catalogue", "Build REVIEWED_<catalogue> from the original and the edits")):
            b = QPushButton(label)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, k=key: self.review_action(k))
            rv.addWidget(b)
            self.rv_btns[key] = b
        self.snap = QCheckBox("Snap to the onset")
        self.snap.setChecked(True)
        self.snap.setToolTip("Place a moved or added pick at the onset (AIC) within 1 s of the click")
        rv.addWidget(self.snap)
        rv.addStretch(1)
        lay.addLayout(rv)
        rv2 = QHBoxLayout()
        rv2.addWidget(QLabel("Reason"))
        self.reason = QLineEdit()
        self.reason.setPlaceholderText("Why: a flag's reason is filled in when you select a flagged pick")
        rv2.addWidget(self.reason, 1)
        self.review_status = QLabel("")
        self.review_status.setWordWrap(True)
        rv2.addWidget(self.review_status, 1)
        lay.addLayout(rv2)
        self._sel, self._pending, self._traces, self._row_y = None, None, {}, {}
        self._t0, self._ax, self._faded, self._sel_artist = 0.0, None, None, None
        self.fig = FigurePane()
        lay.addWidget(self.fig, 1)
        self.fig.canvas.mpl_connect("button_press_event", self._clicked)
        self.flag_note = QLabel("")
        self.flag_note.setWordWrap(True)
        self.flag_note.setTextFormat(Qt.RichText)
        lay.addWidget(self.flag_note)
        self.flags = []
        self._buttons()
        remember_controls(self, "waveforms", {
            "length": self.length, "filter": self.kind, "fmin": self.fmin, "fmax": self.fmax, "components": self.comps,
            "order": self.order, "max_rows": self.max_rows, "only_picked": self.only_picked, "spectrogram": self.spec,
            "class": self.ev_type, "catalogue": self.ev_cat})

    def set_context(self, project, stations):
        self.project, self.stations = project, stations
        restore_controls(self)
        if project is not None:
            self.reviewer.setText((project.settings.get("review") or {}).get("reviewer", ""))
        self.refresh_events()

    # -------------------------------------------------------------- the event list

    def refresh_events(self):
        if self.project is None:
            return
        from .. import catalogue as C
        keep = self.ev_cat.currentText() or (self.project.settings.get("waveforms") or {}).get("catalogue", "")
        self.ev_cat.blockSignals(True)
        self.ev_cat.clear()
        for label, kind, ev, pk in C.available(self.project):
            self.ev_cat.addItem(label, (label, kind, ev, pk))
        i = self.ev_cat.findText(keep)
        self.ev_cat.setCurrentIndex(i if i >= 0 else 0)
        self.ev_cat.blockSignals(False)
        self._cat_chosen()

    def _cat_chosen(self, *_):
        from .. import catalogue as C
        data = self.ev_cat.currentData()
        self.list_cat = None
        if data:
            try:
                self.list_cat = C.load(*data)
            except Exception as exc:
                self.ev_note.setText(f"This catalogue could not be read: {exc}")
        self._fill_events()

    def _fill_events(self, *_):
        cat = getattr(self, "list_cat", None)
        self.ev_table.blockSignals(True)
        self.ev_table.clear()
        if cat is None or not len(cat.events):
            self.ev_table.setRowCount(0)
            self.ev_table.blockSignals(False)
            self.ev_note.setText("Build events on the Events page; they are listed here." if cat is None
                                 else "This catalogue has no events.")
            return
        ev = cat.events
        kind = self.ev_type.currentText()
        if kind != "All classes" and "type" in ev:
            ev = ev[ev["type"] == kind]
        cols = [("event_id", "Event"), ("type", "Class"), ("n_stations", "Stations"), ("nearest_SP_s", "S-P (s)")]
        cols = [(c, h) for c, h in cols if c in ev.columns]
        self.ev_table.setColumnCount(len(cols))
        self.ev_table.setHorizontalHeaderLabels([h for _, h in cols])
        self.ev_table.setRowCount(len(ev))
        for i, (_, r) in enumerate(ev.iterrows()):
            for j, (c, _) in enumerate(cols):
                v = r[c]
                text = "" if pd.isna(v) else (f"{v:.2f}" if isinstance(v, float) and c == "nearest_SP_s" else str(v))
                self.ev_table.setItem(i, j, QTableWidgetItem(text))
        self.ev_table.resizeColumnsToContents()
        self.ev_shown = list(ev["event_id"])
        self.ev_note.setText(f"{len(ev):,} events. Click one to draw its waveforms and picks; Previous and Next "
                             f"step through this list.")
        self.ev_table.blockSignals(False)

    def _event_clicked(self):
        rows = self.ev_table.selectionModel().selectedRows()
        if not rows or getattr(self, "list_cat", None) is None:
            return
        eid = self.ev_shown[rows[0].row()]
        if not self.main.busy():
            self.show_event(self.list_cat, eid, self.ev_shown)

    def _buttons(self):
        has = bool(self.order_ids) and self.current_event is not None
        self.prev_btn.setEnabled(has)
        self.next_btn.setEnabled(has)

    # -------------------------------------------------------------- events

    def show_event(self, cat, event_id, order_ids):
        self.cat, self.order_ids = cat, list(order_ids)
        ev = cat.events[cat.events["event_id"] == event_id]
        if not len(ev):
            return
        self.current_event = ev.iloc[0]
        picks = cat.picks[cat.picks["event_id"] == event_id]
        self._sel, self._pending = None, None
        self.flags = self._flags(self._event_picks())
        first = float(picks["epoch"].min()) if len(picks) else float(self.current_event["time"])
        last = float(picks["epoch"].max()) if len(picks) else first
        t0 = min(first, float(self.current_event["time"])) - 10.0
        self.length.setValue(max(60.0, last - t0 + 30.0))
        self.start.setDateTime(QDateTime.fromSecsSinceEpoch(int(t0), QTimeZone.utc()))
        self.only_picked.setChecked(True)
        self._buttons()
        self.load()

    # -------------------------------------------------------------- review (edits kept apart from the catalogue)

    def _catalogue_name(self):
        """The catalogue the edits belong to: one built on the Events page; edits to REVIEWED_X belong to X."""
        if self.cat is None or getattr(self.cat, "located", False):
            return None
        base = os.path.basename(str(getattr(self.cat, "path", "") or ""))
        if not (base.startswith("events_") and base.endswith(".csv")):
            return None
        name = base[len("events_"):-4]
        return name[len("REVIEWED_"):] if name.startswith("REVIEWED_") else name

    def _event_picks(self):
        """The event's picks with the edits applied; originals an edit changed are kept to be drawn faded."""
        from ..catalogue_review import apply_edits, load_edits
        eid = self.current_event["event_id"]
        orig = self.cat.picks[self.cat.picks["event_id"] == eid]
        self._faded = orig.iloc[0:0]
        name = self._catalogue_name()
        if self.project is None or name is None:
            return orig
        edits = load_edits(self.project.dir, name)
        if not len(edits):
            return orig
        allp, _, _ = apply_edits(self.cat.picks[["event_id", "station", "phase", "epoch"]], edits)
        mine = allp[allp["event_id"] == eid]
        keep = {(r.station, r.phase, round(float(r.epoch), 2)) for r in mine.itertuples()}
        self._faded = orig[[(r.station, r.phase, round(float(r.epoch), 2)) not in keep for r in orig.itertuples()]]
        return mine

    def _faded_for(self, sta):
        return [float(r.epoch) for r in self._faded.itertuples() if r.station == sta] if self._faded is not None else []

    def _status(self, text):
        self.review_status.setText(text)

    def _save_reviewer(self):
        if self.project is not None:
            self.project.settings["review"] = {**(self.project.settings.get("review") or {}),
                                               "reviewer": self.reviewer.text().strip()}
            self.project.save()

    def _clicked(self, event):
        tb = getattr(self.fig, "toolbar", None)
        if self._ax is None or event.inaxes is not self._ax or (tb is not None and getattr(tb, "mode", "")):
            return                                       # the zoom and pan tools keep their clicks
        if not self._row_y or event.xdata is None:
            return
        sta = min(self._row_y, key=lambda s: abs(self._row_y[s] - event.ydata))
        if abs(self._row_y[sta] - event.ydata) <= 0.6:
            self.click_at(sta, self._t0 + event.xdata)

    def click_at(self, sta, t):
        """A click at time t on station sta's trace: places a pending pick, or selects the nearest pick."""
        if self._pending in ("move", "add_P", "add_S"):
            return self._place(sta, t)
        picks = self._event_picks()
        near = picks[picks["station"] == sta]
        if not len(near):
            self._status(f"No pick at {sta} in this event.")
            return None
        r = near.iloc[int((near["epoch"] - t).abs().values.argmin())]
        if abs(float(r.epoch) - t) > 1.0:
            self._status("Click closer to a pick line to select it.")
            return None
        self._sel = (sta, r.phase, float(r.epoch))
        f = self._flag_of(sta, r.phase, float(r.epoch))
        if f is not None and not self.reason.text().strip():
            self.reason.setText(f["text"])
        self._status(f"Selected {sta} {r.phase}.")
        self._draw_selection()
        return self._sel

    def _draw_selection(self):
        if self._ax is None or self._sel is None or self._sel[0] not in self._row_y:
            return
        if self._sel_artist is not None:
            try:
                self._sel_artist.remove()
            except (ValueError, AttributeError):
                pass
        y0 = self._row_y[self._sel[0]]
        self._sel_artist, = self._ax.plot([self._sel[2] - self._t0] * 2, [y0 - 0.5, y0 + 0.5], color="#F1C40F",
                                          lw=4, alpha=0.6)
        self.fig.canvas.draw_idle()

    def _snap(self, sta, t):
        """The onset near a click (AIC within 1 s) when Snap is ticked and the trace is drawn; else the click."""
        from ..catalogue_review import aic_onset
        if not self.snap.isChecked():
            return t, False
        for times, data in self._traces.get(sta, []):
            if len(times) and times[0] <= t <= times[-1]:
                return aic_onset(times, data, t, half=1.0), True
        return t, False

    def review_action(self, key):
        from PySide6.QtWidgets import QInputDialog
        if key == "undo":
            return self._undo()
        if key == "write":
            return self._write()
        if self.project is None or self.current_event is None or self._catalogue_name() is None:
            self._status("Choose an event of a catalogue built on the Events page.")
            return None
        if not self.reviewer.text().strip():
            self._status("Give your name first: every edit records who made it.")
            return None
        if key in ("move", "add_P", "add_S"):
            if key == "move" and self._sel is None:
                self._status("Select a pick first: click near its line.")
                return None
            self._pending = key
            self._status({"move": "Click where the pick should be.", "add_P": "Click on a trace where the P is.",
                          "add_S": "Click on a trace where the S is."}[key])
            return key
        if key in ("delete", "phase", "reassign") and self._sel is None:
            self._status("Select a pick first: click near its line.")
            return None
        sta, ph, t = self._sel if self._sel else (None, None, None)
        if key == "delete":
            return self._edit("delete", station=sta, phase=ph, old=t)
        if key == "phase":
            return self._edit("phase", station=sta, phase=ph, old=t, new_phase="S" if ph == "P" else "P")
        if key == "reassign":
            ev = self.cat.events
            near = ev[(ev["time"] - float(self.current_event["time"])).abs() <= 600]
            ids = [e for e in near["event_id"] if e != self.current_event["event_id"]]
            if not ids:
                self._status("No other event within 10 minutes to move the pick to.")
                return None
            choice, ok = QInputDialog.getItem(self, "Move the pick to another event", "Event", ids, 0, False)
            return self._edit("reassign", station=sta, phase=ph, old=t, new_event_id=choice) if ok else None
        if key == "not_eq":
            return self._edit("not_earthquake")
        return None

    def _place(self, sta, t):
        key, self._pending = self._pending, None
        t2, snapped = self._snap(sta, t)
        method = "onset refinement (AIC, 1 s window)" if snapped else "by hand"
        if key == "move":
            if sta != self._sel[0]:
                self._status(f"Click on {self._sel[0]}'s trace to move its pick.")
                self._pending = key
                return None
            return self._edit("move", station=sta, phase=self._sel[1], old=self._sel[2], new=t2, method=method)
        return self._edit("add", station=sta, phase=key[-1], new=t2, method=method)

    def _edit(self, action, station="", phase="", old=None, new=None, new_phase="", new_event_id="", method="by hand"):
        from ..catalogue_review import record_edit
        before = len(self.flags)
        chk_before = self._recheck(self._event_picks())
        record_edit(self.project.dir, self._catalogue_name(), action, self.reviewer.text().strip(),
                    self.reason.text().strip(), event_id=self.current_event["event_id"], station=station, phase=phase,
                    old=old, new=new, new_phase=new_phase, new_event_id=new_event_id, method=method)
        after = self._event_picks()
        self.flags = self._flags(after)
        chk_after = self._recheck(after) if len(after) else None
        self._sel = None
        self.reason.clear()
        text = (f"Recorded: {action.replace('_', ' ')}{' ' + station + ' ' + phase if station else ''}. "
                f"Flags before {before}, now {len(self.flags)}.")
        if chk_before and chk_after:
            for k, label in (("wadati", "Wadati"), ("hypocentre", "Hypocentre")):
                b, a = chk_before[k].split(";")[0], chk_after[k].split(";")[0]
                text += f" {label}: {b}" + (f", now {a}." if a != b else ", unchanged.")
        self._status(text)
        self.load()
        return action

    def _recheck(self, picks):
        """The Wadati and hypocentre verdicts of these picks, with the Events page's settings and model."""
        from ..catalogue_review import recheck_event
        try:
            ev = self.main.events_page
            s = ev.resolved()[0]
            model = ev.current_model()[0]
            coords = dict(ev.coords or {})
            key = (id(s), len(coords))
            ctx = self._hypo_ctx if getattr(self, "_hypo_key", None) == key else None
            out = recheck_event(picks, s, model, coords or None, ctx)
            self._hypo_ctx, self._hypo_key = out["ctx"], key
            return out
        except Exception:
            return None

    def _undo(self):
        from ..catalogue_review import undo_last
        name = self._catalogue_name()
        if self.project is None or name is None:
            return None
        last = undo_last(self.project.dir, name)
        if last is None:
            self._status("No edit to undo.")
            return None
        if self.current_event is not None:
            self.flags = self._flags(self._event_picks())
            self.load()
        self._status(f"Undone: {last['action'].replace('_', ' ')} {last['station']} {last['phase']}.")
        return last

    def _write(self):
        from ..catalogue_review import write_reviewed
        name = self._catalogue_name()
        if self.project is None or name is None:
            self._status("Choose a catalogue built on the Events page.")
            return None
        s = write_reviewed(self.project.dir, name)
        self.refresh_events()
        self._status(f"Written {s['catalogue']}: {s['applied']} edits applied, {s['unmatched']} no longer find their "
                     f"pick, {s['events_removed']} events removed.")
        return s

    def _flags(self, picks):
        """The rule-based flags of the event shown (catalogue_review); only the P limit needs coordinates."""
        from ..catalogue_review import flags_for_event
        try:
            ev = self.main.events_page
            coords = dict(ev.coords or {})
            vp_min = float(min(ev.current_model()[0]["vp"])) if coords else None
        except Exception:
            coords, vp_min = {}, None

        def dist(a, b):
            la, lo, _ = coords[a]
            lb, lob, _ = coords[b]
            return float(np.hypot((lob - lo) * 111.195 * np.cos(np.radians((la + lb) / 2)), (lb - la) * 111.195))
        flags = flags_for_event(picks, coords=coords or None, vp_min=vp_min, dist=dist if coords else None)
        self._show_flags(flags, picks)
        return flags

    def _flag_of(self, station, phase, epoch):
        for f in self.flags:
            if f["station"] == station and f["phase"] == phase and abs(f["epoch"] - epoch) < 0.01:
                return f
        return None

    def _show_flags(self, flags, picks):
        n_coords = len(set(picks["station"]) & set((getattr(self.main.events_page, "coords", None) or {})))
        tail = ("" if n_coords >= 3 else " The P limit is not checked: fewer than three of these stations have "
                "coordinates.")
        if not flags:
            self.flag_note.setText("<span style='color:#5B6670'>No pick of this event is flagged by the rules." + tail +
                                   "</span>")
            return
        items = [f"<span style='color:{'#C0392B' if f['severity'] == 'sure' else '#B07100'}'>&#9660; <b>{f['station']} "
                 f"{f['phase']}</b> ({'sure' if f['severity'] == 'sure' else 'check'}): {f['text']}</span>"
                 for f in sorted(flags, key=lambda f: (f["severity"] != "sure", f["station"]))]
        self.flag_note.setText(f"<b>{len(flags)} picks flagged by the rules</b> (marked &#9660; above their lines):<br>"
                               + "<br>".join(items) + (f"<br><span style='color:#5B6670'>{tail.strip()}</span>"
                                                       if tail else ""))

    def _step(self, k):
        if self.current_event is None or not self.order_ids:
            return
        try:
            i = self.order_ids.index(self.current_event["event_id"]) + k
        except ValueError:
            return
        if 0 <= i < len(self.order_ids):
            self.show_event(self.cat, self.order_ids[i], self.order_ids)

    # -------------------------------------------------------------- drawing

    def load(self):
        if self.project is None or self.main.busy():
            return
        t0 = float(self.start.dateTime().toSecsSinceEpoch())
        t1 = t0 + self.length.value()
        flt = W.Filter(self.kind.currentText(), self.fmin.value(), self.fmax.value())
        picks = None
        if self.current_event is not None and self.cat is not None:
            picks = self._event_picks()
        stations = set(picks["station"]) if (picks is not None and self.only_picked.isChecked() and len(picks)) else None
        comps = "Z0" if self.comps.currentIndex() == 0 else None
        coords = None
        if self.stations is not None:
            coords = {r.station: (r.lat, r.lon) for r in self.stations.itertuples(index=False) if r.lat == r.lat}
        centre = None
        if self.current_event is not None and self.current_event.get("latitude", np.nan) == self.current_event.get("latitude", np.nan):
            centre = (float(self.current_event["latitude"]), float(self.current_event["longitude"]))
        order, p = self.order.currentText(), self.project

        def job(progress, stop):
            st, chunk = W.load(p, t0, t1, stations=stations, channels=comps)
            st = W.process(st, flt, t0, t1) if len(st) else st
            return W.section(st, picks, order, coords, centre), chunk, flt.describe(), t0, t1

        self.fig.note.setText("Reading the prepared data...")
        self.main.run_worker(workers.TaskWorker(job), self._draw, self._failed)

    def _draw(self, result):
        rows, chunk, ftext, t0, t1 = result
        rows = rows[: self.max_rows.value()]
        fig = self.fig.figure
        fig.clear()
        if not rows:
            days = W.prepared_days(self.project) if self.project is not None else ""
            self.fig.blank(("No prepared data covers this window. " + (f"Prepared: {days}. " if days else "") +
                            "Choose an event from those days, or prepare this day on the Prepare page.")
                           if chunk is None else "No data for these stations in this window.")
            return
        spec = self.spec.isChecked()
        if spec:
            ax, axs = fig.subplots(2, 1, sharex=True, gridspec_kw={"height_ratios": [4, 1]})
        else:
            ax = fig.add_subplot(111)
        self._row_y, self._traces = {}, {}
        for i, (label, sta, pieces, mine) in enumerate(rows):
            y0 = len(rows) - 1 - i
            self._row_y[sta], self._traces[sta] = y0, pieces
            for tf in self._faded_for(sta):             # an original pick changed by an edit: faded and dashed
                ax.plot([tf - t0] * 2, [y0 - 0.45, y0 + 0.45], color="#9AA5B1", lw=1.0, ls="--")
            for times, data in pieces:
                ax.plot(times - t0, y0 + 0.45 * data, lw=0.5, color="#1D2730")
            if mine is not None and len(mine):
                for r in mine.itertuples(index=False):
                    c = P_COLOUR if r.phase == "P" else S_COLOUR
                    ax.plot([r.epoch - t0] * 2, [y0 - 0.45, y0 + 0.45], color=c, lw=1.3)
                    f = self._flag_of(r.station, r.phase, r.epoch)
                    if f is not None:                    # a flagged pick: marked above its line
                        ax.plot([r.epoch - t0], [y0 + 0.5], marker="v", ms=7, ls="none",
                                color="#C0392B" if f["severity"] == "sure" else "#E08E0B")
        self._t0, self._ax, self._sel_artist = t0, ax, None
        ax.set_yticks(range(len(rows)))
        ax.set_yticklabels([r[0] for r in reversed(rows)], fontsize=7)
        ax.set_xlim(0, t1 - t0)
        ax.set_ylim(-0.7, len(rows) - 0.3)
        style_axes(ax)
        when = datetime.fromtimestamp(t0, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        if spec:
            f, ts, sxx = W.spectrogram_data(self._top_trace(rows), 256)
            axs.pcolormesh(ts - t0, f, sxx, shading="auto", cmap="magma")
            axs.set_ylabel("Hz", fontsize=7)
            axs.set_xlabel(f"seconds after {when} UTC", fontsize=8)
            style_axes(axs)
        else:
            ax.set_xlabel(f"seconds after {when} UTC", fontsize=8)
        fig.tight_layout()
        self.fig.canvas.draw_idle()
        if self.current_event is not None:
            e = self.current_event
            where = ""
            if e.get("latitude", np.nan) == e.get("latitude", np.nan):
                where = f", {e['latitude']:.3f} N {e['longitude']:.3f} E, depth {e['depth']:.1f} km"
            self.title.setText(f"Event {e['event_id']}, {e.get('type', '')}{where}")
        else:
            self.title.setText(f"{when} UTC, {self.length.value():g} s")
        self.fig.note.setText(f"{len(rows)} traces, {ftext}, from the {chunk} prepared files.")

    def _top_trace(self, rows):
        from obspy import Trace
        times, data = rows[0][2][0]
        tr = Trace(np.nan_to_num(data))
        tr.stats.sampling_rate = 1.0 / np.median(np.diff(times)) if len(times) > 1 else 100.0
        from obspy import UTCDateTime
        tr.stats.starttime = UTCDateTime(float(times[0]))
        return tr

    def _failed(self, text):
        show_error(self, "Could not draw the waveforms", text, self.main.folders())
