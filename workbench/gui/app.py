"""Start the application.

    python -m workbench                 reopen the last data folder
    python -m workbench <folder>        open that folder (or drop it on the exe)
    python -m workbench --selftest      check the install on built-in synthetic data
"""

import os
import sys
import traceback
from pathlib import Path


def _python_ok():
    major, minor = sys.version_info[:2]
    if (major, minor) >= (3, 14):
        return False, (f"Python {major}.{minor} is running this. ObsPy's MiniSEED reader "
                       f"crashes on 3.14 with a memory access violation. Start the workbench "
                       f"from a Python 3.11 environment.")
    if (major, minor) != (3, 11):
        return True, f"Python {major}.{minor} is running this. The workbench is specified for 3.11."
    return True, ""


def _log_dir():
    d = Path.home() / ".catalogue_workbench"
    d.mkdir(exist_ok=True)
    return d


def _streams_for_windowed_build():
    """A packaged app without a console has no stdout or stderr; anything that prints
    (download progress bars, warnings) would then crash it. Send them to a log file."""
    if sys.stdout is None or sys.stderr is None:
        log = open(_log_dir() / "app.log", "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log
        if sys.stderr is None:
            sys.stderr = log


def _selftest(app):
    from PySide6.QtWidgets import QMessageBox

    from ..selftest import run
    ok, text = run(out=lambda line: print(line, flush=True))
    path = _log_dir() / "selftest.txt"
    path.write_text(text + "\n", encoding="utf-8")
    if "--no-dialog" in sys.argv:
        return 0 if ok else 1
    box = QMessageBox(QMessageBox.Information if ok else QMessageBox.Critical,
                      "Self-test passed" if ok else "Self-test failed",
                      text + f"\n\nSaved to {path}")
    box.exec()
    return 0 if ok else 1


def main():
    _streams_for_windowed_build()
    ok, note = _python_ok()
    if not ok:
        print(note, file=sys.stderr)
    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication(sys.argv)
    from .. import features as _FT
    from .. import i18n
    i18n.load(_FT.load_appearance().get("language", "en"))
    i18n.install()
    app.setApplicationName("Catalogue Workbench")
    app.setStyle("Fusion")
    icon = Path(__file__).with_name("icon.png")
    if icon.exists():
        from PySide6.QtGui import QIcon
        app.setWindowIcon(QIcon(str(icon)))
    if not ok:
        QMessageBox.critical(None, "Wrong Python version", note)
        sys.exit(1)
    if note:
        print(note, file=sys.stderr)
    if "--selftest" in sys.argv:
        sys.exit(_selftest(app))

    from .main_window import MainWindow

    window = MainWindow()
    i18n.translate_tree(window)
    if "--screenshot" in sys.argv:                 # a picture of the window, for the manual and for checks
        from PySide6.QtCore import QTimer
        shot = sys.argv[sys.argv.index("--screenshot") + 1]

        def _shot():
            window.grab().save(shot)
            # Ends at once: picture mode changes nothing, and background jobs (the GPU check loading PyTorch) need
            # not finish first.
            os._exit(0)
        QTimer.singleShot(2500, _shot)

    def excepthook(kind, value, tb):
        text = "".join(traceback.format_exception(kind, value, tb))
        print(text, file=sys.stderr)
        targets = [_log_dir() / "crash.txt"]
        if window.project is not None:
            targets.append(window.project.logs / "crash.txt")
        for t in targets:
            try:
                with open(t, "a", encoding="utf-8") as fh:
                    fh.write(text + "\n")
            except OSError:
                pass
        if getattr(window, "_showing_error", False):
            return                       # one dialog at a time; the rest are in crash.txt
        window._showing_error = True
        try:
            from .common import show_error
            show_error(window, "Something went wrong", text, window.folders())
        finally:
            window._showing_error = False

    sys.excepthook = excepthook
    window.show()
    folders = [a for a in sys.argv[1:] if not a.startswith("--") and Path(a).is_dir()]
    if folders:
        window.start_page.set_data_folder(folders[0])   # dropped on the exe: filled in, not opened
    if "--selftest" not in sys.argv and "--screenshot" not in sys.argv:   # nobody is there to answer
        from .help_page import first_run
        first_run(window)
    sys.exit(app.exec())


_windows = []


def reload_window(old):
    """The window again, in the language now saved, with the same project open: a language switch without a new
    process."""
    from .. import features as FT
    from .. import i18n
    from .main_window import MainWindow
    i18n.load(FT.load_appearance().get("language", "en"))
    i18n.install()
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance()
    quit_last = app.quitOnLastWindowClosed()
    app.setQuitOnLastWindowClosed(False)         # never a moment with no window, so the program cannot quit
    new = MainWindow()
    i18n.translate_tree(new)
    new.resize(old.size())
    new.move(old.pos())
    project = old.project.dir if old.project is not None else None
    new.show()                                   # the new window first, then the old one goes
    new.statusBar().showMessage("Language switched. / Язык переключён.", 15000)
    old.hide()
    old.close()
    old.deleteLater()
    app.setQuitOnLastWindowClosed(quit_last)
    _windows[:] = [new]
    if project is not None:
        new.start_page.open_results_folder(str(project))
    return new
