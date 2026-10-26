"""Dates written in file names, and the shape of a file name.

The day a file is named for is compared with the data inside it (check 1).
Only patterns that are unambiguous are read:

    2026-08-14          year-month-day with dashes
    20260814            eight digits, year first
    2026.226            year and day of year, as in SDS archives
    260814212001        twelve digits, YYMMDDhhmmss, as in DataCube names

A pattern only counts when it is a real calendar date between 1990 and 2099.
"""

import re
from datetime import date, datetime, timedelta

_PATTERNS = [
    ("ymd_dash", re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")),
    ("ymd", re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)")),
    ("yj", re.compile(r"(?<!\d)(\d{4})\.(\d{3})(?!\d)")),
    ("yymmddhhmmss", re.compile(r"(?<!\d)(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})(?!\d)")),
]


def _valid_year(y):
    return 1990 <= y <= 2099


def parse_name_date(name):
    """Return the date a file name refers to, or None."""
    for kind, pat in _PATTERNS:
        for m in pat.finditer(name):
            g = [int(x) for x in m.groups()]
            try:
                if kind in ("ymd_dash", "ymd"):
                    if not _valid_year(g[0]):
                        continue
                    return date(g[0], g[1], g[2])
                if kind == "yj":
                    if not _valid_year(g[0]) or not 1 <= g[1] <= 366:
                        continue
                    d = date(g[0], 1, 1) + timedelta(days=g[1] - 1)
                    if d.year != g[0]:
                        continue
                    return d
                if kind == "yymmddhhmmss":
                    datetime(2000 + g[0], g[1], g[2], g[3], g[4], g[5])
                    return date(2000 + g[0], g[1], g[2])
            except ValueError:
                continue
    return None


def name_shape(name):
    """Collapse letter runs to A and digit runs to 9, keeping punctuation."""
    shape = re.sub(r"[A-Za-z]+", "A", name)
    return re.sub(r"[0-9]+", "9", shape)
