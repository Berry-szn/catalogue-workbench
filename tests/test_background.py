"""The start page's background: appearance only, capped, and absent without its photos (as in the public repository)."""

import os

import pytest

from workbench import features as FT

HAVE = FT.background_file("night") is not None


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CATALOGUE_WORKBENCH_HOME", str(tmp_path / "home"))
    return tmp_path


def test_defaults_and_the_cap(home):
    a = FT.load_appearance()
    want = {"background": "night", "visibility": 25} if HAVE else {"background": "none", "visibility": 25}
    assert {k: a[k] for k in want} == want and a["language"] == "en"
    assert FT.save_appearance({"background": "night", "visibility": 90})["visibility"] == FT.MAX_VISIBILITY
    (home / "home" / "appearance.json").write_text('{"background": "no such", "visibility": 30}')
    assert FT.load_appearance()["background"] in ("night", "none")


def _mean(widget):
    img = widget.grab().toImage()
    w, h = img.width(), img.height()
    pts = [img.pixelColor(int(w * x / 9), int(h * y / 9)) for x in range(1, 9) for y in range(1, 9)]
    return sum(c.red() + c.green() + c.blue() for c in pts) / len(pts)


def test_the_start_page_and_the_dialog(home):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    win = MainWindow()
    win.resize(1100, 750)
    sp = win.start_page
    FT.save_appearance({"background": "none", "visibility": 40})
    sp.apply_appearance()
    plain = _mean(sp)
    dlg = win.edit_background()
    assert ("night" in dlg.radios) == HAVE and "none" in dlg.radios
    if HAVE:
        dlg.radios["night"].setChecked(True)
        dlg.slider.setValue(40)
        a = FT.load_appearance()
        assert (a["background"], a["visibility"]) == ("night", 40)
        assert abs(_mean(sp) - plain) > 20, "the photo shows"
        dlg.slider.setValue(0)
        assert abs(_mean(sp) - plain) < 1, "visibility 0: as without a photo"
    win.close()
    app.processEvents()
