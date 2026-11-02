"""The built-in grouping must give exactly the same results as in version 1.0.13.

Events are built from fixed synthetic picks (8 stations, half a day, three pickers with noise picks) under two
configurations, one with the defaults and one with the P limit enforced, failing events removed, the strict S minus P
limit, a merge, an extra merge and a consensus. Every result file (184) is compared with the reference saved from
1.0.13. Any change to a single pick or event fails this test.

If a change to the results is intended, regenerate the reference with
    WB_REGENERATE_GOLDEN=1 python -m pytest tests/test_builtin_grouping_unchanged.py
and state the reason in CHANGELOG.md."""

import hashlib
import json
import os
from pathlib import Path

from test_consensus import _picks, _run

REFERENCE = Path(__file__).parent / "golden" / "builtin_grouping_1.0.13.json"
CONFIGS = {
    "default": {},
    "strict": dict(pairwise=True, hypo_filter="remove", sp_limit="strict", write_merged=True,
                   merged_pickers=["PhaseNet", "VolPick"], write_consensus=True,
                   consensus_pickers=["EQT", "PhaseNet", "VolPick"], consensus_min=2,
                   extra_merges=[{"pickers": ["EQT", "VolPick"], "rule": "confidence"}]),
}


def _hashes(root):
    st, co, path = _picks(root)
    out = {}
    for name, kw in CONFIGS.items():
        _run(root, name, st, co, path, **kw)
        for f in sorted((root / name).rglob("*")):
            if f.is_file() and f.suffix in (".csv", ".dat") and "previous" not in f.parts:
                text = f.read_bytes().replace(str(root).encode(), b"<TMP>").replace(b"\r\n", b"\n")
                out[f.relative_to(root).as_posix()] = hashlib.sha256(text).hexdigest()
    return out


def test_the_builtin_grouping_gives_the_1_0_13_results(tmp_path):
    got = _hashes(tmp_path)
    if os.environ.get("WB_REGENERATE_GOLDEN") == "1":
        REFERENCE.write_text(json.dumps(got, indent=0, sort_keys=True), encoding="utf-8")
    want = json.loads(REFERENCE.read_text(encoding="utf-8"))
    changed = sorted(k for k in want if got.get(k) != want[k])
    missing = sorted(set(want) - set(got))
    added = sorted(set(got) - set(want))
    assert not (changed or missing or added), (
        f"The built-in grouping's results changed: {len(changed)} files differ, {len(missing)} missing, "
        f"{len(added)} new. First: {(changed + missing + added)[:8]}")
