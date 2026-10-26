"""The flag panel. Every guardrail raised, and what has been decided about it."""

import html

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QHBoxLayout, QHeaderView, QLabel, QPushButton, QSplitter, QTextBrowser, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ..review import ACKNOWLEDGED, DISMISSED, GONE, OPEN, RESOLVED, STATUS_LABELS

SEVERITY_COLOURS = {"critical": "#A61B1B", "high": "#B4530B", "medium": "#8A6A00",
                    "low": "#5B6670"}
SETTLED = "#C9CED3"
FILES_SHOWN = 1000


class FlagsPanel(QWidget):
    """Emits action(name, item) when a decision button is pressed."""

    action = Signal(str, object)

    bulk = Signal(str)
    continue_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)

        self.heading = QLabel("Flags")
        f = self.heading.font()
        f.setPointSizeF(f.pointSizeF() * 1.25)
        f.setBold(True)
        self.heading.setFont(f)
        lay.addWidget(self.heading)

        split = QSplitter(Qt.Vertical)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Severity", "Check", "What was found", "Status"])
        self.tree.setRootIsDecorated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(False)
        hdr = self.tree.header()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.tree.itemExpanded.connect(self._fill_files)
        self.tree.currentItemChanged.connect(self._show)
        split.addWidget(self.tree)

        lower = QWidget()
        ll = QVBoxLayout(lower)
        ll.setContentsMargins(0, 6, 0, 0)
        self.detail = QTextBrowser()
        self.detail.setOpenExternalLinks(False)
        ll.addWidget(self.detail)
        row = QHBoxLayout()
        self.buttons = {}
        for name, text in [("acknowledge", "Acknowledge"), ("dismiss", "Dismiss..."),
                           ("suggest", "Use the suggested value..."),
                           ("correct", "Correct the coordinate..."),
                           ("confirm", "Confirm it is right..."),
                           ("exclude_files", "Exclude these files..."),
                           ("exclude_station", "Exclude the station..."),
                           ("reopen", "Reopen")]:
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, n=name: self._act(n))
            b.hide()
            row.addWidget(b)
            self.buttons[name] = b
        row.addStretch(1)
        ll.addLayout(row)
        split.addWidget(lower)
        split.setSizes([360, 260])
        lay.addWidget(split, 1)

        bulk = QHBoxLayout()
        self.ack_all = QPushButton("Acknowledge all...")
        self.ack_all.clicked.connect(lambda: self.bulk.emit("acknowledge"))
        self.dismiss_all = QPushButton("Dismiss all...")
        self.dismiss_all.clicked.connect(lambda: self.bulk.emit("dismiss"))
        bulk.addWidget(QLabel("Every flag still waiting:"))
        bulk.addWidget(self.ack_all)
        bulk.addWidget(self.dismiss_all)
        bulk.addStretch(1)
        lay.addLayout(bulk)

        gate = QHBoxLayout()
        self.gate_label = QLabel("")
        self.gate_label.setWordWrap(True)
        self.continue_btn = QPushButton("Continue to Prepare")
        self.continue_btn.setEnabled(False)
        self.continue_btn.clicked.connect(self.continue_requested.emit)
        gate.addWidget(self.gate_label, 1)
        gate.addWidget(self.continue_btn)
        lay.addLayout(gate)

    # -------------------------------------------------------------- filling

    def set_items(self, items, may_continue, gate_text, keep_key=None):
        waiting = any(i.needs_decision and not i.flag.critical and i.flag.check not in (2, 4) for i in items)
        self.ack_all.setEnabled(waiting)
        self.dismiss_all.setEnabled(waiting)
        self.items = items
        self.tree.clear()
        bold = QFont(self.tree.font())
        bold.setBold(True)
        select = None
        counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
        for it in items:
            settled = it.status in (ACKNOWLEDGED, DISMISSED, RESOLVED, GONE)
            if it.raised:
                counts[it.severity] = counts.get(it.severity, 0) + 1
            status = STATUS_LABELS[it.status] + (" (changed since)" if it.changed else "")
            w = QTreeWidgetItem([it.severity.capitalize(), it.title, it.summary, status])
            colour = SETTLED if settled else SEVERITY_COLOURS.get(it.severity, "#5B6670")
            w.setBackground(0, QBrush(QColor(colour)))
            w.setForeground(0, QBrush(QColor("#1D2730" if settled else "white")))
            w.setFont(0, bold)
            if settled:
                for c in (1, 2, 3):
                    w.setForeground(c, QBrush(QColor("#6B7680")))
            if it.status == OPEN and it.raised and it.flag.blocking:
                w.setFont(3, bold)
            w.setToolTip(2, it.summary)
            w.setData(0, Qt.UserRole, it.key)
            if it.files:
                QTreeWidgetItem(w, ["", "", "loading"])
            self.tree.addTopLevelItem(w)
            if it.key == keep_key:
                select = w
        raised = sum(counts.values())
        parts = [f"{n} {sev}" for sev, n in counts.items() if n]
        self.heading.setText(f"Flags: {raised} raised" + (f" ({', '.join(parts)})" if parts else ""))
        self.gate_label.setText(gate_text)
        self.gate_label.setStyleSheet("" if may_continue else "color: #A61B1B")
        self.continue_btn.setEnabled(may_continue)
        if select is None and self.tree.topLevelItemCount():
            select = self.tree.topLevelItem(0)
        if select is not None:
            self.tree.setCurrentItem(select)
        else:
            self._show(None, None)

    def _item_for(self, w):
        while w is not None and w.parent() is not None:
            w = w.parent()
        if w is None:
            return None
        key = w.data(0, Qt.UserRole)
        return next((i for i in self.items if i.key == key), None)

    def _fill_files(self, w):
        it = self._item_for(w)
        if it is None or w.childCount() != 1 or w.child(0).text(2) != "loading":
            return
        w.takeChildren()
        for f in it.files[:FILES_SHOWN]:
            QTreeWidgetItem(w, ["", "", f, ""])
        if len(it.files) > FILES_SHOWN:
            QTreeWidgetItem(w, ["", "", f"... and {len(it.files) - FILES_SHOWN:,} more, all "
                                        f"listed in inventory_flags.csv", ""])

    # -------------------------------------------------------------- detail

    def _show(self, current, _previous):
        it = self._item_for(current)
        for b in self.buttons.values():
            b.hide()
        if it is None:
            self.detail.setHtml("<p style='color:#6B7680'>No flags yet.</p>")
            return
        e = html.escape
        colour = SEVERITY_COLOURS.get(it.severity, "#5B6670")
        parts = [f"<p style='margin:0; color:{colour}; font-weight:600'>"
                 f"{e(it.severity.capitalize())}. Check {it.check}: {e(it.title)}</p>",
                 f"<p style='margin-top:4px; font-size:110%'><b>{e(it.summary)}</b></p>",
                 f"<p>{e(it.message)}</p>"]
        if it.detail:
            parts.append("<p style='color:#3A4650'>" + e(it.detail).replace("\n", "<br>") + "</p>")
        if it.files:
            n = len(it.files)
            parts.append(f"<p style='color:#6B7680'>{n:,} file{'s' if n != 1 else ''} affected. "
                         f"Expand the flag above to list {'it' if n == 1 else 'them'}.</p>")
        if it.changed:
            parts.append("<p style='color:#A61B1B'>What this flag covers has changed since the "
                         "last decision, so it needs a decision again.</p>")
        if it.status in (ACKNOWLEDGED, DISMISSED, RESOLVED, GONE) or it.reason:
            what = it.action or STATUS_LABELS[it.status].lower()
            parts.append(f"<p style='color:#1E5F74'><b>Decision:</b> {e(what)}"
                         + (f". Reason: {e(it.reason)}" if it.reason else "")
                         + (f" ({e(it.at)})" if it.at else "") + "</p>")
        self.detail.setHtml("".join(parts))
        self._buttons_for(it)

    def _buttons_for(self, it):
        show = []
        if it.status in (ACKNOWLEDGED, DISMISSED, RESOLVED, GONE):
            show = ["reopen"]
        elif it.status == OPEN and it.raised:
            f = it.flag
            if f.check == 2:
                if f.suggestion:
                    show.append("suggest")
                show.append("correct")
                if "km from the rest" in f.summary:
                    show.append("confirm")
                show.append("exclude_station")
            elif f.check == 4:
                show += ["exclude_files", "exclude_station"]
            else:
                show += ["acknowledge", "dismiss"]
                if f.check == 3:
                    show.append("exclude_files")
        for n in show:
            self.buttons[n].show()

    def _act(self, name):
        it = self._item_for(self.tree.currentItem())
        if it is not None:
            self.action.emit(name, it)

    def current_key(self):
        it = self._item_for(self.tree.currentItem())
        return it.key if it else None
