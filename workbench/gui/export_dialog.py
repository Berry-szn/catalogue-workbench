"""Export on the Locate page: which catalogues, which formats, and where. Nothing is written until Export is
pressed."""

import os

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QVBoxLayout, QWidget)

from .common import hint

FORMATS = (("nonlinloc", "NonLinLoc (NLLOC_OBS): every event"),
           ("hypodd", "HypoDD (phase.dat, station.dat): events the hypocentre check located"),
           ("pks", ".pks pick files: one per event"))


class ExportPanel(QWidget):
    def _nll_settings(self):
        """The Locate page's model, scale, maximum depth and search area, for the NonLinLoc control files."""
        try:
            from ..locate import effective
            lp = self.main.locate_page
            ls = lp.settings
            eff, _ = effective(self.main.project, lp.stations, ls)
            half = max(eff.lat_half * 111.195, 50.0)
            return {"nll_model": ls.model, "nll_scale": ls.scale, "nll_zmax": ls.zmax, "nll_half_km": half}
        except Exception:
            return {}

    def __init__(self, window):
        super().__init__()
        self.main = window
        cat = window.project.dir / "05_catalogue"
        self.cat = cat
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(hint("Choose the catalogues and the formats, then press Export. Each folder gets a README with "
                           "the pick errors used, so an export can be repeated exactly."))
        form = QFormLayout()
        self.pickers = {}
        pw = QWidget()
        pl = QHBoxLayout(pw)
        pl.setContentsMargins(0, 0, 0, 0)
        for p in sorted(x.name for x in (cat / "catalogues").glob("*") if x.is_dir()) if (cat / "catalogues").exists() else []:
            cb = QCheckBox(p)
            cb.setChecked(True)
            cb.toggled.connect(self._ready)
            pl.addWidget(cb)
            self.pickers[p] = cb
        pl.addStretch(1)
        form.addRow("Catalogues", pw)
        self.formats = {}
        for key, label in FORMATS:
            cb = QCheckBox(label)
            cb.toggled.connect(self._ready)
            form.addRow("" if self.formats else "Formats", cb)
            self.formats[key] = cb
        row = QHBoxLayout()
        self.folder = QLineEdit(str(cat / "exports"))
        b = QPushButton("Choose...")
        b.clicked.connect(self._choose)
        row.addWidget(self.folder, 1)
        row.addWidget(b)
        fw = QWidget()
        row.setContentsMargins(0, 0, 0, 0)
        fw.setLayout(row)
        form.addRow("Save to", fw)
        lay.addLayout(form)
        row = QHBoxLayout()
        self.export_btn = QPushButton("Export")
        self.export_btn.clicked.connect(self.run)
        self.open_btn = QPushButton("Show the folder")
        self.open_btn.setEnabled(False)
        self.open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.folder.text())))
        row.addWidget(self.export_btn)
        row.addWidget(self.open_btn)
        row.addStretch(1)
        lay.addLayout(row)
        self.report = QLabel("" if self.pickers else "No catalogue yet: build the events first.")
        self.report.setWordWrap(True)
        lay.addWidget(self.report, 1)
        self._ready()

    def _choose(self):
        d = QFileDialog.getExistingDirectory(self, "Save to", self.folder.text())
        if d:
            self.folder.setText(d)

    def _ready(self, *_):
        self.export_btn.setEnabled(any(b.isChecked() for b in self.pickers.values())
                                   and any(b.isChecked() for b in self.formats.values()))

    def run(self):
        import pandas as pd
        from ..associate import settings_for
        from ..exports import export, export_pks
        from ..hypocentre import pick_sigmas
        ev = self.main.events_page
        s, _ = ev.resolved()
        model = ev.current_model()[0]
        coords = dict(ev.coords)
        want = {k: b.isChecked() for k, b in self.formats.items()}
        tids = []
        src = ev.source.currentData()
        if want["pks"] and src:
            try:
                tids = pd.read_csv(src, usecols=["trace_id"])["trace_id"].dropna().unique()
            except (OSError, ValueError):
                tids = []
        lines = []
        for p, b in self.pickers.items():
            if not b.isChecked():
                continue
            out = os.path.join(self.folder.text(), p)
            bits = []
            if want["nonlinloc"] or want["hypodd"]:
                sp = settings_for(s, p, coords, model)[0]
                d = export(str(self.cat), p, coords, *pick_sigmas(sp.e_p, sp.e_sp), out_dir=out,
                           nonlinloc=want["nonlinloc"], hypodd=want["hypodd"], **self._nll_settings())
                if want["nonlinloc"]:
                    bits.append(f"NonLinLoc {d['events_nonlinloc']} events")
                if want["hypodd"]:
                    bits.append(f"HypoDD {d['events_hypodd']} located events"
                                + (f" ({d['hypodd_none_because']})" if d.get("hypodd_none_because") else ""))
            if want["pks"]:
                d = export_pks(str(self.cat), p, coords, tids, out_dir=os.path.join(out, "pks"))
                bits.append(f".pks pick files {d['events_pks']}")
            lines.append(f"<b>{p}</b>: " + "; ".join(bits))
        self.report.setText("<br>".join(lines) + f"<br><br>In {self.folder.text()}")
        self.open_btn.setEnabled(True)
        return lines
