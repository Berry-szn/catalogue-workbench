"""The Waveforms page reads each window from a prepared set that covers it, not from whichever set has the smallest
files: data prepared earlier for one day must not hide the data of another (a report from users of 0.6.3)."""

from datetime import datetime, timezone
from types import SimpleNamespace

from workbench.waveforms import best_chunk, prepared_days

DAY1, DAY2 = "2024-07-27", "2024-07-28"


def _epoch(day, h=0):
    return datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp() + h * 3600


def _project(tmp_path):
    p = tmp_path / "proj"
    m30 = p / "01_prepared" / "30min"
    m30.mkdir(parents=True)
    rows = ["unit,file,traces,stations"]
    for h in range(24):
        for m in (0, 30):
            unit = f"{DAY1}T{h:02d}{m:02d}"
            (m30 / f"{unit}.mseed").write_bytes(b"x")
            rows.append(f"{unit},{unit}.mseed,3,3")
    (m30 / "units.csv").write_text("\n".join(rows) + "\n")
    direct = p / "01_prepared" / "direct"
    direct.mkdir(parents=True)
    (direct / "units.csv").write_text(f"unit,traces,stations\n{DAY2},33,11\n")
    (direct / "plan.json").write_text("{}")
    return SimpleNamespace(dir=p)


def test_each_day_is_read_from_the_set_that_holds_it(tmp_path):
    prj = _project(tmp_path)
    assert best_chunk(prj, _epoch(DAY1, 5), _epoch(DAY1, 5) + 120) == "30min"
    assert best_chunk(prj, _epoch(DAY2, 5), _epoch(DAY2, 5) + 120) == "direct", "the 0.6.3 bug: day 1's set was used"
    assert best_chunk(prj, _epoch("2024-07-30", 5), _epoch("2024-07-30", 5) + 120) is None
    assert best_chunk(prj) == "30min", "without a window: the smallest files, as before"


def test_the_message_says_which_days_are_prepared(tmp_path):
    assert prepared_days(_project(tmp_path)) == f"30-minute files, {DAY1}; from the raw files, {DAY2}"
