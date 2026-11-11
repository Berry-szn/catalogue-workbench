"""The main window. Stage 1, Open, is the working page in v0.1."""

import os
import traceback
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("QT_API", "pyside6")

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from .common import show_error
from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QBrush, QColor, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMainWindow,
    QMessageBox, QProgressBar, QPushButton, QSplitter, QStackedWidget, QTableWidget,
    QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from .. import __version__
from ..checks import fmt_size, fmt_time, run_checks
from ..coords import ROLE_LABELS, apply_corrections, build_stations, load_stations, mapping_complete
from ..figures import draw_coverage, draw_station_map
from ..project import Project
from ..review import flag_rows, gate, review
from . import workers
from .dialogs import ColumnsDialog, CoordinateDialog, FoldersDialog, ReasonDialog
from .flags_panel import FlagsPanel
from .catalogue_page import CataloguePage
from .events_page import EventsPage
from .locate_page import LocatePage
from .pick_page import PickPage
from .prepare_page import PreparePage, ReportDialog
from .waveforms_page import WaveformsPage

MUTED = "color: #6B7680"
DAY = 86400.0


class SortableItem(QTableWidgetItem):
    def __lt__(self, other):
        a, b = self.data(Qt.UserRole), other.data(Qt.UserRole)
        if a is not None and b is not None:
            try:
                return float(a) < float(b)
            except (TypeError, ValueError):
                pass
        return super().__lt__(other)


def num(value, text):
    item = SortableItem(text)
    item.setData(Qt.UserRole, value)
    item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
    return item


class FigurePane(QWidget):
    def __init__(self, toolbar=True):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.figure = Figure(figsize=(8, 5), dpi=100, facecolor="white")
        self.canvas = FigureCanvasQTAgg(self.figure)
        if toolbar:
            lay.addWidget(NavigationToolbar2QT(self.canvas, self))
        lay.addWidget(self.canvas, 1)
        self.note = QLabel("")
        self.note.setStyleSheet(MUTED)
        lay.addWidget(self.note)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Catalogue Workbench {__version__}")
        self.resize(1440, 880)
        self.setMinimumSize(1100, 700)
        self.settings_store = QSettings("CatalogueWorkbench", "Workbench")
        self.project = None
        self.scan = None
        self.inventory = None
        self.stations_raw = None
        self.station_notes = []
        self.items = []
        self.context = None
        self.job_thread = None
        self.worker = None
        self.coverage_ax = None
        self._build_menu()
        self._build_body()

    # -------------------------------------------------------------- layout

    def _build_menu(self):
        bar = self.menuBar()
        m = bar.addMenu("&Project")
        self.act_new = QAction("New project...", self, shortcut=QKeySequence.New, triggered=self.show_start)
        self.act_open = QAction("Open project...", self, shortcut=QKeySequence.Open,
                                triggered=lambda: (self.show_start(), self.start_page.choose_existing()))
        self.act_close = QAction("Close project", self, triggered=self.close_project)
        self.act_clear = QAction("Clear results...", self, triggered=self.clear_results)
        self.act_stations = QAction("Choose station file...", self, triggered=self.choose_station_file)
        self.act_columns = QAction("Station file columns...", self, triggered=self.edit_columns)
        self.act_elev = QAction("Station elevation unit...", self, triggered=self.edit_elevation_unit)
        self.act_manual = QAction("Compare with manual picks...", self, triggered=self.open_benchmark)
        self.act_import = QAction("Import picks...", self, triggered=lambda: self.import_picks())
        self.act_runs = QAction("Runs...", self, triggered=lambda: self.open_runs())
        self.act_calib = QAction("Station terms and velocity model...", self, triggered=self.open_calibration)
        self.act_folders = QAction("Folders to read...", self, triggered=self.edit_folders)
        self.act_rebuild = QAction("Rebuild inventory", self, triggered=lambda: self.start_scan(True))
        self.act_reveal = QAction("Show the results folder", self, triggered=self.reveal)
        for a in (self.act_new, self.act_open, self.act_close, self.act_clear):
            m.addAction(a)
        m.addSeparator()
        for a in (self.act_stations, self.act_columns, self.act_elev, self.act_folders, self.act_rebuild, self.act_runs, self.act_import,
                  self.act_manual,
                  self.act_calib, self.act_reveal):
            m.addAction(a)
        self.act_bench = QAction("Check the fast reader on this folder...", self,
                                 triggered=self.run_bench)
        m.addAction(self.act_bench)
        m.addSeparator()
        m.addAction(QAction("Quit", self, shortcut=QKeySequence.Quit, triggered=self.close))
        sm = bar.addMenu("&Settings")
        sm.addAction(QAction("Optional features...", self, triggered=self.edit_features))
        sm.addAction(QAction("Picker history...", self, triggered=self.open_history))
        sm.addAction(QAction("Background...", self, triggered=self.edit_background))
        sm.addAction(QAction("Language / Язык...", self, triggered=self.edit_language))
        self.tools_menu = bar.addMenu("&Tools")
        self.apply_features()
        h = bar.addMenu("&Help")
        h.addAction(QAction("Help for this page", self, shortcut=QKeySequence.HelpContents,
                            triggered=lambda: self.show_help()))
        h.addAction(QAction("Show the walkthrough", self, triggered=self.show_walkthrough))
        h.addSeparator()
        self.act_selftest = QAction("Run the self-test", self, triggered=self.run_selftest)
        h.addAction(self.act_selftest)
        h.addAction(QAction("Show the log folder", self, triggered=self.reveal_logs))
        h.addAction(QAction("Picker weights, for computers without internet...", self, triggered=self.show_weights))
        h.addSeparator()
        h.addAction(QAction("About Catalogue Workbench", self, triggered=self.show_about))
        self._project_actions(False)

    def _project_actions(self, on):
        for a in (self.act_stations, self.act_columns, self.act_elev, self.act_folders, self.act_rebuild,
                  self.act_manual, self.act_calib, self.act_reveal, self.act_bench, self.act_close,
                  self.act_clear):
            a.setEnabled(on)

    def _build_body(self):
        outer = QWidget()
        ol = QVBoxLayout(outer)
        ol.setContentsMargins(0, 0, 0, 0)
        ol.setSpacing(0)
        self.banner = QLabel("")
        self.banner.setWordWrap(True)
        self.banner.setStyleSheet("background: #A61B1B; color: white; padding: 8px 12px; font-weight: 600")
        self.banner.hide()
        ol.addWidget(self.banner)
        self.stack = QStackedWidget()
        ol.addWidget(self.stack, 1)
        self.setCentralWidget(outer)
        self.folder_timer = QTimer(self)
        self.folder_timer.setInterval(3000)
        self.folder_timer.timeout.connect(self.check_folders)
        self.folder_timer.start()
        self._paused = False

        from .start_page import StartPage
        self.start_page = StartPage(self)
        self.stack.addWidget(self.start_page)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_open_page(), "1  Open")
        self.prepare_page = PreparePage(self)
        self.pick_page = PickPage(self)
        self.events_page = EventsPage(self)
        self.locate_page = LocatePage(self)
        self.catalogue_page = CataloguePage(self)
        self.waveforms_page = WaveformsPage(self)
        from .agreement_page import AgreementPage
        self.agreement_page = AgreementPage(self)
        self.stations_effective = None
        for page, name in ((self.prepare_page, "2  Prepare"), (self.pick_page, "3  Pick"),
                           (self.events_page, "4  Events"), (self.agreement_page, "5  Agreement"),
                           (self.waveforms_page, "6  Waveforms"), (self.catalogue_page, "7  Catalogue"),
                           (self.locate_page, "8  Location")):
            self.tabs.addTab(page, name)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.next_btn = QPushButton("")
        self.next_btn.setStyleSheet("font-weight: 600; padding: 4px 14px")
        self.next_btn.clicked.connect(self._go_next)
        self.next_btn.hide()
        self.tabs.setCornerWidget(self.next_btn, Qt.TopRightCorner)
        self.stack.addWidget(self.tabs)

    def _build_open_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(12, 10, 12, 8)

        self.summary = QLabel("")
        f = self.summary.font()
        f.setPointSizeF(f.pointSizeF() * 1.3)
        f.setBold(True)
        self.summary.setFont(f)
        self.summary.setWordWrap(True)
        self.subline = QLabel("")
        self.subline.setStyleSheet(MUTED)
        self.subline.setWordWrap(True)
        self.station_line = QLabel("")
        self.station_line.setWordWrap(True)
        self.paths_line = QLabel("")
        self.paths_line.setStyleSheet(MUTED)
        self.paths_line.setWordWrap(True)
        self.paths_line.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.summary)
        lay.addWidget(self.paths_line)
        lay.addWidget(self.subline)
        st_row = QHBoxLayout()
        st_row.addWidget(self.station_line, 1)
        self.station_btn = QPushButton("Choose station file...")
        self.station_btn.clicked.connect(self.choose_station_file)
        st_row.addWidget(self.station_btn, 0, Qt.AlignTop)
        lay.addLayout(st_row)

        prog = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(10)
        self.progress_text = QLabel("")
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.clicked.connect(self.stop_scan)
        prog.addWidget(self.progress, 2)
        prog.addWidget(self.progress_text, 3)
        prog.addWidget(self.stop_btn)
        self.progress_row = QWidget()
        self.progress_row.setLayout(prog)
        self.progress_row.hide()
        lay.addWidget(self.progress_row)

        split = QSplitter(Qt.Horizontal)
        self.views = QTabWidget()
        self.table = QTableWidget()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSortingEnabled(True)
        self.table.verticalHeader().setVisible(False)
        self.views.addTab(self.table, "Stations")
        self.coverage = FigurePane()
        self.coverage.canvas.mpl_connect("motion_notify_event", self._coverage_hover)
        self.views.addTab(self.coverage, "Coverage")
        self.map = FigurePane()
        self.views.addTab(self.map, "Map")
        split.addWidget(self.views)
        self.flags = FlagsPanel()
        self.flags.action.connect(self.on_action)
        self.flags.bulk.connect(self.on_bulk)
        self.flags.continue_requested.connect(self.go_prepare)
        split.addWidget(self.flags)
        split.setSizes([640, 800])
        lay.addWidget(split, 1)
        return page

    # -------------------------------------------------------------- folder and scan

    def folders(self):
        return (self.project.data_dir, self.project.dir) if self.project else ()

    def check_folders(self):
        """Pause, and say so, when the data or results folder disappears (an unplugged drive);
        carry on when it is back."""
        if self.project is None:
            if self._paused:
                self._resume()
            return
        missing = [("results", self.project.dir), ("data", self.project.data_dir)]
        missing = [(k, f) for k, f in missing if not f.is_dir()]
        if missing:
            what = " and ".join(f"the {k} folder {f}" for k, f in missing)
            self.banner.setText(f"Paused: {what} cannot be reached. If it is on an external drive, check that it "
                                f"is connected. Nothing finished is lost; the work continues when it is back.")
            self.banner.show()
            if not self._paused:
                self._paused = True
                self.tabs.setEnabled(False)
        elif self._paused:
            self._resume()
            self.project.save()
            if not self.busy():
                self.evaluate()

    def _resume(self):
        self._paused = False
        self.banner.hide()
        self.tabs.setEnabled(True)

    def show_start(self):
        """Back to the start page; the open project stays open until another is chosen."""
        if self.busy():
            QMessageBox.information(self, "Busy", "Stop the running job first.")
            return
        self.start_page.refresh_recent()
        self.start_page._check()
        self.stack.setCurrentIndex(0)

    def choose_folder(self):
        self.show_start()
        self.start_page.choose_data()

    def close_project(self):
        if self.busy():
            QMessageBox.information(self, "Busy", "Stop the running job first.")
            return
        self.project = None
        self.inventory = None
        self._project_actions(False)
        self.setWindowTitle(f"Catalogue Workbench {__version__}")
        self.show_start()

    def open_folder(self, path, out=None, station_file=None, results_only=False):
        if self.busy():
            return
        try:
            self.project = Project.open(path, out, results_only=results_only)
        except Exception as exc:
            QMessageBox.warning(self, "Cannot open this project", str(exc))
            return
        from .start_page import remember_project
        remember_project(self.project.data_dir, self.project.dir)
        if station_file:
            self.project.set_station_file(str(station_file), None)
        self.setWindowTitle(f"Catalogue Workbench {__version__}: {Path(path).name}")
        self.stack.setCurrentIndex(1)
        self.tabs.setCurrentIndex(0)
        self._project_actions(True)
        self.inventory = None
        self.summary.setText(f"Opening {Path(path).name}")
        self.paths_line.setText(f"Data: {self.project.data_dir}        Results: {self.project.dir}")
        self.subline.setText("")
        self.load_station_file(ask=bool(station_file))
        self._results_only_state()
        self.start_scan(False)

    WAVEFORM_PAGES = ("prepare_page", "pick_page", "waveforms_page")

    def _results_only_state(self):
        """Results only: the pages that read the waveforms are off, with the reason; the rest work from the results
        folder. Opening the project with its data folder turns them on again."""
        off = bool(getattr(self.project, "results_only", False))
        why = (f"Off: this page reads the waveforms, and the data folder {self.project.data_dir} is not here. "
               "Open the project again with its data folder to use it.") if off else ""
        from ..i18n import tr                     # tooltips are not translated on their own
        for name in self.WAVEFORM_PAGES:
            i = self.tabs.indexOf(getattr(self, name))
            self.tabs.setTabEnabled(i, not off)
            self.tabs.setTabToolTip(i, tr(why) if why else "")
        for a in (self.act_rebuild, self.act_folders):
            a.setEnabled(not off)
        if off:
            self.banner.setText(f"Results only: the data folder ({self.project.data_dir}) is not on this computer. "
                                "Events, Agreement, Catalogue and Location work from the results folder; Prepare, Pick "
                                "and Waveforms need the data folder.")
            self.banner.setStyleSheet("background: #2B4C7E; color: white; padding: 8px 12px; font-weight: 600")
            self.banner.show()
        elif self.banner.text().startswith("Results only"):      # opened with the data again: the note goes
            self.banner.setStyleSheet("background: #A61B1B; color: white; padding: 8px 12px; font-weight: 600")
            self.banner.setText("")
            self.banner.hide()

    # -------------------------------------------------------------- one job at a time

    def busy(self):
        return self.job_thread is not None

    def run_worker(self, worker, finished, failed):
        """Run a worker in its own thread. Only one job runs at a time."""
        if self.busy():
            return False
        self.worker = worker
        worker.finished.connect(workers.on_main(finished, self))
        worker.failed.connect(workers.on_main(failed, self))
        self.act_rebuild.setEnabled(False)
        self.act_folders.setEnabled(False)
        self.act_open.setEnabled(False)
        self.job_thread = workers.start(worker, self)
        self.job_thread.finished.connect(self._thread_done)
        self.job_thread.finished.connect(self._apply_pending_language)
        self.next_btn.hide()
        return True

    def _apply_pending_language(self):
        if getattr(self, "_language_pending", False) and not self.busy():
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self.restart)

    def open_runs(self):
        """The Runs window: every pick run, with import, combine, raise threshold, rename and remove."""
        from .runs_dialog import RunsDialog
        if self.project is None:
            self.statusBar().showMessage("Open a project first.", 10000)
            return None
        dlg = RunsDialog(self)
        self._runs_dialog = dlg
        if not getattr(self, "_testing", False):
            dlg.exec()
        return dlg

    # -------------------------------------------------------------- importing picks made elsewhere

    def import_picks(self, files=None):
        """Choose pick files, scan them, choose pickers and thresholds, then import them as a run (all in the
        background; the Pick page's Stop stops it)."""
        from PySide6.QtWidgets import QDialog, QFileDialog
        from .. import importer as I
        from .import_dialog import ColumnDialog
        if self.project is None:
            self.statusBar().showMessage("Open a project first.", 10000)
            return None
        if self.busy():
            self.statusBar().showMessage("Another job is running; import when it has finished.", 10000)
            return None
        if files is None:
            files, _ = QFileDialog.getOpenFileNames(self, "Pick files to import", str(self.project.dir),
                                                    "Pick files (*.csv *.txt);;All files (*)")
        if not files:
            return None
        header = I.read_header(files[0])
        mapping = I.detect_columns(header)
        if any(f not in mapping for f in I.REQUIRED):
            dlg = ColumnDialog(self, header, mapping)
            self._column_dialog = dlg
            if dlg.exec() != QDialog.Accepted:
                return None
            mapping = dlg.mapping()
        self._import = {"files": list(files), "mapping": mapping}
        worker = workers.TaskWorker(I.scan, paths=list(files), mapping=mapping)
        worker.progress.connect(workers.on_main(self._import_progress, self))
        self.pick_page.stop_btn.setEnabled(True)
        self.statusBar().showMessage("Reading the pick files...", 0)
        self.run_worker(worker, self._import_scanned, self._import_failed)
        return mapping

    def _import_progress(self, info):
        self.statusBar().showMessage(str((info or {}).get("text", "")), 0)

    def _import_failed(self, msg):
        self.pick_page.stop_btn.setEnabled(False)
        QMessageBox.warning(self, "Import picks", f"The picks could not be imported:\n{msg}")

    def _import_scanned(self, stats):
        from PySide6.QtCore import QTimer
        self.pick_page.stop_btn.setEnabled(False)
        if not stats:
            self.statusBar().showMessage("No P or S picks were found in these files.", 15000)
            return
        QTimer.singleShot(150, lambda: self._import_choose(stats))

    def _import_choose(self, stats):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QDialog
        from pathlib import Path
        from .. import importer as I
        from .import_dialog import ImportDialog
        if self.busy():                                  # the scan's thread is still closing
            QTimer.singleShot(150, lambda: self._import_choose(stats))
            return
        files = self._import["files"]
        dlg = ImportDialog(self, files, stats, "Imported " + Path(files[0]).stem)
        self._import_dialog = dlg
        if getattr(self, "_testing", False) or dlg.exec() == QDialog.Accepted:
            worker = workers.TaskWorker(I.import_picks, project_dir=str(self.project.dir), paths=files,
                                        mapping=self._import["mapping"], keep=dlg.choices(),
                                        run_name=dlg.run_name.text().strip())
            worker.progress.connect(workers.on_main(self._import_progress, self))
            self.pick_page.stop_btn.setEnabled(True)
            self.run_worker(worker, self._import_done, self._import_failed)

    def _import_done(self, out):
        self.pick_page.stop_btn.setEnabled(False)
        if out is None:
            self.statusBar().showMessage("Import stopped; nothing was kept.", 15000)
            return
        self.statusBar().showMessage(f"Imported into {out.parent.name}. It is listed under Picks on the Events "
                                     f"page; its README gives each picker's days and thresholds.", 20000)
        self.picks_changed()

    def stop_worker(self):
        if self.worker:
            self.worker.stop()

    NEXT_STEP = {  # page index: (what shows the stage has results, label, next page index)
        1: ("01_prepared/*/units.csv", "Continue to Pick", 2),
        2: ("02_picks/*/all_picks.csv", "Continue to Events", 3),
        3: ("03_events/events_*.csv", "Continue to Agreement", 4),
        4: ("05_catalogue/agreement/*/agreement.csv", "Continue to Waveforms", 5),
        5: ("03_events/events_*.csv", "Continue to Catalogue", 6),
    }

    def update_next(self):
        """A Continue button at the right of the tabs once the current stage has results."""
        step = self.NEXT_STEP.get(self.tabs.currentIndex())
        has = False
        if step and self.project is not None and self.project.dir.is_dir():
            has = next(iter(self.project.dir.glob(step[0])), None) is not None
        if has and not self.busy():
            self.next_btn.setText(step[1] + "  ›")
            self.next_btn.show()
        else:
            self.next_btn.hide()

    def _go_next(self):
        step = self.NEXT_STEP.get(self.tabs.currentIndex())
        if step:
            i = step[2]
            while i < self.tabs.count() - 1 and not self.tabs.isTabEnabled(i):    # results only: past pages that are off
                i += 1
            self.tabs.setCurrentIndex(i)

    def _thread_done(self):
        self.job_thread.deleteLater()
        self.job_thread = None
        self.worker = None
        live = self.project is not None and not getattr(self.project, "results_only", False)
        self.act_rebuild.setEnabled(live)
        self.act_folders.setEnabled(live)
        self.act_open.setEnabled(True)
        self.prepare_page._validate()
        self.pick_page._buttons()
        self.events_page.run_btn.setEnabled(self.events_page.source.count() > 0)
        self.locate_page._edited()
        self.update_next()

    def _tab_changed(self, index):
        self.update_next()
        page = self.tabs.widget(index)
        if page is self.prepare_page:
            self.prepare_page._validate()
        elif page is self.pick_page:
            self.pick_page.shown()
        elif page is self.events_page and self.project:
            self.events_page.refresh()
        elif page is self.locate_page and self.project:
            self.locate_page.refresh()
        elif page is self.agreement_page and self.project:
            self.agreement_page.refresh()
        elif page is self.catalogue_page and self.project:
            self.catalogue_page.refresh()

    def prepared_changed(self):
        self.pick_page.refresh()

    def picks_changed(self):
        self.events_page.refresh()
        self.locate_page.refresh()

    def catalogues_changed(self):
        self.locate_page.refresh()
        self.catalogue_page.refresh()
        self.waveforms_page.refresh_events()

    def show_event(self, cat, event_id, order):
        self.tabs.setCurrentWidget(self.waveforms_page)
        self.waveforms_page.show_event(cat, event_id, order)

    def start_scan(self, rebuild):
        if self.project is None or self.busy():
            return
        worker = workers.InventoryWorker(self.project.data_dir, self.project.dir,
                                         self.project.skip_folders, self.project.skip_prefixed,
                                         rebuild, saved_only=bool(getattr(self.project, "results_only", False)))
        worker.progress.connect(self._on_progress)
        worker.status.connect(self.progress_text.setText)
        self.progress.setRange(0, 0)
        self.progress_row.show()
        self.stop_btn.setEnabled(True)
        self.run_worker(worker, self._on_scan_finished, self._on_scan_failed)

    def stop_scan(self):
        if self.worker:
            self.worker.stop()
            self.stop_btn.setEnabled(False)
            self.progress_text.setText("Stopping after the files in progress")

    def _on_progress(self, done, total, elapsed):
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(done)
        rate = done / elapsed if elapsed > 0 else 0.0
        left = (total - done) / rate if rate > 0 else 0.0
        self.progress_text.setText(f"Reading headers: {done:,} of {total:,} files, "
                                   f"{rate:,.0f} a second, about {left:,.0f} s left")

    def _on_scan_failed(self, text):
        self.progress_row.hide()
        show_error(self, "The inventory could not be built", text, self.folders())

    def _on_scan_finished(self, result):
        self.progress_row.hide()
        self.scan = result
        self.inventory = result["inventory"]
        p = self.project
        p.write_errors(result["unreadable"], result["walk_errors"])
        p.snapshot("inventory", {"result": {k: v for k, v in result.items()
                                            if k not in ("inventory", "unreadable", "documents")},
                                 "documents": [d[0] for d in result["documents"]]})
        self.evaluate()

    # -------------------------------------------------------------- station file

    def choose_station_file(self):
        start = str(self.project.data_dir.parent)
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose the station coordinate file", start,
            "Station files (*.csv *.txt *.tsv *.dat *.lst *.xlsx *.xls *.xml);;All files (*)")
        if path:
            self.project.set_station_file(path, None)
            self.load_station_file(ask=True)
            self.evaluate()

    def open_calibration(self):
        from .calibration_dialog import CalibrationDialog
        if self.project is None:
            return
        self.calibration_dialog = CalibrationDialog(self)
        self.calibration_dialog.show()
        return self.calibration_dialog

    def open_benchmark(self):
        """Project > Compare with manual picks: the comparison lives on the Agreement page."""
        if self.project is None:
            return None
        ag = self.agreement_page
        ag.compare.refresh()
        self.tabs.setCurrentWidget(ag)
        ag.tabs.setCurrentWidget(ag.compare.results_tabs)
        self.benchmark_dialog = ag.compare
        return ag.compare

    def edit_elevation_unit(self):
        from PySide6.QtWidgets import QInputDialog
        if self.project is None:
            return
        names = ["auto", "metres", "kilometres", "kilometres_depth"]
        labels = ["Automatic: kilometres when every value is under 10 and has decimals; depth in a LOTOS-style file "
                  "with no value above zero", "Metres", "Kilometres",
                  "Kilometres of depth below sea level, negative above it (LOTOS)"]
        now = names.index(self.project.settings.get("station_elev_unit", "auto"))
        choice, ok = QInputDialog.getItem(self, "Station elevation unit", "Elevations in the station file are in:",
                                          labels, now, False)
        if ok:
            self.project.settings["station_elev_unit"] = names[labels.index(choice)]
            self.project.save()
            self.load_station_file(False)
            self.evaluate()

    def edit_columns(self):
        if self.project and self.project.settings.get("station_file"):
            self.load_station_file(ask=True, force_dialog=True)
            self.evaluate()

    def load_station_file(self, ask, force_dialog=False):
        self.stations_raw, self.station_notes = None, []
        path = self.project.settings.get("station_file")
        if not path:
            self.station_line.setText("No station file yet. Choose one with the button on the right "
                                      "to check coordinates and draw the map.")
            self.station_line.setStyleSheet(MUTED)
            return
        if not Path(path).is_file():
            self.station_line.setText(f"Station file not found: {path}")
            self.station_line.setStyleSheet("color: #A61B1B")
            return
        try:
            stations, header, rows, mapping, notes = load_stations(
                path, self.project.settings.get("station_columns"),
                self.project.settings.get("station_elev_unit", "auto"))
        except Exception as exc:
            self.station_line.setText(f"Station file could not be read: {exc}")
            self.station_line.setStyleSheet("color: #A61B1B")
            return
        if (stations is None or force_dialog) and ask:
            dlg = ColumnsDialog(self, path, header, rows, mapping)
            if dlg.exec():
                mapping = dlg.mapping()
                stations, notes = build_stations(header, rows, mapping)
        if stations is None or not mapping_complete(mapping):
            self.station_line.setText(f"{Path(path).name}: the station, latitude and longitude "
                                      f"columns are not known yet. Choose Station file columns "
                                      f"in the Project menu.")
            self.station_line.setStyleSheet("color: #A61B1B")
            return
        self.project.set_station_file(path, mapping)
        self.stations_raw, self.station_notes = stations, notes
        cols = ", ".join(f"{ROLE_LABELS[r].lower()} in column {i + 1}" for r, i in mapping.items())
        text = f"Station file {Path(path).name}: {len(stations)} stations, {cols}."
        if notes:
            text += " " + " ".join(notes[:3]) + ("." if not notes[0].endswith(".") else "")
        self.station_line.setText(text)
        self.station_line.setStyleSheet(MUTED)

    # -------------------------------------------------------------- evaluation

    def evaluate(self, keep_key=None):
        if self.project is None or self.inventory is None:
            return
        try:
            self._evaluate(keep_key)
        except Exception:
            show_error(self, "The checks failed", traceback.format_exc(), self.folders())

    def _evaluate(self, keep_key):
        p = self.project
        s = p.settings
        inv = self.inventory
        ex_sta = {k.upper() for k in s["excluded_stations"]}
        ex_files = set(s["excluded_files"])
        eff = inv[~inv["station"].str.upper().isin(ex_sta) & ~inv["path"].isin(ex_files)] \
            if len(inv) else inv
        stations = apply_corrections(self.stations_raw, s["coordinate_corrections"])
        if stations is not None:
            stations = stations[~stations["station"].str.upper().isin(ex_sta)].reset_index(drop=True)
        flags, ctx = run_checks(eff, self.scan["unreadable"], stations)
        self.context = ctx
        self.items = review(flags, s["decisions"])
        may, text = gate(self.items)
        if not len(eff):
            may, text = False, ("No MiniSEED was found in the data folder, so there is nothing to prepare. Check "
                                "the folder: Project > New project.")
        p.write_flags(flag_rows(self.items))
        p.write_stations(ctx["stations"])
        self.flags.set_items(self.items, may, text, keep_key or self.flags.current_key())
        self._summary(eff, ctx, len(ex_files), len(ex_sta))
        self._station_table(ctx["stations"], flags)
        self._figures(ctx, flags, stations)
        self.prepare_page.set_stage1(p, eff, ctx, self.items, may, text)
        self.pick_page.set_stage1(p, ctx, stations)
        self.stations_effective = stations
        # Each page receives the project on its own: a fault in one page never leaves the others empty.
        failed = []
        for page in (self.events_page, self.locate_page, self.catalogue_page, self.waveforms_page, self.agreement_page):
            try:
                page.set_context(p, stations)
            except Exception as exc:
                import logging
                import traceback
                logging.getLogger(__name__).error("%s could not load the project:\n%s", type(page).__name__,
                                                  traceback.format_exc())
                failed.append(f"{type(page).__name__}: {type(exc).__name__}: {exc}")
        if failed:
            QMessageBox.warning(self, "A page could not load the project",
                                "The other pages are ready; the details are in the log folder.\n\n" + "\n".join(failed))

    def _summary(self, eff, ctx, n_ex_files, n_ex_sta):
        r = self.scan
        if not len(eff):
            self.summary.setText("No readable MiniSEED found in this folder.")
        else:
            span = ctx["span"]
            files = eff["path"].nunique()
            chans = eff.drop_duplicates(["network", "station", "location", "channel"]).shape[0]
            size = eff.drop_duplicates("path")["file_size"].sum()
            days = int(round((span[1] - span[0]) / DAY)) if span else 0
            text = (f"{files:,} files, {eff['station'].nunique()} stations, {chans} channels, "
                    f"{days} days, {fmt_size(size)}, from {fmt_time(span[0])[:10]} to "
                    f"{fmt_time(span[1] - 1)[:10]}")
            self.summary.setText(text)
        bits = []
        if r["files_read"]:
            bits.append(f"Read {r['files_read']:,} files in {r['reading_s']:.1f} s, headers only")
        elif not r["files_reused"]:
            bits.append(f"No MiniSEED here: {r['files_listed']:,} files in the folder, none of them readable as "
                        f"MiniSEED" if r["files_listed"] else "No MiniSEED files in this folder")
        else:
            when = (r.get("headers_read") or "")[:16].replace("T", " ")
            bits.append(f"Nothing read this time: every file's size and modification time match the headers "
                        f"read on {when} UTC by version {r.get('read_by') or 'unknown'}, kept in the results "
                        f"folder. Project > Rebuild inventory reads them all again")
        if r["files_reused"] and r["files_read"]:
            bits.append(f"{r['files_reused']:,} unchanged files taken from the cache")
        if r["full_reads"]:
            bits.append(f"{r['full_reads']:,} merged files needed every header read (layout column of "
                        f"inventory.csv)")
        if r["stopped"] or not r["complete"]:
            bits.append("STOPPED: not every file has been read. Rebuild to finish")
        if r["skipped_folders"]:
            bits.append("Skipped folders: " + ", ".join(r["skipped_folders"][:6]))
        if r["documents"]:
            n = len(r["documents"])
            bits.append(f"{n:,} document{'s' if n != 1 else ''} not read")
        if n_ex_files or n_ex_sta:
            bits.append(f"Excluded by you: {n_ex_files:,} file{'s' if n_ex_files != 1 else ''}, "
                        f"{n_ex_sta} station{'s' if n_ex_sta != 1 else ''}")
        if ctx["outside_rows"]:
            n = ctx["outside_rows"]
            bits.append(f"{n:,} trace{'s' if n != 1 else ''} timestamped outside these dates")
        self.subline.setText(". ".join(bits) + ".")

    def _station_table(self, table, flags):
        cols = ["Station", "Network", "Channels", "Rates (Hz)", "First sample", "Last sample",
                "Days", "Coverage", "Files", "Size", "Latitude", "Longitude", "Elevation",
                "Install", "Flags"]
        self.table.setSortingEnabled(False)
        self.table.clear()
        self.table.setColumnCount(len(cols))
        self.table.setHorizontalHeaderLabels(cols)
        self.table.setRowCount(0 if table is None else len(table))
        if table is None or not len(table):
            return
        per_station, critical = {}, set()
        for f in flags:
            if not f.blocking:
                continue
            for sta in set(f.stations) | ({f.scope} if f.scope != "dataset" else set()):
                per_station[sta.upper()] = per_station.get(sta.upper(), 0) + 1
                if f.critical:
                    critical.add(sta.upper())
        red = QBrush(QColor("#FBEAEA"))
        for r, row in enumerate(table.itertuples(index=False)):
            lat_ok = np.isfinite(row.lat) and abs(row.lat) <= 90
            lon_ok = np.isfinite(row.lon) and abs(row.lon) <= 180
            mark = " (corrected)" if row.corrected else ""
            cells = [
                SortableItem(row.station), SortableItem(row.network), SortableItem(row.channels),
                SortableItem(row.rates), SortableItem(fmt_time(row.first, True)),
                SortableItem(fmt_time(row.last, True)), num(row.days, str(row.days)),
                num(row.coverage, f"{row.coverage:.0%}"), num(row.files, f"{row.files:,}"),
                num(row.bytes, fmt_size(row.bytes)),
                num(row.lat, f"{row.lat:.5f}{mark}" if lat_ok else (row.lat_raw or "")),
                num(row.lon, f"{row.lon:.5f}{mark}" if lon_ok else (row.lon_raw or "")),
                num(row.elev, "" if not np.isfinite(row.elev) else f"{row.elev:g}"),
                SortableItem(fmt_time(row.install_ts) if np.isfinite(row.install_ts) else ""),
                num(per_station.get(row.station.upper(), 0),
                    str(per_station.get(row.station.upper(), 0) or "")),
            ]
            if not row.in_station_file and self.stations_raw is not None:
                cells[10].setText("not in station file")
            for c, item in enumerate(cells):
                if row.station.upper() in critical:
                    item.setBackground(red)
                self.table.setItem(r, c, item)
            for c in (10, 11):
                ok = lat_ok if c == 10 else lon_ok
                if not ok and row.in_station_file:
                    cells[c].setForeground(QBrush(QColor("#A61B1B")))
        self.table.setSortingEnabled(True)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.Interactive)
        self.table.setColumnWidth(2, 220)

    def _figures(self, ctx, flags, stations):
        cov_st, cov_days, mat = ctx["coverage"]
        installs = {}
        if stations is not None:
            installs = {r.station.upper(): r.install_ts for r in stations.itertuples(index=False)}
        self.coverage_data = (cov_st, cov_days, mat)
        self.coverage_ax = draw_coverage(self.coverage.figure, cov_st, cov_days, mat, installs,
                                         ctx["outside_rows"])
        self.coverage.canvas.draw_idle()
        self.coverage.note.setText("Move the pointer over a cell to read it. From file start "
                                   "and end times: gaps inside a file are not seen here.")
        flagged = {f.scope for f in flags if f.check == 2}
        draw_station_map(self.map.figure, ctx["stations"], flagged, ctx["median_coord"])
        self.map.canvas.draw_idle()
        figs = self.project.dir / "03_figures"
        try:
            self.coverage.figure.savefig(figs / "coverage.png", dpi=150)
            self.map.figure.savefig(figs / "station_map.png", dpi=150)
        except Exception:
            pass

    def _coverage_hover(self, event):
        if self.coverage_ax is None or event.inaxes is not self.coverage_ax or event.xdata is None:
            return
        stations, days, mat = self.coverage_data
        r, c = int(round(event.ydata)), int(round(event.xdata))
        if 0 <= r < len(stations) and 0 <= c < len(days):
            day = datetime.fromtimestamp(days[c] * DAY, tz=timezone.utc).strftime("%Y-%m-%d")
            self.coverage.note.setText(f"{stations[r]}, {day}: {mat[r, c]:.0%} of the day has data")

    # -------------------------------------------------------------- decisions

    def on_bulk(self, name):
        """Acknowledge or dismiss every flag still waiting, except critical ones, which need their own fix."""
        waiting = [i for i in self.items if i.needs_decision]
        can = [i for i in waiting if not i.flag.critical and i.flag.check not in (2, 4)]
        left = len(waiting) - len(can)
        if not can:
            QMessageBox.information(self, "Nothing to decide in bulk",
                                    "No flag is waiting that can be decided this way." +
                                    (f" {left} critical flag{'s' if left != 1 else ''} must be fixed or excluded "
                                     f"one at a time." if left else ""))
            return
        listing = "\n".join(f"  {i.severity.capitalize()}: {i.summary}" for i in can)
        tail = (f"\n\n{left} critical flag{'s' if left != 1 else ''} not included: "
                f"{'they need' if left != 1 else 'it needs'} a fix or an exclusion, one at a time." if left else "")
        if name == "acknowledge":
            box = QMessageBox(self)
            box.setWindowTitle("Acknowledge all")
            box.setText(f"Acknowledge these {len(can)} flags? Each is recorded as acknowledged, as if you had "
                        f"pressed Acknowledge on it.")
            box.setInformativeText(listing + tail)
            box.setStandardButtons(QMessageBox.Ok | QMessageBox.Cancel)
            box.button(QMessageBox.Ok).setText(f"Acknowledge {len(can)}")
            if box.exec() != QMessageBox.Ok:
                return
            for i in can:
                self.project.decide(i.flag, "acknowledged", action="acknowledged")
        else:
            dlg = ReasonDialog(self, "Dismiss all",
                               f"These {len(can)} flags will be dismissed with one reason, kept with each of them "
                               f"in inventory_flags.csv:\n\n{listing}{tail}\n\nWhy are they not a problem?",
                               f"Dismiss {len(can)}")
            if not dlg.exec():
                return
            for i in can:
                self.project.decide(i.flag, "dismissed", dlg.reason, "dismissed")
        self.evaluate()

    def on_action(self, name, item):
        p, f = self.project, item.flag
        key = item.key
        if name == "acknowledge":
            p.decide(f, "acknowledged", action="acknowledged")
        elif name == "dismiss":
            dlg = ReasonDialog(self, "Dismiss this flag",
                               f"{item.summary}\n\nWhy is this not a problem? The reason is kept "
                               f"with the flag in inventory_flags.csv.", "Dismiss")
            if not dlg.exec():
                return
            p.decide(f, "dismissed", dlg.reason, "dismissed")
        elif name in ("suggest", "correct"):
            row = self._station_row(f.scope)
            sug = f.suggestion if name == "suggest" else None
            dlg = CoordinateDialog(self, f.scope, row.lat_raw if row is not None else "",
                                   row.lon_raw if row is not None else "",
                                   sug["lat"] if sug else None, sug["lon"] if sug else None,
                                   sug["text"] if sug else "")
            if not dlg.exec():
                return
            lat, lon = dlg.values()
            p.correct_coordinate(f, f.scope, lat, lon, row.lat_raw if row is not None else "",
                                 row.lon_raw if row is not None else "", dlg.reason)
        elif name == "confirm":
            dlg = ReasonDialog(self, "Confirm the coordinate",
                               f"{item.summary}\n\nHow do you know this coordinate is right?",
                               "Confirm")
            if not dlg.exec():
                return
            p.decide(f, "resolved", dlg.reason, "confirmed the coordinate is right")
        elif name == "exclude_files":
            dlg = ReasonDialog(self, "Exclude these files",
                               f"Leave out {len(f.files):,} files from every later stage? They "
                               f"stay on disk untouched, and Reopen brings them back.",
                               "Exclude", default=f"{f.title}")
            if not dlg.exec():
                return
            p.exclude_files(f, f.files, dlg.reason)
        elif name == "exclude_station":
            sta = f.scope if f.scope != "dataset" else (f.stations[0] if f.stations else "")
            dlg = ReasonDialog(self, f"Exclude {sta}",
                               f"Leave out every file from {sta} in every later stage? The data "
                               f"stays on disk untouched, and Reopen brings it back.", "Exclude")
            if not dlg.exec():
                return
            p.exclude_station(f, sta, dlg.reason)
        elif name == "reopen":
            if QMessageBox.question(self, "Reopen this flag",
                                    "Undo the decision on this flag, and any exclusion or "
                                    "correction made with it?") != QMessageBox.Yes:
                return
            p.reopen(key)
        self.evaluate(keep_key=key)

    def _station_row(self, code):
        if self.stations_raw is None:
            return None
        m = self.stations_raw[self.stations_raw["station"].str.upper() == code.upper()]
        return None if not len(m) else next(m.itertuples(index=False))

    def go_prepare(self):
        self.tabs.setCurrentIndex(1)

    # -------------------------------------------------------------- other

    def edit_folders(self):
        dlg = FoldersDialog(self, self.project.data_dir, self.project.skip_folders,
                            self.project.skip_prefixed)
        if dlg.exec():
            skip, prefixed = dlg.result_settings()
            self.project.set_skip(skip, prefixed)
            self.start_scan(False)

    def _report_job(self, title, job, running_text):
        if self.busy():
            QMessageBox.information(self, "A job is running", "Wait for the current job to finish.")
            return
        worker = workers.TaskWorker(job)
        self.progress.setRange(0, 0)
        self.progress_text.setText(running_text)
        self.progress_row.show()
        self.stop_btn.setEnabled(True)

        def progress(info):
            if isinstance(info, tuple) and len(info) == 3:
                stage, done, total = info
                self.progress.setRange(0, max(total, 1))
                self.progress.setValue(done)
                self.progress_text.setText(f"{stage}: {done:,} of {total:,}")
            else:
                self.progress_text.setText(str(info))

        def finished(text):
            self.progress_row.hide()
            ReportDialog(self, title, text).exec()

        def failed(text):
            self.progress_row.hide()
            show_error(self, f"{title} failed", text, self.folders())

        worker.progress.connect(workers.on_main(progress, self))
        self.stack.setCurrentIndex(1 if self.project else self.stack.currentIndex())
        self.run_worker(worker, finished, failed)

    def show_help(self, key=None):
        from .help_page import PAGE_SECTION, HelpDialog
        if key is None:
            key = PAGE_SECTION[self.tabs.currentIndex()] if self.stack.currentIndex() == 1 else "start"
        if getattr(self, "help_dialog", None) is None:
            self.help_dialog = HelpDialog(self)
        self.help_dialog.show_section(key)
        self.help_dialog.show()
        self.help_dialog.raise_()
        return self.help_dialog

    def show_walkthrough(self):
        from .help_page import Walkthrough
        self.walkthrough = Walkthrough(self)
        self.walkthrough.show()
        return self.walkthrough

    def apply_features(self):
        """Show the tools of the optional features that are switched on; no Tools menu when none is."""
        from .. import features as FT
        on = FT.load()
        self.tools_menu.clear()
        if on.get("directions"):
            self.tools_menu.addAction(QAction("Directions (rose diagram)...", self, triggered=self.open_directions))
        if on.get("snr"):
            self.tools_menu.addAction(QAction("Signal-to-noise per pick...", self, triggered=self.open_snr))
        if on.get("event_types"):
            self.tools_menu.addAction(QAction("Event types (VT/LP)...", self, triggered=self.open_event_types))
        if on.get("run_report"):
            self.tools_menu.addAction(QAction("Run report...", self, triggered=self.make_report))
        self.plugin_errors = []
        for mod, name, err in FT.plugins():           # add-ons from this computer's plugins folder
            if mod is not None:
                try:
                    mod.add_to(self, self.tools_menu)
                    continue
                except Exception as exc:
                    err = f"{type(exc).__name__}: {exc}"
            self.plugin_errors.append(f"{name}: {err}")
            import logging
            logging.getLogger(__name__).warning("add-on %s not loaded: %s", name, err)
        self.tools_menu.menuAction().setVisible(bool(self.tools_menu.actions()))
        if hasattr(self, "events_page"):
            self.events_page.apply_features()
        if hasattr(self, "pick_page"):
            self.pick_page.apply_features()

    def edit_language(self, choice=None):
        """English or Russian: saved, and switched in the running window straight away (or as soon as a running job
        finishes). Compared with the language the window shows, not the saved one."""
        from PySide6.QtWidgets import QInputDialog
        from .. import features as FT
        from .. import i18n
        from ..i18n import LANGUAGES
        names = list(LANGUAGES)
        now = i18n.language()
        if choice is None:
            label, ok = QInputDialog.getItem(self, "Language / Язык", "Language / Язык", [LANGUAGES[k] for k in names],
                                             names.index(now), False)
            if not ok:
                return None
            choice = names[[LANGUAGES[k] for k in names].index(label)]
        a = FT.load_appearance()
        a["language"] = choice
        FT.save_appearance(a)
        if choice != now and not getattr(self, "_testing", False):
            self.restart()                               # no second question: the choice was just made
        return choice

    def clear_results(self):
        from .clear_dialog import ClearDialog
        if self.project is None:
            QMessageBox.information(self, "No project", "Open a project first.")
            return None
        if self.busy():
            QMessageBox.information(self, "A job is running", "Wait for the current job to finish.")
            return None
        self.clear_dialog = ClearDialog(self)
        self.clear_dialog.show()
        return self.clear_dialog

    def restart(self):
        """Switch the language inside the running program: the window is built again in the chosen language and
        the open project reopened (refused while a job is running). No new process, so nothing can block it."""
        if self.busy():
            # Kept, and applied the moment the job finishes (a picking run can last hours).
            self._language_pending = True
            self.statusBar().showMessage("The language will switch as soon as the current job finishes.", 0)
            return None
        self._language_pending = False
        from .app import reload_window
        try:
            return reload_window(self)
        except Exception as exc:                         # said plainly, never a silent failure
            QMessageBox.warning(self, "Language / Язык",
                                f"The language could not be switched in this window ({type(exc).__name__}: {exc}). "
                                f"It is saved: the program starts in it next time.\n\nЯзык сохранён и будет "
                                f"применён при следующем запуске.")
            return None

    def edit_background(self):
        from .background_dialog import BackgroundDialog
        self.background_dialog = BackgroundDialog(self)
        self.background_dialog.show()
        return self.background_dialog

    def open_history(self):
        from .history_dialog import HistoryDialog
        self.history_dialog = HistoryDialog(self)
        self.history_dialog.show()
        return self.history_dialog

    def edit_features(self):
        from .. import features as FT
        from .features_dialog import FeaturesDialog
        dlg = FeaturesDialog(self)
        if dlg.exec():
            FT.save(dlg.chosen())
            self.apply_features()
        return dlg

    def open_snr(self):
        from .snr_dialog import SNRDialog
        if self.project is None:
            QMessageBox.information(self, "No project", "Open a project first.")
            return None
        self.snr_dialog = SNRDialog(self)
        self.snr_dialog.show()
        return self.snr_dialog

    def open_event_types(self):
        from .event_types_dialog import EventTypesDialog
        if self.project is None:
            QMessageBox.information(self, "No project", "Open a project first.")
            return None
        self.event_types_dialog = EventTypesDialog(self)
        self.event_types_dialog.show()
        return self.event_types_dialog

    def make_report(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from ..report import make
        if self.project is None:
            QMessageBox.information(self, "No project", "Open a project first.")
            return None
        path = make(self.project.dir)
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        self.statusBar().showMessage(f"Report written to {path}", 15000)
        return path

    def open_directions(self):
        from .directions_dialog import DirectionsDialog
        if self.project is None:
            QMessageBox.information(self, "No project", "Open a project first.")
            return None
        self.directions_dialog = DirectionsDialog(self)
        self.directions_dialog.show()
        return self.directions_dialog

    def show_weights(self):
        from ..picking import weights_folder
        folder = weights_folder()
        have = folder.exists() and any(folder.rglob("*.pt*"))
        box = QMessageBox(self)
        box.setWindowTitle("Picker weights")
        box.setText(f"The pickers' weights are kept in\n{folder}\n\n"
                    + ("Weights are present on this computer." if have else
                       "No weights here yet: each picker downloads its weights the first time it is used, which needs "
                       "internet.") +
                    "\n\nFor a computer without internet: pick once with every picker you need on a computer that has "
                    "internet, then copy this whole folder to the same place on the other computer (the .seisbench "
                    "folder in its home folder), or point the SEISBENCH_CACHE_ROOT environment variable at the copy.")
        open_btn = box.addButton("Open the folder", QMessageBox.ActionRole) if folder.exists() else None
        box.addButton(QMessageBox.Close)
        box.exec()
        if open_btn is not None and box.clickedButton() is open_btn:
            from PySide6.QtCore import QUrl
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
        return folder

    def show_about(self):
        from .help_page import AboutDialog
        AboutDialog(self).exec()

    def run_selftest(self):
        from ..selftest import run

        def job(progress, stop):
            ok, text = run(out=progress)
            return (text + "\n\nThe self-test uses made-up data in a temporary folder; it "
                    "checks the installation, not your data.")

        if self.project is None:
            QMessageBox.information(self, "Self-test", "The self-test takes a minute or two. "
                                    "Its report opens when it finishes.")
        self._report_job("Self-test", job, "Running the self-test on built-in synthetic data")

    def run_bench(self):
        from ..bench import run_bench
        p = self.project

        def job(progress, stop):
            text, path = run_bench(p.data_dir, skip=p.skip_folders,
                                   keep_prefixed=not p.skip_prefixed, out=lambda line: None,
                                   progress=progress, stop=stop, results_dir=p.dir)
            return text + f"\n\nSaved to {path}"

        self._report_job("Fast reader check", job,
                         "Timing the header read and cross-checking 40 files with a full read")

    def reveal_logs(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        target = self.project.logs if self.project else Path.home() / ".catalogue_workbench"
        target.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def reveal(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.project.dir)))

    def closeEvent(self, event):
        if self.worker:
            self.worker.stop()
        if self.job_thread:
            self.job_thread.quit()
            self.job_thread.wait(5000)
        event.accept()
