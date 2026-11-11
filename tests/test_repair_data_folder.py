"""A project.json whose data folder is its own results folder (saved by mistake while the data drive was not connected)
must be repaired, never refused for ever; a data folder chosen by hand is checked."""

import json
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class _Window(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.opened = []

    def open_folder(self, data, out=None, station_file=None, results_only=False):
        self.opened.append((data, out, results_only))


def _broken(tmp_path):
    out, data = tmp_path / "Mutnovsky_analysis", tmp_path / "daily_all_stations"
    out.mkdir()
    data.mkdir()
    (data / "MGF01_20260810.mseed").write_bytes(b"x")
    (out / "project.json").write_text(json.dumps({"data_folder": str(out.resolve())}), encoding="utf-8")
    return out, data


def test_the_check():
    from workbench.project import check_output_folder, data_folder_problem
    assert data_folder_problem("/a/b", "/a/b") == "it is the results folder itself"
    assert data_folder_problem("/a/b/c", "/a/b") == "it is inside the results folder"
    assert data_folder_problem("/a", "/a/b") == "the results folder is inside it"
    assert data_folder_problem("/d/data", "/c/results") == ""
    assert "open it from Recent projects on the start page to repair it" in check_output_folder("/a/b", "/a/b")


def test_a_wrong_record_is_repaired_from_recent_projects(app, tmp_path, monkeypatch):
    """The user's case: 'The results folder cannot be inside the data folder' for every opening, drive connected."""
    from workbench.gui.start_page import StartPage
    out, data = _broken(tmp_path)
    asked = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", lambda *a, **k: (asked.append(a[2]), QtWidgets.QMessageBox.Yes)[1])
    w = _Window()
    StartPage(w).open_results_folder(str(out), remembered=str(data))
    assert "saved by mistake" in asked[0] and str(data) in asked[0]
    assert json.loads((out / "project.json").read_text(encoding="utf-8"))["data_folder"] == str(data.resolve())
    assert w.opened == [(str(data.resolve()), str(out), False)]


def test_choosing_never_takes_the_results_folder(app, tmp_path, monkeypatch):
    from workbench.gui.start_page import StartPage
    out, data = _broken(tmp_path)
    answers, warned = [str(out), str(data)], []
    monkeypatch.setattr(QtWidgets.QFileDialog, "getExistingDirectory", lambda *a, **k: answers.pop(0))
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda *a, **k: warned.append(a[2]))
    chosen = StartPage(_Window())._choose_data_folder(str(out))
    assert "it is the results folder itself" in warned[0] and chosen == data, "refused, then the MiniSEED folder taken"
