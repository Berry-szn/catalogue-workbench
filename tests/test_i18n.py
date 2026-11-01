"""The Russian interface: the table and patterns, the window translated, English untouched, no stale entries."""

import ast
import glob
import json
import os

import pytest

from workbench import i18n

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def russian(tmp_path, monkeypatch):
    monkeypatch.setenv("CATALOGUE_WORKBENCH_HOME", str(tmp_path / "home"))
    i18n.load("ru")
    yield
    i18n.load("en")                     # the wrappers stay, but pass English through unchanged


def test_lookup_patterns_and_fallback(russian):
    assert i18n.tr("Build events") == "Собрать события"
    assert i18n.tr("&Project") == "&Проект"
    assert i18n.tr("3  Pick") == "3  Пикировка"
    assert i18n.tr("Picking: hour 71 of 1,608. The results appear here when the run stops or finishes.").startswith(
        "Пикировка: час 71 из 1,608.")
    assert i18n.tr("Some text nobody translated") == "Some text nobody translated"
    i18n.load("en")
    assert i18n.tr("Build events") == "Build events"


def test_the_window_in_russian(russian):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.main_window import MainWindow
    i18n.install()
    win = MainWindow()
    i18n.translate_tree(win)
    menus = [a.text() for a in win.menuBar().actions()]
    assert "&Проект" in menus and "&Справка" in menus and "&Настройки" in menus
    tabs = [win.tabs.tabText(i) for i in range(win.tabs.count())]
    assert "2  Подготовка" in tabs and "4  События" in tabs
    texts = {w.text() for w in win.findChildren(QtWidgets.QPushButton)}
    assert "Создать проект и прочитать заголовки" in texts
    assert win.edit_language("en") == "en"
    i18n.load("en")
    win.close()
    app.processEvents()


def test_every_entry_matches_real_text():
    """A key that matches no text in the program would silently do nothing: catch typos."""
    strings = set()
    for f in glob.glob(os.path.join(HERE, "workbench", "gui", "*.py")):
        for node in ast.walk(ast.parse(open(f, encoding="utf-8").read())):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                strings.add(node.value)
    table = json.load(open(os.path.join(HERE, "workbench", "i18n", "ru.json"), encoding="utf-8"))["text"]
    stale = [k for k in table if k not in strings]
    assert not stale, stale[:10]


def test_the_russian_help_mirrors_the_english():
    from workbench.gui.help_page import SECTIONS, STEPS
    from workbench.i18n.help_ru import SECTIONS as RS, STEPS as RT
    assert [k for k, _, _ in RS] == [k for k, _, _ in SECTIONS], "the same sections, in the same order"
    assert [p for p, _, _ in RT] == [p for p, _, _ in STEPS], "the same steps, on the same pages"
    for (k, _, en), (_, title, ru) in zip(SECTIONS, RS):
        assert en.count("<tr>") == ru.count("<tr>"), f"{k}: the same table rows"
        assert any("\u0400" <= c <= "\u04ff" for c in title + ru), f"{k} is in Russian"


def test_help_and_walkthrough_follow_the_language(russian):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench.gui.help_page import HelpDialog, about_text, sections, steps
    assert sections()[0][1] == "Что делает программа" and steps()[0][1] == "Добро пожаловать"
    dlg = HelpDialog()
    assert dlg.index.item(0).text() == "Что делает программа"
    dlg.show_section("checks")
    assert "Прямая Вадати" in dlg.text.toHtml()
    assert "Основано на" in about_text() and "Версия" in about_text()
    i18n.load("en")
    assert sections()[0][1] == "What it does"
    dlg.close()
    app.processEvents()


def test_choosing_a_language_switches_it_without_a_second_question(tmp_path, monkeypatch):
    """1.0.10: the choice switches the window at once; compared with the language the window shows."""
    monkeypatch.setenv("CATALOGUE_WORKBENCH_HOME", str(tmp_path / "home"))
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from workbench import features as FT
    from workbench.gui.main_window import MainWindow
    i18n.load("en")
    win = MainWindow()
    restarted, asked = [], []
    monkeypatch.setattr(win, "restart", lambda: restarted.append(True))
    monkeypatch.setattr(QtWidgets.QMessageBox, "question", staticmethod(lambda *a, **k: asked.append(a)))
    FT.save_appearance({**FT.load_appearance(), "language": "ru"})     # saved says Russian, the window shows English
    assert win.edit_language("ru") == "ru"
    assert restarted == [True] and not asked, "switched at once, no second question"
    assert win.edit_language("en") == "en" and restarted == [True], "already the language shown: nothing to do"
    win.close()
    app.processEvents()


def test_the_self_test_switches_a_window_and_puts_everything_back(tmp_path, monkeypatch):
    monkeypatch.setenv("CATALOGUE_WORKBENCH_HOME", str(tmp_path / "home"))
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets")
    from workbench import features as FT
    from workbench.selftest import _language_switch_check
    FT.save_appearance({**FT.load_appearance(), "language": "en"})
    i18n.load("en")
    name, ok, detail = _language_switch_check()
    assert ok, detail
    assert FT.load_appearance()["language"] == "en" and i18n.language() == "en", "everything put back"

