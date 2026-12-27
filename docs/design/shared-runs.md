# Shared runs: one file another person can open, run and change (Dec 26, 2026)

Status: a first version is built (`share.py`, `reweather.py`; `basinledger export`, `open`, `verify`, `weather`). The
file's name and layout can still change: nothing has been released with it. [A] marks an assumption.

## The problem

A coupled run is spread over a config, several models' folders, maps, water users' tables, weather in more than one
form, the study's own code and programs installed in different ways. Handed to somebody else it breaks in known ways:

1. **Paths.** The config, and the models' own files, name places on the first person's machine.
2. **Code.** A study's Python builds the groundwater model when a run starts, from data nobody else has.
3. **Programs.** HEC-HMS, HEC-RAS, SWAT+, SWMM and MODFLOW 6 each come separately, in versions that matter.
4. **No way to tell.** The receiver's run finishes, and nobody knows if its numbers are the sender's.
5. **Weather.** The commonest change to a shared run is its weather. Each model reads it its own way, so it is easy to
   change one and leave the rest on the old series with no sign of it.
6. **What goes along unseen.** Folder names, user names and notes in files nobody has opened for years.

## What others do

| | What it settles | What it leaves |
|---|---|---|
| [SSP](https://ssp-standard.org/docs/2.0) (Modelica Association; systems of FMUs) | a zip with one file for the system's structure, its parts and parameters beside it | the parts are FMUs; hydrology's models aren't |
| [COMBINE archive](https://pmc.ncbi.nlm.nih.gov/articles/PMC4272562/) (systems biology) | a zip with a manifest naming every file and its format | says what is inside, not whether it runs |
| [HydroShare](https://help.hydroshare.org/hydroshare-resources/content-types/model-instance) | the program apart from the model instance; downloads as BagIt | one model at a time; no links between models |
| [USGS groundwater model archives](https://water.usgs.gov/ogw/policy/gw-model/modelers-setup.html) (that policy has since been rescinded) | a set layout, a readme with how to run it, and a reviewer who runs it | done by hand |
| [eWaterCycle](https://ewatercycle.readthedocs.io/en/1.4.0/examples/generate_forcing.html) | forcing made for each model from one source by a recipe | each model's forcing on its own, not a coupled run's |

This takes the zip and manifest from the first two, the program kept apart from HydroShare, and the reviewer who runs it
from USGS, done by the tool each time. A search of a few hours, not a systematic review [A].

## The design

**A shared run is a folder; the file is that folder zipped.** A folder works with git, a shared drive or a data
repository, and can be read with no tool at all. The file ends in `.bl` (`.basin` is HEC-HMS's).

```
run.toml            the config: comments kept, every path inside the folder
models/             each model's own files, as that model keeps them
weather/  users/  data/
expected/           the run's first days, from the machine it was made on
basinledger.json    every file's size and SHA-256; programs and versions; what was built; the proof
README.md           what it is and how to run it
```

**Models stay in their own formats.** A receiver opens `models/modflow6` in FloPy or ModelMuse and `models/hecras` in
HEC-RAS. No new model format is invented; the new part is the manifest and the proof.

**The copy is proved before it is written.** `export` runs the first days (10 unless told) of the original and of the
copy, from different folders, and writes the file only if the ledgers and series are the same to the bit. The listing
can miss a file. The proof can't, except where the copy still reads the original by a full path; `review` looks for
those, and a test on another machine is the real check. The same days travel in `expected/`, and `verify` runs them on
the receiver's machine: identical, close (each column within 1e-4 of its largest value [A], another platform's
arithmetic) or different, with the column that differs most. A difference of 1e-12 or less in the column's own unit is
rounding whatever its share [A], and 1e-9 or less in a balance's closure share [A]: those columns are zero but for
rounding, so a share of their largest value says nothing. A concentration's difference is never set aside this way.

**It is checked across machines.** On every pull request, Linux, macOS and Windows each make the same 11 runs and open
all three sets (`tools/share_check.py`, `.github/workflows/shared.yml`), held to 1e-6, tighter than `verify`'s own
tolerance. Files made on Linux and Windows and run on a Mac agreed within 6.5e-8 over 30 days (Dec 26, 2026). These are
small models. A large one with an iterating solver can be further apart, which is why `verify` allows more.

**A built model travels built.** With `[modflow6] builder`, the file holds the model the builder made for the run's
whole period. The receiver needs neither the code nor its data. The manifest keeps the builder's name and hash.

**Opening runs nothing.** Every file is checked against the manifest before the folder appears. Files that would land
outside it, files the manifest doesn't list and configs naming a program to run are refused. Python the run needs (a
study's own rules) stays in the file until the receiver asks for it with `--with-code`.

**Programs are named, not included.** They are large, differ by platform and have their own terms. `open` says which are
missing or differ in version.

**One command changes the weather, for every model or none.** `weather run.toml` lists each place weather comes in, its
days and its means over the run. `weather run.toml --use <folder>` says what they would be on other weather, and with
`--out <new.toml>` writes a second config on it. The new series are hourly for `[forcing]` places (HEC-HMS, HEC-RAS,
SWMM, users) and daily for SWAT+, whose gages take the nearest station where the columns are stations. It refuses if
any model would stay on the old weather, if a series doesn't cover the run or if it lacks a variable the old one had.
The new config has no calibration record, because a calibration is to the weather it was made on.

## Checked

- Every example whose data was on the machine (SWAT+, MODFLOW 6, SWMM, HEC-HMS, HEC-RAS, the grid, AERMOD, the lagoon,
  a published MODFLOW 6 model at its own monthly steps) exports, and each copy matches its original to the bit. Not
  tried: HEC-RAS's water temperature, NextGen and the land change example.
- HSPF alone (RESPEC's TEST10) exports with its UCI and data files, and its copy matches to the bit.
- The SWAT+, MODFLOW 6 and SWMM example opened in another folder matches with the operating system refusing every read
  of the original's folders.
- Not yet across machines: HEC-HMS, HEC-RAS, and models of a study's size.

## Not built, in the order they seem to matter

1. **Longer weather.** `--use` keeps the run's days. Moving a run to other years needs its start and end changed, and
   for SWAT+ gage files beyond the ones it has.
2. **Weather inside a model's files.** A MODFLOW 6 EVT package made from reference ET, HSPF's WDM series and AERMOD's
   surface file hold weather of their own. HSPF and AERMOD are refused; EVT isn't noticed.
3. **Weather that can't be passed on.** Some sources don't allow redistribution. The file would hold the source, the
   request and the hash in place of the series, and `open` would fetch it.
4. **Several runs in one file**: a base and its scenarios over the same models, once each.
5. **A saved state**, so a receiver starts after the warm-up.
6. **Large models.** Leaving a model's old outputs behind, and a file by reference to a data repository's copy.

## Decisions for Andrew

1. The names `export` / `open` / `verify` / `weather` for the commands. (The ending, `.bl`, was settled Dec 26, 2026.)
2. Whether a file can be shared with no proof. Built: yes, with `--proof-days 0`, and it says so everywhere.
3. Whether the config's comments travel. Built: yes. They hold the [A] marks and the reasons, and sometimes notes meant
   for one reader; `export` points out only machine paths, so the sender reads the rest.
4. What comes first of the list above.
