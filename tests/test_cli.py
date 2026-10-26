"""The command line runs the same engine end to end: synthetic data, events, comparison, calibration."""

import pandas as pd
import pytest

from test_pipeline import _ring
from workbench import __version__
from workbench.cli import main


def test_the_whole_chain_from_the_command_line(tmp_path, capsys):
    st = _ring(25.0, 8)
    st.to_csv(tmp_path / "stations.csv", index=False)
    model = "ak135"
    assert main(["synthetic", "--stations", str(tmp_path / "stations.csv"), "--model", model, "--out",
                 str(tmp_path / "syn"), "--days", "1", "--noise", "10", "--seed", "4"]) == 0
    picks = tmp_path / "syn" / "all_picks.csv"
    assert main(["events", str(picks), "--stations", str(tmp_path / "stations.csv"), "--model", model, "--out",
                 str(tmp_path / "run")]) == 0
    ev = pd.read_csv(tmp_path / "run" / "catalogue" / "catalogues" / "Synthetic" / "events_Synthetic.csv")
    assert len(ev) > 5 and "hypo_check" in ev.columns
    assert "Event window" in (tmp_path / "run" / "catalogue" / "README.md").read_text(encoding="utf-8")
    tp = pd.read_csv(tmp_path / "syn" / "truth_picks.csv")
    tp = tp[tp.truth >= 0].rename(columns={"truth": "event_id"})
    tp[["event_id", "station", "phase", "time_UTC"]].to_csv(tmp_path / "manual.csv", index=False)
    assert main(["compare", str(picks), "--manual", str(tmp_path / "manual.csv"), "--stations",
                 str(tmp_path / "stations.csv"), "--model", model, "--out", str(tmp_path / "cmp")]) == 0
    out = capsys.readouterr().out
    assert "Synthetic: precision" in out and (tmp_path / "cmp" / "README.md").exists()


def test_version_models_and_a_clear_error(capsys):
    with pytest.raises(SystemExit):
        main(["--version"])
    assert __version__ in capsys.readouterr().out
    main(["models"])
    assert "ak135" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="no built-in model matches"):
        main(["synthetic", "--stations", "x.csv", "--model", "no such model", "--out", "x"])
