# Demo run sheet, Catalogue Workbench 0.6.0: five minutes

The demo shows finished work on real data, not a run in progress. Picking takes tens of minutes; crash safety and
reopening make it safe to do it the night before and open the results live. Numbers in square brackets come from
your own rerun of 22 to 24 September: fill them in from the screen and never quote one you have not seen.

## The night before

1. **Copy the three demo days to the laptop's own disk**, for example `C:\demo\data`, with `stations.csv` in
   `C:\demo`. A USB drive that drops mid-demo is the most likely failure, and the app now says so if it happens.
2. **Self-test while online**: Help > Run the self-test, ten PASS lines. On the Pick page, tick every picker you will
   show and press Measure speed, so their weights download.
3. **Create the project** on the start page: data `C:\demo\data`, results suggested beside it, station file found.
4. **Open**: Acknowledge all (the four duplicate-instrument sites); note the flag count.
5. **Prepare**: Write files unticked, press Prepare: "Planned 3 days in 0 s. Nothing was copied."
6. **Pick**: PhaseNet, EQTransformer and VolPick EQTransformer at the authors' thresholds; Measure speed, then Pick.
   Note each picker's picks per station per day and verdict.
7. **Events**: choose the Gorely model; Representative Vp 6.0 and Vs 3.46; Minimum S picks 1. Read the derived lines:
   window [15.9] s from [ASA and RUS, 41.9 km], S search [31.6] s. Build events. Run the chance test.
8. **Waveforms**: find one clear local event and one clear regional event and note their ids.
9. **Check**, from 05_catalogue: S minus P beyond 60 s, worst spread, no pick in two events, ids of fourteen digits,
   pick accounting (summary.csv: accounted is True for every picker). Open one .dat in Excel.
10. Close the app. Laptop on mains power, sleep and notifications off, other programs closed.

## The five minutes

### 1. Start (0:00 to 0:30)

Open the app; the recent project is one click.

> "A real deployment: thirty stations on Mutnovsky, three days. The application reads the folder, flags what usually
> goes wrong, and never writes a byte into the data."

### 2. The flags (0:30 to 1:10)

Open page: the summary line and the flags.

> "Before anything ran, it found [N] problems: four sites recording on two or three instruments at once. Picking
> all of them would count every earthquake two or three times. Nothing moves on until each has a decision."

### 3. Prepare and Pick (1:10 to 2:10)

Prepare: "nothing was copied".

> "Most tools copy the data first. This one records a plan and reads the raw files through it: no 75 GB copy, and
> every window is identical to what a copy would hold, sample for sample."

Pick: the verdicts side by side.

> "Same data, same day. EQTransformer [x] picks per station per day, plausible. VolPick EQTransformer [y], [verdict].
> One pick every few minutes per station is not seismicity, and the application says so."

### 4. Events (2:10 to 3:20)

Point at the derived lines.

> "Nothing here is tuned to this volcano. The window comes from the two stations furthest apart and the slowest
> velocity in the model: [41.9] km at 2.71 km/s is [15.9] seconds. Point it at a 2 km mine array or a 300 km network
> and every limit changes by itself."

> "Grouping by time alone attaches S picks from other earthquakes. On our test picks, S minus P beyond 60 seconds
> went from 19 to none, and the worst spread inside one event from 108 seconds to under 6, with the events kept."

Then the output: 05_catalogue, one .dat open.

> "The catalogue is written in the format READ_autopick and LOTOS read, with every pick traced: the picks in
> events plus the unused picks equal the input, and each unused pick says why."

### 5. Agreement and waveforms (3:20 to 4:20)

Agreement page, prepared the night before with the pickers ticked: the overlap heat map, native beside rate-matched.

> "Do the pickers agree? [VolPick EQTransformer] contains most of [PhaseNet]'s events, but only [x] per cent of its
> own are confirmed by anyone. Matched to the same pick rate, [the gap closes or not]: that is how much of the
> disagreement is calibration."

Waveforms page: the local event, then the regional one.

> "And the check that catches everything: the picks on the waveforms. P in red, S in blue, stations in order of
> arrival, so the move-out runs down the page."

### 6. Close (4:20 to 5:00)

> "It survives the laptop falling over: every choice is saved as it is made, finished hours are never repeated, and
> a project reopens exactly as it was. Every run writes a run card with every setting and where it came from, so
> someone else can reproduce it."

One slide: what is next.

## If something goes wrong

- **A red line says a folder cannot be reached**: the drive dropped. Reconnect it; the work continues.
- **"Not enough memory"**: close other programs; nothing finished is lost. Show the finished results instead.
- **The app closes**: reopen it; the project restores itself. The cause is in `%USERPROFILE%\.catalogue_workbench\crash.txt`.
- **Anything else**: every result from the night before is in the results folder: 05_catalogue/README.md, summary.csv,
  the .dat files and events_PICKER.csv.

## The slide: what is next

1. **Analysis figures**: events per day for every picker, S minus P with the class boundaries, hour of day, station
   counts against the quality cut, and ten waveform plots per picker and class, saved for slides.
3. **Locations compared**: READ_autopick and PyOcto on the same catalogue.
4. **Margins measured on this network** from a hand-picked day, replacing the carried-over values.
