"""Station coordinate files.

The format is not assumed. A file is read as a table of text, the columns are
matched to roles by their header names where possible, and the user confirms
or sets the mapping when they cannot be matched. Raw values are kept beside
the parsed ones, so a coordinate written as 5251646 is shown exactly as written.
"""

import csv
import re
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROLES = ["station", "lat", "lon", "elev", "install"]
ROLE_LABELS = {"station": "Station code", "lat": "Latitude", "lon": "Longitude",
               "elev": "Elevation", "install": "Install date"}
REQUIRED = ["station", "lat", "lon"]

_ALIASES = {
    "station": {"station", "sta", "station code", "stationcode", "code", "site", "site code",
                "name", "station name", "id", "station id"},
    "lat": {"lat", "latitude", "lat deg", "y"},
    "lon": {"lon", "long", "longitude", "lng", "lon deg", "x"},
    "elev": {"elev", "elevation", "height", "alt", "altitude", "z", "elev m", "elevation m"},
    "install": {"install", "installed", "install date", "installation", "installation date",
                "deployed", "deployment", "deployment date", "deploy date", "start",
                "start date", "start time", "on date"},
}


def _norm(header):
    h = re.sub(r"[\(\)\[\]]", " ", str(header).lower())
    h = re.sub(r"[_\-/]+", " ", h)
    return re.sub(r"\s+", " ", h).strip()


def parse_number(text):
    s = str(text).strip().replace("\u00b0", "")
    if not s:
        return float("nan")
    if "," in s and "." not in s and s.count(",") == 1:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return float("nan")


_DATE_FORMATS = [
    "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M", "%Y/%m/%d", "%Y/%m/%d %H:%M", "%d/%m/%Y", "%d/%m/%Y %H:%M",
    "%d/%m/%Y %H:%M:%S", "%d.%m.%Y", "%d.%m.%Y %H:%M", "%Y%m%d", "%Y-%j",
]


def parse_date(text):
    """Parse an install date. Slashed dates are read day first, as in British use."""
    s = str(text).strip().rstrip("Z")
    if not s or s.lower() in ("nan", "nat", "none"):
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        ts = pd.Timestamp(s)
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        return ts.to_pydatetime()
    except Exception:
        return None


def _rows_from_text(path):
    raw = Path(path).read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    sample = "\n".join(lines[:20])
    try:
        delim = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        delim = None
    if delim is None:
        return [ln.split() for ln in lines]
    rows = [[c.strip() for c in row] for row in csv.reader(lines, delimiter=delim)]
    if delim == "\t":
        # Tabs and spaces mixed, as in LOTOS-style station files ("CODE<tab> lat  lon  elev"): a field that
        # still holds several numbers means the real separator is any whitespace.
        def several_numbers(cell):
            parts = cell.split()
            return len(parts) > 1 and all(_is_number(x) for x in parts)
        if rows and sum(any(several_numbers(c) for c in r) for r in rows) >= max(1, len(rows) // 2):
            return [ln.split() for ln in lines]
    return rows


def _is_number(text):
    try:
        float(text)
        return True
    except ValueError:
        return False


def _rows_from_excel(path):
    df = pd.read_excel(path, header=None, dtype=str)
    return [["" if pd.isna(v) else str(v).strip() for v in row]
            for row in df.itertuples(index=False)]


def _rows_from_inventory(path):
    from obspy import read_inventory
    inv = read_inventory(str(path))
    rows = [["station", "lat", "lon", "elev", "install"]]
    for net in inv:
        for sta in net:
            rows.append([sta.code, repr(sta.latitude), repr(sta.longitude),
                         repr(sta.elevation), str(sta.start_date or "")])
    return rows


def read_table(path):
    """Return (header, rows) as lists of strings. header is None if the file has none."""
    suffix = Path(path).suffix.lower()
    if suffix in (".xlsx", ".xlsm", ".xls"):
        rows = _rows_from_excel(path)
    elif suffix == ".xml":
        rows = _rows_from_inventory(path)
    else:
        rows = _rows_from_text(path)
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        raise ValueError("the file holds no rows")
    first = rows[0]
    named = any(_norm(c) in a for c in first for a in _ALIASES.values())
    numeric = sum(1 for c in first if parse_number(c) == parse_number(c))
    if named or numeric < 2:
        return [str(c) for c in first], rows[1:]
    width = max(len(r) for r in rows)
    return [f"Column {i + 1}" for i in range(width)], rows


def _guess_headerless(header, rows):
    """For files like stations.dat (lon, lat, elevation, code, no header): read the roles off the values."""
    cols = list(zip(*[r + [""] * (len(header) - len(r)) for r in rows]))
    numeric, text = {}, []
    for i, col in enumerate(cols):
        vals = [parse_number(v) for v in col if str(v).strip()]
        if vals and all(v == v for v in vals):
            numeric[i] = vals
        elif any(str(v).strip() for v in col):
            text.append(i)
    def decimals(i):
        """Median digits after the point: coordinates carry several, elevations one or none."""
        counts = sorted(len(str(v).strip().split(".")[1]) if "." in str(v) else 0
                        for v in cols[i] if str(v).strip())
        return counts[len(counts) // 2] if counts else 0

    mapping = {}
    if text:
        mapping["station"] = text[0]
    coords = [i for i in numeric if decimals(i) >= 3] or list(numeric)
    lon = [i for i in coords if all(abs(x) <= 180 for x in numeric[i]) and any(abs(x) > 90 for x in numeric[i])]
    lat = [i for i in coords if all(abs(x) <= 90 for x in numeric[i]) and i not in lon]
    if len(lon) > 1:
        lon = sorted(lon, key=decimals, reverse=True)[:1]
    if len(lon) == 1 and lat:
        mapping["lon"] = lon[0]
        mapping["lat"] = sorted(lat, key=decimals, reverse=True)[0]
        rest = [i for i in numeric if i not in (mapping["lon"], mapping["lat"])]
        if rest:
            mapping["elev"] = sorted(rest, key=decimals)[0]
    return mapping


def guess_mapping(header, rows=None):
    if rows is not None and header and all(h.startswith("Column ") for h in header):
        return _guess_headerless(header, rows)
    mapping = {}
    for role in ROLES:
        for i, h in enumerate(header):
            if _norm(h) in _ALIASES[role] and i not in mapping.values():
                mapping[role] = i
                break
    return mapping


def mapping_complete(mapping):
    return all(mapping.get(r) is not None for r in REQUIRED)


def build_stations(header, rows, mapping):
    """Return (stations DataFrame, notes)."""
    notes = []
    recs, seen = [], set()

    def cell(row, role):
        i = mapping.get(role)
        return row[i].strip() if i is not None and i < len(row) else ""

    for row in rows:
        code = cell(row, "station")
        if not code:
            continue
        if code.upper() in seen:
            notes.append(f"{code} appears more than once; the first row is used")
            continue
        seen.add(code.upper())
        lat_raw, lon_raw = cell(row, "lat"), cell(row, "lon")
        elev_raw, install_raw = cell(row, "elev"), cell(row, "install")
        install = parse_date(install_raw) if install_raw else None
        if install_raw and install is None:
            notes.append(f"{code}: install date '{install_raw}' could not be read")
        recs.append({
            "station": code, "lat_raw": lat_raw, "lon_raw": lon_raw,
            "elev_raw": elev_raw, "install_raw": install_raw,
            "lat": parse_number(lat_raw), "lon": parse_number(lon_raw),
            "elev": parse_number(elev_raw) if elev_raw else float("nan"),
            "install_ts": install.timestamp() if install else float("nan"),
        })
    df = pd.DataFrame(recs, columns=["station", "lat_raw", "lon_raw", "elev_raw", "install_raw",
                                     "lat", "lon", "elev", "install_ts"])
    return df, notes


def lotos_layout(path):
    """A LOTOS-style station file: no header row, and lines that mix tabs and spaces ("CODE<tab> lat  lon  elev")."""
    try:
        lines = [ln for ln in open(path, encoding="utf-8", errors="replace").read().splitlines() if ln.strip()][:20]
    except OSError:
        return False
    if not lines:
        return False
    first = lines[0].replace("\t", " ").split()
    numeric_first_row = len(first) >= 3 and all(_isnum(x) for x in first[1:3])
    return numeric_first_row and sum("\t" in ln and " " in ln for ln in lines) >= max(1, len(lines) // 2)


def _isnum(x):
    try:
        float(x)
        return True
    except ValueError:
        return False


def elevation_unit(stations, unit="auto", lotos=False):
    """Elevations in metres, positive above sea level. unit: metres, kilometres, kilometres_depth (depth below sea
    level in kilometres, negative above it, as in LOTOS station files), or auto: values all under 10 in size and
    with decimals look like kilometres; in a LOTOS-style file with no value above zero they are read as depth.
    Every choice is stated in a note."""
    if stations is None or "elev" not in stations or not len(stations):
        return stations, []
    e = stations["elev"]
    fin = e[np.isfinite(e)]
    looks_km = len(fin) > 0 and fin.abs().max() < 10 and (fin.abs() > 0).any() and not np.allclose(fin, fin.round())
    depth = unit == "kilometres_depth" or (unit == "auto" and looks_km and lotos and (fin <= 0).all() and (fin < 0).any())
    if depth:
        stations = stations.copy()
        stations["elev"] = -e * 1000.0
        hi = stations.loc[stations["elev"].idxmax()]
        why = ("the file has the LOTOS layout, every value is under 10 in size with decimals, and none is above zero"
               if unit == "auto" else "as set under Project > Station elevation unit")
        return stations, [f"Elevations read as depth below sea level in kilometres, negative above it, as in LOTOS "
                          f"station files ({why}): {hi['station']} is at {hi['elev']:.0f} m above sea level. Change it "
                          f"under Project > Station elevation unit."]
    if unit == "kilometres" or (unit == "auto" and looks_km):
        stations = stations.copy()
        stations["elev"] = e * 1000.0
        why = ("every value is under 10 in size and has decimals, so they look like kilometres"
               if unit == "auto" else "as set under Project > Station elevation unit")
        return stations, [f"Elevations read as kilometres: {why}. Change it under Project > Station elevation unit."]
    return stations, []


def load_stations(path, mapping=None, elev_unit="auto"):
    """Read a station file. Returns (stations, header, rows, mapping, notes)."""
    header, rows = read_table(path)
    mapping = dict(mapping) if mapping else guess_mapping(header, rows)
    if not mapping_complete(mapping):
        return None, header, rows, mapping, []
    stations, notes = build_stations(header, rows, mapping)
    stations, unit_notes = elevation_unit(stations, elev_unit, lotos_layout(path))
    notes = list(notes) + unit_notes
    return stations, header, rows, mapping, notes


def apply_corrections(stations, corrections):
    """Return a copy with user corrections applied, and a 'corrected' column."""
    if stations is None:
        return None
    df = stations.copy()
    df["corrected"] = False
    for code, c in (corrections or {}).items():
        m = df["station"].str.upper() == code.upper()
        if m.any():
            df.loc[m, "lat"] = c["lat"]
            df.loc[m, "lon"] = c["lon"]
            df.loc[m, "corrected"] = True
    return df


STATION_WORDS = ("station", "coord", "sta_list", "stalist")
STATION_SUFFIXES = {".csv", ".dat", ".txt", ".tsv", ".xlsx", ".xls", ".xml", ".lst"}


def find_station_files(data_dir, out_dir=None, limit=8):
    """Station files near the data, best guess first.

    Looks in the data folder and its subfolders, the folder above it and that folder's
    subfolders, and the loose files one level further up, for files whose names say station
    or coordinates. Results folders (anything holding a project.json) are skipped, so the
    app never offers its own output back."""
    from pathlib import Path as _P
    data_dir = _P(data_dir)

    def is_results(folder):
        return (folder / "project.json").exists()

    def files_in(folder, with_subfolders):
        out = []
        try:
            entries = list(folder.iterdir())
        except OSError:
            return out
        out += [e for e in entries if e.is_file()]
        if with_subfolders:
            for sub in entries:
                if sub.is_dir() and not is_results(sub) and sub.name[:1] not in "._":
                    try:
                        out += [e for e in sub.iterdir() if e.is_file()]
                    except OSError:
                        pass
        return out

    places = [(data_dir, True, 0), (data_dir.parent, True, 1), (data_dir.parent.parent, False, 2)]
    seen, found = set(), []
    for place, deep, depth in places:
        if not place.is_dir() or is_results(place):
            continue
        for f in files_in(place, deep):
            name = f.name.lower()
            if f.suffix.lower() not in STATION_SUFFIXES or not any(w in name for w in STATION_WORDS):
                continue
            key = str(f.resolve())
            if key in seen:
                continue
            seen.add(key)
            found.append(((0 if f.stem.lower() in ("stations", "station") else 1, depth, len(name)), f))
    return [f for _, f in sorted(found, key=lambda x: x[0])][:limit]


def describe_station_file(path):
    """One line on what a station file holds, for showing before it is used."""
    try:
        stations, header, rows, mapping, notes = load_stations(path)
    except Exception as exc:
        return False, f"cannot be read: {exc}"
    if stations is None:
        return True, f"{len(rows)} rows; the columns will need choosing"
    ok = int(((stations["lat"].abs() <= 90) & (stations["lon"].abs() <= 180)).sum())
    bad = len(stations) - ok
    return True, f"{len(stations)} stations" + (f", {bad} with impossible coordinates to check" if bad else "")
