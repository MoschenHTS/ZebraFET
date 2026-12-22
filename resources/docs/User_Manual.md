<!--
ZebraFET User Guide — source document.
The About dialog serves this file and the PDF beside it from the same tab, so
regenerate the PDF after every edit.
-->

# ZebraFET User Guide

**Software version 2.4.0 — guideline: OECD Test Guideline 236 (2025 edition)**

This guide takes you from installing ZebraFET to a finished Word report for a
Fish Embryo Acute Toxicity (FET) test. Each section covers one stage of the work
and introduces the parts of the software you need at that point. The stages in
sections 5 to 9 map one-to-one onto the entries in the **Go** menu.

The software records observations and computes endpoints. It does not replace
the guideline: read OECD TG 236 itself for the biological requirements. The full
text is available from **Help > OECD TG 236**.

## The whole path in one page

| Step | What you do | Section |
|---|---|---|
| 1 | Install ZebraFET and start it | 1, 2 |
| 2 | Create the project: substance, concentrations, replicates, plates | 5 |
| 3 | Assign every group to wells and save the layout | 6 |
| 4 | Each day: score the wells, record water quality, finalize the day | 7 |
| 5 | Optional: attach photographs | 8 |
| 6 | Complete **Edit > Project Settings** so the report's methods are complete | 9 |
| 7 | Run the analysis on the last day and check the validity banner | 9 |
| 8 | Export the Word report | 10 |
| 9 | Back up the project as a `.zfet` archive | 11 |

If you would rather see the whole path on real data first, section 3 opens a
finished example.

---

## 1. Installing ZebraFET

### What you need

| Platform | Minimum | Notes |
|---|---|---|
| macOS | 13 (Ventura) | Apple Silicon only for the installer |
| Windows | 10 version 1809 (build 17763), 64-bit | |
| Linux | glibc 2.35 — Ubuntu 22.04+, Debian 12+, RHEL 9+, Fedora 36+ | x86_64 |

Any computer that meets the floor for its system will do. The confidence interval
of the LC50 is bootstrapped, so a full analysis takes several seconds rather than
being instantaneous.

An Intel Mac, or any system below these floors, can run ZebraFET from source
(see the end of this section).

### Download

Installers are on the project's GitHub **Releases** page,
`https://github.com/MoschenHTS/ZebraFET/releases`. Download the file for your
system:

| System | File |
|---|---|
| macOS | `ZebraFET-macOS.pkg` |
| Windows | `ZebraFET-setup.exe` |
| Linux | `ZebraFET-x86_64.AppImage` |

No Python or other software is needed.

### The installers are not code-signed

ZebraFET is released without an Apple Developer or Windows code-signing
certificate, so each system warns you the first time. This is expected. The
installers are built in the open from the tagged source by GitHub Actions.

**macOS.** Right-click the `.pkg` and choose **Open**; double-clicking gives no
way past the warning. If the system still refuses, remove the quarantine flag in
Terminal:

```
xattr -dr com.apple.quarantine /path/to/ZebraFET-macOS.pkg
```

The installer places `ZebraFET.app` in **Applications**.

**Windows.** SmartScreen may show "Windows protected your PC". Choose **More
info**, then **Run anyway**. Some antivirus products flag programs built with
PyInstaller as a false positive. The installer adds a Start menu entry, offers a
desktop shortcut, and registers the `.zfet` file type so that double-clicking a
project archive opens it in ZebraFET. By default it installs for the current user
only, which needs no administrator rights.

**Linux.** The AppImage needs no installation. Make it executable and run it:

```
chmod +x ZebraFET-x86_64.AppImage
./ZebraFET-x86_64.AppImage
```

### Running from source

For a system the installers do not cover, or to work on the code, you need
Python 3.10 or later:

```
git clone https://github.com/MoschenHTS/ZebraFET.git
cd ZebraFET
pip install -r requirements.txt
python main.py
```

### Updating

A few seconds after it starts, ZebraFET asks GitHub whether a newer release
exists. The request carries only the program's name and version, and if the
computer is offline nothing happens. When there is a newer version, an **Update
Available** window shows what changed. **Update Now** opens the download page in
your browser; download and run the new installer over the old one. Your projects
and settings are kept, because they live in your data folder rather than in the
application. **Not Now** asks again at the next launch, and **Skip This Update**
stops the reminder for that release.

---

## 2. First launch

The first launch opens a short setup wizard with four pages:

1. **Welcome** — what the wizard will do.
2. **License Agreement** — the GNU General Public License v3.0. Tick **I have read
   and accept the terms of this license** to continue.
3. **Data Directory** — where ZebraFET keeps your work. The suggested folder is
   `ZebraFET` inside **Documents** on Windows and Linux, and inside
   `Library/Application Support` on macOS. Press **Browse…** to choose another
   place, for instance a folder your institution backs up. The wizard warns if the
   parent folder does not exist.
4. **Setup Complete** — a summary of what was saved.

Your work lives under the data folder:

- `projects/` — one subfolder per project, each holding the project database,
  its photographs and the reports you generate. This is the folder to back up.
- `registry.db` — the index behind the Projects Hub. It is rebuilt from the
  project folders, so losing it costs you nothing but the recent list.

You can move the data folder later from **File > Change Data Folder**. The new
folder is used from the next launch. Existing projects are not moved; they stay
where they are until you import them or move them yourself.

The diagnostic log, `zebrafet.log`, is kept separately in the location your
operating system reserves for application data, so it survives a change of data
folder. **Help > Open Log Folder** reveals it. You rarely need it, but it is the
first thing to send when you report a problem.

### Finding your way around

ZebraFET opens on the **Projects Hub**. Once a project is open, a sidebar on the
left carries the stages of the work in the order you use them:

| Sidebar entry | Use it to |
|---|---|
| Projects Hub | Return to the list of projects |
| Concentration Plan | Review the groups; record measured concentrations |
| Plate Layout | Assign groups to wells |
| Experiment View | Score the wells each day |
| Photo Documentation | Attach photographs |
| Results and Analysis | Analyse, view figures, export |

Icons at the foot of the sidebar give quick access to exporting the project as an
archive, the project settings, the theme and the About window. The stage entries
are also in the **Go** menu, with the shortcuts Ctrl+1 to Ctrl+6 (section 12). The other menus are **File** (projects, import, export, data
folder), **Edit** (undo, copy figure, project settings), **Analysis**
(recalculate, LC50 time-series), **View** (light and dark theme, collapse the
sidebar) and **Help** (this guide, the guideline, licenses, the log folder). The
theme you choose is remembered.

---

## 3. Try the example project

The repository's `examples` folder holds `CeO2-Gd.zfet`, a complete 96 h test of
gadolinium-doped cerium oxide nanoparticles at six concentrations and a negative
control, 60 embryos per group. Download it from
`https://github.com/MoschenHTS/ZebraFET/tree/main/examples`.

1. On the Projects Hub choose **Import Project** (or **File > Import > Project
   Archive (.zfet)…**) and select the file. You can also drag the file onto the
   Hub window.
2. The project opens. Go to **Results and Analysis**, set the analysis day to
   **Day 4**, and press **Recalculate**.
3. You should obtain an LC50 of 65.52 mg/L (95% interval 56.92–74.98), a
   two-parameter logistic model, and a NOEC and LOEC of 39.8 and 100 mg/L.
4. Export a Word report (section 10) to see what the finished document looks like.

If your numbers match, the installation is working. Delete the example from the
Hub (right-click the card, **Delete Project**) when you are done.

---

## 4. The Projects Hub

The hub lists your projects as cards. The search box above them narrows the list
by name, researcher or substance, and **Sort by** orders it by last modified,
name, start date or progress; the sort you pick is remembered.

- Click a card to open the project.
- **Create New Project** starts a new one (also **File > New Project**, Ctrl+N).
- **Import Project** opens a `.zfet` archive; dropping a project folder or a
  `.zfet` file onto the window does the same.
- Right-click a card for **Open Project Folder** (shows the files), **Rename
  Project**, **Export Project…** and **Delete Project**. Deleting removes the
  folder and everything in it, after a confirmation, and cannot be undone.
- A project whose folder has been moved or renamed appears greyed as "Folder not
  found". Click it (or right-click > **Locate Folder…**) and choose the folder that
  holds the project; the folder must contain a database named after itself, such
  as `MyProject/MyProject.db`. **Remove from List** drops the entry without
  touching any files.

---

## 5. Planning the test

Choose **Create New Project**. The page has the project description on the left
and the concentration plan on the right.

### Identify the experiment

Fill in the project name, the main researcher, the test substance and the unit
its concentrations are expressed in (mg/L, µM, and so on). The name, researcher
and substance are required. The project name becomes the project's folder name, so
it must contain letters or digits and cannot end with a dot or a space. Always
enter the unit as well: it labels every axis, table and endpoint from this point
on, and the form does not insist on it.

Set the **number of days** the test runs. OECD TG 236 specifies 96 h, which is
four days of observations. The start date is set to the day you create the
project; change it later in **Edit > Project Settings** if the test began on
another day.

Three collapsible panels, **Substance Details**, **Water Quality & Conditions**
and **Test Organisms**, hold the information the report's Materials and Methods
section draws on: CAS number, molar mass, purity, dilution water, hardness, pH,
temperature, photoperiod, species and strain. None of it is required to proceed,
and all of it can be added later (section 9), but a report is only as complete as
the record behind it.

### Define the concentration groups

Set how many groups of each kind the test uses:

| Group | Purpose |
|---|---|
| Negative control | Dilution water only. Required — TG 236 validity is judged against it. |
| Concentration | The test substance dilution series. |
| Solvent control | Required whenever a carrier solvent is used. |
| Positive control | 4 mg/L 3,4-dichloroaniline, run at least twice a year. |

The concentration plan table grows as you change these counts. Each row carries:

| Column | Meaning |
|---|---|
| ID | The group's name on plates and in the report. Co1 for controls and C1, C2… for concentrations by default; every ID must be unique. |
| Type | Set by the group counts above. |
| Conc. | The nominal concentration, in the project's unit. |
| Wells/Rep | Wells in one replicate of this group. |
| Per Plate | Tick to place the group's wells once on every plate instead of once per replicate — for example a control that must appear on each plate. |
| Color | Identifies the group on the plate; click to change it. |

To build a dilution series, enter the highest concentration and a dilution factor
in **Serial Dilution Calculator**, then press **Generate Series**. The table
fills from the top concentration downward. TG 236 asks for a geometric series with
a separation factor no greater than 2.2; the software does not enforce this, so
check the spacing the generator produced. You can also type any concentration
directly into the table.

### Plates, replicates and embryos

**Project Requirements** holds the rest of the design:

- **Plate Format** — 96-, 48-, 24-, 12- or 6-well plates. Choose the one you
  actually use, because the layout grid follows it.
- **Replicates per Group** — how many times each group is repeated. A group's
  total is its **Wells/Rep** times the replicates: 20 wells and 3 replicates give
  60 embryos. TG 236 requires 20 embryos per test concentration and 20 in the
  control.
- **Number of Plates** — the plates the plan will be spread over. The field shows
  the minimum the plan needs, and a badge beside it reads **✓ OK** or **LOW (Min:
  N)** as you type.

**Total Embryos** shows how many embryos the plan needs. Order and rear enough
embryos before the test starts.

Press **Create Project**. The software checks the form, and tells you what is
missing or wrong: an empty required field, a repeated or blank group ID, or
"per plate" groups that alone fill a whole plate. If a project of the same name
already exists it asks before overwriting it; unless you mean to replace that
project, answer No and choose another name. The project folder and its database
are then created, and the software moves on to the plate layout.

### Recording measured concentrations

If you measure the exposure concentrations analytically, record them after the
project exists. Open **Go > Concentration Plan**, enter each measured value in the
**Measured** column and press **Save Changes**.

- Only substance groups take a value; a blank cell means not measured, and the
  cells of the controls are disabled.
- **Deviation (%)** shows the difference from nominal, (measured − nominal) /
  nominal.
- The **Estimate endpoints on** selector above the table chooses which values the
  curves, LC50, NOEC and LOEC are estimated on: nominal, or measured where
  recorded. The default is nominal.
- A group without a measurement keeps its nominal value, and so does a group whose
  measured value is zero, which a log-scale curve cannot place; that row reads
  "not used (zero)". The note under the selector states how many groups use a
  measured value.
- The report lists both values for every group and states which were used.

> The concentration plan stays editable after creation, from the Concentration
> Plan screen. Changing it rebuilds the plate layout and the daily scoring
> sheets, so make structural changes before you start scoring. Recording
> measured values does not change the layout.

---

## 6. Laying out the plates

**Go > Plate Layout** assigns each concentration group to physical wells. The
plate grid matches the format chosen at creation.

Working method:

1. Click a group under **Select Concentration**. It becomes the active brush.
2. Click a well to assign it, or drag across the grid to assign a run of wells.
   Dragging on empty space draws a rectangular selection and assigns everything
   inside it.
3. **Unassign Well** turns the brush into an eraser. **Clear Plate** empties the
   plate you are on.
4. Use the plate tabs to move between plates. **Duplicate Plate** copies the
   current layout onto the next plate, which is the fastest way to lay out
   replicate plates.

The **Well Assignment Counters** panel shows assigned wells against planned wells
for every group. The layout is complete when each counter reads its target.

Press **Save Layout** to commit. The status bar confirms how many wells were
written. Until you save, the layout exists only on screen.

Layout changes are undoable: **Edit > Undo** (Ctrl+Z) reverses a plate clear,
duplicate, or assignment.

Mirror this layout on the real plates, or print it from the report's plate-layout
appendix, so that the wells you score are the wells the software expects.

---

## 7. Scoring each day

**Go > Experiment View** is where the daily observations are recorded. It has a
tab per day, and within a day a tab per plate. A finalized day is marked
"(Completed)" and opens read-only.

### Recording a well

Click a well in the grid. The editor on the right shows its current record.
Assign one of the five statuses:

| Key | Status | Meaning |
|---|---|---|
| 1 | Live Embryo | Alive, not yet hatched. |
| 2 | Dead Embryo | Dead before hatching. |
| 3 | Live Hatched | Alive and hatched. |
| 4 | Dead Hatched | Dead after hatching. |
| 5 | Absent | No embryo present. By default the well takes the commonest state of its group on that day (ties go to the live state); the **Absent wells** option in the Results tab can instead exclude it or count it as alive or dead. |

Arrow keys move between wells, so a plate can be scored without touching the
mouse: press the number, press the arrow, repeat.

**Dead Embryo** and **Dead Hatched** reveal the four lethal endpoints of TG 236 —
coagulation of the embryo, lack of somite formation, non-detachment of the tail
and lack of heartbeat. Record every one you observed; the report tabulates them
separately.

For any live embryo, record the sublethal observations that apply. The nine
morphological endpoints are offered as checkboxes:

- Yolk sac oedema
- Pericardial oedema
- Spinal curvature (scoliosis)
- Tail malformation
- Head / jaw malformation
- Fin malformation or absence
- Pigmentation abnormalities
- Uninflated swim bladder
- Developmental delay

To record something the list does not cover, type it into the box under the
checkboxes and press **+ Add**. The condition is remembered on this computer, so
it is offered on every well and in every project from then on, and it is analysed
like the nine standard endpoints. Names cannot contain a comma, and a name that
matches an existing one in a different letter case reuses the existing spelling.

In a project created with version 2.3.0 or later, a well's sublethal conditions
carry forward to the following days until you change them, as the status does.
Untick a condition on the day it no longer applies. Projects created with earlier
versions do not carry conditions forward.

The notes field takes free text for anything the checkboxes do not cover; notes
appear in the report's raw-data table.

A well whose status contradicts the day before (a dead embryo recorded as alive)
shows a warning triangle as soon as the entry is saved; it clears when either day
is corrected.

Every edit is written to the project database as you make it. There is no unsaved
state to lose.

### You do not have to touch every well

A well you leave alone keeps the state of the day before: when the day is
finalized it is written as a row copied from the previous day. So on days 2 to 4
you only need to record what changed — new deaths, hatching, new malformations,
an embryo that has gone missing. On day 1 every well starts as a live embryo, so
record the ones that are not, and look at every well once so that none is passed
over by mistake.

If an embryo cannot be found or assessed, mark the well **Absent** rather than
leaving it as live; absence stays in force on later days. Section 9 explains how
absent wells enter the numbers.

### Water quality

The **Water Quality** button on each day records the physicochemical
measurements TG 236 asks you to monitor: temperature, dissolved oxygen, pH and
conductivity. These appear in the report's monitoring table. Leaving every field
blank clears the day rather than storing an empty row.

### Closing the day

**Review Day's Summary** shows what changed since the previous day — a check on
transcription before you commit. For day 1 it lists every well that is not a
plain live embryo.

**Finalize Day** locks the day and carries irreversible states forward:
an embryo dead on day 2 is dead on days 3 and 4, and hatching does not reverse.
Days must be finalized in order — the button is disabled until the day before is
finalized — and the software will not finalize a day whose records contradict the
day before it: a well that was dead, or absent, and is now recorded alive. Correct
the inconsistencies it lists, then finalize. A confirmation tells you the day is
final and that photographs can now be added.

**Reopen Day for Editing** unlocks a finalized day. Because later days were
filled from this one, reopening a day also reopens every finalized day after it;
the confirmation names them. Wells you never opened keep following the day before,
wells you scored by hand stay as you entered them, and a change you make on the
reopened day carries into the later days.

Finalize each day when it is fully scored. The analysis counts a well that has no
record on a finalized day as an unchanged live embryo, but on a day that is still
open it leaves such a well out, so analyses of open days understate the number of
embryos.

---

## 8. Documenting with photographs

**Go > Photo Documentation** has a tab per day. It proposes what is worth
photographing on that day, based on what you scored. Suggestions come in three
kinds:

- **Malformation** — wells showing a recorded sublethal endpoint.
- **Representative Status** — a well typical of its concentration group.
- **Significant Status** — a status that appears in a notable share of a group.

Select a suggestion, then a well within it, and attach photographs in any of
three ways: press **Attach Photo…**, double-click the well's row, or drop image
files onto the well's row in the table. PNG, JPEG and TIFF files are accepted, several at a
time. The files are copied into the project folder, so the project stays
self-contained and can be moved or exported without breaking the links.
Thumbnails appear in the gallery below; right-click one and choose **Remove
Photo** to delete it, which also deletes the copied file.

Photographs reach the report through the **Appendix: photographic
documentation** section.

---

## 9. Analyzing the results

Before you analyse, finish the record the report will draw on.

**Complete the project settings.** **Edit > Project Settings** holds everything
about the test that is not an observation: project information, substance
parameters (CAS number, purity, supplier, solvent), water quality and test
conditions (water type, pH, hardness, temperature, photoperiod, the acceptable
control mortality, the batch fertilization rate), test organisms (species,
strain, source), methodology (static, semi-static or flow-through; stock solution
preparation; embryo selection criteria) and free **Notes for Report**. These
fields fill the Materials and Methods section; a field left blank appears in the
report as “[Not specified]”, so fill in everything that applies before you export.
(The batch fertilization rate is the one exception: it is left out when blank.)
Press **Save** to keep the changes.

**Finalize every day** you want the analysis to use.

### Running the analysis

**Go > Results and Analysis** computes the endpoints. The analysis runs by itself
when you open the page after the data have changed, and again whenever you change
the analysis day or any option below. **Recalculate** (also **Analysis >
Recalculate**, F5) runs it on demand. The analysis runs off the interface thread;
the controls re-enable when it finishes. Choose the analysis day — normally the
last. Your choices on this page are saved with the project.

### What the software checks first

A red **TEST INVALID** banner appears when an assessed validity criterion of
TG 236 fails: control mortality above the acceptable threshold set in project
settings (10% by default), or, on the final day, control hatching below 80%.
The banner carries the same criteria the report's validity section applies, so
what you see on screen is what the report will say. A failed criterion does not
stop the analysis — the numbers are still computed — but the test does not meet
the guideline.

### Fitting options

The defaults suit a standard test. Change them only for a reason you can state in
the report.

- **Model** — auto-selection by AICc (the default), or a fixed 4PL (all free),
  3PL (bottom or top fixed) or 2PL (both fixed) log-logistic fit. A fixed
  asymptote is set with the **Bottom** and **Top** boxes that appear beside the
  list.
- **Abbott's correction** — corrects mortality for control response. When it
  applies, the summary table gains an Abbott-corrected column.
- **Reference control** — whether the reference is the pooled controls, the
  negative control alone, or the solvent control alone. The same reference is
  used for the validity verdict and for the NOEC, so the two cannot disagree.
  Options for a control the project does not have are disabled.
- **NOEC correction** — the multiplicity adjustment applied to the pairwise
  comparisons behind NOEC and LOEC: Holm (the default) or Bonferroni.
- **Absent wells** — how a well recorded as absent enters the analysis:
  majority (the default), exclude, count as alive or count as dead. The last two
  bracket the other choices, so running both shows how far absent wells could move
  the endpoints.

### What you get

The summary table gives, per group: the wells assigned, the embryos actually
scored, deaths, mortality, hatching and malformation rates. Both denominators
are shown because they differ whenever a well was empty — the scored count is
the denominator behind every percentage.

Ten endpoints are reported:

| Endpoint | Note |
|---|---|
| Model | The curve selected or fixed. |
| LC50 | From the fitted curve, with confidence interval. |
| LC50 (Spearman-Kärber) | Trimmed non-parametric estimate, independent of the fit. |
| Slope | Hill slope of the fitted curve. |
| R² | Fit quality. |
| NOEC | Highest concentration not differing from control. |
| LOEC | Lowest concentration differing from control. |
| Trend (Cochran-Armitage) | Test for a monotone dose-response. |
| Sublethal LOEC | Lowest concentration with a raised rate of ≥1 abnormality. |
| Teratogenic Index | LC50/EC50 — separation of lethal from sublethal effect. |

Six figures are available as tabs: Mortality Dose-Response, LC50 Time-Series,
Mortality Time-Course, Fate Composition, Hatching Rate and Malformation Profile.
**LC50 Time-Series** fits the LC50 at every daily timepoint and is computed on
demand, with the **LC50 Time-Series** button or **Analysis > LC50 Time-Series**;
it takes about as long as one analysis per day. Compute it before you export if
you want that section in the report.

Any group that cannot be evaluated — no scored embryos — is named below the
table rather than silently dropped.

### Where the numbers come from

Two further tabs show how the observations became the numbers.

- **Data Handling** counts, per group, the wells assigned, entered by the operator,
  carried forward, without a row, absent, imputed, excluded, and finally scored.
  It opens on the analysed day; choose **All days** to see every day. Hold the
  pointer over a column heading for its definition. A notice appears under the
  endpoints whenever absent wells were imputed or excluded on the analysed day,
  or wells have no observation: on a finalized day such a well counts as alive,
  on an open day it is left out.
- **Plates** gives the deaths per plate within each group and a permutation test
  of whether the plates agree. It is a check and changes no estimate.

Selecting either tab gives the panel more room, because both are wide tables.

### Reading a flagged result

An LC50, or a limit of its interval, that falls outside the concentrations tested
is marked as an extrapolation: the LC50 label carries a warning, and in the
time-series an open marker, a dotted line at the limit crossed and a note in the
report identify the day. The malformation EC50 and the teratogenic index carry the
same warning, since the index is only as reliable as the two concentrations it
divides. State such a value as an estimate beyond the tested range, or repeat the
test with a wider series.

Sometimes no LC50 can be given. **Not reached** means the fitted curve never
crosses 50% mortality within the concentrations tested. **No mortality observed**
means the LC50 lies above the highest concentration tested, and **100% mortality at
all concentrations** that it lies below the lowest. None of these is a number to
report as an LC50: state the limit, and repeat the test with a wider series if you
need a value.

---

## 10. Producing the report

The Word report is built from what the Results page holds at that moment, so set
the page up first.

### Before you export

1. Every day of the test is finalized, and the project settings are complete
   (section 9).
2. On **Results and Analysis**, the analysis day is the one you want to report —
   normally the last — and the model, reference control, NOEC correction and
   absent-well choices are the ones you will describe. Wait for the calculation
   to finish; the controls are locked while it runs.
3. If you want the LC50 over time, press **LC50 Time-Series** and let it finish.
4. If you record measured concentrations, they are entered and the **Estimate
   endpoints on** selector is set as you intend (section 5).
5. Water quality is recorded on each day, and photographs are attached, if the
   report should include them.
6. Read the **TEST INVALID** banner, if any. The report states the verdict
   either way.

### Generating it

Choose **File > Export > Word Report…**, or press **Export Results** on the
Results page and then **Generate Full Report (DOCX)**.

1. The **Report Contents** window lists the optional sections, all ticked the
   first time. Untick what you do not want, then press **Generate**. Your
   selection is remembered for the next report. The test validity assessment, the
   lethal endpoint results and the references are always included.
2. Choose where to save. The suggested place is the project's `reports` folder,
   named `FET_Report_<project>_<date>.docx`.
3. A message confirms the path when the report is written. If it fails, the
   message says so; **Help > Open Log Folder** has the detail.

The optional sections are:

| Section | Contents |
|---|---|
| Materials and Methods | Substance, organism, test conditions, design and exposure, endpoints assessed, statistical methods and validity criteria, drawn from the project settings and the concentration plan |
| LC50 time-series | LC50 at each daily timepoint (only if you computed it) |
| Mortality time-course | Cumulative mortality by group over the test |
| Fate composition | Live, dead and hatched fractions |
| Sublethal endpoint analysis | Per-endpoint tests, sublethal NOEC/LOEC, effect sizes |
| Hatching rate | Hatching by group |
| Malformation profile | Malformation rates by group |
| Appendix: plate layout | The well assignment map of every plate |
| Appendix: raw observational data | Every well observation (see below) |
| Appendix: malformation frequency | Frequency of each endpoint per group, among survivors |
| Appendix: photographic documentation | The attached photographs |

The sections that are always present cover test validity against TG 236, the wells
that entered the analysis (assigned, entered, carried forward, absent, scored),
the replicate-plate check, the lethal effects with the LC50, NOEC and LOEC, the
curve-fitting details and the references. When measured concentrations were
recorded, the report says which basis the endpoints rest on and tabulates nominal
against measured values.

When the raw-data appendix is included, the full table is written as a CSV file
beside the report, named like it with `_RawData.csv`, and the appendix refers to
it. Keep the two together.

### After you export

The report is an ordinary `.docx`: open it in Word or LibreOffice to add a cover
page, adjust wording or format it for the journal or laboratory. ZebraFET does not
read it back, so make changes to the data in ZebraFET and generate the report
again; do not edit numbers in the document by hand. The report cites
ZebraFET and the methods it used in its reference list; keep those references.

---

## 11. Other exports, backup and sharing

### Exports

Everything below is on the **File > Export** menu, and the figures also have
buttons above the plot area. Each acts on the analysis the Results page shows.

- **Analysis Tables (Excel + CSV)** — a folder of the computed results:
  per-group summary, endpoints, sublethal tests and effect sizes, the data
  handling counts, the concentrations used and the replicate-plate check. It holds
  one Excel workbook (one sheet per table), which opens correctly whatever your
  regional number format, and the same tables as CSV files for a statistics
  package.
- **Raw Data (Excel or CSV)** — one row per well observation, as a workbook or a
  CSV; choose the type in the save dialog. This is the input to the analysis, not
  its output, and is the right export for reanalysis elsewhere. A well's
  sublethal conditions are listed in one cell, separated by semicolons.
- **Current Figure** — the visible figure as PNG, SVG or PDF at 600 dpi.
  **Edit > Copy Figure** puts the same image on the clipboard. Use **Copy Figure**
  and **Export Figure** below the plot for the same thing.

### Backing up and moving a project

- **Project Archive (.zfet)** (File > Export, or **Export Project…** on a hub
  card) packs the whole project, photographs included, as one file for sharing or
  archiving.
- **File > Import > Project Archive (.zfet)…**, or **Import Project** on the Hub,
  opens one on another machine. The project is unpacked into your data folder. If
  a project of the same name is already there the import stops with a message and
  changes nothing; rename one of them first.
- On Windows and macOS, double-clicking a `.zfet` file starts ZebraFET and imports
  it.
- To back up without an archive, copy the project's folder out of
  `projects/`. Press **File > Save to Disk** (Ctrl+S) first so that the database
  file on disk is fully up to date.

Back up the project when the last day is finalized and again when the report is
done. A project that is the basis of a publication is worth keeping as an archive
with the report and the data.

---

## 12. Keyboard reference

ZebraFET uses each platform's standard sequences, so a few differ between
Windows, Linux and macOS. The menus always show the sequence in force on the
machine you are running; where the table below gives two, the second is macOS.
On macOS, read Ctrl as Command throughout.

| Shortcut | Action |
|---|---|
| Ctrl+N | New project |
| Ctrl+O | Open project |
| Ctrl+W | Close project, return to the Hub |
| Ctrl+S | Flush the database to disk |
| Ctrl+Z | Undo |
| Ctrl+Y / Cmd+Shift+Z | Redo |
| Ctrl+1 … Ctrl+6 | Jump to a stage: Hub, Concentration Plan, Plate Layout, Experiment View, Photo Documentation, Results |
| F5 / Cmd+R | Recalculate the analysis |
| F1 / Cmd+? | This guide |
| Cmd+, | Project settings (macOS; use the Edit menu elsewhere) |
| 1 … 5 | Set the selected well's status |
| Arrow keys | Move between wells |

**About Ctrl+S.** Edits are committed as you make them, so there is no unsaved
work. What Ctrl+S does is flush the database's write-ahead log, leaving the
`.db` file on disk fully up to date. Use it before copying or backing up a
project folder. If the flush fails, the software says so — it will not report a
save it did not perform.

---

## 13. When something goes wrong

| What you see | What to do |
|---|---|
| The system refuses to open the installer | Expected for an unsigned program; follow the steps in section 1 for your system. |
| A project card is greyed "Folder not found" | The folder was moved or renamed. Click the card and **Locate Folder…**, or **Remove from List** if it is gone. |
| **Finalize Day** is disabled | The day before is not finalized; finalize days in order. |
| **Finalize Day** lists inconsistencies | A well that was dead or absent the day before is recorded alive. Correct it, or reopen the earlier day that is wrong. |
| A wrong entry on a finalized day | **Reopen Day for Editing**, correct it, finalize again. Later days are reopened with it. |
| The results say "No data recorded… Press 'Recalculate' to begin" | The chosen day has no observations, or nothing has been calculated yet. Choose the right day and press **Recalculate**. |
| **TEST INVALID** | A TG 236 criterion failed (control mortality too high, or control hatching below 80% on the last day). The numbers are computed, but the test does not meet the guideline; the report says so. |
| No LC50 is given ("Not reached", "No mortality observed", "100% mortality at all concentrations") | See section 9. The effect does not straddle 50% within the concentrations tested. |
| A group is named as excluded from the statistics | It had no scored embryos on the analysed day. Check the day is finalized and the wells were recorded. |
| The LC50 time-series section is missing from the report | The series was not computed. Press **LC50 Time-Series**, wait, and export again. |
| A report fails to write | The message gives the reason. Common causes are a file of the same name still open in Word, or a folder you cannot write to: close it and save again, or choose another folder. **Help > Open Log Folder** has the detail. |
| An import stops with "Project Already Exists" | A project of that name is in your data folder. Rename one of them. |
| Something else | **Help > Open Log Folder**, then report the problem with `zebrafet.log` on the project's GitHub Issues page. |

---

## 14. Where things are

| Item | Location |
|---|---|
| Projects | The data folder chosen in setup, under `projects/` |
| Reports | The project's own `reports` folder, unless you chose another |
| Photographs | Inside the project folder |
| Log file | **Help > Open Log Folder** (`zebrafet.log`) |
| Data folder | Shown in the setup summary; change from **File > Change Data Folder** |
| This guide | **Help > User Guide**, also as a PDF beside it |
| OECD TG 236 | **Help > OECD TG 236** |
| Licenses | **Help > Licenses** |
| Statistical methods | `docs/statistics.md` in the repository |
| Help and bug reports | GitHub Issues: `https://github.com/MoschenHTS/ZebraFET/issues` |

---

## 15. Citing ZebraFET

ZebraFET is released under the GNU General Public License v3.0. Each release is
archived with a DOI; the **About** tab carries the DOI and the repository
address for the version you are running. If you publish results obtained with
ZebraFET, cite it, and give the version number: the report states it.
