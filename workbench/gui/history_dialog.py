"""Settings > Picker history: each picker's rates across builds, complete pick runs only unless asked."""

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout)

from .. import history as HI
from .common import hint


class HistoryDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.setWindowTitle("Picker history")
        self.resize(1000, 700)
        lay = QVBoxLayout(self)
        lay.addWidget(hint("Every Build events adds one row per picker, kept on this computer. Rates per station per "
                           "day and shares make short and long runs comparable; each run is one point. Only complete "
                           "pick runs are shown unless you include the others. Networks are kept apart by default."))
        row = QHBoxLayout()
        self.network = QComboBox()
        self.partial = QCheckBox("Include partial and unknown pick runs")
        self.measure = QComboBox()
        for k, v in HI.MEASURES.items():
            self.measure.addItem(v, k)
        for w in (self.network, self.partial, self.measure):
            row.addWidget(w)
        files = QPushButton("Show the file")
        files.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(HI.path().parent))))
        row.addWidget(files)
        lay.addLayout(row)
        self.picture = QLabel()
        self.picture.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.picture)
        self.table = QTableWidget()
        lay.addWidget(self.table, 1)
        self._networks()
        for sig in (self.network.currentIndexChanged, self.partial.toggled, self.measure.currentIndexChanged):
            sig.connect(self.refresh)
        self.refresh()

    def _networks(self):
        nets = list(dict.fromkeys(HI.load(include_partial=True)["network"])) if HI.path().exists() else []
        self.network.blockSignals(True)
        self.network.clear()
        for n in nets[::-1]:
            self.network.addItem(n, n)
        self.network.addItem("All networks together", None)
        self.network.blockSignals(False)

    def refresh(self, *_):
        df = HI.load(self.partial.isChecked(), self.network.currentData())
        cols = ["built_at", "project", "pick_run", "pick_run_status", "picker", "days", "stations",
                "picks_per_station_per_day", "events_per_day", "share_breaking_P_limit", "share_no_single_source"]
        self.table.setColumnCount(len(cols))
        self.table.setHorizontalHeaderLabels([c.replace("_", " ") for c in cols])
        self.table.setRowCount(len(df))
        for i, r in enumerate(df[cols].itertuples(index=False)):
            for j, v in enumerate(r):
                self.table.setItem(i, j, QTableWidgetItem("" if v != v else str(v)))
        if len(df):
            png = HI.figure(df, self.measure.currentData(), str(HI.path().parent / "picker_history.png"))
            self.picture.setPixmap(QPixmap(png))
        else:
            self.picture.setText("No builds recorded yet" + ("" if self.partial.isChecked() else
                                                             " from complete pick runs") + ".")
