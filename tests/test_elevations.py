"""Station elevations: LOTOS depth read as height above sea level, nothing else flipped, exports in metres."""

from workbench.coords import load_stations


def _lotos(tmp_path):
    p = tmp_path / "stations.dat"
    p.write_text("BBB01\t 52.887977  157.738186  -0.352 \r\nBSP14\t 52.861549  157.817868  -0.385 \r\n"
                 "BSP18\t 52.864159  157.833418  -0.429 \r\n", encoding="utf-8")
    return p


def test_a_lotos_file_gives_height_above_sea_level(tmp_path):
    st, *_, notes = load_stations(str(_lotos(tmp_path)))
    s = st.set_index("station")
    assert s.loc["BSP14", "elev"] == 385.0 and s.loc["BSP18", "elev"] == 429.0, "as DIMAS gives them"
    assert "depth below sea level" in notes[-1] and "BSP18 is at 429 m above sea level" in notes[-1]


def test_an_ocean_bottom_csv_is_not_flipped(tmp_path):
    p = tmp_path / "obs.csv"
    p.write_text("station,lat,lon,elev\nOBS1,40.1,140.2,-2.512\nOBS2,40.2,140.3,-2.731\n", encoding="utf-8")
    s = load_stations(str(p))[0].set_index("station")
    assert s.loc["OBS1", "elev"] == -2512.0, "a CSV of negative kilometres stays below sea level"
    s = load_stations(str(p), elev_unit="kilometres_depth")[0].set_index("station")
    assert s.loc["OBS1", "elev"] == 2512.0, "unless depth is chosen"


def test_hypodd_stations_are_written_in_metres(tmp_path):
    from test_exports import _catalogue
    from workbench.exports import export
    co, cat = _catalogue(tmp_path)
    co = {k: (v[0], v[1], 0.385) for k, v in co.items()}
    export(str(cat), "Synthetic", co, 0.17, 0.52)
    line = (cat / "exports" / "Synthetic" / "hypodd_station.dat").read_text().splitlines()[0]
    assert line.split()[-1] == "385"
