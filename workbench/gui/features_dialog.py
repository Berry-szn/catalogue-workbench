"""Settings > Optional features: one tick box per extra, with what it does. Off unless ticked."""

from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QLabel, QVBoxLayout

from .. import features as FT
from .common import hint


class FeaturesDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.setWindowTitle("Optional features")
        self.resize(560, 300)
        lay = QVBoxLayout(self)
        lay.addWidget(hint("Extras that most work does not need. They stay hidden unless ticked here; the choice is "
                           "kept on this computer, not in a project."))
        state = FT.load()
        self.boxes = {}
        for key, (title, text) in FT.FEATURES.items():
            cb = QCheckBox(title)
            cb.setChecked(state.get(key, False))
            lay.addWidget(cb)
            note = QLabel(text)
            note.setWordWrap(True)
            note.setStyleSheet("color: #6E6E6E; margin-left: 22px;")
            lay.addWidget(note)
            self.boxes[key] = cb
        lay.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def chosen(self):
        return {k: cb.isChecked() for k, cb in self.boxes.items()}
