"""--screenshot: the program starts, saves a picture of its window and closes by itself (nobody answers dialogs)."""

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_screenshot_saves_a_picture_and_closes(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "appearance.json").write_text('{"background": "none", "visibility": 25, "language": "ru"}')
    out = tmp_path / "window.png"
    env = dict(os.environ, CATALOGUE_WORKBENCH_HOME=str(home), QT_QPA_PLATFORM="offscreen", PYTHONPATH=HERE)
    r = subprocess.run([sys.executable, "-c", "import sys; from workbench.gui.app import main; main()",
                        "--screenshot", str(out)], env=env, timeout=90, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-800:]
    assert out.exists() and out.stat().st_size > 10_000
