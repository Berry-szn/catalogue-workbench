"""Drive the window without a person: open a folder, add the station file, make every
decision, and save screenshots. For checking the build, on synthetic or real data.

    python tools/gui_smoke.py <data folder> [station file] [screenshot folder]
"""

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from workbench.gui.main_window import MainWindow  # noqa: E402


def pump(app, until, timeout=120):
    t0 = time.monotonic()
    while not until():
        app.processEvents()
        time.sleep(0.02)
        if time.monotonic() - t0 > timeout:
            raise TimeoutError("timed out")


def shoot(win, folder, name):
    win.grab().save(str(Path(folder) / f"{name}.png"))


def main():
    data = sys.argv[1]
    station_file = sys.argv[2] if len(sys.argv) > 2 else None
    shots = Path(sys.argv[3] if len(sys.argv) > 3 else "shots")
    shots.mkdir(exist_ok=True)
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    win = MainWindow()
    win.resize(1440, 880)
    win.show()
    shoot(win, shots, "0_empty")
    t0 = time.monotonic()
    win.open_folder(data)
    pump(app, lambda: not win.busy() and win.inventory is not None)
    print(f"open and inventory: {time.monotonic() - t0:.2f} s")
    if station_file:
        win.project.set_station_file(station_file, None)
        win.load_station_file(ask=False)
        win.evaluate()
    app.processEvents()
    for i, name in enumerate(["stations", "coverage", "map"]):
        win.views.setCurrentIndex(i)
        app.processEvents()
        shoot(win, shots, f"1_{name}")
    print("gate:", win.flags.gate_label.text())
    for it in win.items:
        print(f"  [{it.severity:8}] {it.status:18} {it.summary}")


if __name__ == "__main__":
    main()
