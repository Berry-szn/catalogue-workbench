# Changelog

## 1.0.20

- A project whose project.json named its own results folder as the data folder could not be opened at all ("The
  results folder cannot be inside the data folder"), even with the data drive connected. Such a record was saved when
  the data drive was not connected and the results folder was chosen as "where the MiniSEED files are now". Opening
  it now offers the data folder Recent projects remembers and corrects the record, or asks for the data folder.
- Choosing where the data is now is checked: never the results folder or a folder inside or around it, and a folder
  without MiniSEED files only when confirmed.
- The message for a data folder that is the results folder says what is wrong and how to repair it. Russian texts.

## 1.0.19

- Results without the data folder. A results folder whose data folder cannot be found (another computer, a drive not
  connected) can now be opened with "Open the results only": Events, Agreement, Catalogue and Location work from the
  results folder, the station list comes from the inventory saved there, and Prepare, Pick and Waveforms are off with
  the reason. project.json keeps the data folder, so opening the project with its data later turns them on again.
  Before, the project could not be opened at all without choosing a data folder.
- Russian texts for the new messages.

## 1.0.18

- One rule for high quality. The results table's high-quality subset (the _HQ rows, and 03_events/*_HQ files) now
  uses the same five settings as the HQ catalogue files in 05_catalogue: at least the set number of stations and
  picks, of stations with both P and S, the mean P confidence, and the P and S limits. Before, the table checked
  only stations and picks, so it listed more events than the HQ files held (for example 1,312 local events in the
  table against 390 in the files). Both now come from one function, so they cannot differ again.
- Two Russian translations of texts removed in 1.0.17 taken out.
- Tests: the language test follows the Pick page drawing of 1.0.16; the 30-minute preparation test builds its data in
  a process of its own, so it no longer runs out of memory on a small machine; a new test checks that the table's
  and the files' high-quality events are the same.

## 1.0.17

- Runs (Pick page and Project menu): every pick run in one table, with how it was made, its pickers and their lowest
  probability, days, picks and size; Import, Combine, Raise threshold, Rename and Remove in one place.
- Raise threshold makes a new run with only the picks at or above new thresholds, without picking again; a run
  picked here keeps measured rates (its hours of data are carried over).
- Rename changes the name shown everywhere; the folder keeps its name, so picking, resuming and anything built from
  the run keep working. Remove moves a run to the Recycle Bin (or to _cleared where there is none), warning first when
  another run or the current catalogue was made from it, and refusing while the run is being picked.
- Combine asks for a name and shows what will happen to each picker before OK: one run only, copied; several runs on
  different days, joined into one picker; several runs on the same days, kept apart. Each decision can be changed,
  and the run is built again with the same decisions when one of its runs changes.

## 1.0.16

- Pick page, Show pickers: a tick list of every picker of every run. Ticked pickers, from any runs (for example
  PhaseNet from one run and EdgePhase from another), are shown together in the pick rate, threshold sweep and picks
  per day. With none ticked, the run for the current settings is shown, as before.
- No more freezing on large runs: each run is counted once in the background (2 million picks in well under a minute)
  and the counts are kept in its folder as pick_summary.json, made again when its picks change; the tabs are drawn
  from these counts instead of from every pick. Ticking a second run while the first is being counted counts it next.

## 1.0.15

- Pick page, Show: every run in the project, including imported and combined runs, with its pick rate, threshold
  sweep and picks per day. Imported and combined runs have estimated rates (each station-day with picks counts as
  a full day of data), and the page says so.
- Combine runs can join the same picker from several runs into one picker, for runs covering different days (for
  example days picked here added to days picked in a notebook). Spellings such as VolPick_EQTransformer and
  VolPick-EQT count as the same picker; every part is cut to the highest of their thresholds; a day covered by two
  runs is taken from the run listed first; the README lists each part. Keeping them apart (numbered) is unchanged.
- Import picks suggests the names this program uses (EQTransformer as EQT, VolPick_PhaseNet as VolPick-PhaseNet).

## 1.0.14

- Import picks (Pick page and Project menu): picks made elsewhere, for example in a notebook, become a pick run.
  Columns are recognised by name or matched by hand; each picker is imported at its own threshold and under a name
  of your choice. Files are read in chunks (7 million picks scanned in under a minute). The run's README and
  import.json record the source files, column mapping, thresholds and the days each picker has picks on. Stop
  stops an import and nothing is kept.
- Test: the built-in grouping gives exactly the 1.0.13 results (184 files under two configurations, identical on
  Linux and Windows and across separate runs).

## 1.0.13

- Fixed: the Agreement page could stop with "QLayout.removeWidget called with wrong argument types" when it was
  shown again after catalogues had been built (present since 1.0.4). A test now refreshes it repeatedly.
- Neutral wording: pick rates are described as usual (under 100 picks per station per day), high (100 to 400) or
  very high (over 400), stated with the measured rate and what can be done, instead of "plausible" and "not
  credible". Other texts that judged rather than reported were reworded in both languages. Files written by older
  versions with the former words are still read.
- Corrected: over 400 picks per station per day is one pick every 3.6 minutes or more often (it said 3.5).

## 1.0.12

- Combine runs (Events page, section 1): pickers from several finished runs used together, for example a picker
  added later, without picking again; the runs are not changed. The combined run appears in Picks on every page, is
  built again by itself when one of its runs changes, and its README gives each run's days, picks and pickers. A
  picker present in more than one run keeps its name in the first and is numbered in the others (PhaseNet_2).
- Several merges and consensus catalogues in one build: Add, in the merge and consensus boxes, writes the
  combination set there as a catalogue of its own as well, named by what it contains (MERGED_EQT+VolPick,
  MERGED_..._confidence for the confidence rule, CONSENSUS_2of3_..._within1s when the tolerance is not the default).
  Each merge keeps its own record of sources; the Events page's own consensus keeps the names it always had. The
  margins and the chance test read the pickers and rule from a merged catalogue's name.

## 1.0.11

- Stations in the events (Events page, section 1): every station with picks in the chosen run, ticked by default.
  An unticked station is left out wherever picks are grouped into events: Build events, the chance test, the
  Agreement comparison and PyOcto; the event window and limits use only the stations in the events. The pick files
  are never changed, so ticking a station again brings it back. Stations left out on the Prepare page were never
  picked and do not appear. The arithmetic lines and the run card name the stations left out.
- The eighth page is called Location.

## 1.0.10

- Language: choosing English or Russian switches the running window straight away, with no second question (or as
  soon as a running job finishes). The choice is compared with the language the window shows, not the saved one.
  If the switch cannot be made, a message says why and that the choice applies at the next start, instead of
  nothing happening.
- The self-test now switches a window to Russian and back, exactly as Settings > Language does, so the switch is
  checked inside the built Windows program at every release, not only in Python.

## 1.0.9

- PyOcto can locate the merged picks: the Locate page offers "Merged picks" beside each picker, merged exactly as
  Build events merges them (the Events page's tolerance, rule and measured accuracies).
- The NonLinLoc export is ready to run: besides the picks, two control files (P and S travel times) with the Locate
  page's velocity model and scale as LAYER lines, every station with its elevation as GTSRCE lines, and grids sized
  to the network, the search area and the maximum depth; run_nonlinloc.bat and run_nonlinloc.sh run Vel2Grid,
  Grid2Time and NLLoc in order. Tested with NonLinLoc itself: synthetic events located within 0.1 km of the truth.
- Neutral wording: general messages no longer name one lab's programs (the catalogue format is named where a
  format is chosen); "The crust ends at a layer of" is now "Search sources down to the first layer at", which is
  what it controls (with the Gorely model, 8.2 km/s searches to the model's deepest layer, for slab events).

## 1.0.8

From the Mutnovsky PyOcto results and an audit of every settings page:
- Fixed: opening a project could silently reset the Locate page's settings. While the page filled its controls, the
  velocity model was filled by a helper that switched off the "filling" guard too early; if the velocity scale was
  not 1.000 (for example after Choose the scale), the next control fired a save that wrote the remaining controls'
  defaults over the search area, maximum depth, local and regional ranges and minimum picks.
- Fixed: "Regional up to" could not show "derived" (its lowest value was 10 km), so the derived range became 10 km
  and every event beyond the local radius was classed far, none regional. It now shows "derived" like the area.
- A warning when PyOcto's typed search area is very uneven in kilometres (for example 500 km north and south but
  7 km east and west, which squeezes events into a strip).
- Tests that every settings page gives back exactly the settings it was given (Locate, Pick, Events), so a control
  that cannot show a value, or a save during filling, is caught.

## 1.0.7

- The merge is fast on long, busy runs: each pick is compared only with the kept picks just before and after it in
  time (kept picks are more than the tolerance apart, so no other can be within it), instead of with every kept pick
  of its station. The result is exactly the same (tested against the plain definition, ties included); 300,000
  picks over 30 stations and 67 days merge in a few seconds instead of many minutes.

## 1.0.6

- Fixed: choosing "Merged" for the chance test (Are they more than chance?) fell back to the first picker when Run
  was pressed, because Run saves the settings first and that rebuilt the list. The choice is now kept.

## 1.0.5

From use on Mutnovsky:
- Stop answers within one picker instead of after the whole hour: it is checked after an hour's data are read and
  between pickers, and the hour in progress is left to be picked again (nothing of it is written or marked done).
  While stopping, the window says what is happening ("Stopping: writing the results of 1,146 finished hours...",
  then "Writing the results: 400 of 1,146 hours read"), so there is no need to close the program.
- Picks per day: every calendar day is on the axis, so a day with no picks (not picked yet, or no data) is a gap
  instead of a straight line drawn across it.

## 1.0.4

- The comparison with manual picks moves to the Agreement page (Against manual picks); Project > Compare with manual
  picks opens it there. Besides pickers, it now judges the catalogues Build events made (each picker's,
  high-quality, consensus, merged) on their own events, as built. Pictures, saved beside the tables: precision and
  recall against tolerance, timing differences, manual events found, stations per found event against the
  analyst's, and margins against tolerance. A table lists every manual event as found (with its stations) or missed
  by each candidate; a double-click opens the event on the Waveforms page. Automatic events on the analyst's days that
  match no manual event are counted as "not in the manual list", never as false. Adding catalogues leaves the
  pickers' numbers unchanged (tested).

## 1.0.3

- Fixed: the language did not switch while a job was running, which on a long picking run meant for hours. A choice
  made during a job is now kept and applied as soon as the job finishes; the new window is shown before the old one
  closes, so the program can never quit in between.
- Pick page: Refresh shows the hours finished so far during a run, read on request and written nowhere (results are
  not redrawn by themselves, to keep the computer free for picking). Start again moves the run's picks into
  _cleared and picks every hour from the beginning at the next Pick.

## 1.0.2

From use on Mutnovsky:
- Fixed: Settings > Language did not switch. It now switches inside the running program: the window is built again
  in the chosen language with the same project open, with no restart for the system to block.
- The Events page comes in five numbered sections, in the order the work is done: picks, velocity model, grouping,
  checks, and the catalogues to write. The high-quality subset, the consensus and the merge each have their own box,
  ticked in its title, with their settings inside. Only the layout changed: a test loads settings into the page and
  reads them back unchanged.
- Each Build events moves the previous run's files into 05_catalogue/previous/<date and time>, so the folders hold
  one run, the one the run card describes; before, files of an earlier run that the new one did not write stayed
  beside it. Project > Clear results moves chosen results (pick runs, events, located events, earlier runs) into
  _cleared; nothing is deleted.
- The hypocentre check can be switched off; each event then says "not run: switched off", and the pages and the
  export say so instead of reporting failures.
- Stations with picks but no coordinates are named in a warning under Settings and in the run card, with what they
  affect (the window, the pair limits, the array and hypocentre checks, locating). An event with too few stations
  with coordinates is reported as such, not as "0 tested".
- Only the warning lines under Settings are red; the arithmetic is grey.

## 1.0.1

Fixed after an internal audit (every file of a merged Build events on Bolshe-Bannye checked against every other:
events against picks, picks against the raw picks, S after P, high-quality catalogues within the full ones, the
summaries and the merge report against the files; all consistent):
- A merged catalogue was built with the largest margins of the pickers it merges, but the exports and the chance test
  worked out its margins again from the saved settings and fell back to the shared margins. The rule now lives in one
  place (settings_for), so building, exporting and testing use the same pick errors.
- The chance test can judge a merged catalogue: while Merged is ticked it is offered, and it merges the picks exactly
  as Build events does before shifting and regrouping them. The manual and the help already advised it.
- When the pickers of a pick file cannot be read, the Events page says so instead of showing no boxes.

## 1.0.0

The first full release, after nineteen release candidates tested on real data from Bolshe-Bannye and Mutnovsky.
- From a folder of raw MiniSEED to an earthquake catalogue in eight pages: Open (ten checks on the data), Prepare
  (a plan, no copy), Pick (six pickers and your own weights, resuming correctly), Events (grouping with limits
  derived from the station geometry and the velocity model, and four checks on every event), Agreement, Waveforms,
  Catalogue, and Locate (PyOcto, positions from Build events, files for READ_autopick and LOTOS, exports for
  NonLinLoc, HypoDD and .pks).
- Consensus and merge as separate catalogues; comparison with manual picks and measured margins; station terms and
  velocity model checks; optional features; add-ons; English and Russian.
- The manual gains chapter 19, New in version 1.0, with pages captured on Bolshe-Bannye; the quick guide and the
  method document (a new section on merging pickers) are brought up to date.

## 1.0.0rc19

- Merge, separate from the consensus (Events page, Catalogues to write > Merged): every arrival that any ticked
  picker saw, each once, merged before grouping, so events are seen on more stations. Two picks of one station and
  phase within Merge duplicates within are one arrival (non-maximum suppression, so no arrival is kept twice); the
  pick kept is from the pickers measured against manual picks first, the more accurate first, then the higher
  confidence (or the higher confidence only). The merged picks go through Build events as one more picker
  (MERGED_...), with the same grouping, checks, files and exports; its margins are the largest of the merged
  pickers' measured margins. merge_sources.csv records each kept pick's picker, why it was kept and what it replaced;
  merge_report.json and the run card give the counts. On Bolshe-Bannye, merging PhaseNet and VolPick found 23 of the
  analyst's 43 events, against 15 and 20 for each alone.
- The consensus needs at least 2 pickers to agree; a saved "confirmed by at least 1" (the old merge) is read as a
  merge, never as a consensus.
- The Agreement page shows each merged catalogue: the arrivals, who saw them, and events and stations per event
  against each merged picker on its own.
- Add-ons: Python files in the plugins folder of this computer's settings add entries to the Tools menu; one that
  fails is listed and skipped, never stopping the program.

## 1.0.0rc18

- Fixed (found on a real project: 146 hours, 29 August 21:00 to 4 September 22:00, marked done in one minute with
  nothing read): an hour whose files could not be reached (a disconnected drive, moved files) was written empty and
  marked done, and was never picked again. Each hour's files are now checked before it is read: an hour whose files
  cannot all be opened is not marked done and nothing is written for it, and after two such hours in a row the run
  stops and says which folder it could not read. A readable hour that holds no data (a real gap) is still done.
- Repair: an hour recorded as done by an earlier version with nothing read (an empty coverage file) is picked again;
  hours that read data are kept. The run reports how many were picked again.

## 1.0.0rc17

- Fixed (reported on rc14): picking from the raw files (no copy) started again from the first hour after the data
  were prepared for a longer date range. Each hour's "already done" fingerprint was made from the whole no-copy plan,
  so any change to the plan (more days, files for other days) made every finished hour count as not done. It is now
  made from the raw files that hour reads and the settings only: preparing more days or adding files for other days
  leaves finished hours alone, and a changed setting or a changed file still means picking again.
- Fixed (seen by comparing 0.6.3 and rc14 on one project: 832 hours done in one, none in the other): the fingerprint
  also held every pick setting, so a setting added in a later version (own_models, in rc5) made every finished hour
  count as not done. It now holds only what changes the picks: each picker with its weights and thresholds, your own
  models, and which prepared data are read.
- Hours picked by any earlier version are kept when their pick file is newer than every file they read (the raw files
  without a copy, the prepared files with one): their data have not changed since. They are recorded under the new
  fingerprint, and the run reports how many were kept.
- The time estimates say what they assume: the whole-run estimate is for every station every hour, an upper limit;
  the time left during a run is marked as a first guess for its first three hours.

## 1.0.0rc16

- Settings > Language / Язык now offers to restart at once, in both languages, and restarts the program in the chosen
  language (refused while a job is running); before, the choice waited silently for the next start.
- The self-test checks the Russian interface table inside the running program, packaged or not: it loads the table
  and translates a phrase, so a packaged copy that cannot find it says so.
- Fixed: the self-test failed on Windows consoles that cannot show Cyrillic (printing the Russian phrase raised
  UnicodeEncodeError); such a console now gets plain characters, and the report file keeps the text as it is.
- --screenshot FILE: the program saves a picture of its window and closes, for the manual and for checks.

## 1.0.0rc15

- The Locate page starts with a Method choice: PyOcto (groups the picks and locates them here, unchanged; its events
  appear on the Waveforms and Catalogue pages), Positions from Build events (the position each event got from the
  hypocentre check, drawn with nothing run), READ_autopick or LOTOS (the catalogue files those programs read, with
  their folder), and NonLinLoc, HypoDD or .pks (the export, which moves here from Tools > Export as; the optional
  Exports switch is gone). The event catalogue is only read, never changed; a test checks it byte for byte.
- Choosing a method saves only the method: it never touches the velocity model the Events page shares.
- PyOcto is given only the raw picks of the chosen picker, since it groups the picks itself; the event catalogues
  are no longer offered to it (our events are located by the other methods).

## 1.0.0rc14

- Fixed (reported on rc10): opening a project whose catalogue was built by an earlier version crashed the Events
  page with KeyError 'hypo_tested_ALL', and because the pages receive the project in turn, the Locate, Catalogue,
  Waveforms and Agreement pages were left empty (no pick runs, no velocity model). The checks summary now reads such
  a catalogue and says to build the events again for the new checks; and each page receives the project on its own,
  so a fault in one page never leaves the others empty (it is logged and shown once).
- Export as: when HypoDD gets no events, the message says why (a catalogue built before the hypocentre check, or no
  event passing it).
- Wording for everyone: phrases tied to one group's notebooks or people (the "Mendeleev rule", "Koulakov's rule",
  "as in the notebooks") are replaced by what the step does, in English and Russian.
- Tools > Export as now asks before writing anything: which catalogues, which formats (NonLinLoc, HypoDD, .pks pick
  files) and where to save; Export stays disabled until a format is chosen, and only the chosen formats are written.
  The .pks files go to a folder named pks.
- The Locate page's note is plainer: "Locates events with PyOcto, using the velocity model below. Local events keep
  their depth; regional events are fixed at 10 km. Results go to 04_located."

## 1.0.0rc13

- Help brought up to date: new sections on the checks on every event (P limit, Wadati line, one hypocentre, distance
  range, the deleted residual), measuring against manual picks (measured and per-picker margins, the tolerance curve,
  station terms and the model), the optional features, and the settings (picker history, background, language, the
  command line); the Events table lists the catalogue, consensus, S minus P limit and hypocentre settings.
- Russian Help and walkthrough (workbench/i18n/help_ru.py), with the same sections, tables and steps as the English,
  checked by a test; the About labels and the recent-projects list follow the language too.
- Fixed: the walkthrough's last step said Locate was on page 7 (it is page 8); the crash file's path showed doubled
  backslashes.

## 1.0.0rc12

- Russian interface: Settings > Language / Язык (English or Русский, applied at the next start). One table of
  translations (workbench/i18n/ru.json, 388 entries) and patterns for messages with numbers; text the table does not
  hold stays in English, so nothing can break, and the program's logic is untouched. Files the program writes (run
  cards, CSV columns, catalogues) and the figures stay in English, because other programs and readers depend on them.
  Not yet translated: the recent-projects list, the Help pages and the walkthrough.
- The Events page and the Help table no longer say the margins come from Mutnovsky-Gorely: they say the defaults come
  from manual picks on another network and how to measure your own.

## 1.0.0rc11

- Fixed (reported by users of 0.6.3): the Waveforms page read every window from the prepared set with the smallest
  files, whatever days it held. After preparing one day as 30-minute or hourly files and working on another day
  prepared differently (for example from the raw files), every window of the new day showed "No data for these
  stations in this window", even after restarting. Each window is now read from a set that covers it (the fastest of
  those that do); when none does, the page says which days each prepared set holds.

## 1.0.0rc10

- Optional feature, Run report (Tools > Run report): the whole project in one self-contained HTML file with its
  pictures embedded, read from the project's own files (data, pick runs and whether each is complete, events per
  picker, the checks on every event, the derived limits, chance tests, the latest comparison with manual picks and
  calibration, directions, event types, and the input checksums), to open in any browser, e-mail or print. Sections
  with nothing behind them are left out.
- Wording: the application names file formats, not one program: Tools > Export as (NonLinLoc, HypoDD, .pks pick
  files); comparisons read .ssd and .pks event files.

## 1.0.0rc9

- Fixed: LOTOS station files give depth below sea level in kilometres, negative above it; they were read as
  elevation, so every station of such a file was placed below sea level (on Bolshe-Bannye, BSP14 at -385 m instead of
  +385 m, as DIMAS gives it). Grouping and the checks were not affected (they use differences in height); located
  depths and exported elevations were. A LOTOS-style file (no header, tabs and spaces mixed) whose values are all in
  kilometres and none above zero is now read as depth, with a note giving the highest station; a CSV is never
  flipped (an ocean-bottom network keeps its negative elevations). Project > Station elevation unit offers the choice.
- Fixed: the HypoDD station file wrote elevations held in kilometres as if they were metres (0 instead of 385).
- Export as .pks pick files: one per event, for correction by an analyst in a program that reads them, and
  reading back with Compare with manual picks; values the catalogue does not hold are written as stated in a README.

## 1.0.0rc8

- Events page, Catalogues to write: the HQ catalogues and the consensus can each be switched off.
- Consensus between any pickers: tick two or more, and set "confirmed by at least N". A pick is kept when at least N
  of them have a pick of the same station and phase within the merge tolerance, once, from the first ticked picker
  that has it. N = 1 merges every ticked picker's picks (the run summary says "merged", not "confirmed"). The default
  is the previous rule, EQTransformer and PhaseNet with N = 2, and a test shows it gives exactly the same events.
- Settings > Picker history: every Build events adds one row per picker, kept on the computer: picks per station per
  day, events per day and the shares that fail each check, so runs of any length compare; each run is one point.
  Only complete pick runs (every planned hour picked, not stopped, from the run's own record) are shown unless asked;
  networks are kept apart by their station set.
- Settings > Background: a photo behind the start page only, with its visibility (up to 60 per cent). No other page
  changes. The photos are kept out of the public repository until their licences are confirmed.
- Windows app: Microsoft's C++ runtime (MSVCP140 and VCRUNTIME140) is placed in the app's own folder, so compiled
  modules such as PyOcto load on computers without the Visual C++ redistributable.

## 1.0.0rc7

- Optional feature, Event types (VT/LP) (Tools > Event types): the frequency index of every event (Buurman and West
  2010: high-band over low-band spectral amplitude on the vertical after each P pick, median over stations). The
  boundary between VT and LP is fitted to the events with a two-group Gaussian mixture, deterministic, kept only when
  the Bayesian information criterion prefers two groups, there are at least 30 events and each group holds at least
  5; events between the groups are "unclear". Otherwise only the index is given, with the reason. The bands
  (Augustine's by default), the window and these minimums are settings, saved with the fit in fit.json.

## 1.0.0rc6

- Optional feature, Signal-to-noise per pick (Tools > Signal-to-noise): for every pick of a run, the RMS amplitude in
  a window after the pick over the RMS before it, band-passed, from the same data the pickers saw (the no-copy
  plan); the vertical for P, both horizontals for S; each station-hour read once. The band and windows are stated
  settings, recorded in snr_settings.json. The summary gives quantiles per picker and per station, not a pass mark.
  On Bolshe-Bannye (27 to 28 July): EQTransformer's P picks have a median ratio of 10.6, PhaseNet's 2.9, with a
  tenth of PhaseNet's P picks at 1.35 or below, close to noise.

## 1.0.0rc5

- Optional feature, Own picker weights: the Pick page gains a box to add a PhaseNet or EQTransformer saved with
  SeisBench's model.save() (its .json and .pt), with its own thresholds. It picks alongside the published pickers
  and is named after its file (for example PhaseNet-own-kamchatka_v1), in the picks and the run folder name. When
  the feature is switched off, own models are taken out of the run, also in a project saved with one. Tested by
  saving the published PhaseNet weights as an own model: it picks exactly the same arrivals.

## 1.0.0rc4

- Optional feature, Apply station terms: the Events page gains a Station terms box for a station_terms.csv from a
  calibration run (command line: --station-terms). Only significant terms are applied; grouping and every check use
  the corrected times, and the catalogue files keep the observed times. When the feature is switched off nothing is
  applied, whatever was chosen before. The run card states the file, the number of terms and the largest.
- Optional feature, Exports for NonLinLoc and HypoDD (Tools > Export): NLLOC_OBS for every event, with Gaussian
  pick errors from each picker's own margins; HypoDD phase.dat and station.dat for the events the hypocentre check
  located, from that origin and without the picks it removed, with a table of HypoDD ids against event ids.

## 1.0.0rc3

- Settings > Optional features: extras that most work does not need stay hidden unless ticked; the choice is kept
  on the computer, not in a project. A Tools menu appears only while one of them is on.
- The first optional feature, Tools > Directions: a rose diagram of back azimuths from the array check, per picker,
  with events that pass the check and events it flagged shown apart. The mean direction is drawn only when the
  Rayleigh test finds a preferred direction (p < 0.05); written to 05_catalogue/directions/.
- Not added: choosing the "best-fitting" P at each station. On Bolshe-Bannye, of 15 wrong P picks (PhaseNet) and 55
  (VolPick) in events matched to manual events, the picker had a correct P at that station for only 1 and 3: the
  wrong pick is usually the only one. Removing it (Enforce the P limit, or the hypocentre check's Remove) is the fix.

## 1.0.0rc2

- Margins per picker: a picker can have its own P and S minus P margins (Compare with manual picks offers "for
  this picker only", the default). Its window, S search, pair limits, hypocentre check and chance test are derived
  again from them; the other pickers run exactly as before. The run card lists them.
- Compare with manual picks: the measured margins against the matching tolerance, from the smallest tolerance to
  twice the largest (margins_by_tolerance.csv and the report): where they level off the tail is complete; where they
  keep growing, wrong picks are being let in.
- Station terms and velocity model: the search ranges can be set in the dialog and on the command line
  (--top-range, --vpvs-range, --scale-range, --rounds).
- The Events page shows what the checks on every event found, per picker.
- Help > Picker weights: where the weights are kept, and how to copy them to a computer without internet.
- The run card states the S minus P formula in use, and the S minus P limit across this array; a sentence written
  for one network (Mutnovsky) was removed.
- README: the licences of the bundled packages, checked from their metadata.

## 1.0.0rc1

- First release candidate. Command line (`catalogue-workbench`: events, compare, calibrate, synthetic, models, selftest) running the same engine as the window; installable with pip (extras: gui, pickers, locate).
- A project carried to another computer: a raw file whose size is unchanged but whose modification time differs (a copy) is checked by its first and last records and taken from the cache when both match, instead of being read again; a file whose date alone changed is no longer read again; a greyed-out Pick or Measure speed now says why.
- Licensed under GPL-3.0-or-later.

## 0.6.11

- Project > Station terms and velocity model, from located manual events (DIMAS .ssd, or a CSV with origin time,
  latitude, longitude and depth columns): residuals of every manual pick in the chosen model; station terms per
  station and phase after removing each event's own median, with a robust spread, the count and whether they are
  significant; for a chosen picker, each station's share of the pairs that break the P limit, and whether those
  picks agree with the analyst; and a search over variants of the model (the top layer, Vp/Vs, all speeds) that
  relocates every event, reports the misfit per pick, warns when the best is at the edge of a range, and offers
  the best as a model file, applied only when confirmed. Events beyond the hypocentre search region are left out
  (a flat model cannot predict them) and listed.
- Fixed: the S pick error was sqrt(sigma_SP^2 - sigma_P^2), which is negative when measured margins pair a
  heavy-tailed P with a tight S minus P, and was clamped to almost zero, giving S picks absurd weights in the
  hypocentre check. One rule is now used everywhere: S picks are never taken to be more precise than P picks.
  Projects that applied measured margins in 0.6.9 or 0.6.10 should build their events again.
- On Bolshe-Bannye: 13 of 60 station terms are significant, all within 0.12 s; the data prefer a slightly faster
  model with lower Vp/Vs than Avacha, at the edge of the ranges searched, but neither change moves the share of
  PhaseNet events breaking the P limit much (41 to 38 per cent). In events matched to manual events, every pair that
  breaks the P limit includes a pick the analyst did not make, typically a P about 1 s late: the P limit is catching
  wrong picks, not a wrong model.

## 0.6.10

- Comparing with manual picks: manual picks at stations where a picker made no picks at all are left out of its
  recall and counted, not scored as misses (on Bolshe-Bannye four stations had no automatic picks; recall rose from
  0.33 to 0.37 for PhaseNet). Mismatched station codes stop the comparison with a reason. The README records its
  inputs: the version, the automatic pick file with its SHA-256, the manual files with one SHA-256 over them all, the
  model, the margins and their source, and the settings. DIMAS location errors are read too.
- Distance ranges: each event's median S minus P is inverted with the model's own P and S first arrivals for every
  source depth through the crust, widened by the standard error of the median S minus P (from the S minus P
  margin), giving distance_km_min and distance_km_max beside the single-factor distance_km. Against 37 events located
  by hand in DIMAS, with the measured S minus P margin, the range overlaps the manual distance within DIMAS's own
  stated error for 30 (81 per cent); the single factor put events 2.6 km too far on median. The ranges do not include
  the model's own error, and the run card says so.

## 0.6.9

- Project > Compare with manual picks. Reads DIMAS .ssd and .pks files, a .dat catalogue or a CSV with station,
  phase and time (by content, not file name; same-stem files are one event). Scores each picker at 0.1, 0.5 and
  1.0 s: precision inside each manual event's window at the stations the analyst picked, recall of the manual
  picks, F1; timing residuals per phase with bias, robust sigma and 95th percentile; manual events found (shared P
  picks at two or more stations); for located manual events, the hypocentre check's position and origin time and
  the Wadati origin time against the manual ones. Written to 05_catalogue/benchmark/.
- Measured margins: the 95th percentile of the difference between two stations' residuals in one event (no
  Gaussian assumption) and the Gaussian estimate, offered with "Use these measured margins", never applied without
  confirmation; the run card then records their source. Margins typed by hand are now recorded as typed.
- On Bolshe-Bannye (43 manual DIMAS events): the measured S minus P margin is about 0.34 s for every picker, not
  the 1.51 s carried over from Mutnovsky; PhaseNet's and VolPick's P errors have a heavy tail (empirical 0.74 s
  against 0.21 s Gaussian), EQTransformer's do not (0.14 s). With measured margins 41 per cent of PhaseNet's events
  still break the P limit, so pick error does not explain those breaks.

## 0.6.8

- The hypocentre check for each event: one source in the 1D model must fit all of its picks within pick error.
  Pairwise limits can all pass while no single source fits. A grid search over position and depth (the region is the
  reach of the largest class boundary plus the array's extent; depths to the model's Moho; cells down to one P pick
  error at the slowest P) gives a position, depth, origin time and RMS; a chi-squared test at 99 per cent (a setting)
  judges it, and an event that fails loses its worst pick and is fitted again. Flag only by default; Remove drops
  events no single source fits and misfitting picks, each with its reason in picks_PICKER_unused.csv, recomputes the
  event, and applies the same filter inside the chance test. Travel-time tables match the direct-and-head-wave
  calculation to a millisecond.
- Measured: on synthetic data with heavy noise and coherent bursts the filter took false events from 6 to 5 of 24
  with recall unchanged, and the chance count from 10.2 to 8.6; on eight days of Bolshe-Bannye PhaseNet picks, 80 of 92
  events fit one source, 4 do not, 8 cannot be tested, and the chance count fell from 6.0 to 4.3. Requiring one
  hypocentre removes a minority of false events: a few noise picks at three to five stations can usually be fitted by
  some source within pick error.

## 0.6.7

- The Wadati check for each event, which needs no location. One source in constant Vp/Vs gives a straight line of
  S minus P against P time, with slope Vp/Vs - 1, meeting zero at the origin time. Picks grouped by chance have no
  reason to line up. Each events_PICKER.csv gets Vp/Vs with its 95 per cent range, the origin time, the scatter, the
  stations used and a verdict; summary.csv gives the share flagged. The pick scatter comes from the margins, the
  Vp/Vs range from the model's layers (widened by a setting, 0 by default), and an event is judged only when its P
  times spread enough to show S minus P growing: otherwise it is reported as not judged, never flagged.
- The station most out of line, in both the Wadati check and the array check, is named by its deleted residual:
  its misfit to the line or plane through the other stations. A station far from the rest pulls an ordinary fit
  towards itself and hid its own error; on a real Bolshe-Bannye event the ordinary fit named BSP09, the deleted
  residual names BSP27, whose P was 1.2 s early. A flagged event also says whether it is consistent without that
  station's picks: then it is one bad pick to fix, not a false event to discard.
- workbench/synthetic.py: synthetic picks with a known answer from any station list and 1D model, with pick errors
  from the margins, noise at a stated rate, coherent bursts and events outside the network, every pick labelled with
  its truth, spec.json with the seed, and an exact score (precision, recall, F1, the true share of false events).
  On it, coherent bursts produce false events that the day-shift chance test does not see, as the review predicted.

## 0.6.6

From a review of the method. No default changed.

- The Pick page no longer shows an earlier run's "Stopped part-way" message while a run is going: it follows the
  run, and is recomputed when the run stops or finishes.
- The S minus P pair limit has one formula, used everywhere, and a choice on the Events page: constant Vp/Vs, d x
  (1/Vs_min - 1/Vp_max), as before and the default, exact when P and S follow the same rays; or any velocity
  structure, d x (1/Vs_min + 1/Vp_min), which holds always. The derived lines and the run card say which.
- The run card has a section, What the checks assume, that says when a check cannot fail: the S minus P column,
  when the S minus P test was applied while grouping (summary.csv counts the S picks it dropped); the P column, with
  Enforce the P limit on. Neither is then an independent check.
- A derived line says when Minimum picks is not above Minimum stations, so that it decides nothing.
- Below one chance event per shift on average, the chance test gives the counts and the largest single shift
  instead of a ratio; its note says it is an estimate that undercounts noise coherent across stations.
- Pick rates in summary.csv and evidence.csv are named as means (picks_per_station_per_day_mean); the Pick page's
  verdict is the median per station-day, as it says.

## 0.6.5

Nothing sized for one network is left in the checks or in Locate; each rule is derived from the data and stated in
its flag or in 04_located/derived_limits.txt.

- A station is far from the network when it is more than ten times the network's median distance from its middle
  (was 500 km), so decimal-point errors are caught on a 2 km array and a 2,000 km network is not flagged.
- A gap shorter than a quarter of the whole data span keeps one deployment (was 15 days); the clock check allows
  one deployment length either side (was 30 days); a station starts early, without an install date, when it starts
  more than three times the spread of the middle half of start times before the median start, and at least a day
  (was 7 days).
- PhaseNO keeps the authors' 30 km links, widened only for a station that would otherwise have no neighbour, and
  the log says when the network is wider than the 2-degree box its coordinates are scaled to.
- Locate's search area, local radius and regional limit are derived from the array and the Events page's classes
  and velocities unless typed (were 4 and 5 degrees, 30 km and 200 km). Projects saved with the old values derive them.
- Project > Station elevation unit: automatic, metres or kilometres. Automatic reads values all under 10 and with
  decimals as kilometres, and says so.
- The chance test records its random seed and shifts, in its result and in 05_catalogue/chance_test_PICKER.csv; the
  run card records the SHA-256 of the pick file.

## 0.6.4

- Station files that mix tabs and spaces between columns (as LOTOS-style files often do) are read correctly.
- One sample rate written two ways in different headers (124.99999237 and 125 Hz) counts as one rate in the checks.
- The check of the array against a located catalogue reports events beyond the array and under it separately: a
  source under the stations has no direction to measure.

