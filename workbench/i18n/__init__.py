"""The interface in another language, without touching the program's logic.

A table maps each English piece of on-screen text to its translation (ru.json); patterns translate messages that
carry numbers. Text the table does not hold stays in English, so nothing can break. When a language other than
English is chosen (Settings > Language, applied at the next start), the functions that put text on screen are wrapped
to look it up, and every window is translated once when it is built. What the program writes to files (run cards,
CSV columns, catalogues) and the figures stay in English, because other programs and readers depend on them."""

import json
import re
from pathlib import Path

LANGUAGES = {"en": "English", "ru": "Русский"}
_table, _patterns, _lang = {}, [], "en"
_installed = False


def load(lang):
    """Read the table for lang; English needs none."""
    global _table, _patterns, _lang
    _lang = lang if lang in LANGUAGES else "en"
    _table, _patterns = {}, []
    if _lang == "en":
        return
    path = Path(__file__).resolve().parent / f"{_lang}.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    _table = dict(data.get("text", {}))
    _patterns = [(re.compile(p), t) for p, t in data.get("patterns", [])]


def tr(text):
    """The translation of one piece of text, or the text itself."""
    if _lang == "en" or not isinstance(text, str) or not text.strip():
        return text
    if text in _table:
        return _table[text]
    amp = text.replace("&", "")
    if amp != text and amp in _table:
        return _table[amp]
    for rx, tmpl in _patterns:
        m = rx.fullmatch(text)
        if m:
            return tmpl.format(*m.groups())
    return text


def language():
    return _lang


def install():
    """Wrap the functions that put text on screen, once. In English the wrappers pass text through unchanged, so
    the language can be switched while the program runs."""
    global _installed
    if _installed:
        return
    _installed = True
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import (QAbstractButton, QComboBox, QGroupBox, QLabel, QLineEdit, QMenu, QMessageBox,
                                   QStatusBar, QTabWidget, QWidget)

    def wrap(cls, name, positions=(0,)):
        orig = getattr(cls, name)

        def f(self, *a, **k):
            a = list(a)
            for i in positions:
                if i < len(a):
                    a[i] = tr(a[i])
            return orig(self, *a, **k)
        setattr(cls, name, f)

    for cls, name in ((QLabel, "setText"), (QAbstractButton, "setText"), (QGroupBox, "setTitle"),
                      (QWidget, "setToolTip"), (QLineEdit, "setPlaceholderText"), (QWidget, "setWindowTitle"),
                      (QStatusBar, "showMessage"), (QAction, "setText"), (QMenu, "setTitle")):
        wrap(cls, name)
    wrap(QTabWidget, "setTabText", (1,))
    wrap(QTabWidget, "addTab", (1,))
    orig_add = QComboBox.addItem

    def add_item(self, *a, **k):
        a = list(a)
        if a and isinstance(a[0], str):
            a[0] = tr(a[0])
        return orig_add(self, *a, **k)
    QComboBox.addItem = add_item
    from PySide6.QtWidgets import QDialog
    for name in ("show", "exec"):                     # dialogs: translated as they open
        orig = getattr(QDialog, name)

        def opened(self, *a, _orig=orig, **k):
            translate_tree(self)
            return _orig(self, *a, **k)
        setattr(QDialog, name, opened)
    for name in ("information", "warning", "question", "critical"):
        orig = getattr(QMessageBox, name)

        def box(*a, _orig=orig, **k):
            a = list(a)
            for i in (1, 2):
                if i < len(a) and isinstance(a[i], str):
                    a[i] = tr(a[i])
            return _orig(*a, **k)
        setattr(QMessageBox, name, staticmethod(box))


def translate_tree(root):
    """Translate text already set when widgets were built (constructors, form labels, menus, tabs)."""
    if _lang == "en" or root is None:
        return
    from PySide6.QtWidgets import QAbstractButton, QComboBox, QGroupBox, QLabel, QMenu, QTabWidget, QWidget
    widgets = [root] + root.findChildren(QWidget)
    for w in widgets:
        if isinstance(w, (QLabel, QAbstractButton)):
            w.setText(w.text())
        elif isinstance(w, QGroupBox):
            w.setTitle(w.title())
        if isinstance(w, QComboBox):
            for i in range(w.count()):
                w.setItemText(i, tr(w.itemText(i)))
        if isinstance(w, QTabWidget):
            for i in range(w.count()):
                w.setTabText(i, w.tabText(i))
        if isinstance(w, QMenu):
            w.setTitle(w.title())
        if w.toolTip():
            w.setToolTip(w.toolTip())
        for act in w.actions():
            act.setText(act.text())
            if act.menu() is not None:
                act.menu().setTitle(act.menu().title())
    if root.windowTitle():
        root.setWindowTitle(root.windowTitle())
