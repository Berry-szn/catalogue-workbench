"""Every dialog, and every decision button pressed through the real window. Synthetic data."""

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QMessageBox  # noqa: E402

from make_synthetic import make  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def wait(app, cond, timeout=60):
    t0 = time.monotonic()
    while not cond():
        app.processEvents()
        time.sleep(0.02)
        assert time.monotonic() - t0 < timeout


def test_dialog_rules(app, tmp_path):
    from workbench.coords import guess_mapping, read_table
    from workbench.gui import dialogs

    d = dialogs.ReasonDialog(None, "t", "p", "Dismiss")
    ok = d.box.button(QDialogButtonBox.Ok)
    assert not ok.isEnabled()
    d.text.setPlainText("  because  ")
    assert ok.isEnabled() and d.reason == "because"

    d = dialogs.CoordinateDialog(None, "MGF03", "5253170", "13.36120", 52.5317, 13.3612)
    ok = d.box.button(QDialogButtonBox.Ok)
    assert ok.isEnabled() and d.values() == (52.5317, 13.3612)
    for lat in ("5253170", "abc"):
        d.lat.setText(lat)
        assert not ok.isEnabled()
    d.lat.setText("52.5")
    d.why.setText("")
    assert not ok.isEnabled()

    f = tmp_path / "noheader.txt"
    f.write_text("A 52.5 13.3 41\nB 52.6 13.4 38\nC 52.4 13.2 40\n")
    header, rows = read_table(f)
    assert header[0] == "Column 1" and len(rows) == 3 and not guess_mapping(header)
    d = dialogs.ColumnsDialog(None, f, header, rows, {})
    ok = d.box.button(QDialogButtonBox.Ok)
    assert not ok.isEnabled()
    for role, i in (("station", 1), ("lat", 2), ("lon", 3)):
        d.combos[role].setCurrentIndex(i)
    assert ok.isEnabled() and d.mapping() == {"station": 0, "lat": 1, "lon": 2}
    d.combos["elev"].setCurrentIndex(2)
    assert not ok.isEnabled()


def test_buttons_through_the_window(app, tmp_path, monkeypatch):
    from workbench.gui import dialogs
    from workbench.gui.main_window import MainWindow

    def answer(self):
        if isinstance(self, dialogs.ReasonDialog):
            self.text.setPlainText("tested")
        elif isinstance(self, dialogs.CoordinateDialog) and not self.lat.text():
            self.lat.setText("52.53")
            self.lon.setText("13.36")
            self.why.setText("tested")
        box = getattr(self, "box", None)
        return 1 if box is None or box.button(QDialogButtonBox.Ok).isEnabled() else 0

    monkeypatch.setattr(QDialog, "exec", answer)
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))

    data, station_file = make(tmp_path, days=5)
    win = MainWindow()
    win.show()
    win.open_folder(str(data))
    wait(app, lambda: not win.busy() and win.inventory is not None)
    win.project.set_station_file(str(station_file), None)
    win.load_station_file(ask=True)
    win.evaluate()

    def select(pred):
        for i in range(win.flags.tree.topLevelItemCount()):
            w = win.flags.tree.topLevelItem(i)
            it = win.flags._item_for(w)
            if pred(it):
                win.flags.tree.setCurrentItem(w)
                app.processEvents()
                return it
        return None

    def click(name):
        b = win.flags.buttons[name]
        assert b.isVisible(), name
        b.click()
        app.processEvents()

    select(lambda i: i.check == 2 and i.scope == "MGF03" and i.raised)
    assert not win.flags.buttons["acknowledge"].isVisible()
    click("suggest")
    select(lambda i: i.check == 2 and i.scope == "SBN" and i.raised)
    click("correct")
    select(lambda i: i.check == 4 and i.raised)
    click("exclude_station")
    select(lambda i: i.check == 3 and i.raised)
    click("exclude_files")
    select(lambda i: i.check == 6 and i.raised)
    click("dismiss")
    while select(lambda i: i.needs_decision):
        click("acknowledge")
    assert win.flags.continue_btn.isEnabled()
    s = win.project.settings
    assert abs(s["coordinate_corrections"]["MGF03"]["lat"] - 52.5317) < 1e-9
    assert "MGF07" in s["excluded_stations"]

    select(lambda i: i.check == 4)
    click("reopen")
    assert not win.flags.continue_btn.isEnabled()
    assert "MGF07" not in win.project.settings["excluded_stations"]

    monkeypatch.setattr(dialogs.FoldersDialog, "result_settings", lambda self: (["MGF07"], True))
    win.edit_folders()
    wait(app, lambda: not win.busy())
    assert "MGF07" not in set(win.inventory["station"])
    win.close()


def test_acknowledge_all_and_dismiss_all(app, tmp_path, monkeypatch):
    """The bulk buttons decide every waiting flag except critical ones, after showing the list."""
    from PySide6.QtWidgets import QDialog, QMessageBox
    from make_synthetic import make
    from workbench.gui import dialogs
    from workbench.gui.main_window import MainWindow
    data, station_file = make(tmp_path, days=5)
    win = MainWindow()
    win.show()
    win.open_folder(str(data))
    while win.busy():
        app.processEvents()
    win.project.set_station_file(str(station_file), None)
    win.load_station_file(ask=False)
    win.evaluate()
    waiting = [i for i in win.items if i.needs_decision]
    critical = [i for i in waiting if i.flag.critical or i.flag.check in (2, 4)]
    assert critical and len(waiting) > len(critical) and win.flags.dismiss_all.isEnabled()
    shown = {}
    import workbench.gui.main_window as mw
    real = mw.ReasonDialog

    class Recording(real):
        def __init__(self, parent, title, prompt, ok):
            shown["text"] = prompt
            super().__init__(parent, title, prompt, ok)

    monkeypatch.setattr(mw, "ReasonDialog", Recording)

    def answer(self):
        if isinstance(self, dialogs.ReasonDialog):
            self.text.setPlainText("Expected for this deployment")
            return QDialog.Accepted
        return QDialog.Rejected

    monkeypatch.setattr(QDialog, "exec", answer)
    win.on_bulk("dismiss")
    assert "critical" in shown["text"] and "not included" in shown["text"]
    left = [i for i in win.items if i.needs_decision]
    assert {i.key for i in left} == {i.key for i in critical}, "only the critical ones still wait"
    dismissed = [d for d in win.project.settings["decisions"].values() if d["status"] == "dismissed"]
    assert len(dismissed) == len(waiting) - len(critical)
    assert all(d["reason"] == "Expected for this deployment" for d in dismissed)
    assert not win.flags.dismiss_all.isEnabled()
    for i in [i for i in win.items if i.status == "dismissed"]:
        win.project.settings["decisions"].pop(i.key)
    win.evaluate()
    monkeypatch.setattr(QMessageBox, "exec", lambda self: QMessageBox.Ok)
    win.on_bulk("acknowledge")
    acked = [d for d in win.project.settings["decisions"].values() if d["status"] == "acknowledged"]
    assert len(acked) == len(waiting) - len(critical)
    win.close()
