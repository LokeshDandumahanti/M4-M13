# M9–M13 on this PC

Open `http://127.0.0.1:8876/downstream`. The original M4–M8 workbench remains at `/`.
The parent `outputs/Start-VAIPER.cmd` starts the same local server.

The implementation follows the downloaded **VAIPER Project 1 pipeline modules** scope document.
All calculations use deterministic tools. Optional local Ollama narration is checked against
the computed facts, with deterministic fallback. Models cannot set results or approvals. An engineer supplies and reviews the
missing interface, shop and process information. Reports remain draft until their gates clear.

## Implemented workflows

| Module | Working functionality | Limits that remain visible |
|---|---|---|
| M9 | Optional exploratory CalculiX solve of the saved cases, existing criterion-level assessment, HTML report, requirement/activity CSV, element/integration-point stress hotspot and mesh location when raw output exists | Missing raw DAT files in the saved examples cannot produce hotspot locations. Numerical acceptance, model currency, screening status and engineering validity remain separate. Reviewing the assessment does not validate the design. |
| M10 | Seeded Latin-hypercube DOE over supported parameters; real CAD and optional coarse C3D10 FEA per trial; mass or sourced material/conversion-cost objective; Gaussian-process surrogate with leave-one-out RMSE/max error; uncertainty-penalised optimisation; CAD/coarse-FEA candidate check; thickness/yield-scatter screening; trade-off SVG/CSV; optional linked M4–M9 full-case confirmation | The initial small local study is exploratory. Full-case confirmation and measured scatter are separate steps. A surrogate or coarse screen cannot establish permanent set, joint failure or production robustness. Cost is a mass-based material plus conversion estimate, not a blank/nesting or tooling cost model. |
| M11 | Existing feature/rule measurements, sourced findings, regenerated CAD with explicitly approved parameter corrections, developed flat geometry from supported sheet feature trees, merged cut contours and bend/form layers in DXF, sheet-size fit, bend allowances, calculated Gardiner/elastic-plastic or measured springback proposals, K-factor endpoint DXFs and verified CAD parameter-fix search | C7b's solid template has no validated sheet tree, so no production flat is invented. C8's sheet tree can unfold but its welded side plates need a process deviation. Pressed draw-in/formability and unmeasured springback remain open. |
| M12 | Interface/fastener register; radial tool checks; actual cylindrical tool-envelope intersections against the bracket and run-relative aligned mating STEP parts; weld-rule findings; assembly sequence and instruction sheet | Mating geometry, socket/reach/torque, weld schedule and mistake-proofing review references must be supplied. Automatic reversed/mirrored nominal locating-pattern checks are implemented; full installed-body collision and manufacturing-tolerance checks require reviewed mating inputs. |
| M13 | OpenCascade orthographic hidden-line views; dimension, datum, parameter and special-characteristic register; PDF/DXF/STEP package; seeded normal-distribution Monte Carlo for round-hole and capsule-slot fit, correlated datum translations/pattern rotations, joint fit probability and 95% confidence bounds; controlled engineer drawing release | Uses supplied process scatter and reviewed mating dimensions. The optional bend-aware model adds Cpk-based bend propagation and four-foot coplanarity, including the attributed source study method. General/position controls are proposed until reviewed. Drawing release is separate from prototype validation/design sign-off. |

## Review and traceability

Choose an existing source run, enter the relevant stage inputs, and select **Generate report**.
Long jobs run in a background process; the page shows their progress and errors. The main
pipeline, solver queue and downstream workers cannot mutate the same engineering data concurrently.

Reports include SHA-256 hashes of source CAD, decks, requirements, evidence, algorithms and
dependency lockfiles. Changes invalidate the saved review. Changing settings also invalidates
reports; generate the affected stages again. External mating STEP files must be placed inside
the source run and use its assembly coordinate frame.

M9 approval records review of a current completed assessment, including failed and exploratory
cases. M10 approval selects a screened trade-off for further engineering. Neither closes the
design verification plan. M11/M12/M13 need their technical open inputs resolved before approval.
M13 additionally requires current M11/M12 reviews. Drawing release produces separately stamped
PDF/DXF files and a release manifest only after current M11/M12/M13 approvals.

Parameter corrections need a named engineer and reference. Corrected CAD needs a new linked
M4–M9 run before drawing release. An M10 full-confirmation run appears in the run selector;
select it before continuing M11–M13 on the changed design.

## Command line

From this repository in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m scripts.run_downstream runs/c7b-full --stage M9
.\.venv\Scripts\python.exe -m scripts.run_downstream runs/c7b-full --stage M10
.\.venv\Scripts\python.exe -m scripts.run_downstream runs/c8-nominal --stage M11
.\.venv\Scripts\python.exe -m scripts.run_downstream runs/c7b-full --stage M12
.\.venv\Scripts\python.exe -m scripts.run_downstream runs/c7b-full --stage M13
```

Settings are saved in each run's `downstream_settings.json`. Reports are in `m9_downstream/`
through `m13_downstream/`. Add `--solve` to M9 only when you intend to solve every case.
M10's `confirm_full_fea` similarly runs the entire proposed candidate through M4–M9; it may
need considerably more memory/time/disk than viewing the supplied examples.

The `/verify` M10 study and its confirmation also run from the command line. The confirmation solves
every case, so ask first:

```powershell
.\.venv\Scripts\python.exe -m modules.m10_optimisation study studies/seat_riser_m10.yaml --out runs/c7b-full/m10_optimisation
.\.venv\Scripts\python.exe -m modules.m10_optimisation confirm runs/c7b-full/m10_optimisation --out runs/c7b-m10-nominal
.\.venv\Scripts\python.exe -m modules.m10_optimisation confirm runs/c7b-full/m10_optimisation --out runs/c7b-m10-thinnest --thickness thinnest --low-memory
```

`--thickness thinnest` builds the optimum at nominal minus the study's tolerance, where the search judged
stiffness, stress and frequency. The report keeps one confirmation per thickness and stays `INCOMPLETE`
until the thinnest sheet is confirmed; a failure at either thickness makes it `NOT_CONFIRMED`.
`--low-memory` solves static decks with CalculiX's iterative solver instead of PARDISO, which ran out of
memory on a 16 GB laptop. Both options are on the M10 card. If the shop's stocked gauges are known, list
them as `stock_gauges_mm` in the study file and each candidate is rounded up to the next gauge before it
is checked. With 3.2 mm as the only gauge the optimum is 249.29 g, every screened gate passing.

Slot stack entries use `minimum_hole_diameter_mm` as the minimum slot width, plus
`minimum_slot_length_mm` and an in-plane unit `slot_axis`. Length/orientation must be taken from
the reviewed mating drawing; they are not inferred from a flat projection. One stack is required
for every applicable bolted/locating interface. The model tests fit at fixed reviewed datums.

## Integrated upstream source implementation

The original `m10-m13` branch is now included and available at `/verify`, using
upstream's source runs and the same local application. See [integration notes](upstream-integration.md)
and `upstream-source-manifest.json` for attribution and the imported revision.

M11 springback, M12 wrong-hand fitting and M13 200,000-sample tolerance results
have been replayed locally. The 40-point M10 study is implemented and available;
its full optimum/CalculiX confirmation is a separate long-running analysis and
must not be represented as a completed engineering validation.
