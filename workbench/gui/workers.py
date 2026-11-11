"""Long jobs run here, never on the UI thread."""

import threading
import time
import traceback

from PySide6.QtCore import QObject, QThread, Signal, Slot

from ..scan import build_inventory


class InventoryWorker(QObject):
    progress = Signal(int, int, float)
    status = Signal(str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, data_dir, workbench_dir, skip, prefixed, rebuild, saved_only=False):
        super().__init__()
        self.args = (data_dir, workbench_dir, skip, prefixed, rebuild)
        self.saved_only = saved_only                 # results only: the inventory saved in the results folder
        self.stop_event = threading.Event()
        self._last = 0.0

    def stop(self):
        self.stop_event.set()

    def _progress(self, done, total, elapsed):
        now = time.monotonic()
        if now - self._last >= 0.1 or done == total:
            self._last = now
            self.progress.emit(done, total, elapsed)

    def run(self):
        data_dir, wb_dir, skip, prefixed, rebuild = self.args
        try:
            if self.saved_only:
                from ..scan import saved_inventory_result
                self.finished.emit(saved_inventory_result(wb_dir))
                return
            result = build_inventory(data_dir, wb_dir, skip, prefixed, rebuild=rebuild,
                                     progress=self._progress, stop=self.stop_event,
                                     status=self.status.emit)
            self.finished.emit(result)
        except Exception:
            self.failed.emit(traceback.format_exc())


def start(worker, owner):
    """Run worker.run in a new QThread. Returns the thread."""
    thread = QThread(owner)
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.finished.connect(thread.quit)
    worker.failed.connect(thread.quit)
    thread.finished.connect(worker.deleteLater)
    thread.start()
    return thread


class TaskWorker(QObject):
    """Run fn(progress=..., stop=...) in a thread. progress takes any object."""

    progress = Signal(object)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, **kwargs):
        super().__init__()
        self.fn = fn
        self.kwargs = kwargs
        self.stop_event = threading.Event()
        self._last = 0.0

    def stop(self):
        self.stop_event.set()

    def _progress(self, info):
        now = time.monotonic()
        if now - self._last >= 0.2:
            self._last = now
            self.progress.emit(info)

    def run(self):
        try:
            result = self.fn(progress=self._progress, stop=self.stop_event, **self.kwargs)
            self.finished.emit(result)
        except Exception:
            self.failed.emit(traceback.format_exc())


class _MainThreadCall(QObject):
    def __init__(self, fn, owner):
        super().__init__(owner)
        self.fn = fn

    @Slot(object)
    def call(self, value):
        self.fn(value)


def on_main(fn, owner):
    """Wrap fn so a worker's signal runs it on the window's thread.

    PySide6 runs a plain function or lambda connected to a worker's signal in the
    worker's thread, where touching a widget can crash the app. A method of a
    QObject that lives in the main thread is called there instead, so this hands
    each call to one."""
    return _MainThreadCall(fn, owner).call
