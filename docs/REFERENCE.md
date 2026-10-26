# Catalogue Workbench: reference

The pages, settings and files in detail. The user manual (PDF) is attached to each release.

## The Windows app

Unzip `CatalogueWorkbench-windows.zip` anywhere and keep the folder together. Double-click
`CatalogueWorkbench.exe`, or drop the data folder onto it. Once, while online, run **Help > Run the
self-test**: it downloads the PhaseNet weights and must report ten PASS lines. Then, still online,
press **Measure speed** on the Pick page with every picker you will use ticked, so all their weights
are downloaded too. After that it works offline.

## From source, on Windows

```
conda create -n workbench python=3.11 -y
conda activate workbench
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install -r requirements.txt
python -m workbench
```

With an NVIDIA card, install PyTorch with CUDA instead of the CPU line, using the command pytorch.org gives
for the card. Python 3.11 only: the app refuses 3.14, where ObsPy's MiniSEED reader crashes.

## Starting

The app opens on a start page and opens nothing by itself. For a new project:

1. **MiniSEED folder**: where the raw files are. Only their headers are read; nothing in it is changed.
2. **Results folder**: where every result is written. A folder beside the data, named after it, is suggested;
   choose any other. It cannot be inside the data folder. If it already holds the project for this data,
   opening it keeps all earlier work.
3. **Station coordinates**: station files near the data (the data folder, the folder above it and its
   subfolders) are found and offered, with how many stations each holds. Choose another, or add one later with
   the button on the Open page.

**Open a project** lists recent projects, data and results folders side by side, greyed out when a drive is not
connected. Any results folder can also be opened directly: project.json in it records the data folder, the
station file and every decision. If the data has moved, the app asks where it is now.

**If a drive is unplugged.** Every few seconds the app checks that the data and results folders are still there.
If one is not, a red line says which, and the work pauses; it carries on when the folder is back. Nothing finished
is lost: Prepare and Pick write each file under a temporary name and keep it only when it is complete, so they
start again from the last finished file. Errors are explained in plain words; the technical text is under Show
Details. Keeping the results folder on the computer's own disk, with only the data on the external drive, means
the external drive is only read from.

**If the computer falls over.** Every choice on every page is written to project.json the moment it changes,
and reopening the project restores each page as it was: the folders, the station file, the model, the
velocities and depth range, the thresholds, the classes, the margins, the filters. Files are written under a
temporary name, forced to disk and then swapped into place, so a crash leaves the old complete file or the new
complete one, never half of one; project.json keeps its last good copy as project.json.bak and falls back to it
if a crash broke it. Prepare and Pick record a day or hour as done only once its file is safely on disk, so
after a crash they continue from where they were and never repeat finished work; the Pick page says how far a
stopped run got. Finished picks, events and catalogues are shown on reopening without being rebuilt. Recent
projects are listed on the start page: one click reopens one.

**If memory runs short.** Picking an hour on every station at once is what uses the most memory. If it runs out,
the hour is picked again on half the stations at a time, then a quarter, down to one, instead of the run stopping;
each time is recorded in logs/errors.csv. PhaseNO and EdgePhase look at stations together, so in that case their
picks may differ slightly from one pass, and the log says so. Memory is released after every hour.

**Help is inside the application.** Help > Help for this page (F1) opens the section for the page you are on:
what it needs, what it gives, every setting and what moving it does, which picker to use, the velocity models,
how to read the results and the common errors. Help > Show the walkthrough takes a new user through one day of
their own data; it is offered once, on the first run. Help > About gives the version, build date and library
versions for a bug report.

## Stage 1, Open

The paths of the data and the results stay on screen. **Choose station file...** is beside the station line. A file like `stations.dat` (longitude,
latitude, elevation, code, no header) is read without questions: the columns are told apart by their values.

The header reader takes every channel's first and last sample from a few records per file. Files it
cannot settle that way, such as merged all-station day files, are read header by header, one at a time,
so the disk is read in order and Stop never waits on more than one file. Record numbers prove that each
block of a many-channel file is unbroken before a quick answer is trusted. **Project > Check the fast
reader on this folder** times the read and checks 40 files against a full ObsPy read.

Gaps inside a file are not seen at this stage: start and end are the envelope.

**Acknowledge all...** and **Dismiss all...** decide every flag still waiting in one go, after listing them; a
dismissal takes one reason, kept with each flag. Critical flags (impossible coordinates, an unlocked clock) are left
out: each needs its own fix or exclusion.

**Opening a project again is quick on purpose.** The headers read the first time are kept in the results folder,
with each file's size and modification time. On the next open a file is read again only if either has changed; the
Open page then says when the headers were read and by which version. **Project > Rebuild inventory** reads every
file again. Version 0.4.1 reads every older cache once more, because the reader was improved after 0.1.

The ten guardrails and their rules are listed in each flag's detail and at the top of
`workbench/checks.py`. Without install dates in the station file, stations that start early are noted for
information only, and nothing is cut: a permanent station that simply started first is not pre-install data.

## Stage 2, Prepare

**Nothing is copied by default.** Prepare records its plan (the band kept at each station, the channel names, the
pre-install cuts, the date range and which raw files cover which times) in `01_prepared/direct/plan.json`, with
`units.csv` and `dropped.csv` worked out from the headers, the record of what is kept and what is left out. Pick
and Waveforms then read each window from the raw files through the plan and do the band selection, relabelling,
cut and resampling in memory, with Prepare's own code. Tested on the Mutnovsky files: every window read this way
is identical, sample for sample, to the prepared file, including the edges of the date range. Reading one hour of
seven stations took 0.3 s this way against 0.1 s from a prepared file, small against the tens of seconds the
pickers take.

**Write prepared MiniSEED files** is a tick box for anyone whose other software needs them; the output chunk
(daily, hourly, 30 minutes) then applies, so 30-minute files for DIMAS still come out. When files are written,
the steps below describe them.


The nine steps from the specification, for every hour of every unit, all stations together. Resampling is a
zero-phase low-pass followed by Lanczos interpolation onto times that are whole multiples of 1/100 s, so every
hour, unit and station shares one grid. That differs from a reference made with ObsPy's `resample` by a
few milliseconds of grid offset; **Compare the selected unit with a reference file** reports it. Windows are
half-open, so no sample is written twice. Resumable: a unit is written to a `.partial` file and renamed only
when complete.

## Stage 3, Pick

Six pickers, any combination, run together so each hour is read once:

| Picker | Source | Input | Starting threshold |
|---|---|---|---|
| PhaseNet | Zhu and Beroza 2019, original weights | demeaned, unfiltered | 0.30, as in the notebooks |
| EQTransformer | Mousavi et al. 2020, original weights | demeaned, unfiltered | 0.30, as in the notebooks |
| VolPick PhaseNet | Zhong and Tan 2024, volcano-tectonic and long-period earthquakes | demeaned, unfiltered | 0.39, from the weights |
| VolPick EQTransformer | the same volcanic data | demeaned, unfiltered; detection 0.10, overlap 5,500 samples, the authors' values | 0.22, from the weights |
| PhaseNO | Sun et al. 2023, all stations jointly | 1 Hz high-pass, the authors' preprocessing | 0.30, the authors' |
| EdgePhase | Feng et al. 2022, EQTransformer with a graph between stations | 1 to 45 Hz band-pass, the authors' preprocessing | 0.05, the authors' |

Every picker has its own P and S threshold on the page, starting from these values; **Reset thresholds to the
authors' values** puts them back. A run's folder name records each picker's thresholds, so changing one starts a
new run instead of mixing results.

PhaseNO and EdgePhase are ported from `mutnovsky_picking_new_pickers.ipynb`. They need the station file, and
their weights come from the authors' GitHub repositories, used only if the SHA-256 fingerprint matches and every
weight fits the network. Their filters are the models' own training conditions; every other picker gets
unfiltered data, and display filters belong to the Waveforms page.

Measured on one processor core: about 0.5 s per station-hour for PhaseNet, 3 s for EdgePhase and 24 s for
PhaseNO, which really wants a GPU. The page times the chosen pickers on your own data before a run.

One hour at a time with 30 s of padding, a pick file per hour, so a stopped run resumes. The master table is
`02_picks/<run>/all_picks.csv` with the notebooks' columns `model, station, trace_id, phase, time_UTC, confidence`.
After a run: picks per station per day for each picker with a verdict (under 100 plausible, 100 to 400 high,
over 400 not credible), the threshold sweep, and picks per day.

## Stage 4, Events

The associator from `mendeleev_ml_picking`, ported line for line: picks of one station and phase within 1 s
merged, P picks from at least 3 stations inside the window make an event, each station's first S between 0.3 s
and 120 s after its P, at least 3 picks and 1 S, typed by the S minus P time of the nearest station. The types are
a setting: local under 5 s, regional under 25 s, far beyond (Mendeleev), or local, intermediate, regional (Bannie).

**The window can come from the array.** Two stations d km apart see one earthquake's P at most d / Vp_min apart,
wherever it is, so the furthest pair of stations with picks, divided by the slowest P speed, plus the pick error,
is the longest one earthquake can take to cross the network. The page names the pair and shows the sum. A fixed
window is still available.

**Every pair of P picks must fit one source.** A pick that no single source could explain together with the
others is left free to start the next event, so two earthquakes inside one window are split rather than merged.

**Are they more than chance?** As in `mutnovsky_picking`, section 8: each station's picks are shifted by its own
whole number of days, which keeps the time-of-day pattern of noise, and regrouped ten times. Real earthquakes cannot
survive the shift. Every station gets a different day where there are enough days; stations that must share a day
are also moved by up to 30 minutes, or fragments of real events survive and are counted as chance. Needs at least
three days of picks. On synthetic tests, a fixed 15 s window made 2,656 chance events out of noise where the array
window made 50.

Then the consensus (EQTransformer picks that a PhaseNet pick agrees with within 2 s) and the HQ tiers.

Checked against the uploaded `catalogue_PhaseNet_RAW_blocks.csv`: fed that catalogue's picks, the port gives
back the same 8,128 events, 8,126 with the same picks; the other two hinge on the 0.3 s rule, which the CSV's
0.01 s rounding tips the other way.

Files, in `03_events/`, exactly as the notebooks write them: `events_<name>.csv`, `catalogue_<name>.csv`
and `catalogue_<name>_blocks.csv` (a blank row after each event), plus `tiers_summary.csv`.

## The catalogue, written by Stage 4

Every Events run also writes the catalogue in the fixed format that READ_autopick and LOTOS read, into
`05_catalogue` in the results folder, so a catalogue needs no locating:

```
05_catalogue/
  catalogues/<PICKER>/picks_<PICKER>_{ALL,local,intermediate,regional,unclassified}.dat
  catalogues/<PICKER>/events_<PICKER>.csv        one row per event, with both geometric limits
  catalogues/<PICKER>/picks_<PICKER>_unused.csv  every pick in no event, with the reason
  catalogues/<PICKER>/HQ/picks_<PICKER>_HQ_*.dat
  catalogues/stations.csv
  summary.csv
  README.md                                      the run card: inputs, every setting, sources, results
```

One row per pick: `event_id,origin_UTC,station,phase,phase_index,arrival_UTC,confidence,type`. The id is
YYYYMMDDHHMMSS; **origin_UTC is the first arrival in the group, not a located origin time**; times to 0.01 s
(pickers whose peaks fall between samples are rounded by up to 5 ms); confidence with trailing zeros removed;
rows by station, then P before S; CRLF line endings. A pick is never in two events, and the input pick count
equals the picks in events plus the unused picks.

Classes come from the **median** S minus P over the stations with both phases; the minimum and maximum are in
the event table. Default classes: local under 2.5 s, intermediate under 10 s, regional beyond, unclassified
with no S minus P. Minimum S picks per event: 1 by default.

**Nothing is tuned to one network.** Every limit is derived at run time from the station file and the chosen
velocity model, and the Events page and the run card show the arithmetic:

- Velocities: the slowest P and S and the fastest P in the model. Representative crustal Vp and Vs: the
  thickness-weighted slowness mean down to the first layer at 7.6 km/s or faster, unless stated.
- Event window: furthest station pair / slowest P + e_P.
- P pair limit: d / slowest P + e_P, for every pair, d in three dimensions.
- S minus P pair limit: d x (1/slowest S - 1/fastest P) + e_SP, for every pair.
- S search: the largest class boundary + furthest pair x (1/Vs_rep - 1/Vp_rep) + e_SP, unless stated.
- Distance: S minus P x Vp_rep Vs_rep / (Vp_rep - Vs_rep).

Representative velocities average the whole crust unless a depth range is given; shallow local events sample only the top few kilometres, so give the depth they occupy, or state the velocities. New projects start with the ak135 global reference model, which no network is tuned to, and the Events page warns before a run on it, with the window it gives on this array; choose the network's
own model on the Events page (it is shared with the Locate page) or load one from a file. On Mutnovsky with the
Gorely model this gives an event window of 15.9 s (ASA to RUS, 41.9 km), S minus P pair limits from 1.7 s to
20.3 s, an S search of 32.4 s with classes of 5 and 25 s, and 7.16 km/s for distance; stating Vp 6.0 and
Vs 3.46 km/s gives 8.17 km/s. Settings saved by versions before 0.5.2, which stored these as fixed numbers,
are derived instead.

The margins describe pick timing, not geometry, so they cannot be derived from it: e_P 0.47 s and e_SP 1.51 s
are carried over from the Mutnovsky-Gorely comparison with manual picks (median absolute differences P 0.074
to 0.113 s, S 0.276 to 0.350 s, as the 95th percentile of a two-station difference assuming normal errors);
they were not measured on this network. The normal assumption underestimates the tail: a mispick is an error of
seconds, so the margins cover timing scatter, not wrong picks.

While grouping, the S minus P limit is applied to S picks: the S that disagrees with most of the event's other
stations is dropped and the event kept; a dropped S stays free for another event and, if none takes it, is
listed as unused with that reason. The P limit is flagged, not enforced, by default; enforcing it is a setting.
**Catalogues built before 0.5.0 enforced the P limit while grouping, so their event counts are not comparable
with catalogues built since; for a comparison between pickers every model must run the same way.**

High-quality subset: at least 8 stations, 10 phases, 3 stations with both P and S, mean P confidence 0.5,
and both geometric limits passed.

## The array as a second witness

Coincidence grouping decides which picks form an event; the median S minus P decides its class. The array then
checks both. Each event's P picks (four or more stations) are fitted with a plane wave: apparent velocity across
the array, back azimuth, and scatter about the plane, with 95 per cent ranges from the fit, using a single-pick
scatter of e_P / (1.96 sqrt 2), the same carried-over margin as every other limit.

Curvature is accounted for, not cut off. For each event the wavefront's expected departure from a plane is
a^2 / (8 D v), with a the width of the stations that recorded that event, D the distance from its median S minus
P and v the representative Vp; it is added to the scatter the test allows, sqrt(sigma^2 + curvature^2), and to
the fit's ranges. The test is not applied only where curvature makes the plane-wave picture meaningless: when the
curvature exceeds a stated share of the crossing time a / v, which is a / (8 D) above 0.125 by default, the
source within one recorded width of the array. An event is flagged when:

- its wavefront crosses the array slower than any P wave in the model, so its P picks cannot be one wavefront;
- its apparent velocity falls outside what the model's first P from the distance its S minus P implies would
  give, over source depths taken from the model's own crustal layers down to the first layer at 7.6 km/s or
  faster (flat layered model, direct and head waves);
- its picks scatter about the plane more than pick error and curvature allow (chi-squared at 99 per cent).

A flagged event names its station with the largest residual. The four choices (stations at least 4, confidence
99 per cent, the curvature ratio 0.125, the Moho at 7.6 km/s) are settings on the Events page, shown in the
derived lines and the run card.

**Validation against located events.** On the Events page, a CSV of located events (origin time, latitude,
longitude, depth), such as a regional catalogue, is matched to the events by predicted first arrival within the
array's own window; the direction and apparent velocity each should have had are compared with the plane fit:
median angular difference, the share whose model velocity lies in the measured range, and the share passing the
array check, every event written to array_validation_PICKER.csv. With true travel times from known sources at 60
to 300 km on a 40 km ring, every event passes and directions are recovered within 5 degrees.

The verdict, in words, is the array_check column of every events_PICKER.csv, with apparent_velocity_km_s, its 95
per cent range, backazimuth_deg and plane_rms_s; summary.csv gives the share flagged per class.

On the Mutnovsky test day, the three regional earthquakes whose picks sit on the waveforms all pass: 7.07 to 7.18
km/s against a model range of 7.0 to 7.9 km/s, back azimuths 109 to 150 degrees, scatter 0.015 to 0.126 s. The one
EQTransformer event classed far fails: 3.6 km/s and 2.6 s of scatter. Its waveforms show why: DVGB's P was picked
6.5 s early on emergent energy, which also inflated its S minus P and pushed the class from regional to far.

## Stage 5, Agreement

Compares the pickers' events. Two events are the same earthquake when they share P picks at two or more
stations, each within the merge-duplicates tolerance (one shared station is too weak: unrelated events can share
one arrival by coincidence). Matching is one-to-one, and an earthquake holds at most one event per picker.

Tick any two to five pickers, choose how many must agree, and optionally one that must be among them (PhaseNet as
an anchor reproduces the Mendeleev rule). **Earthquakes confirmed by N pickers** (the default) keeps each picker's
own grouping and writes the version seen on the most stations, its picks only, with the agreeing pickers as a
column and the class recomputed by the median rule. **Picks confirmed by N pickers, then re-associated** keeps the
arrivals several pickers agree on and groups them again.

Agreement is reported twice: at each picker's own threshold, and rate-matched, with every threshold raised until
the pickers make the same picks per station per day. The gap between the two is how much of the disagreement is
calibration rather than detection. The target rate is a setting, shown, and not derived. The evidence table per
picker (pick rate and verdict, events, P to S ratio, daytime share) has no score and no ranking: leaving out a
picker for disagreeing is circular, so the decision is the user's.

Written to `05_catalogue/agreement/<set>/` (agreement.csv, overlap_matrix.csv, evidence.csv, rate_matching.csv,
unique_<picker>.csv), the consensus to `05_catalogue/catalogues/CONSENSUS_<set>/` in the READ_autopick format,
and figures to `05_catalogue/images/`: the overlap heat maps native and rate-matched side by side, events per day
per picker on a log axis, S minus P with the class boundaries, an UpSet plot, and waveform panels of each
picker's unique events. The consensus and each picker's unique events are listed on the Waveforms page.

## Stage 6, Waveforms

Choose a catalogue and a class on the left, click an event: its waveforms and picks are drawn, stations in
order of P arrival. Previous and Next step through the list. Reading takes only the records of the window
asked for, from an index of each file built once, so a 1.5 GB day file is not read for every event.

## Stage 8, Locate (optional)

PyOcto, as in the Mendeleev notebooks: travel-time tables from a depth, Vp, Vs table (1 km steps, 600 km
across, 2 s tolerance), an area of 4 degrees of latitude and 5 of longitude either side of the network,
depth to 120 km, at least 8 picks with 3 P, 3 S and 3 stations with both, picks at confidence 0.5 or more,
month by month with a busy month capped at its 40,000 most confident picks. Events within 30 km of the
network keep their solved depth; regional events are fixed at 10 km. **Choose the scale** applies Koulakov's
rule: locate the first month with the model scaled by 0.92 to 1.08 and keep the lowest mean residual.

The velocity presets are the notebooks' models, each with its source and its limits stated: Gorely shallow with
standard crust and mantle below (approximate), the published Gorely-Mutnovsky local model, the Stage 2 interim
model, and the model derived from `avacha.gdg`. Any model can be typed in or loaded from a text file of depth,
Vp and Vs.

Files, in `04_located/`: `events_PYOCTO_<source>_located.csv`, `assignments_PYOCTO_<source>.csv` with every
pick's residual, and `catalogue_PYOCTO_<source>.csv` in the pick format.

## Stage 7, Catalogue

Any tier from Stage 4, any located set from Stage 5, or an outside catalogue in the pick format such as
`picks.dat` or a manual DIMAS catalogue. Filters by type, stations and picks; the event table, map, depth
sections, events per day, hour of day, and S minus P. The checks:

- **Geometric consistency.** For one source and two stations a distance d apart, P arrivals cannot differ by more
  than d / Vp_min, and S minus P times by more than d x (1/Vs_min - 1/Vp_max), each plus the pick error, with the
  velocities from the Locate model. An event that breaks either is very likely two earthquakes read as one.
- **Hour of day.** Natural seismicity does not follow the working day.
- **Compare.** Match with another catalogue by origin time.

Export to `05_catalogue/`: an events table, the picks in the notebooks' format and in blocks, and QuakeML
with origins, picks and arrivals.

## Waveforms, more

From the Catalogue page, **Show waveforms of the selected event**, or any start time and length. Band-pass 2 to
20 Hz by default (the notebooks' figure band), high-pass, low-pass or none; vertical or all components; ordered
by P arrival, distance or station; P picks in red, S in blue; a spectrogram of the top trace; previous and next
event.

## On real data: Mutnovsky, 4 and 5 August 2026

The two merged day files supplied with the notebooks were run through every stage. Only the 7 permanent stations
were recording on those days (the Scouts start on 11 August), so this is the sparse case.

- Open: both files read in 1.4 s; `stations.csv` read without questions; the four duplicate-instrument sites flagged.
- Prepare: 96 half-hour files in 13 s, peak memory 0.18 GB, one band per station.
- Pick, 25 hours at a threshold of 0.3: median picks per station per day of 15 for EQTransformer (plausible),
  231 for PhaseNet (high), 368 for VolPick PhaseNet (high) and 642 for VolPick EQTransformer (not credible).
- Events: 3 consensus events, each a regional earthquake about 90 km away by its 11 to 12 s S minus P. On the
  waveforms, every P and S pick sits on its onset. All six pickers pick the same P at MTV within 0.15 s.
- Locate: with 7 stations over 42 km, almost nothing meets PyOcto's rules. Demonstrate on a day when the Scouts
  are recording.

## What is written, and where

Nothing is ever written inside the data folder. Everything goes in the results folder chosen on the start
page (projects made by 0.3 and earlier keep theirs in `_workbench` beside the data):

```
<results folder>/
  project.json             every setting and decision
  inventory.csv, inventory_flags.csv, stations.csv
  01_prepared/<chunk>/     prepared data, units.csv, dropped.csv
  02_picks/<run>/          hours/, all_picks.csv, rates_per_day.csv
  03_events/               events, catalogue and blocks files per tier, tiers_summary.csv
  04_located/              PyOcto events, assignments, catalogue; vmodels/ (cached travel-time tables)
  05_catalogue/            exports
  logs/                    done files, errors.csv, a settings snapshot for every run, benchmark reports
```

## Tests

`python -m pytest tests` runs 147 tests, including the whole pipeline through every page in the real window,
on synthetic data built to look like the real problems. On that data, from synthetic waveforms through
PhaseNet, the associator and PyOcto, the median epicentre error is about half a kilometre. None of this proves
anything about real data; only a run on the real folder does.
