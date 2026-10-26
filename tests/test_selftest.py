"""The self-test that is run on demo machines and after every build must itself pass here."""

import pytest


def test_selftest_passes():
    import importlib.util

    from workbench.selftest import run
    pick = importlib.util.find_spec("seisbench") is not None
    ok, text = run(out=lambda line: None, pick=pick)
    assert ok, text
    if not pick:
        pytest.skip("SeisBench not installed, picking part not run")
