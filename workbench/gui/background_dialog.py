"""Settings > Background: the start page's photo and how visible it is. Appearance only: no other page changes."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QRadioButton, QSlider, QVBoxLayout

from .. import features as FT
from .common import hint


class BackgroundDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.main = window
        self.setWindowTitle("Background")
        lay = QVBoxLayout(self)
        lay.addWidget(hint("A photo behind the start page only. The other pages, the figures and the results never "
                           "change."))
        a = FT.load_appearance()
        self.radios = {}
        for key, (title, name) in FT.BACKGROUNDS.items():
            if key != "none" and FT.background_file(key) is None:
                continue
            r = QRadioButton(title)
            r.setChecked(key == a["background"])
            r.toggled.connect(self._changed)
            lay.addWidget(r)
            self.radios[key] = r
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, FT.MAX_VISIBILITY)
        self.slider.setValue(a["visibility"])
        self.slider.valueChanged.connect(self._changed)
        self.label = QLabel("")
        lay.addWidget(self.label)
        lay.addWidget(self.slider)
        ok = QDialogButtonBox(QDialogButtonBox.Close)
        ok.rejected.connect(self.accept)
        lay.addWidget(ok)
        self._changed()

    def _changed(self, *_):
        key = next((k for k, r in self.radios.items() if r.isChecked()), "none")
        a = FT.save_appearance({"background": key, "visibility": self.slider.value()})
        self.label.setText(f"Visibility: {a['visibility']} per cent")
        self.main.start_page.apply_appearance()
