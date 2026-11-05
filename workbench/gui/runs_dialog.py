"""Runs: every pick run of the project in one table, with import, combine, raise threshold, rename and delete."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QCheckBox)

from .. import runs as R
from . import workers
from .common import hint


def run_folders(project):
    from .events_page import pick_runs
    return [Path(path).parent for _lab, path in pick_runs(project)] if project is not None else []


class RunsDialog(QDialog):
    COLS = ["Name", "Made by", "Pickers (lowest probability)", "Days", "Picks", "Size"]

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle("Runs")
        self.resize(1000, 460)
        lay = QVBoxLayout(self)
        lay.addWidget(hint("Every pick run of this project. Days, picks and thresholds appear once a run has been "
                           "counted (in the background, once). Removing a run moves it to the Recycle Bin."))
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.buttons = {}
        for key, text in (("import", "Import..."), ("combine", "Combine..."), ("raise", "Raise threshold..."),
                          ("rename", "Rename..."), ("delete", "Remove"), ("folder", "Open folder")):
            b = QPushButton(text)
            b.clicked.connect(getattr(self, f"do_{key}"))
            row.addWidget(b)
            self.buttons[key] = b
        row.addStretch(1)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        self.fill()

    # -------------------------------------------------------------- table

    def fill(self):
        self.infos = [R.run_info(d) for d in run_folders(self.main.project)]
        self.table.setRowCount(len(self.infos))
        missing = []
        for i, info in enumerate(self.infos):
            pick = ", ".join(f"{m} {t:g}" for m, t in info["pickers"].items()) if info["pickers"] else "counting..."
            if info["pickers"] is None:
                missing.append(info["path"])
            vals = [info["label"], info["made_by"], pick, "" if info["days"] is None else str(info["days"]),
                    "" if info["picks"] is None else f"{info['picks']:,}", f"{info['size_mb']:,.0f} MB"]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                it.setToolTip(f"Folder: {info['folder']}")
                self.table.setItem(i, c, it)
        if missing and not self.main.busy():
            from .pick_page import count_runs
            worker = workers.TaskWorker(count_runs, runs=missing)
            worker.progress.connect(workers.on_main(lambda info: self.note.setText(str(info.get("text", ""))), self))
            self.main.run_worker(worker, lambda _r: self._after_count(), lambda msg: self.note.setText(msg))

    def _after_count(self):
        from PySide6.QtCore import QTimer
        if self.main.busy():
            QTimer.singleShot(120, self._after_count)
            return
        self.note.setText("")
        self.fill()

    def selected(self):
        r = self.table.currentRow()
        if r < 0 or r >= len(self.infos):
            self.note.setText("Choose a run in the table first.")
            return None
        return self.infos[r]

    def _changed(self):
        self.main.picks_changed()
        self.fill()

    # -------------------------------------------------------------- actions

    def do_import(self):
        self.accept()
        self.main.import_picks()

    def do_combine(self):
        dlg = CombineDialog(self.main)
        self._combine = dlg
        if dlg.exec() == QDialog.Accepted and dlg.result_path:
            self._changed()

    def do_folder(self):
        info = self.selected()
        if info:
            QDesktopServices.openUrl(QUrl.fromLocalFile(info["path"]))

    def do_rename(self):
        info = self.selected()
        if not info:
            return
        text, ok = QInputDialog.getText(self, "Rename", "Name shown for this run (its folder keeps its name):",
                                        QLineEdit.Normal, info["label"])
        if ok and text.strip():
            R.set_label(info["path"], text)
            self._changed()

    def do_delete(self):
        info = self.selected()
        if not info:
            return
        pp = getattr(self.main, "pick_page", None)
        if self.main.busy() and pp is not None and getattr(pp, "_running", False) and \
                info["folder"] == pp.settings.tag:
            self.note.setText("This run is being picked: stop it first.")
            return
        made, built = R.dependents(self.main.project.dir, info["folder"])
        warn = []
        if made:
            warn.append("These runs were made from it and could not be built again: " + ", ".join(made) + ".")
        if built:
            warn.append("The current catalogue was built from it; the catalogue stays, but could not be rebuilt.")
        ans = QMessageBox.question(self, "Remove run", f"Remove {info['label']}? It goes to the Recycle Bin, so it can "
                                   "be restored.\n\n" + "\n".join(warn))
        if ans != QMessageBox.Yes:
            return
        from PySide6.QtCore import QFile
        res = QFile.moveToTrash(info["path"])
        ok = res[0] if isinstance(res, tuple) else bool(res)
        if ok:
            self.note.setText(f"{info['label']} was moved to the Recycle Bin.")
        else:
            dest = R.move_to_cleared(self.main.project.dir, info["folder"])
            self.note.setText(f"There is no Recycle Bin here, so {info['label']} was moved to {dest}.")
        self._changed()

    def do_raise(self):
        info = self.selected()
        if not info:
            return
        if not info["pickers"]:
            self.note.setText("This run is still being counted; try again in a moment.")
            return
        dlg = RaiseDialog(self, info)
        self._raise = dlg
        if dlg.exec() != QDialog.Accepted:
            return
        worker = workers.TaskWorker(R.raise_threshold, project_dir=str(self.main.project.dir), folder=info["folder"],
                                    keep=dlg.keep(), name=dlg.name.text())
        worker.progress.connect(workers.on_main(lambda i: self.note.setText(str(i.get("text", ""))), self))
        self.main.run_worker(worker, lambda _p: self._raised(), lambda msg: self.note.setText(msg))

    def _raised(self):
        from PySide6.QtCore import QTimer
        if self.main.busy():
            QTimer.singleShot(120, self._raised)
            return
        self.note.setText("The new run is ready.")
        self._changed()


class RaiseDialog(QDialog):
    def __init__(self, parent, info):
        super().__init__(parent)
        self.setWindowTitle(f"Raise threshold: {info['label']}")
        lay = QVBoxLayout(self)
        lay.addWidget(hint("A new run with only the picks at or above the new thresholds; this run stays as it is. "
                           "A threshold can only go up: picks below the one used were never kept."))
        self.rows = {}
        form = QFormLayout()
        for m, low in info["pickers"].items():
            tick = QCheckBox(m)
            tick.setChecked(True)
            spin = QDoubleSpinBox()
            spin.setDecimals(2)
            spin.setRange(round(low, 2), 1.0)
            spin.setSingleStep(0.05)
            spin.setValue(round(low, 2))
            row = QHBoxLayout()
            row.addWidget(tick)
            row.addWidget(QLabel(f"lowest now {low:g}"))
            row.addWidget(spin)
            form.addRow(row)
            self.rows[m] = (tick, spin)
        lay.addLayout(form)
        self.name = QLineEdit(f"{info['label']} at higher threshold")
        f2 = QFormLayout()
        f2.addRow("Name of the new run", self.name)
        lay.addLayout(f2)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Make the run")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.note = QLabel("")
        lay.addWidget(self.note)

    def keep(self):
        return {m: float(s.value()) for m, (t, s) in self.rows.items() if t.isChecked()}

    def _ok(self):
        if not self.keep():
            self.note.setText("Tick at least one picker.")
        elif not self.name.text().strip():
            self.note.setText("Give the new run a name.")
        else:
            self.accept()


class CombineDialog(QDialog):
    """Tick runs, give the result a name, and see what happens to each picker before pressing OK."""

    def __init__(self, main):
        super().__init__(main)
        from ..picking import run_days
        self.main = main
        self.result_path = None
        self._days, self._run_days = {}, run_days
        self.setWindowTitle("Combine runs")
        self.resize(820, 560)
        lay = QVBoxLayout(self)
        lay.addWidget(hint("Tick two or more runs. Their pickers are used together, without picking again; the runs "
                           "are not changed."))
        self.list = QListWidget()
        for d in run_folders(main.project):
            it = QListWidgetItem(R.label(d))
            it.setData(Qt.UserRole, d.name)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
            self.list.addItem(it)
        self.list.itemChanged.connect(lambda _=None: self.update_plan())
        lay.addWidget(self.list, 1)
        lay.addWidget(QLabel("What will happen"))
        self.plan = QTableWidget(0, 3)
        self.plan.setHorizontalHeaderLabels(["Picker", "Decision", "Why"])
        self.plan.verticalHeader().setVisible(False)
        self.plan.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.plan, 1)
        form = QFormLayout()
        self.name = QLineEdit("")
        form.addRow("Name of the combined run", self.name)
        lay.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.note = QLabel("")
        self.note.setStyleSheet("color: #A61B1B;")
        lay.addWidget(self.note)
        self.decisions = {}

    def chosen(self):
        return [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.Checked]

    def update_plan(self):
        from ..picking import suggest_decisions
        runs = self.chosen()
        base = self.main.project.dir / "02_picks"
        for r in runs:
            if r not in self._days:
                self._days[r] = self._run_days(base / r)
        sug = suggest_decisions(self.main.project, runs, {r: self._days[r] for r in runs}) if runs else {}
        self.suggested = sug
        self.plan.setRowCount(len(sug))
        self.boxes = {}
        for i, (key, v) in enumerate(sug.items()):
            self.plan.setItem(i, 0, QTableWidgetItem(v["name"]))
            if v["decision"] == "single":
                self.plan.setItem(i, 1, QTableWidgetItem("copied"))
            else:
                box = QComboBox()
                box.addItem("join into one picker", "join")
                box.addItem("keep apart (numbered)", "apart")
                box.setCurrentIndex(box.findData(self.decisions.get(key, v["decision"])))
                box.currentIndexChanged.connect(lambda _=None, k=key, b=box: self.decisions.__setitem__(k, b.currentData()))
                self.plan.setCellWidget(i, 1, box)
                self.boxes[key] = box
            self.plan.setItem(i, 2, QTableWidgetItem(v["why"]))
        self.plan.resizeColumnsToContents()
        joined = [v["name"] for v in sug.values() if v["decision"] == "join"]
        if not self.name.isModified():
            if len(joined) == 1 and len(sug) == 1:
                n = len(set().union(*[ds for _r, _m, ds in sug[next(iter(sug))]["parts"]]))
                self.name.setText(f"{joined[0]}, {n} days")
            else:
                self.name.setText(" + ".join(v["name"] for v in sug.values()))

    def _ok(self):
        from ..picking import combine_named
        runs = self.chosen()
        if len(runs) < 2:
            self.note.setText("Tick at least two runs.")
            return
        decisions = {k: b.currentData() for k, b in getattr(self, "boxes", {}).items()}
        try:
            self.result_path = combine_named(self.main.project, runs, self.name.text(), decisions)
        except (ValueError, FileExistsError) as exc:
            self.note.setText(str(exc))
            return
        self.accept()
