"""The run report: one self-contained HTML file, sections only for what the project has."""

import os
import re
from html.parser import HTMLParser

import pytest

from test_history import _build


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CATALOGUE_WORKBENCH_HOME", str(tmp_path / "home"))
    return tmp_path


def test_a_report_from_a_project(home):
    from workbench.report import make
    _build(home, "proj", 1, 81, True)
    (home / "proj" / "05_catalogue" / "directions").mkdir()
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.plot([1, 2]); plt.savefig(home / "proj" / "05_catalogue" / "directions" / "rose_diagram.png"); plt.close()
    out = make(home / "proj")
    t = open(out, encoding="utf-8").read()
    heads = re.findall(r"<h2>(.*?)</h2>", t)
    assert heads[:2] == ["Picks", "Events"] and "Directions" in heads and "Reproducibility" in heads
    assert "Comparison with manual picks" not in heads and "Chance test" not in heads, "nothing behind: left out"
    assert "data:image/png;base64," in t and "http" not in t, "self-contained"
    assert "complete" in t and "SHA-256" in t
    HTMLParser().feed(t)


def test_the_report_tool_appears_only_when_switched_on(home):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench import features as FT
    from workbench.gui.main_window import MainWindow
    win = MainWindow()
    assert not any("Run report" in a.text() for a in win.tools_menu.actions())
    FT.save({"run_report": True})
    win.apply_features()
    assert [a.text() for a in win.tools_menu.actions()] == ["Run report..."]
    win.close()
    app.processEvents()
