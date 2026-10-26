"""No page may store an attribute under the name of a Qt widget method (event, depth, window...).

Qt calls some of those itself; hiding one with, say, a table or None crashes the window."""

import glob
import re
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets")


def test_no_attribute_hides_a_qt_method():
    names = set(dir(QtWidgets.QWidget)) | set(dir(QtWidgets.QMainWindow)) | set(dir(QtWidgets.QDialog))
    gui = Path(__file__).resolve().parents[1] / "workbench" / "gui"
    bad = []
    for f in sorted(glob.glob(str(gui / "*.py"))):
        src = open(f, encoding="utf-8").read()
        attrs = set(re.findall(r"self\.([A-Za-z_]\w*)\s*(?:,\s*self\.[A-Za-z_]\w*\s*)*=(?!=)", src))
        attrs |= set(re.findall(r"self\.([A-Za-z_]\w*)\s*,", src))
        bad += [f"{Path(f).name}: self.{a}" for a in sorted(attrs & names)]
    assert not bad, "attributes hide Qt methods: " + ", ".join(bad)
