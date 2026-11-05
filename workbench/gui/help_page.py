"""Help, About and the first-run walkthrough, all inside the application."""

import os
import sys
from datetime import datetime, timezone

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QPushButton, QStackedWidget, QTextBrowser, QVBoxLayout, QWidget)

from .. import __version__

T = "<table cellpadding='4' cellspacing='0' border='1' style='border-collapse:collapse'>"


def _rows(rows):
    head = "<tr><th align='left'>Setting</th><th align='left'>Default</th><th align='left'>Moving it</th></tr>"
    return T + head + "".join(f"<tr><td>{a}</td><td>{b}</td><td>{c}</td></tr>" for a, b, c in rows) + "</table>"


SECTIONS = [
    ("overview", "What it does", """
<p>Catalogue Workbench turns a folder of raw MiniSEED into an earthquake catalogue you can defend: it reads the
data, flags what usually goes wrong before anything runs, picks P and S with machine-learning pickers, groups the
picks into events, checks every event against the station geometry, and writes the catalogue in a fixed text
format (READ_autopick and LOTOS read it). Locating is optional.</p>
<p>Eight pages, in order: <b>Open</b>, <b>Prepare</b>, <b>Pick</b>, <b>Events</b>, <b>Agreement</b>,
<b>Waveforms</b>, <b>Catalogue</b>, <b>Locate</b>. A <b>Continue</b> button at the top right moves on when a page has results.
Press <b>F1</b> on any page for its section here.</p>
<p>Nothing is ever written inside your data folder. Every choice is saved the moment you make it, and a project
reopens exactly as you left it, even after a crash; finished work is never repeated.</p>"""),
    ("start", "Starting a project", """
<p>On the start page: <b>1.</b> choose the folder of MiniSEED; <b>2.</b> choose where results go (a folder
beside the data is suggested); <b>3.</b> choose the station file (one found near the data is offered). Then
<b>Create the project and read the headers</b>. Recent projects are listed on the right: one click reopens one.</p>
<p>The first opening of large merged day files reads each file once, about as long as copying the folder; later
openings take seconds.</p>"""),
    ("open", "Page 1, Open", """
<p><b>Needs:</b> a project. <b>Gives:</b> what is in the folder, a coverage chart, a station map, and the flags.</p>
<p>Each flag says what was found, what it would cost and how to deal with it. Medium and low flags can be
acknowledged or dismissed with a reason; critical ones (impossible coordinates, a clock that never locked) must be
fixed or excluded. Prepare stays locked until every flag has a decision. <b>Acknowledge all</b> and
<b>Dismiss all</b> leave critical flags out.</p>
<p><b>Choose station file...</b> beside the station line; <b>Project &gt; Rebuild inventory</b> reads every header
again; <b>Project &gt; Check the fast reader</b> compares the quick read with a full one on 40 files.</p>"""),
    ("prepare", "Page 2, Prepare", """
<p><b>Needs:</b> every flag decided. <b>Gives:</b> a plan of what each station contributes. By default nothing is
copied: Pick and Waveforms read your raw files through the plan and do the band choice, relabelling, pre-install
cut and resampling in memory.</p>""" + _rows([
        ("Write prepared MiniSEED files", "off", "On also writes the prepared data, about the size of the raw data, "
                                                 "for other software. Picks from it are a separate run."),
        ("Output chunk", "Daily", "Only when writing: hourly or 30-minute files for software that cannot take a day."),
        ("Target sample rate", "100 Hz", "The pickers were trained at 100 Hz; leave it for picking."),
        ("Network code", "the code in the data", "Written into every trace and output id."),
        ("Date range", "full range", "Fewer days, a shorter plan; Pick can use only planned days."),
        ("Remove pre-install data", "on", "Off keeps recordings from before installation, such as test signals."),
        ("Keep, per channel", "one band per site (HH, BH, SH, EH, HN)", "A second band at a site counts every "
                                                                         "arrival there twice."),
    ])),
    ("pick", "Page 3, Pick", """
<p><b>Needs:</b> a plan or prepared files. <b>Gives:</b> picks per hour, the pick rate per station per day with a
verdict, a threshold sweep and picks per day. Press <b>Measure speed</b> first: it times the chosen pickers on your
data and estimates the run.</p>
<p><b>Show pickers</b>, above the results, lists every picker of every run in the project, including imported and
combined runs. Tick any of them, from any runs, to see them together in the pick rate, threshold sweep and picks per
day; with none ticked, the run for the current settings is shown. Each run is counted once in the background and the
counts are kept in its folder (pick_summary.json), so showing it again is instant. A run picked here has measured
rates; for an imported or combined run the rates are estimated, each station-day with picks counting as a full day of
data.</p>
<p><b>Runs...</b> lists every pick run with how it was made, its pickers and their lowest probability, days, picks
and size, and holds everything done to runs: <b>Import</b>, <b>Combine</b>, <b>Raise threshold</b> (a new run with
only the picks at or above the new thresholds; a run picked here keeps its measured rates), <b>Rename</b> (the name
shown; the folder keeps its name, so nothing built from it breaks) and <b>Remove</b> (to the Recycle Bin, with a
warning when another run or the current catalogue was made from it).</p>
<p><b>Import picks</b> (also in the Project menu) uses picks made elsewhere, for example in a notebook, as a pick
run. Columns are recognised by name (station or sta, phase, time or time_UTC, prob or confidence, picker or model);
otherwise you match them by hand. Choose which pickers to import, each one's threshold and its name here, then the
picks are written to a new run under 02_picks. Its README and import.json record the source files, the thresholds and
the days each picker has picks on; days without picks cannot be told apart from days not picked. Stop on this page
stops an import, and nothing is kept.</p>
""" + _rows([
        ("Pickers", "PhaseNet, EQTransformer", "Each extra picker adds time. Per station-hour on one core: PhaseNet "
                                                "about 1 s, EQTransformer 2 s, VolPick EQTransformer 8 s, EdgePhase "
                                                "3 s, PhaseNO 24 s."),
        ("P and S threshold, per picker", "the authors' values", "Higher: fewer, surer picks; weak and regional "
                                                                  "arrivals lost. Lower: more picks, more noise."),
        ("Prepared data", "From the raw files (no copy)", "Which source is read."),
        ("Days", "all planned", "Fewer days, a shorter run."),
    ]) + """
<p>If memory runs short, an hour is picked again on smaller groups of stations instead of stopping; each time is
recorded in logs/errors.csv. A stopped or crashed run continues where it was.</p>
<p>Before each hour the files it needs are checked. If they cannot be read (a disconnected drive, moved files),
the hour is not marked done, and after two such hours the run stops and says which folder it could not read.
Connect the drive and press Pick again: finished hours are kept and the rest are picked.</p>
<p>During a run the results are not redrawn by themselves, to keep the computer free for picking: press
<b>Refresh</b> to see the hours finished so far. <b>Start again</b> moves the run's picks into _cleared and picks
every hour from the beginning at the next Pick.</p>"""),
    ("events", "Page 4, Events", """
<p><b>Needs:</b> picks. <b>Gives:</b> events, their classes, the high-quality subset, and the catalogue files
in 05_catalogue of the results folder, with a README run card.</p>
<p><b>Choose the network's velocity model first.</b> Every limit is derived from the stations with picks and the
model, and the lines under Settings show the arithmetic. The page warns before a run on the global reference
model.</p>""" + _rows([
        ("Velocity model", "ak135 (global reference)", "Faster model: shorter window, tighter limits, events split. "
                                                       "Slower: wider. Load your own from a file of depth, Vp, Vs."),
        ("Representative Vp, Vs", "from the model", "Typed values are used for distance and the S search, and "
                                                    "recorded as stated."),
        ("Average the crust down to", "the whole crust", "A shallower depth suits shallow local events."),
        ("Event window", "from the station geometry", "Fixed uses a typed number instead."),
        ("Merge duplicates within", "1.0 s", "Higher merges more same-station picks."),
        ("Minimum stations, picks, S picks", "3, 3, 1", "Higher: fewer, better events. Minimum S 0 lets in events "
                                                         "with no class or distance."),
        ("Look for S up to", "derived", "Longer attaches S of other earthquakes; shorter misses distant S."),
        ("Margins, P and S minus P", "0.47 s, 1.51 s", "Higher: more tolerant. The defaults come from manual picks on "
                                                       "another network; measure your own with Project > Compare with "
                                                       "manual picks, per picker if they differ."),
        ("Enforce the P limit", "off", "On changes event counts; every picker in a comparison must match."),
        ("Drop an inconsistent S", "on", "Off keeps S picks no single source could give."),
        ("Event types", "local 2.5 s, intermediate 10 s, regional", "On the median S minus P; the largest boundary "
                                                                     "also sets the S search."),
        ("HQ thresholds", "8 stations, 10 picks, 3 with P and S, P confidence 0.5, geometry passed",
         "Higher: a smaller, cleaner subset."),
        ("Catalogues to write", "HQ and consensus on", "Off: that catalogue is not written at all."),
        ("Consensus between, confirmed by at least", "EQTransformer and PhaseNet, 2", "Any two or more pickers; "
                                                    "higher N: fewer, surer picks."),
        ("Merge", "off; every picker when on", "Every arrival any ticked picker saw, each once, merged before "
                                               "grouping: events on more stations, false picks of every picker too. "
                                               "Between two picks of one arrival: measured accuracy first, then "
                                               "confidence."),
        ("S minus P limit", "constant Vp/Vs", "Any velocity structure: looser, always valid."),
        ("Hypocentre check", "flag", "Remove drops events no single source fits, and misfitting picks; Off does "
                                     "not run it, and each event then says so."),
    ]) + """
<p>When combining runs, the window shows <b>what will happen</b> to each picker before you press OK, and the combined
run gets the name you give it. A picker found in several runs on different days is <b>joined</b> into one picker, for
example days picked here added to days picked in a notebook; on the same days it is kept apart (numbered, to compare
the runs). Each decision can be changed. Joining cuts every part to the highest of their thresholds, so all days are alike, and a day covered by two
runs is taken from the run listed first.</p>
<p><b>Combine runs</b> (section 1) uses pickers from several finished runs together, for example a picker added
later, without picking again; the combined run appears in Picks on every page and is built again by itself when one
of its runs changes. In the merge and consensus boxes, <b>Add</b> writes the combination set there as a catalogue of
its own as well, named by what it contains (for example MERGED_EQT+VolPick, CONSENSUS_2of3_...), so several
combinations are built together and can be compared.</p>
<p><b>Stations in the events</b> (section 1) lists every station with picks in the chosen run; untick one to leave it
out wherever picks are grouped: Build events, the chance test, the Agreement comparison and PyOcto. The pick files are
never changed, so ticking it again brings it back. To leave a station out of picking itself, untick Keep on the
Prepare page.</p>
<p>The settings come in five numbered sections, in the order the work is done: picks, velocity model, grouping,
checks, and the catalogues to write. Each extra catalogue (high-quality subset, consensus, merge) has its own box,
written only when its title is ticked. Each Build events first moves the previous run's files into
05_catalogue/previous, so the folders hold one run, the one the run card describes. <b>Project &gt; Clear
results</b> moves chosen results into _cleared; nothing is deleted.</p>
<p><b>The array as a second witness.</b> Each event's P picks are fitted with a plane wave: apparent velocity,
back azimuth and scatter. Beyond the distance where a plane fits within pick error, an event is flagged if its
wavefront is slower than any P wave in the model, if its apparent velocity does not match a first P from the
distance its S minus P implies, or if its picks scatter beyond pick error. The verdict is the array_check column
of each events file; nearer events are reported as not applicable.</p>
<p><b>Are they more than chance?</b> shifts each station's picks by whole days and regroups ten times; real
earthquakes do not survive the shift. It needs three or more days.</p>"""),
    ("checks", "Checks on every event", """
<p>Every event in the catalogue files carries the verdicts of four checks, and the Events page sums them up per
picker after each build.</p>
<p><b>P limit.</b> Two stations d km apart cannot see one earthquake's P more than d / slowest P speed apart
(Fermat's principle), plus the margin. A break usually means a wrong pick, often a P picked late.</p>
<p><b>Wadati line.</b> For one source, S minus P grows in a straight line with P time; the slope gives Vp/Vs and
the line meets zero at the origin time. Judged only when the P times spread enough; otherwise <i>not judged</i>.</p>
<p><b>One hypocentre.</b> A grid search in the velocity model must fit all of an event's picks within pick error;
a pick that does not fit is named. The search area and its resolution are derived from the array and the model.</p>
<p><b>Distance range.</b> The median S minus P turned into a range of distances with the model's own travel times
over the depths of the crust, instead of one factor.</p>
<p>The station named as most out of line is found by its <i>deleted residual</i>: its misfit to the line or plane
through the other stations, so a station far from the rest cannot hide its own error.</p>"""),
    ("manual", "Measuring against manual picks", """
<p>On the Agreement page, <b>Against manual picks</b> (also Project &gt; Compare with manual picks) scores pickers
and the catalogues Build events made (each picker's, high-quality, consensus, merged) against picks made by hand; a
catalogue is judged on its own events, as built. Pictures show precision and recall, timing differences, the manual
events found and stations per event; a table lists every manual event as found or missed by each, and a double-click
opens its waveforms. Automatic events on the analyst's days that match no manual event are counted as "not in the
manual list", never as false.</p>
<p><b>Project &gt; Compare with manual picks</b> scores each picker against picks made by hand (.ssd or .pks event
files, a .dat catalogue, or a CSV): precision and recall at several tolerances, timing differences, which manual
events were found, and the margins measured on your network. <b>Use these measured margins</b> applies them, for
one picker or all, only when you confirm; the run card records their source. The margins are also shown against
the matching tolerance: where they level off, the tail of the errors is complete.</p>
<p><b>Project &gt; Station terms and velocity model</b> uses located manual events: each station's consistent
delay, whether P-limit breaks come from picks the analyst did not make, and variants of the model scored by
relocating every event. A suggested model is applied only when you confirm, with a warning when the best value is
at the edge of the range searched.</p>"""),
    ("agreement", "Page 5, Agreement", """
<p><b>Needs:</b> events from two or more pickers. <b>Gives:</b> which earthquakes several pickers found and which
only one did, the overlap between every pair in both directions, a consensus catalogue in the READ_autopick and
LOTOS format, and figures for slides.</p>
<p>Two events are the same earthquake when they share P picks at two or more stations, each within the
merge-duplicates tolerance. Tick the pickers that count, choose how many must agree and, if you want, one that
must be among them (for example PhaseNet as an anchor). An unticked picker still has its own
catalogue; it simply does not count.</p>
<p><b>Earthquakes confirmed by N pickers</b> keeps each picker's own grouping and writes the version seen on the
most stations, its picks only. <b>Picks confirmed by N pickers, then re-associated</b> keeps the arrivals several
pickers agree on and groups them again.</p>
<p><b>Rate-matched</b> agreement raises each picker's threshold until all make the same picks per station per day.
The gap between native and rate-matched agreement shows how much of the disagreement is calibration rather than
detection. The target is a choice, not derived.</p>
<p>The evidence table has no score and no ranking on purpose. Leaving out a picker for disagreeing is circular: one
that genuinely finds small events the others miss looks worst by majority vote. Read the columns, and look at its
unique events on the Waveforms page.</p>"""),
    ("waveforms", "Page 6, Waveforms", """
<p>Choose a catalogue and a class on the left and click an event: its traces are drawn in order of P arrival, P in
red and S in blue. <b>Filters here are for looking only</b>: the pickers saw demeaned data. Previous and Next step
through the list. Unpicked stations (untick <i>Only stations with picks</i>) show arrivals the pickers missed.</p>"""),
    ("catalogue", "Page 7, Catalogue", """
<p>Tables and figures for any catalogue: events per day, hour of day, S minus P, depth, the geometric check, a
comparison with another catalogue, and export to CSV and QuakeML. Filters here change what you see, never the
catalogue.</p>"""),
    ("locate", "Page 8, Location", """
<p><b>Method</b> chooses how: <b>PyOcto</b> groups the picks and locates them here; <b>Positions from Build
events</b> shows the position each event got from the hypocentre check, with nothing run; <b>READ_autopick or
LOTOS</b> lists the catalogue files those programs read; <b>NonLinLoc, HypoDD or .pks</b> exports their files. The
event catalogue is only read, never changed.</p>
<p>PyOcto associates and locates with the chosen model. <b>Choose the scale</b> tries the model scaled by 0.92 to
1.08 and applies the best only with at least 10 events and not at the edge of the range. Local events keep their
solved depth; regional ones are fixed at 10 km. You can instead export the catalogue to READ_autopick and locate
there.</p>"""),
    ("optional", "Optional features", """
<p>Extras most work does not need stay hidden until ticked in <b>Settings &gt; Optional features</b>; the choice is
kept on this computer. They appear in a Tools menu or on the page they belong to: <b>Directions</b> (a rose diagram
of back azimuths), <b>Apply station terms</b>, <b>Own picker
weights</b>, <b>Signal-to-noise per pick</b>, <b>Event types (VT/LP)</b> and a <b>Run report</b> in one HTML file.
A feature that is switched off is never applied, whatever was chosen before.</p>"""),
    ("settings", "Settings", """
<p><b>Picker history</b>: one row per picker for every Build events, kept on this computer, as rates per station
per day and shares, so runs of any length compare; complete pick runs only unless you include the others.
<b>Background</b>: a photo behind the start page only, with its visibility. <b>Language / Язык</b>: English or
Russian, applied at the next start; files the program writes stay in English.</p>
<p><b>Without the window</b>: the command line <i>catalogue-workbench</i> runs the same engine (events, compare,
calibrate, synthetic, models, selftest).</p>"""),
    ("pickers", "Which picker when", """
<p><b>EQTransformer</b> is the most conservative on volcanic data: the fewest picks and the lowest pick rate.
<b>PhaseNet</b> picks more and is a good partner for a consensus. <b>VolPick</b> models are retrained on volcanic
earthquakes and find more small events, and more false ones: check their rate. <b>PhaseNO</b> and
<b>EdgePhase</b> look at all stations at once and need coordinates; PhaseNO is slow without a GPU.</p>
<p>Run two or more, compare their pick rates and events, and trust what several agree on.</p>"""),
    ("models", "Velocity models", """
<p><b>ak135</b> is a neutral global reference and the default for a new project; near-surface volcanic and
sedimentary layers are much slower, so for local work it gives windows and limits that are too tight. The
Kamchatka presets (Gorely shallow plus standard crust, Gorely-Mutnovsky local, the Stage 2 interim, Avacha) suit
those volcanoes. <b>Supply your own</b> whenever your network has a published model: a text file of depth (km),
Vp and Vs (km/s) per line; Vs = Vp / 1.73 when it is missing.</p>"""),
    ("results", "Reading the results", """
<p><b>Pick rate per station per day</b>: under 100 usual, 100 to 400 high (compare with the waveforms), over 400
very high: one pick every 3.6 minutes or more often, which usually includes noise.</p>
<p><b>Local events per day</b>: a few to a few tens is typical of a volcano network; hundreds per day usually
indicates thresholds set too low or noise being grouped.</p>
<p><b>Hour of day</b>: earthquakes are spread evenly over the clock; a daytime peak means traffic, machinery or
people. <b>P to S ratio</b> should be above 1. <b>Geometric violations</b>: events that break a limit are usually
two earthquakes read as one; open them on the Waveforms page.</p>
<p>Every number in a run is traceable: summary.csv, events_PICKER.csv, picks_PICKER_unused.csv (every pick in no
event, with the reason) and README.md (every setting and where it came from).</p>"""),
    ("errors", "Common errors", """
<p><b>A folder cannot be reached</b>: a drive was unplugged. Work pauses and continues when it is back.</p>
<p><b>Not enough memory</b>: close other programs or run fewer pickers at once; finished hours are kept.</p>
<p><b>The disk is full</b>: free space or choose a results folder on another disk; the step resumes.</p>
<p><b>No MiniSEED found</b>: the folder holds no readable data; check it on the start page.</p>
<p><b>Nothing located</b>: too few stations or picks for PyOcto's rules; try more days, another picker or a lower
minimum confidence.</p>
<p>Anything else is in %USERPROFILE%\\.catalogue_workbench\\crash.txt; send that file with a report.</p>"""),
]

def sections():
    """The Help in the interface language: the Russian version when Russian is chosen."""
    from .. import i18n
    if i18n.language() == "ru":
        from ..i18n.help_ru import SECTIONS as RU
        return RU
    return SECTIONS


PAGE_SECTION = ["open", "prepare", "pick", "events", "agreement", "waveforms", "catalogue", "locate"]


class HelpDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Catalogue Workbench Help")
        self.resize(980, 680)
        lay = QHBoxLayout(self)
        self.index = QListWidget()
        self.index.setMaximumWidth(230)
        self.text = QTextBrowser()
        self.text.setOpenExternalLinks(True)
        self.sections = sections()
        for key, title, _ in self.sections:
            it = QListWidgetItem(title)
            it.setData(Qt.UserRole, key)
            self.index.addItem(it)
        self.index.currentRowChanged.connect(self._show_row)
        lay.addWidget(self.index)
        lay.addWidget(self.text, 1)
        self.show_section("overview")

    def _show_row(self, row):
        if 0 <= row < len(self.sections):
            key, title, body = self.sections[row]
            self.text.setHtml(f"<h2>{title}</h2>{body}")

    def show_section(self, key):
        row = next((i for i, (k, _, _) in enumerate(self.sections) if k == key), 0)
        self.index.setCurrentRow(row)
        self._show_row(row)


def build_date():
    path = sys.executable if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
    try:
        return datetime.fromtimestamp(os.path.getmtime(path), tz=timezone.utc).strftime("%Y-%m-%d")
    except OSError:
        return "unknown"


def about_text():
    from ..i18n import tr
    from ..project import software_versions
    try:
        libs = software_versions()
    except Exception:
        libs = {}
    lib_lines = "".join(f"{k} {v}<br>" for k, v in libs.items())
    return (f"<h2>Catalogue Workbench</h2>"
            f"<p>Akinrinsola Joshua Agbelusi<br>"
            f"<a href='mailto:Akinrinsola.Agbelusi@skoltech.ru'>Akinrinsola.Agbelusi@skoltech.ru</a><br>"
            f"<a href='https://berry-szn.github.io'>berry-szn.github.io</a></p>"
            f"<p><b>{tr('Built on')}</b><br>ObsPy, SeisBench, PyOcto</p>"
            f"<p><b>{tr('Pickers')}</b><br>PhaseNet, Zhu and Beroza, 2019<br>EQTransformer, Mousavi et al., 2020<br>"
            f"EdgePhase, Feng et al., 2022<br>PhaseNO, Sun et al., 2023<br>VolPick, Zhong and Tan, 2024</p>"
            f"<p style='color:#5B6670'>{tr('Version')} {__version__}, {tr('built')} {build_date()}<br>"
            f"Python {sys.version.split()[0]}{' (packaged)' if getattr(sys, 'frozen', False) else ''}<br>{lib_lines}</p>")


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("About Catalogue Workbench")
        lay = QVBoxLayout(self)
        self.label = QLabel(about_text())
        self.label.setOpenExternalLinks(True)
        self.label.setTextInteractionFlags(Qt.TextBrowserInteraction)
        lay.addWidget(self.label)
        box = QDialogButtonBox(QDialogButtonBox.Ok)
        box.accepted.connect(self.accept)
        lay.addWidget(box)


STEPS = [
    (None, "Welcome", "This walk takes you through one day of your own data, page by page. It takes about ten "
                      "minutes plus the picking time. You can leave at any point and find it again under Help."),
    (None, "1. Start a project", "On the start page choose your MiniSEED folder, a results folder and the station "
                                 "file, then Create the project. For a first try, a folder with one or two day files "
                                 "is quickest."),
    (0, "2. Open", "Read the flags. Acknowledge what you agree with, dismiss with a reason what you do not, fix or "
                   "exclude anything critical. Then Continue to Prepare."),
    (1, "3. Prepare", "Leave Write prepared MiniSEED files unticked, restrict the date range to one day, check the "
                      "network code and the mapping, and press Prepare. It takes seconds: nothing is copied."),
    (2, "4. Pick", "Tick PhaseNet and EQTransformer, press Measure speed, then Pick. Read the verdict: under 100 "
                   "picks per station per day is the usual range."),
    (3, "5. Events", "Choose your network's velocity model, read the derived lines under Settings, and press Build "
                     "events. The catalogues go to 05_catalogue."),
    (4, "6. Agreement", "With two or more pickers, tick the ones that count and press Compare the pickers: which "
                         "earthquakes several found, which only one did, and a consensus catalogue."),
    (5, "7. Waveforms", "Choose a catalogue and click an event: the picks should sit on the arrivals. This is the "
                        "check that catches everything."),
    (6, "8. Catalogue", "Run the geometric check and look at hour of day. Locate on page 8 is optional."),
]


def steps():
    from .. import i18n
    if i18n.language() == "ru":
        from ..i18n.help_ru import STEPS as RU
        return RU
    return STEPS


class Walkthrough(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.main = window
        self.setWindowTitle("A first run through your own data")
        self.setModal(False)
        self.resize(520, 260)
        lay = QVBoxLayout(self)
        self.pages = QStackedWidget()
        for tab, title, text in steps():
            w = QWidget()
            wl = QVBoxLayout(w)
            t = QLabel(title)
            t.setStyleSheet("font-weight: 600; font-size: 13pt")
            body = QLabel(text)
            body.setWordWrap(True)
            wl.addWidget(t)
            wl.addWidget(body)
            wl.addStretch(1)
            self.pages.addWidget(w)
        lay.addWidget(self.pages, 1)
        row = QHBoxLayout()
        self.back = QPushButton("Back")
        self.go = QPushButton("Show me this page")
        self.next = QPushButton("Next")
        self.never = QPushButton("Do not show again")
        for b in (self.never, self.back, self.go, self.next):
            row.addWidget(b)
        lay.addLayout(row)
        self.back.clicked.connect(lambda: self._step(-1))
        self.next.clicked.connect(lambda: self._step(1))
        self.go.clicked.connect(self._go)
        self.never.clicked.connect(self._never)
        self._step(0)

    def _step(self, k):
        i = max(0, min(len(steps()) - 1, self.pages.currentIndex() + k))
        self.pages.setCurrentIndex(i)
        self.back.setEnabled(i > 0)
        self.next.setText("Finish" if i == len(steps()) - 1 else "Next")
        self.go.setEnabled(steps()[i][0] is not None and self.main.project is not None)
        if k > 0 and i == len(steps()) - 1 and self.next.text() == "Finish" and getattr(self, "_at_end", False):
            self.close()
        self._at_end = i == len(steps()) - 1

    def _go(self):
        tab = steps()[self.pages.currentIndex()][0]
        if tab is not None and self.main.project is not None:
            self.main.stack.setCurrentIndex(1)
            self.main.tabs.setCurrentIndex(tab)

    def _never(self):
        QSettings("CatalogueWorkbench", "CatalogueWorkbench").setValue("walkthrough_done", True)
        self.close()


def first_run(window):
    """Offer the walkthrough the first time the application opens."""
    if not QSettings("CatalogueWorkbench", "CatalogueWorkbench").value("walkthrough_done", False, type=bool):
        window.walkthrough = Walkthrough(window)
        window.walkthrough.show()
        QSettings("CatalogueWorkbench", "CatalogueWorkbench").setValue("walkthrough_done", True)
