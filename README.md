# Catalogue Workbench

[![DOI](https://zenodo.org/badge/github/1487616829.svg)](https://doi.org/10.5281/zenodo.24956026)

From a folder of raw MiniSEED to a checked earthquake catalogue. Machine-learning pickers find the arrivals; the
workbench groups them into earthquakes using limits derived from your own station geometry and velocity model,
checks the result, measures it against manual picks, and writes catalogues for READ_autopick, LOTOS and other tools.
Built for local and volcanic networks, and kept free of numbers tuned to any one network.

Licence: GPL-3.0-or-later. Each release, with its Windows app, is listed under Releases on GitHub and archived on
Zenodo with its own DOI.

## What it does

| Page | What happens | Why |
|---|---|---|
| Open | The headers of every file are read; ten checks raise flags (duplicate instruments, coordinates, clocks, gaps) | Field data go wrong in known ways; better to see it before processing |
| Prepare | One band per site, standard names, data before installation cut, resampled to 100 Hz; a plan, nothing copied | The pickers were trained on 100 Hz data with standard channels |
| Pick | PhaseNet, EQTransformer, VolPick, PhaseNO, EdgePhase (SeisBench); pick-rate verdict | Picks are the raw evidence; the verdict stops a noisy threshold becoming a catalogue |
| Events | Picks grouped into earthquakes; typed by S minus P; catalogues written with a run card | Every limit follows from the geometry and the model |
| Agreement | Two to five pickers compared, also at the same pick rate | Agreement shows reliability, and separates calibration from detection |
| Waveforms | Any event's picks on the traces | The final check is by eye |
| Catalogue | Tables, figures, comparison and export | Patterns reveal problems |
| Locate | Optional location with PyOcto | Locations, or take the files to other locators |

## The method in brief

- **Event window** = largest station distance / slowest P + the P margin.
- **P pair limit** `|tP_i - tP_j| <= d_ij / Vp_min + e_P`, which follows from Fermat's principle for any source position.
- **S minus P pair limit**, exact when Vp/Vs is constant; a strict bound for any structure is available.
- Each event is also checked by a **plane-wave fit across the array**, a **Wadati line** (Vp/Vs and origin time without
  a location) and a **single-hypocentre grid search**; a **chance test** shifts each station by whole days and
  groups again.
- **Distances** come as ranges from the model's own travel times.

Every derived number is printed with its source in the run card (`README.md` in each catalogue folder), with the
SHA-256 of the pick file, so a run can be repeated exactly. The physics, logic and limits are set out in the method
document attached to each release.

## Measuring the catalogue

- **Compare with manual picks**: precision and recall at several tolerances, timing residuals, manual events found,
  and the margins measured on your own network. Reads `.ssd` and `.pks` event files, `.dat` catalogues and CSV.
- **Station terms and velocity model**: station delays, which stations take part in breaks of the P limit, and
  variants of the model scored against located events.
- **Synthetic data with a known answer** from any station list and model, for testing.

## Languages

English and Russian (Settings > Language / Язык).

## Optional features

Extras that most work does not need are hidden until switched on in **Settings > Optional features**, so the main
screen stays simple. Available now: **Directions**, a rose diagram of back azimuths from the array check; **Apply
station terms** from a calibration run; **Own picker weights** saved with
SeisBench; **Signal-to-noise** per pick; **Event types (VT/LP)** from the frequency index; a **Run report** in one HTML file.

## Install

**Windows app.** Download `CatalogueWorkbench-VERSION-windows.zip` from the release, unzip, and run
`CatalogueWorkbench.exe`. The first start on a new computer can take a few minutes while Windows Defender checks
the files; later starts are quicker. The first use of each picker downloads its weights, which needs internet; for a
computer without internet, see Help > Picker weights.

**With pip** (Python 3.10 or later), from this repository; the package is not on PyPI:

    pip install "catalogue-workbench[all] @ git+https://github.com/Berry-szn/catalogue-workbench.git"   # window, pickers and locator
    pip install "catalogue-workbench @ git+https://github.com/Berry-szn/catalogue-workbench.git"        # engine and command line only

To install a particular release, add its tag at the end, for example `...catalogue-workbench.git@v1.0.20`.

## Quick start

The window:

    catalogue-workbench-gui

The command line runs the same engine:

    catalogue-workbench models
    catalogue-workbench synthetic --stations stations.csv --model ak135 --out syn --days 2
    catalogue-workbench events syn/all_picks.csv --stations stations.csv --model ak135 --out run
    catalogue-workbench compare picks.csv --manual dimas_folder --stations stations.csv --model Avacha --out cmp
    catalogue-workbench calibrate --manual dimas_folder --stations stations.csv --model Avacha --out cal
    catalogue-workbench selftest

## Tests

    pip install -e ".[all,test]"
    pytest

The tests use synthetic networks from 2 km to 300 km and events with known answers. No real data are included in
this repository.

## Roadmap

Magnitudes, completeness and the b-value; template matching and cross-correlation relocation; back azimuth from
single stations; volcanic event types; further locators (GaMMA, NonLinLoc, HypoDD exports); a Russian interface.

## Citation

Cite the release you used: `CITATION.cff` gives the citation (GitHub shows it under "Cite this repository"), and
each release has its own DOI on Zenodo (release v1.0.20: https://doi.org/10.5281/zenodo.24956027; all
versions: https://doi.org/10.5281/zenodo.24956026). Please also cite the pickers you use (the SeisBench models cite their own
papers).

## Licence

GPL-3.0-or-later; see `LICENSE`. The Windows app bundles other packages under their own licences, all compatible
with it: SeisBench (GPL-3.0), Pyrocko (GPL-3.0-or-later), PySide6 (LGPL-3.0 or GPL), ObsPy (LGPL-3.0), PyOcto (MIT),
PyTorch (Apache-2.0), and NumPy, pandas, SciPy, matplotlib, openpyxl and psutil (BSD, MIT or PSF-style).

## Contact

Akinrinsola Joshua Agbelusi, Akinrinsola.Agbelusi@skoltech.ru, https://berry-szn.github.io
