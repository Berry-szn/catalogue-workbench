"""The first page: say what to open and where results go. Nothing opens until the user chooses."""

import json
import os
from pathlib import Path

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout, QWidget)

from ..coords import describe_station_file, find_station_files
from ..project import check_output_folder, project_data_folder, suggested_output_for
from .common import MUTED, hint

MSEED_SUFFIXES = {".mseed", ".miniseed", ".msd", ".seed", ".pri0", ".pri1", ".pri2", ".bhz", ".bhn", ".bhe"}
RECENT_KEY = "recent_projects"


def quick_count(folder, cap=200000):
    """Files and bytes under a folder, without reading any of them."""
    n = size = 0
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith((".", "_"))]
        for f in files:
            n += 1
            try:
                size += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
            if n >= cap:
                return n, size, True
    return n, size, False


def recent_projects():
    try:
        return json.loads(QSettings("CatalogueWorkbench", "CatalogueWorkbench").value(RECENT_KEY, "[]") or "[]")
    except Exception:
        return []


def remember_project(data_dir, out_dir):
    items = [r for r in recent_projects() if Path(r.get("out", "")) != Path(out_dir)]
    items.insert(0, {"data": str(data_dir), "out": str(out_dir)})
    QSettings("CatalogueWorkbench", "CatalogueWorkbench").setValue(RECENT_KEY, json.dumps(items[:10]))


def forget_project(out_dir):
    items = [r for r in recent_projects() if Path(r.get("out", "")) != Path(out_dir)]
    QSettings("CatalogueWorkbench", "CatalogueWorkbench").setValue(RECENT_KEY, json.dumps(items))


class StartPage(QWidget):
    _bg_cache = {}

    def apply_appearance(self):
        from .. import features as FT
        self._appearance = FT.load_appearance()
        self.update()

    def paintEvent(self, event):
        """The chosen photo under everything, at the chosen visibility; the page itself is unchanged on top."""
        from PySide6.QtCore import Qt as _Qt
        from PySide6.QtGui import QPainter, QPixmap
        from .. import features as FT
        a = getattr(self, "_appearance", None) or FT.load_appearance()
        self._appearance = a
        path = FT.background_file(a["background"])
        if path is not None and a["visibility"] > 0:
            pix = self._bg_cache.get(str(path)) or self._bg_cache.setdefault(str(path), QPixmap(str(path)))
            if not pix.isNull():
                scaled = pix.scaled(self.size(), _Qt.KeepAspectRatioByExpanding, _Qt.SmoothTransformation)
                p = QPainter(self)
                p.setOpacity(a["visibility"] / 100.0)
                p.drawPixmap(0, 0, scaled, (scaled.width() - self.width()) // 2, (scaled.height() - self.height()) // 2,
                             self.width(), self.height())
                p.end()
        super().paintEvent(event)

    def __init__(self, window):
        super().__init__()
        self.main = window
        self.out_edited = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(40, 30, 40, 30)
        title = QLabel("Catalogue Workbench")
        title.setStyleSheet("font-size: 22pt; font-weight: 600")
        lay.addWidget(title)
        lay.addWidget(hint("From a folder of raw MiniSEED to a located earthquake catalogue. Start a new project, "
                           "or open one you have worked on before."))
        row = QHBoxLayout()
        lay.addLayout(row, 1)

        new = QGroupBox("New project")
        form = QFormLayout(new)
        form.setVerticalSpacing(10)
        self.data = QLineEdit()
        self.data.setReadOnly(True)
        self.data.setPlaceholderText("The folder that holds your MiniSEED files")
        b = QPushButton("Choose...")
        b.clicked.connect(self.choose_data)
        form.addRow("1. MiniSEED folder", self._line(self.data, b))
        self.data_note = QLabel("")
        self.data_note.setStyleSheet(MUTED)
        self.data_note.setWordWrap(True)
        form.addRow("", self.data_note)

        self.out = QLineEdit()
        self.out.setPlaceholderText("Where every result is written")
        self.out.textEdited.connect(self._out_typed)
        self.out.editingFinished.connect(self._check)
        b = QPushButton("Choose...")
        b.clicked.connect(self.choose_out)
        form.addRow("2. Results folder", self._line(self.out, b))
        self.out_note = QLabel("A folder is suggested once the data folder is chosen. Nothing is ever written in "
                               "the data folder.")
        self.out_note.setStyleSheet(MUTED)
        self.out_note.setWordWrap(True)
        form.addRow("", self.out_note)

        self.stations = QComboBox()
        self.stations.currentIndexChanged.connect(self._station_changed)
        b = QPushButton("Choose...")
        b.clicked.connect(self.choose_stations)
        form.addRow("3. Station coordinates", self._line(self.stations, b))
        self.st_note = QLabel("Station files near the data are found and offered here. You can also add one later "
                              "on the Open page.")
        self.st_note.setStyleSheet(MUTED)
        self.st_note.setWordWrap(True)
        form.addRow("", self.st_note)

        self.create_btn = QPushButton("Create the project and read the headers")
        self.create_btn.setEnabled(False)
        self.create_btn.setMinimumHeight(36)
        self.create_btn.clicked.connect(self.create_project)
        form.addRow("", self.create_btn)
        row.addWidget(new, 3)

        old = QGroupBox("Open a project")
        ol = QVBoxLayout(old)
        ol.addWidget(QLabel("Recent projects"))
        self.recent = QListWidget()
        self.recent.itemDoubleClicked.connect(lambda it: self.open_recent(it))
        ol.addWidget(self.recent, 1)
        line = QHBoxLayout()
        b = QPushButton("Open the selected one")
        b.clicked.connect(lambda: self.open_recent(self.recent.currentItem()))
        line.addWidget(b)
        b = QPushButton("Open a results folder...")
        b.clicked.connect(self.choose_existing)
        line.addWidget(b)
        b = QPushButton("Remove from list")
        b.clicked.connect(self.remove_recent)
        line.addWidget(b)
        ol.addLayout(line)
        ol.addWidget(hint("A project lives in its results folder: project.json there records the data folder, "
                          "the station file and every decision."))
        row.addWidget(old, 2)
        self.refresh_recent()
        self._fill_stations([])

    @staticmethod
    def _line(widget, button):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(widget, 1)
        h.addWidget(button)
        return w

    # -------------------------------------------------------------- new project
    def set_data_folder(self, folder):
        folder = Path(folder)
        self.data.setText(str(folder))
        n, size, capped = quick_count(folder)
        if n == 0:
            self.data_note.setText("This folder is empty.")
            self.data_note.setStyleSheet("color: #A61B1B")
        else:
            gb = size / 1e9
            more = " or more" if capped else ""
            slow = (" The first opening reads the headers; for merged many-station day files that means reading "
                    "each file once, so it takes about as long as copying the folder. Later openings take seconds."
                    if gb >= 5 else "")
            self.data_note.setText(f"{n:,}{more} files, {gb:,.1f} GB. Their headers are read when the project is "
                                   f"created; nothing in this folder is changed.{slow}")
            self.data_note.setStyleSheet(MUTED)
        if not self.out_edited or not self.out.text():
            self.out.setText(str(suggested_output_for(folder)))
            self.out_edited = False
        found = find_station_files(folder, self.out.text() or None)
        self._fill_stations(found)
        self._check()

    def choose_data(self):
        start = self.data.text() or str(Path.home())
        folder = QFileDialog.getExistingDirectory(self, "The folder that holds your MiniSEED files", start)
        if folder:
            self.set_data_folder(folder)

    def _out_typed(self, _text):
        self.out_edited = True

    def choose_out(self):
        start = self.out.text() or (str(Path(self.data.text()).parent) if self.data.text() else str(Path.home()))
        folder = QFileDialog.getExistingDirectory(self, "Where results should be written", start)
        if folder:
            self.out.setText(folder)
            self.out_edited = True
            self._check()

    def _fill_stations(self, found):
        keep = self.stations.currentData()
        self.stations.blockSignals(True)
        self.stations.clear()
        for f in found:
            ok, text = describe_station_file(f)
            self.stations.addItem(f"{f.name}  ({text}), in {f.parent}", str(f))
        self.stations.addItem("None for now", "")
        if keep:
            i = self.stations.findData(keep)
            if i < 0:
                ok, text = describe_station_file(keep)
                self.stations.insertItem(0, f"{Path(keep).name}  ({text}), in {Path(keep).parent}", keep)
                i = 0
            self.stations.setCurrentIndex(i)
        self.stations.blockSignals(False)
        self._station_changed()

    def _station_changed(self, *_):
        path = self.stations.currentData()
        if not path:
            if self.stations.count() > 1:
                self.st_note.setText("Station files were found near the data; choose one above, or add one later.")
            else:
                self.st_note.setText("No station file found near the data. Choose one, or add it later on the Open "
                                     "page. Without one, coordinates cannot be checked, the map cannot be drawn and "
                                     "nothing can be located.")
            return
        ok, text = describe_station_file(path)
        self.st_note.setText(f"{Path(path).name}: {text}." + ("" if ok else " Choose another file."))

    def choose_stations(self):
        start = str(Path(self.data.text()).parent) if self.data.text() else str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "Station coordinates", start,
                                              "Station files (*.csv *.dat *.txt *.tsv *.xlsx *.xls *.xml *.lst);;"
                                              "All files (*)")
        if path:
            found = [Path(self.stations.itemData(i)) for i in range(self.stations.count()) if self.stations.itemData(i)]
            if Path(path) not in found:
                found.insert(0, Path(path))
            self._fill_stations(found)
            self.stations.setCurrentIndex(self.stations.findData(str(Path(path))))

    def _check(self):
        data, out = self.data.text().strip(), self.out.text().strip()
        if not data or not out:
            self.create_btn.setEnabled(False)
            return
        problem = check_output_folder(data, out)
        if problem:
            self.out_note.setText(problem)
            self.out_note.setStyleSheet("color: #A61B1B")
            self.create_btn.setEnabled(False)
            return
        if (Path(out) / "project.json").exists():
            self.out_note.setText("This folder already holds the project for this data. Opening it keeps all the "
                                  "earlier work and decisions.")
            self.create_btn.setText("Open this project")
        else:
            self.out_note.setText("Every result goes here, made if needed. Nothing is ever written in the data "
                                  "folder.")
            self.create_btn.setText("Create the project and read the headers")
        self.out_note.setStyleSheet(MUTED)
        self.create_btn.setEnabled(not self.main.busy())

    def create_project(self):
        data, out = self.data.text().strip(), self.out.text().strip()
        self.main.open_folder(data, out=out, station_file=self.stations.currentData() or None)

    # -------------------------------------------------------------- existing projects
    def refresh_recent(self):
        self.recent.clear()
        for r in recent_projects():
            out = Path(r.get("out", ""))
            here = (out / "project.json").exists()
            from ..i18n import tr
            it = QListWidgetItem(f"{Path(r.get('data', '')).name}\n    {tr('data:')} {r.get('data')}\n    "
                                 f"{tr('results:')} {out}"
                                 + ("" if here else "\n    " + tr("(results folder not found: drive not connected?)")))
            it.setData(Qt.UserRole, str(out))
            if not here:
                it.setForeground(Qt.gray)
            self.recent.addItem(it)

    def open_recent(self, item):
        if item is None:
            return
        self.open_results_folder(item.data(Qt.UserRole))

    def choose_existing(self):
        folder = QFileDialog.getExistingDirectory(self, "A results folder (it holds project.json)", str(Path.home()))
        if folder:
            self.open_results_folder(folder)

    def open_results_folder(self, out):
        try:
            data = project_data_folder(out)
        except Exception as exc:
            QMessageBox.warning(self, "Not a project", str(exc))
            return
        if not data.is_dir():
            QMessageBox.information(self, "Data folder not found",
                                    f"This project's data was in {data}, which cannot be found now; a drive may "
                                    f"not be connected. Connect it, or choose where the data is now.")
            folder = QFileDialog.getExistingDirectory(self, "Where the MiniSEED files are now", str(Path.home()))
            if not folder:
                return
            data = Path(folder)
            pj = Path(out) / "project.json"
            saved = json.loads(pj.read_text(encoding="utf-8"))
            saved["data_folder"] = str(data.resolve())
            pj.write_text(json.dumps(saved, indent=2), encoding="utf-8")
        self.main.open_folder(str(data), out=str(out))

    def remove_recent(self):
        it = self.recent.currentItem()
        if it is not None:
            forget_project(it.data(Qt.UserRole))
            self.refresh_recent()
