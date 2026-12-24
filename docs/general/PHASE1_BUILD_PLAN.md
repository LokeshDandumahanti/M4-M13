# Phase 1 build plan: general M4 to M8 core

22 December 2026. Status: approved by upstream on 22 December 2026 and built. The text below is the plan as approved.

**Goal:** A new formed, bolted bracket goes from a project file to checked CalculiX decks with no change to core code, while C5 keeps its current results.

**Approach:** Move part-specific data out of Python into two places: a family pack (what is true of any formed bolted bracket) and a project file (what is true of one part). The core then works from interface roles, features and named result probes. Eight small steps, each compared with a saved reference before the next starts.

**Tools:** The existing Python 3.12 environment, Pydantic, build123d, Gmsh and CalculiX. No new Python packages.

**Based on:** `docs/general/HANDOFF.md` sections 4 to 6, `docs/general/PLAN.md`, and the code at `bd9ca5e`.

## 1. What a yes covers

1. Code changes in M4-M8-General only, on a local branch. No push, and no merge to main without asking.
2. A short list of declared differences in the C5 comparison (section 3). Anything outside that list stops the work.
3. Reading, never writing, the eight saved solver output files in `M4-M8\runs\c5-v3-20261222`. Step 5 needs them so that C5 does not have to be solved again.
4. Installing CalculiX 2.24 into this folder's `.tools`, in step 6. The existing set-up script downloads it from dhondt.de, and the Intel MKL files from PyPI, and checks both against fixed SHA-256 values.
5. One linear solve of the second bracket, in step 6. A C5 linear deck takes about 90 seconds. C5 itself is not solved.

I will build the steps in order in this thread and report at the end, or sooner if something stops the work.

## 2. Starting point, checked on 22 December 2026

| Check | Result |
|---|---|
| Install | The environment was already present and matches the lock file. This was not a clean install from nothing |
| Tests | 53 of 53 passed in 273 s |
| C5 rebuild without solves | Completed. 263.6 g, 10 failure modes, 8 CAE cases, 6 physical tests, 94 requirements. All 8 decks passed preflight |
| Comparison with `baseline/c5` | All 14 checks match. The M9 report was not compared, because nothing was solved |
| Comparison with the original C5 run | The 8 decks, mesh, node sets and `dvp_package.json` are byte-identical |

## 3. Rules for every step

- **C5 check.** After each step, run the changed module's tests, rebuild C5 without solving, and compare. Run the full test suite once at the end.
- **Stop rule.** If C5 changes in a way not declared below, stop and explain why before going on.
- **`baseline/c5` is never edited.** The wider reference made in step 0 goes in a new folder.
- **Missing is never a pass.** Unknown roles, metrics, probes, templates or requirement IDs raise an error that names the item.
- **No invented engineering data.** Limits come from the project's requirement file. The pack holds only the form of a rule. New failure modes get no ratings.
- **Crash cases stay screening only.** Their status does not change in phase 1.
- `inputs/srb_req_001.json` and `inputs/cae_sop.yaml` stay where they are, unchanged.

**Declared differences in the C5 comparison.** The compare script today reports any new field as a difference. Step 0 adds a list holding the exact path, expected value and reason for each allowed difference. The list starts empty and gets only these entries, all in step 5:

| File | Difference | Reason |
|---|---|---|
| `dvp_package.json` | `schema_version` goes from 1.0.0 to 1.1.0 | Fields are added |
| `dvp_package.json` | New `interfaces` list | M9 needs to know which interface a result belongs to |
| `dvp_package.json` | New `probes` list on each case | M9 reads results by name |

Existing fields keep their names and values. Decks, mesh, mass, scores, DFMEA rows and requirement links have no allowed differences.

## 4. Where things will live

```text
families/formed_bolted_bracket/
  family.yaml          name, version, scope limits, parameters with units and ranges
  interfaces.yaml      roles and joint types the family supports
  dfm_rules.yaml       rule, formula, what it applies to
  load_cases.yaml      case templates and the probes that read them
  failure_modes.yaml   generic modes tied to a feature or joint, without ratings
  verification.yaml    generic test templates
  cae_recipe.yaml      element, coupling and support rules
  templates.py         the four current shapes
projects/
  default.yaml         points to seat_riser
  seat_riser/          project.yaml, failure_modes.yaml, load_cases.yaml, verification.yaml
  equipment_bracket/   project.yaml, requirements.json
core/project.py        loads and validates a project and its pack
```

**One change from the handoff.** It says C5's data moves into the first pack. I propose putting the seat-specific parts in the seat riser project instead: seat wording, `SRB-` links, the ten failure modes, eight cases and six tests. In the pack, every later bracket would inherit seat failure modes and crash cases.

## 5. The steps

### Step 0. Save a wider reference

The current comparison covers C5 only, and skips the DFMEA table, mesh quality, node sets and load-path image. C1 to C4 have no saved reference, so a refactor could change them unnoticed.

**Files that change**
- Create: `baseline/general/` (M4 and M5 results for C1 to C5; hashes of the C5 decks, mesh and node sets), `scripts/compare_general_baseline.py`, `tests/test_general_baseline.py`
- Modify: `scripts/compare_c5_baseline.py` (allowed-difference list, empty)

**How C5 stays the same:** No pipeline file is touched. The reference is made from today's code.

**Test that proves it**
- [ ] A fresh rebuild matches both references.
- [ ] Changing one number, one deck line or adding one field in a copy makes the comparison fail and name it.
- [ ] A missing file is reported as missing, not as a match.

### Step 1. Project file and family pack loader

**Files that change**
- Create: `core/project.py`, `projects/default.yaml`, `projects/seat_riser/project.yaml`, `family.yaml` and `templates.py` in the pack, `tests/test_project_loader.py`
- Modify: `schemas/pipeline.py`, `orchestrator.py`, `modules/m4_concepts/templates.py`, `modules/m4_concepts/topo_opt.py`, `modules/m4_concepts/nl_editor.py`, `scripts/run_c5_example.py`, `scripts/run_thin_slice.py`, and the three existing tests that import the C5 concept list

**What is built**
- `load_project(path: Path | None = None) -> Project`. With no path it loads the seat riser, so current commands still work.
- `ConceptParameters` accepts any template and parameter the pack declares, and checks each against the pack's range.
- The project file holds the requirement file path, concepts, material, envelope source, load-path case, load-path support and load positions, and screening weights.
- The run manifest hashes every module file plus the pack and project files. Several modules are missing from its hand-written list today.

**How C5 stays the same:** The same values move from Python to YAML. The four shape builders move without edits.

**Test that proves it**
- [ ] The loaded C1 to C5 parameters equal today's `default_rear_inboard_concepts()`, key for key.
- [ ] 3.3 mm sheet is refused for the seat riser, naming the parameter and its range.
- [ ] An unknown template, a missing file and a misspelled YAML key each raise a clear error.
- [ ] Editing a pack file changes the manifest hash.
- [ ] Both references match.

### Step 2. Interface roles

**Files that change**
- Create: `interfaces.yaml` and `cae_recipe.yaml` in the pack, `tests/test_interface_roles.py`
- Modify: `schemas/pipeline.py`, `projects/seat_riser/project.yaml`, `modules/m5_screening/coarse_fea.py`, `modules/m5_screening/screener.py`, `modules/m8_cae_prep/mesher.py`, `deck_builder.py`, `preflight.py`, `working_load.py` and `ccx_runner.py`

**What is built**
- `Interface`: `id`, `role` (fixed, loaded, datum, contact or keep_out), `region_tag`, `joint`, `clamp_radius_mm`. Any number of each.
- Set names come from the interface ID, so `floor` and `track` still give `NSET_FLOOR_COUPLED` and `NSET_TRACK_REF`.
- Clamp distance is measured square to the hole axis instead of always in the XY plane.
- The lumped mass uses its full offset from the loaded interface instead of a vertical offset only.
- Contact support is switched on per load case. It stays on for the working-load deck only.
- Two pieces of M5 code that are never called are removed: the analytical proxy and the coarse-mesher branch.

**How C5 stays the same:** Its holes are vertical, so the new clamp distance gives the same nodes. Interfaces are written in the project's order, so node numbers and deck lines keep their order. Zero offset terms are left out.

**Test that proves it**
- [ ] The C5 decks, mesh and node sets are byte-identical.
- [ ] A small test part with two fixed holes and one loaded face gives three couplings and passes preflight.
- [ ] A horizontal hole selects the correct clamp ring.
- [ ] A case with no fixed interface, an unknown interface, or an empty clamp area is refused.
- [ ] A mesh whose IDs overlap the reserved reference nodes is refused.

### Step 3. Features that carry their own tags

**Files that change**
- Create: `core/features.py`, `dfm_rules.yaml` in the pack, `tests/test_features_dfm.py`
- Modify: the pack's `templates.py`, `modules/m4_concepts/dfm_check.py`, `modules/m8_cae_prep/mesher.py`, `projects/seat_riser/project.yaml`

**What is built**
- Every hole, bend and flange reports its tag, position, axis and size. These go in a new `<concept>_features.json`, so `m4_summary.json` does not change.
- Rules run on every feature found and report the worst one by name.
- Formulas are limited to the form `a*t + b*R`. No text from a file is run as code.
- The project maps each rule to its requirement ID and limit source.

**How C5 stays the same:** Existing measurements and definitions are kept, including where hole-to-bend distance starts. Messages keep their wording.

**Test that proves it**
- [ ] C1 to C5 give the same pass or fail as today. C2 still fails hole-to-bend at 10.25 mm against 11.00 mm.
- [ ] In a part with four holes, moving only the fourth too near an edge fails, and the message names it.
- [ ] A rule with no matching feature reports "not applicable", never "pass".
- [ ] C5 mesh and decks are byte-identical.

**Possible finding:** Some holes are not fully checked today. For example, the flanged L does not check the track hole against the end edge. If checking every hole changes a C1 to C4 result, I will stop and show you.

### Step 4. Failure modes, load cases and tests as data

**Files that change**
- Create: `failure_modes.yaml`, `load_cases.yaml` and `verification.yaml` in both the pack and the seat riser project; `tests/test_pack_content.py`
- Modify: `modules/m6_dfmea/dfmea_generator.py`, `modules/m6_dfmea/review.py`, `modules/m7_dvp/dvp_generator.py`, `modules/m7_dvp/evidence.py`, `modules/m7_dvp/working_load_test_sheet.py`, `modules/m8_cae_prep/working_load.py`, `workbench/solve_queue.py`, `workbench/server.py`

**What is built**
- The generators fill templates from the project and pack. Only declared fields can be filled in.
- The project lists the load cases it requires, replacing the fixed LC1 to LC7 rule.
- The special rules for `DVP-04-WORK` and `SRB-PER-001` become properties of a case: it unloads after loading, and it covers a named requirement.
- Starting ratings stay with the seat riser's ten modes. A mode without ratings shows as open.

**How C5 stays the same:** The text and numbers move without edits, in the same order.

**Test that proves it**
- [ ] C5 gives the same 10 modes, 8 cases, 6 tests and 94 requirement links, with identical text.
- [ ] Removing a required case, or linking to an unknown requirement, raises an error.
- [ ] An unrated mode is never shown as approved or low risk.
- [ ] Existing evidence and solve-queue tests pass unchanged.

### Step 5. Named result probes, and the M9 reading change

**Files that change**
- Create: `core/probes.py`, `core/compat_1_0.py` (reads old plans), `tests/test_probes.py`, `tests/fixtures/c5_dat/` (small extracts from saved solver outputs, with source hashes)
- Modify: `schemas/pipeline.py`, `schemas/versions.py`, `schemas/json/`, `modules/m7_dvp/dvp_generator.py`, `modules/m7_dvp/evidence.py`, `modules/m8_cae_prep/ccx_runner.py`, `modules/m9_results/assess.py`, `scripts/compare_c5_baseline.py`, `docs/m9-m13-handoff.md`

**What is built**
- `Probe`: `name`, `kind`, `interface`, `direction`, `unit`. Kinds are displacement, stiffness, peak von Mises stress, frequency and plastic strain.
- An acceptance check names a probe instead of one of six fixed metrics.
- `dvp_package` goes to 1.1.0. Version 1.0.0 files still load through one compatibility module. Other schemas stay at 1.0.0.
- The M9 to M13 note explains the new fields. It also corrects the statement that the vertical-stiffness deck has floor-pad support, which it does not.

**How C5 stays the same:** Probes point to the same nodes and directions as today. Only the three declared differences appear.

**Test that proves it**
- [ ] The eight saved C5 output files, read through probes, give every value and status in the reference M9 report. This is one full read-only replay, with no solve. The small extracts then keep the check in the test suite.
- [ ] A missing, incomplete or stale result reports as missing, never as a pass.
- [ ] A probe with the wrong unit or an unknown interface is refused.
- [ ] A saved 1.0.0 plan still loads.

### Step 6. Second bracket

**Files that change**
- Create: `projects/equipment_bracket/project.yaml` and `requirements.json`, `tests/test_equipment_bracket.py`
- Modify: the pack's `templates.py` and `family.yaml` (a plain L with several base holes, bent by construction)
- Modify: `workbench/server.py`, `workbench/assistant.py` and `workbench/static/` (labels, ranges and prompt come from the project)
- No change to `core/`, `modules/`, `schemas/` or `orchestrator.py`. If one is needed, the earlier step was incomplete. I will fix it there and say so.

Every value below is an ASSUMPTION for testing the software. None is a design value.

| Item | Assumed value |
|---|---|
| Sheet | 3.0 mm, inside bend radius 3.0 mm |
| Base, height, width | 60 mm, 80 mm, 100 mm |
| Fixed bolts | Two M8 bolts in 9 mm holes, 30 mm either side of centre, 35 mm from the upright |
| Clamp radius | 8 mm |
| Loaded face | Outer face of the upright, 200 N |
| Steel | E 210,000 MPa, Poisson's ratio 0.3, density 7,850 kg/m³, yield 235 MPa |
| Mass limit | 400 g. A hand estimate of the part is about 315 g |
| Envelope | 80 × 120 × 100 mm |

It gets three decks: working load, stiffness and first mode. Loading the whole face as one rigid surface makes the part look stiffer than it is, so the result is not conservative. The report will say so.

**How C5 stays the same:** C5 uses its own project file and templates. Both references are compared again.

**Test that proves it**
- [ ] `git diff` for this step shows no change in the four core locations.
- [ ] The hole-to-bend result agrees with a hand calculation: 27.5 mm against a 10.5 mm limit.
- [ ] All three decks pass preflight with two fixed couplings and one loaded face.
- [ ] One linear deck solves. Its applied load balances its reactions, and M9 reads the named probe with the same value as a direct read of the output file.
- [ ] Every output carries the ASSUMPTION label. The two unsolved decks show as not run.
- [ ] The workbench opens both projects, and the equipment bracket shows no seat wording.

### Step 7. Keep part names out of the core

**Files that change**
- Create: `tests/test_core_has_no_part_names.py`
- Modify: any core file the test finds, `README.md`, `docs/general/HANDOFF.md`, `CLAUDE.md`

**What is built:** A scan of `core/`, `modules/`, `schemas/`, `orchestrator.py` and `workbench/` for seat, track, C5 and `SRB-`. It also checks M5 and M8 for floor. The only exception is the 1.0.0 compatibility module. The old Streamlit page, `app.py`, stays on C5 and is not scanned.

**How C5 stays the same:** Only names and comments in code change. Text that reaches a C5 output already comes from the project file.

**Test that proves it**
- [ ] The scan passes, and fails when a banned word is added to a core file.
- [ ] The full test suite passes.
- [ ] Both references match, with only the three declared differences.

## 6. Cases most likely to cause trouble

| Case | Expected behaviour | Tested in |
|---|---|---|
| Misspelled key in a project file | Refused, naming the key | Step 1 |
| Two interfaces with the same ID or overlapping clamp areas | Refused before meshing | Step 2 |
| A hole that no rule covers | Listed as unchecked | Step 3 |
| A project with no crash cases | Runs, with no LC1 to LC7 error | Step 4 |
| Old results beside a changed project file | Shown as stale | Step 5 |

Each gets its own test in the step shown.

## 7. Open engineering points

These do not block phase 1.

- **Hole-to-bend definition.** C5's limit is 10.0 mm. The code measures 10.5 mm, a pass by 0.5 mm. Measured from the bend tangent line it would be 9.1 mm, a fail. I will keep today's definition so that C5 matches, and write it down in the rule file. Someone needs to confirm which definition SRB-MFG-003 intends.
- **The second bracket's real part.** If you name one, its data replaces the assumptions in step 6.

## 8. Not in phase 1

AI agents, new schemas for M4 to M6 outputs, automatic partial reruns, plasticity data, permanent set, bolt preload and contact, bent gussets for C5, and any M10 to M13 work.
