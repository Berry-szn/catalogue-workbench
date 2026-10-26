"""Tools > Directions: the rose diagram of back azimuths from the array check."""

import os

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import QDialog, QDoubleSpinBox, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout

from .common import hint


class DirectionsDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.main = window
        self.png = None
        self.setWindowTitle("Directions")
        self.resize(1000, 620)
        lay = QVBoxLayout(self)
        lay.addWidget(hint("Where the earthquakes beyond the array come from, from the array check's plane-wave fit, in "
                           "the catalogues written by Build events. Events the check flagged are shown in grey: their "
                           "direction is less trustworthy. Sources under the array have no direction."))
        row = QHBoxLayout()
        self.bin = QDoubleSpinBox()
        self.bin.setRange(5, 45)
        self.bin.setValue(15)
        self.bin.setSuffix(" degree bins")
        self.draw_btn = QPushButton("Draw")
        self.draw_btn.clicked.connect(self.draw)
        self.folder_btn = QPushButton("Show the folder")
        self.folder_btn.clicked.connect(self.reveal)
        self.folder_btn.setEnabled(False)
        row.addWidget(self.bin)
        row.addWidget(self.draw_btn)
        row.addWidget(self.folder_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self.text = QLabel("")
        self.text.setWordWrap(True)
        lay.addWidget(self.text)
        self.picture = QLabel()
        self.picture.setAlignment(Qt.AlignCenter)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(self.picture)
        lay.addWidget(area, 1)

    def draw(self):
        from ..directions import make
        cat = self.main.project.dir / "05_catalogue"
        if not (cat / "catalogues").exists():
            self.text.setText("No catalogue yet: build the events first.")
            return
        self.png, summary = make(str(cat), self.bin.value())
        self.picture.setPixmap(QPixmap(self.png))
        self.text.setText("<br>".join(
            f"<b>{r['picker']}</b>: {r['passing']} pass the array check, {r['flagged']} flagged" +
            ((f"; preferred direction {r['mean_direction_deg']:g} degrees (Rayleigh test p = {r['rayleigh_p']:.3g})"
              if r["preferred_direction"] else
              f"; no preferred direction (Rayleigh test p = {r['rayleigh_p']:.3g})") if r["rayleigh_p"] is not None else "")
            for r in summary)
            or "No event had a direction.")
        self.folder_btn.setEnabled(True)

    def reveal(self):
        if self.png:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(self.png)))
