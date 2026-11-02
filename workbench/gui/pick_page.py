"""Stage 3, Pick."""

import pandas as pd
import os

from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QGridLayout, QGroupBox, QHBoxLayout, QListWidget, QMessageBox,
                               QLabel, QProgressBar, QPushButton, QTableWidget, QTabWidget,
                               QVBoxLayout, QWidget)

from ..associate import coords_from
from ..picking import (DEFAULT_THRESH, MULTISTATION, PICKERS, PickRun, thresholds, PickSettings, device_info, device_text, estimate_text,
                       load_result, measure_speed, prepared_sets, prepared_units, summarise_days,
                       threshold_sweep)
from ..prepare import CHUNK_LABELS
from . import workers
from .common import MUTED, VERDICT_COLOURS, FigurePane, dspin, fill_table, hint, style_axes, show_error



class PickPage(QWidget):
    def __init__(self, window):
        super().__init__()
        self.main = window
        self.project = None
        self.ctx = None
        self.info = None
        self.measured = None
        self.cache = {}
        self.coords = {}
        self.settings = PickSettings()
        self._filling = False
        self._build()

    # -------------------------------------------------------------- layout

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 8)
        self.device = QLabel("Checking for a GPU...")
        f = self.device.font()
        f.setPointSizeF(f.pointSizeF() * 1.1)
        f.setBold(True)
        self.device.setFont(f)
        lay.addWidget(self.device)
        self.estimate = QLabel("")
        self.estimate.setWordWrap(True)
        lay.addWidget(self.estimate)

        row = QHBoxLayout()
        box = QGroupBox("Settings")
        form = QFormLayout(box)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        for c, text in enumerate(("Picker", "P threshold", "S threshold")):
            lab = QLabel(text)
            lab.setStyleSheet("font-weight: 600")
            grid.addWidget(lab, 0, c)
        self.use, self.p_thr, self.s_thr = {}, {}, {}
        for i, (model, weights, label, note) in enumerate(PICKERS, 1):
            cb = QCheckBox(label)
            cb.setToolTip(note)
            pt, st = DEFAULT_THRESH[(model, weights)]
            ps, ss = dspin(0.01, 0.99, pt, 0.01, 2), dspin(0.01, 0.99, st, 0.01, 2)
            for w in (ps, ss):
                w.setToolTip(f"The authors' value is {pt:g} for P and {st:g} for S.")
                w.valueChanged.connect(self._edited)
            grid.addWidget(cb, i, 0)
            grid.addWidget(ps, i, 1)
            grid.addWidget(ss, i, 2)
            self.use[(model, weights)], self.p_thr[(model, weights)], self.s_thr[(model, weights)] = cb, ps, ss
            cb.toggled.connect(self._edited)
        form.addRow(grid)
        reset = QPushButton("Reset thresholds to the authors' values")
        reset.clicked.connect(self._reset_thresholds)
        form.addRow("", reset)
        self.own_box = QGroupBox("Your own weights (optional feature)")
        ol = QFormLayout(self.own_box)
        orow = QHBoxLayout()
        self.own_type = QComboBox()
        self.own_type.addItems(["PhaseNet", "EQTransformer"])
        self.own_p, self.own_s = QDoubleSpinBox(), QDoubleSpinBox()
        for sp, lab in ((self.own_p, "P "), (self.own_s, "S ")):
            sp.setRange(0.01, 0.99)
            sp.setSingleStep(0.01)
            sp.setValue(0.30)
            sp.setPrefix(lab)
        add_own = QPushButton("Add a saved model...")
        add_own.clicked.connect(self._add_own)
        for w in (self.own_type, self.own_p, self.own_s, add_own):
            orow.addWidget(w)
        ol.addRow(orow)
        self.own_list = QListWidget()
        self.own_list.setMaximumHeight(70)
        ol.addRow(self.own_list)
        rm_own = QPushButton("Remove the selected model")
        rm_own.clicked.connect(self._remove_own)
        ol.addRow(rm_own)
        ol.addRow(hint("A PhaseNet or EQTransformer saved with SeisBench's model.save() (its .json and .pt). It picks "
                       "alongside the pickers above and is named after its file, for example PhaseNet-own-kamchatka_v1."))
        form.addRow(self.own_box)
        from .. import features as _FT
        self.own_box.setVisible(_FT.enabled("own_weights"))
        form.addRow("", hint("Each picker has its own threshold; the starting values are its authors': VolPick "
                             "PhaseNet 0.39 and VolPick EQTransformer 0.22 from their weights, PhaseNO 0.3, EdgePhase "
                             "0.05, and 0.3 for PhaseNet and EQTransformer, a common starting value. A run's folder name "
                             "records each picker's thresholds, so changing one starts a new run instead of mixing "
                             "results. Hover over a picker for its source."))
        form.addRow("Preprocessing", QLabel("Demean only"))
        form.addRow("", hint("Except PhaseNO (1 Hz high-pass) and EdgePhase (1 to 45 Hz band-pass): those are the "
                             "filters their authors trained them with. Filters for looking at waveforms are on the "
                             "Waveforms page."))
        self.prepared = QComboBox()
        self.day_from, self.day_to = QComboBox(), QComboBox()
        form.addRow("Prepared data", self.prepared)
        dl = QHBoxLayout()
        dl.addWidget(self.day_from)
        dl.addWidget(QLabel("to"))
        dl.addWidget(self.day_to)
        form.addRow("Days", dl)
        self.prepared.currentIndexChanged.connect(self._prepared_changed)
        self.day_from.currentIndexChanged.connect(self._edited)
        self.day_to.currentIndexChanged.connect(self._edited)
        row.addWidget(box, 2)

        res = QGroupBox("Results")
        rl = QVBoxLayout(res)
        self.headline = QLabel("No run yet for these settings.")
        self.refresh_btn = QPushButton("\u21bb Refresh")
        self.refresh_btn.setToolTip("Read the results again; during a run, the hours finished so far")
        self.refresh_btn.clicked.connect(self.refresh_results)
        f = self.headline.font()
        f.setPointSizeF(f.pointSizeF() * 1.5)
        f.setBold(True)
        self.headline.setFont(f)
        self.headline.setWordWrap(True)
        head = QHBoxLayout()
        head.addWidget(self.headline, 1)
        self.show_run = QComboBox()
        self.show_run.addItem("Show: the run for these settings", "")
        self.show_run.setToolTip("Any run in this project, including imported and combined ones")
        self.show_run.currentIndexChanged.connect(lambda _=None: self.show_results())
        head.addWidget(self.show_run)
        head.addWidget(self.refresh_btn)
        rl.addLayout(head)
        self.verdicts = QLabel("")
        self.verdicts.setWordWrap(True)
        rl.addWidget(self.verdicts)
        rl.addWidget(hint("Picks per station per day, median over the days picked: under 100 usual, "
                          "100 to 400 high, over 400 very high."))
        self.tabs = QTabWidget()
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.tabs.addTab(self.table, "Pick rate")
        self.sweep = FigurePane()
        self.tabs.addTab(self.sweep, "Threshold sweep")
        self.daily = FigurePane()
        self.tabs.addTab(self.daily, "Picks per day")
        rl.addWidget(self.tabs, 1)
        self.where = hint("")
        rl.addWidget(self.where)
        row.addWidget(res, 3)
        lay.addLayout(row, 1)

        run = QHBoxLayout()
        self.measure_btn = QPushButton("Measure speed")
        self.measure_btn.clicked.connect(self.check)
        self.run_btn = QPushButton("Pick")
        self.run_btn.clicked.connect(self.start)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop)
        self.again_btn = QPushButton("Start again...")
        self.again_btn.setToolTip("Move this run's picks into _cleared and pick every hour again")
        self.again_btn.clicked.connect(self.start_again)
        self.import_btn = QPushButton("Import picks...")
        self.import_btn.setToolTip("Use picks made elsewhere, for example in a notebook, as a pick run")
        self.import_btn.clicked.connect(lambda: self.main.import_picks())
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(10)
        self.progress_text = QLabel("")
        self.why = QLabel("")
        self.why.setWordWrap(True)
        self.why.setStyleSheet("color: #8A5A00;")
        for w in (self.measure_btn, self.run_btn, self.stop_btn, self.again_btn, self.import_btn, self.why):
            run.addWidget(w)
        run.addWidget(self.progress, 1)
        run.addWidget(self.progress_text, 2)
        lay.addLayout(run)

    # -------------------------------------------------------------- context

    def set_stage1(self, project, ctx, stations=None):
        self.coords = coords_from(stations)
        for (m, w), cb in self.use.items():
            if m in MULTISTATION:
                cb.setEnabled(len(self.coords) >= 2)
                if len(self.coords) < 2:
                    cb.setChecked(False)
                    cb.setToolTip("Needs a station file with coordinates, chosen on the Open page.")
        if project is not self.project:
            self.settings = PickSettings.from_json(project.settings.get("picking"))
            self.measured = None
        self.project, self.ctx = project, ctx
        self.refresh()
        self.apply_features()

    def refresh(self):
        if self.project is None:
            return
        self._filling = True
        s = self.settings
        chosen = {(m["model"], m["weights"]) for m in s.models}
        for key, cb in self.use.items():
            cb.setChecked(key in chosen)
        for m in s.models:
            key = (m["model"], m["weights"])
            if key in self.p_thr:
                pt, st = thresholds(m)
                self.p_thr[key].setValue(pt)
                self.s_thr[key].setValue(st)
        sets = prepared_sets(self.project)
        self.prepared.clear()
        for chunk in sets:
            self.prepared.addItem(CHUNK_LABELS[chunk], chunk)
        if sets:
            i = self.prepared.findData(s.prepared)
            self.prepared.setCurrentIndex(i if i >= 0 else 0)
            s.prepared = self.prepared.currentData()
        self._fill_days(sets.get(s.prepared, []))
        self._filling = False
        self.apply_features()
        self._update_estimate()
        self._fill_show_runs()
        self.show_results()
        self._buttons()

    def _fill_days(self, days):
        for box, value, default in ((self.day_from, self.settings.date_from, 0),
                                    (self.day_to, self.settings.date_to, len(days) - 1)):
            box.clear()
            for d in days:
                box.addItem(d, d)
            if days:
                i = box.findData(value)
                box.setCurrentIndex(i if i >= 0 else default)
        self.settings.date_from = self.day_from.currentData() or ""
        self.settings.date_to = self.day_to.currentData() or ""

    def _prepared_changed(self, *_):
        if self._filling:
            return
        self.settings.prepared = self.prepared.currentData() or "day"
        self._filling = True
        self._fill_days(prepared_sets(self.project).get(self.settings.prepared, []))
        self._filling = False
        self._edited()

    def _reset_thresholds(self):
        for key, (pt, st) in DEFAULT_THRESH.items():
            if key in self.p_thr:
                self.p_thr[key].setValue(pt)
                self.s_thr[key].setValue(st)

    def _edited(self, *_):
        if self._filling or self.project is None:
            return
        s = self.settings
        s.models = [{"model": m, "weights": w, "p": round(self.p_thr[(m, w)].value(), 2),
                     "s": round(self.s_thr[(m, w)].value(), 2)}
                    for (m, w), cb in self.use.items() if cb.isChecked()] + self._own_in_use()
        s.date_from = self.day_from.currentData() or ""
        s.date_to = self.day_to.currentData() or ""
        self.project.settings["picking"] = s.to_json()
        self.project.save()
        self.measured = None
        self._update_estimate()
        self.show_results()
        self._buttons()

    def _own_in_use(self):
        """Own models run only while the feature is switched on."""
        from .. import features as FT
        return [dict(m) for m in (self.settings.own_models or [])] if FT.enabled("own_weights") else []

    def apply_features(self):
        from .. import features as FT
        on = FT.enabled("own_weights")
        self.own_box.setVisible(on)
        s = self.settings
        own = [m for m in s.models if str(m.get("weights", "")).startswith("file:")]
        if not on and own:                            # switched off: never run, whatever was added before
            s.models = [m for m in s.models if m not in own]
            if self.project is not None:
                self.project.settings["picking"] = s.to_json()
                self.project.save()
        self._show_own()

    def _show_own(self):
        from ..picking import model_label
        self.own_list.clear()
        for m in self.settings.own_models or []:
            self.own_list.addItem(f"{model_label(m['model'], m['weights'])}: P {m['p']:g}, S {m['s']:g}   "
                                  f"({m['weights'][5:]})")

    def _add_own(self):
        from ..picking import OWN, model_label, own_base
        path, _ = QFileDialog.getOpenFileName(self, "A model saved with SeisBench", "", "SeisBench model (*.json *.pt)")
        if not path:
            return
        base = own_base(path)
        if not (os.path.exists(base + ".json") and os.path.exists(base + ".pt")):
            QMessageBox.warning(self, "Incomplete model", f"{base}.json and {base}.pt must both be there.")
            return
        entry = {"model": self.own_type.currentText(), "weights": OWN + base, "p": round(self.own_p.value(), 2),
                 "s": round(self.own_s.value(), 2)}
        label = model_label(entry["model"], entry["weights"])
        self.settings.own_models = [m for m in (self.settings.own_models or [])
                                    if model_label(m["model"], m["weights"]) != label] + [entry]
        self._show_own()
        self._edited()

    def _remove_own(self):
        rows = sorted({i.row() for i in self.own_list.selectedIndexes()}, reverse=True)
        own = list(self.settings.own_models or [])
        for r in rows:
            own.pop(r)
        self.settings.own_models = own
        self._show_own()
        self._edited()

    def _buttons(self):
        busy = self.main.busy()
        ok = bool(self.settings.models) and bool(self.settings.date_from)
        torch_ok = self.info is not None and self.info["torch"] is not None
        self.run_btn.setEnabled(ok and torch_ok and not busy)
        self.measure_btn.setEnabled(ok and not busy)
        # A greyed-out button always says why.
        if getattr(self, "_running", False):
            why = ""
        elif busy:
            why = ("Another job is running (see the bar at the bottom of the window, for example the check of the data "
                   "folder after opening). Pick and Measure speed come back when it finishes.")
        elif not self.settings.models:
            why = "Tick at least one picker."
        elif not self.settings.date_from:
            why = ("No prepared days to pick. Run Prepare first. If the project came from another computer, open it "
                   "from the start page choosing this computer's data folder and the same results folder.")
        elif not torch_ok:
            why = "PyTorch could not be loaded on this computer, so picking cannot run here."
        else:
            why = ""
        self.why.setText(why)
        self.why.setVisible(bool(why))

    # -------------------------------------------------------------- device and estimate

    def shown(self):
        if self.project is None:
            return
        self.refresh()
        if self.info is None or (self.measured is None and self.settings.date_from):
            self.check()

    def check(self):
        if self.main.busy() or self.project is None:
            return
        p, s, cache, coords = self.project, PickSettings.from_json(self.settings.to_json()), self.cache, dict(self.coords)

        def job(progress, stop):
            info = device_info()
            measured = None
            if info["torch"] is not None and s.date_from and s.models:
                try:
                    measured = measure_speed(p, s, cache=cache, coords=coords)
                except Exception as exc:
                    measured = {"error": f"{type(exc).__name__}: {exc}"}
            return info, measured

        self.estimate.setText("Checking the device and timing the models on 10 minutes of your prepared "
                              "data. The first time, the model weights are downloaded.")
        self.estimate.setStyleSheet(MUTED)
        self.progress.setRange(0, 0)
        self.main.run_worker(workers.TaskWorker(job), self._checked, self._failed)
        self._buttons()

    def _checked(self, result):
        info, measured = result
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        self.info = info
        self.device.setText(device_text(info))
        if measured and "error" in measured:
            self.measured = None
            self.estimate.setText("Could not measure speed: " + measured["error"])
            self.estimate.setStyleSheet("color: #A61B1B")
        else:
            if measured:
                self.cache = measured.pop("cache", self.cache)
            self.measured = measured
            self._update_estimate()
        self._buttons()

    def _update_estimate(self):
        if self.info is None or self.project is None:
            return
        self.estimate.setStyleSheet("")
        if not self.settings.date_from:
            self.estimate.setText("Nothing prepared yet. Prepare the data in Stage 2, then come back.")
            return
        if self.measured is None:
            self.estimate.setText("Speed not measured for these models yet. Press Measure speed.")
            return
        units = [u for u in prepared_units(self.project, self.settings.prepared)
                 if self.settings.date_from <= u["day"] <= self.settings.date_to]
        n_sta = max((u["stations"] for u in units), default=0)
        n_days = len({u["day"] for u in units})
        per = ", ".join(f"{k} {v:.2f} s" for k, v in self.measured["per_model"].items())
        self.estimate.setText(estimate_text(self.measured, n_sta, n_days, self.info,
                                            " and ".join(self.settings.labels))
                              + f" Per station-hour: {per}.")

    # -------------------------------------------------------------- run

    def start(self):
        if self.main.busy():
            return
        p, s, cache, coords = self.project, PickSettings.from_json(self.settings.to_json()), self.cache, dict(self.coords)

        def job(progress, stop):
            return PickRun(p, s, progress=progress, stop=stop, cache=cache, coords=coords).run()

        worker = workers.TaskWorker(job)
        worker.progress.connect(self._on_progress)
        self._running = True
        self.headline.setText("Picking. The results appear here when the run stops or finishes.")
        self.headline.setStyleSheet("")
        self.progress.setRange(0, 0)
        self.progress_text.setText("Loading the models and reading the first hour")
        self.stop_btn.setEnabled(True)
        self.main.run_worker(worker, self._finished, self._failed)
        self._buttons()

    def stop(self):
        self.main.stop_worker()
        self.stop_btn.setEnabled(False)
        self.progress_text.setText("Stopping: the hour in progress is left to be picked again, then the results of "
                                   "the finished hours are written. Finished hours are kept.")

    def _on_progress(self, info):
        if "message" in info:                              # stopping, or writing the results file
            self.progress_text.setText(info["message"])
            return
        self.progress.setRange(0, info["total"])
        self.progress.setValue(info["n"])
        done = f" {info['skipped']} hours were already done." if info["skipped"] else ""
        left = info["left"]
        left_text = f"{left / 3600:.1f} h" if left > 5400 else f"{left / 60:.0f} min"
        guess = " (estimated from the first hours; more precise as hours finish)" if info["n"] <= 3 else ""
        self.progress_text.setText(f"Hour {info['n']} of {info['total']} ({info['hour']}). "
                                   f"{info['picks']:,} picks in that hour. About {left_text} left{guess}.{done}")
        self.headline.setText(f"Picking: hour {info['n']:,} of {info['total']:,}. The results appear here when the "
                              f"run stops or finishes.")
        self.headline.setStyleSheet("")

    def _finished(self, result):
        self._running = False
        self.stop_btn.setEnabled(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        repaired = (f" {result['hours_repaired']} hours recorded as done by an earlier version without any data "
                    f"read were picked again." if result.get("hours_repaired") else "")
        self.progress_text.setText(("Stopped. " if result["stopped"] else "Finished. ")
                                   + f"{result['hours_run']} hours picked in {result['took_s']:.0f} s, "
                                   f"{result['picks']:,} picks in total.{repaired}")
        if result.get("stopped_unreadable"):
            self.progress_text.setText("Stopped. " + result["stopped_unreadable"])
            QMessageBox.warning(self, "The data cannot be read", result["stopped_unreadable"])
        self.show_results()
        self._buttons()
        self.main.picks_changed()

    def _failed(self, text):
        self._running = False
        self.stop_btn.setEnabled(False)
        self.progress.setRange(0, 1)
        self.progress_text.setText("")
        self.show_results()
        self._buttons()
        show_error(self, "Stage 3 failed", text, self.main.folders())

    # -------------------------------------------------------------- results

    def _partial(self):
        """A run that stopped or crashed part-way: how far it got, so nothing finished is redone."""
        if self.project is None or not self.settings.models:
            return ""
        try:
            run = PickRun(self.project, self.settings, coords=dict(self.coords))
            plan = run.plan()
            done = run._done()
        except Exception:
            return ""
        n = sum(1 for h in plan if done.get((self.settings.tag, h[0])) == h[4])
        if not n:
            return ""
        return (f"Stopped part-way: {n:,} of {len(plan):,} hours picked. Press Pick to continue; the finished hours "
                f"are kept and not picked again.")

    def refresh_results(self):
        """On request only: during a run, the hours finished so far; otherwise the results read again."""
        from ..picking import partial_result
        if self.project is None:
            return None
        if getattr(self, "_running", False):
            r = partial_result(self.project, self.settings)
            if len(r["picks"]):
                self._draw(r, partial=True)
            else:
                self.headline.setText("So far: no finished hour yet.")
            return r
        self.show_results()
        return None

    def start_again(self):
        """Move this run's picks into _cleared and pick every hour again; nothing is deleted."""
        from .clear_dialog import clear
        if self.project is None or getattr(self, "_running", False) or self.main.busy():
            QMessageBox.information(self, "A job is running", "Stop or finish the current run first.")
            return None
        run_dir = self.project.dir / "02_picks" / self.settings.tag
        if not run_dir.exists():
            QMessageBox.information(self, "Nothing to start again", "This run has no picks yet: press Pick.")
            return None
        if QMessageBox.question(self, "Start this run again",
                                f"Move the picks of {self.settings.tag} into _cleared in the results folder and pick "
                                f"every hour again when you press Pick? Nothing is deleted.") != QMessageBox.Yes:
            return None
        dest = clear(self.project.dir, [run_dir])
        self.main.statusBar().showMessage(f"The earlier picks were moved to {dest}. Press Pick to start again.", 20000)
        self.show_results()
        self.main.picks_changed()
        return dest

    def _fill_show_runs(self):
        from .events_page import pick_runs
        keep = self.show_run.currentData()
        self.show_run.blockSignals(True)
        self.show_run.clear()
        self.show_run.addItem("Show: the run for these settings", "")
        for lab, path in (pick_runs(self.project) if self.project else []):
            if lab != self.settings.tag:
                self.show_run.addItem("Show: " + lab, str(path))
        i = self.show_run.findData(keep)
        self.show_run.setCurrentIndex(max(i, 0))
        self.show_run.blockSignals(False)

    def show_results(self):
        if getattr(self, "_running", False):
            return                                     # never show an old run's state while this one is going
        other = self.show_run.currentData() if hasattr(self, "show_run") else ""
        if other and self.project is not None:
            from pathlib import Path as _Path
            from ..picking import run_result
            r = run_result(_Path(other).parent)
            if r and len(r["picks"]):
                self._draw(r)
                if r.get("estimated_rates"):
                    self.where.setText(self.where.text() + ". This run was imported or combined, so its rates are "
                                       "estimated: each station-day with picks counts as a full day of data.")
                return
        r = load_result(self.project, self.settings) if self.project else None
        if not r or not len(r["picks"]):
            part = self._partial()
            self.headline.setText(part or "No run yet for these settings.")
            self.headline.setStyleSheet("color: #8A6A00" if part else "")
            self.verdicts.setText("")
            self.where.setText("")
            fill_table(self.table, [], [("station", "Station", None)])
            self.sweep.blank("Pick first.")
            self.daily.blank("Pick first.")
            return
        self._draw(r)

    def _draw(self, r, partial=False):
        rows, heads = summarise_days(r["rates"])
        lines = []
        first = None
        for m, h in heads.items():
            colour = VERDICT_COLOURS.get(h["label"], "#1D2730")
            first = first or (m, h, colour)
            nc = h.get("very_high", h.get("not_credible", []))
            if h["label"] in ("very high", "not credible") or not nc:
                lines.append(f"<span style='color:{colour}'><b>{m}</b>: {h['median']:,.0f} picks per station "
                             f"per day. {h['text']}</span>")
            else:
                where = ", ".join(nc[:8]) + (" and more" if len(nc) > 8 else "")
                lines.append(f"<span style='color:{colour}'><b>{m}</b>: {h['median']:,.0f} picks per station per "
                             f"day across the network, {h['label']}. On their own, {where} "
                             f"{'is' if len(nc) == 1 else 'are'} very high: compare with their waveforms or raise "
                             f"this picker's threshold.</span>")
        if first:
            m, h, colour = first
            self.headline.setText(("So far: " if partial else "") + f"{m}: {h['median']:,.0f} picks per station per day")
            self.headline.setStyleSheet(f"color: {colour}")
        self.verdicts.setText("<br>".join(lines))
        fill_table(self.table, rows, [("model", "Model", None), ("station", "Station", None),
                                      ("days", "Days", "{:.0f}"), ("picks", "Picks", "{:,.0f}"),
                                      ("picks_per_day", "Picks per day", "{:,.0f}"),
                                      ("verdict", "Verdict", None)], "verdict", VERDICT_COLOURS)
        self.where.setText(f"{len(r['picks']):,} picks in {r['master']}")
        self._draw_sweep(r["picks"])
        self._draw_daily(r["picks"])

    def _draw_sweep(self, picks):
        start = self.settings.lowest_threshold
        if self.show_run.currentData() and len(picks) and "confidence" in picks:
            start = max(0.05, round(float(picks["confidence"].min()) - 0.0049, 2))
        sw = threshold_sweep(picks, start=start)
        fig = self.sweep.figure
        fig.clear()
        axes = fig.subplots(1, 2, sharey=True)
        for ax, ph in zip(axes, ["P", "S"]):
            for m in sorted(sw["model"].unique()) if len(sw) else []:
                d = sw[(sw["model"] == m) & (sw["phase"] == ph)]
                ax.plot(d["threshold"], d["picks"].clip(lower=1), marker="o", ms=3, label=m)
            vals = sw.loc[sw["phase"] == ph, "picks"] if len(sw) else []
            if len(vals) and vals.max() > 20 * max(vals.min(), 1):
                ax.set_yscale("log")
            ax.set_title(f"{ph} picks surviving", fontsize=9)
            ax.set_xlabel("threshold", fontsize=8)
            ax.grid(alpha=0.3)
            style_axes(ax)
        axes[0].set_ylabel("picks", fontsize=8)
        axes[0].legend(fontsize=8)
        fig.tight_layout()
        self.sweep.canvas.draw_idle()
        self.sweep.note.setText("How many picks survive a higher threshold, so the choice can be defended. "
                                "It starts at the threshold used for picking.")

    def _draw_daily(self, picks):
        fig = self.daily.figure
        fig.clear()
        ax = fig.add_subplot(111)
        d = picks.assign(day=pd.to_datetime(picks["time_UTC"].str[:10]))
        daily = d.groupby(["day", "model"]).size().unstack(fill_value=0)
        if len(daily):                                     # every calendar day: a day with no picks is a gap
            daily = daily.reindex(pd.date_range(daily.index.min(), daily.index.max(), freq="D"))
        for m in daily.columns:
            ax.plot(daily.index, daily[m].values, lw=1.2, marker="o", ms=2.5, label=m)
        ax.set_ylabel("picks per day", fontsize=8)
        ax.legend(fontsize=8)
        style_axes(ax)
        fig.autofmt_xdate()
        fig.tight_layout()
        self.daily.canvas.draw_idle()
        self.daily.note.setText("All stations together, before association. Check sudden jumps on the Waveforms "
                                "page. A gap is a day with no picks: not picked yet, or no data.")
