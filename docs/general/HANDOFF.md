# VAIPER General: handoff

Written 22 December 2026 for the new project. It replaces the older `CLAUDE_HANDOFF.md`, which described commit `a4113a6`.

## 1. Goal and scope

upstream wants the pipeline to work for all similar stamped or sheet-metal parts, with an agentic AI workflow. Today it only works for one seat bracket, called C5.

| Item | Position | Source |
|---|---|---|
| Modules | M4 to M8. M9 only if strictly needed | upstream |
| M9 to M13 | Another team, working from the starting-point repository | upstream |
| Starting point | Stays as it is. The general version is a separate project | upstream |
| Build order | General core first, agents after it | upstream chose this on 22 December |
| Whole plan (`PLAN.md`) | Proposed, not approved | upstream has approved only the build order |
| Phase 1 build plan | Approved by upstream on 22 December and built on branch `phase1-build-plan` | See section 9 |

## 2. Starting point

- Repository: source-reference-omitted (public), branch `main`, commit `d461c45`.
- `d461c45` changes two documentation files only. The code is `8870b42`, which is the commit the tests and solves cover.
- The original published snapshot was `a4113a6`. Since then the work added the 50 mm C5 base, versioned schemas, the M9 case report, the CalculiX set-up script and two M8 fixes.
- The full solver outputs are on upstream's laptop only, not on GitHub.

## 3. What is verified

**Code**
- All 53 tests pass on upstream's laptop.
- A fresh clone of `d461c45` was installed and tested on Linux on 22 December. All 53 tests passed, C5 rebuilt, and 8 of 8 decks passed preflight.
- That Linux rebuild matched the laptop run. Seven decks were identical. The eighth, the working-load deck, differed only in mesh node numbers.
- Not tested: a fresh install on Windows.

**C5, run `c5-v3-20261222`** (`C5_gusseted_L_2p8`, 2.8 mm sheet, 50 mm base)

| Check | Result | Limit | Status |
|---|---|---|---|
| CAD mass | 263.6 g | 300 g or less | Pass |
| DFM rules | No violations | | Pass |
| Working-load stress, M8 | 59.2 MPa | below 355 MPa | Pass |
| Permanent set after working load | Not evaluated | 0.1 mm or less | **Open** |
| Vertical stiffness, M8 | 10.6 kN/mm | 5.0 or more | Pass |
| Fore-aft stiffness, M8 | 4.21 kN/mm | 2.0 or more | Pass |
| First mode, M8 | 22.4 Hz | 20 Hz or more | Pass, screening only |
| LC1, LC2, LC4, LC7 | Solver completed | None configured | **Screening only** |

- M5 agrees on stiffness and first mode: 10.4 kN/mm, 4.17 kN/mm and 22.3 Hz.
- M5 working stress is 19.2 MPa because M5 reports the 99.5th percentile and M8 reports the maximum. The two are not directly comparable.
- The run has 10 DFMEA modes, 8 CAE cases, 6 physical tests, 20 other planned activities and 94 linked requirements.
- Every result is marked `EXPLORATORY_UNVALIDATED_MATERIAL`. All five engineer gates in this run are still pending.

The reference files are in `baseline/c5`. `scripts/compare_c5_baseline.py` compares a new run with them.

## 4. Known limits

1. **Crash cases are screening only.** LC1, LC2, LC4 and LC7 solve, but the model has no plasticity data. LC4 peaks at about 13,000 MPa, which has no physical meaning. They need an approved elastic-plastic curve from coupon tests.
2. **Permanent set is not evaluated.** An elastic model always springs back to zero, so that reading proves nothing.
3. **Requirements have no wording.** `inputs/srb_req_001.json` has 94 IDs with section, priority and method, but no requirement sentences. The M6 and M7 agents need the full SRB-REQ-001 Rev B text.
4. **Floor contact is simplified.** Every deck clamps the floor bolt area. Only the working-load deck also supports the rest of the floor pad, because its load is purely downward. The other seven use the clamp alone, so fore-aft stiffness and first mode are conservative. Contact with bolt preload is not modelled. `docs/m9-m13-handoff.md` now says this correctly.
5. **C5's gussets are fused boxes with no bend.** C5 has no true flat pattern. This matters for M11, not for M4 to M8.
6. **Geometry uses nominal thickness.** Minimum-tolerance thickness, weld-nut mass, bend relief and vehicle interfaces are open.
7. **There is little AI today.** A model is called for dimension edits, the workbench assistant and mesh notes. `ai_log.jsonl` records ordinary code steps only. If the model is missing, these calls fall back to rules.

**CalculiX settings that work.** Use 8 threads, one per physical core. More was up to three times slower. PARDISO was fastest when timed on C6 on 22 December 2026: 38 seconds for a linear deck, against 66 to 109 for PaStiX, with the same displacements. The nonlinear decks need PARDISO, because PaStiX crashes after the first increment. `inputs/cae_sop.yaml` and `ccx_runner.py` already set this. As generated, linear decks take about 90 seconds, modal 1.5 to 3.5 minutes, and nonlinear 30 to 35 minutes each.

**Fast solves.** `run_project ... --solve all --fast` solves with PARDISO, and puts the whole load of an elastic deck without contact in one increment. The generated deck does not change. The run keeps a copy of the deck as solved, with its hash. On C5, LC4 took 3 minutes and gave the saved 13,048.68 MPa and 3.96557 mm, and the first mode gave the saved 22.426 Hz. The other C5 cases were not repeated. All 8 C6 decks took about 10 minutes, one at a time. A solve needs about 6 to 7 GB, so do not run two at once. Decks with plasticity or contact keep their increments.
 Install the solver with `uv run --no-sync python -m scripts.setup_calculix`.

**Cloud threads.** Gmsh needs a system library there: `sudo apt-get install -y libglu1-mesa libgl1 libxrender1 libxcursor1 libxft2 libxinerama1`. CalculiX set-up is Windows only.

## 5. What ties the code to C5

Read from the code at `d461c45`. Phase 1 removed these. The table is kept as the record of what changed.

| Place | What is fixed |
|---|---|
| `schemas/pipeline.py`, `ConceptParameters` | Four template names, four seat positions, 2.0 to 3.2 mm sheet, one floor hole and one track hole |
| `schemas/pipeline.py`, `AcceptanceCheck` | Six allowed metrics, including vertical and fore-aft stiffness |
| `orchestrator.py` | Requirements path, LC4 for the load path, assumption A17 for the envelope, five default concepts |
| `m4_concepts/templates.py` | L shapes put bolts at ±19 mm. Each builder writes its own tags |
| `m4_concepts/topo_opt.py` | Floor pads below, load at top centre |
| `m4_concepts/dfm_check.py` | Three named holes, limits looked up by assumption number (A17, A22, A23) |
| `m5_screening/coarse_fea.py` | `floor_mount_hole`, `track_mount_hole`, 12 mm clamp radius, a quarter of the seat mass, stiffness along X and Z |
| `m5_screening/screener.py` | Limits taken from `PER_STIFF`, `PER_MODAL` and A23 |
| `m6_dfmea/dfmea_generator.py`, `review.py` | Ten failure modes in code, with starting ratings keyed to those ten |
| `m7_dvp/dvp_generator.py` | Eight CAE cases and six tests in code. LC1 to LC7 must exist |
| `m8_cae_prep/mesher.py` | Two couplings, floor and track, with a 12 mm clamp radius |
| `m8_cae_prep/deck_builder.py` | Fixes the floor and loads the track. Refuses any other tag. Material name HSLA355 |
| `m8_cae_prep/preflight.py` | Requires floor and track couplings, and `NSET_SEAT_CG` for modal decks |
| `m8_cae_prep/ccx_runner.py`, `m9_results/assess.py` | Read displacement at the track node sets and stiffness along X and Z |
| `m7_dvp/evidence.py`, `m8_cae_prep/working_load.py` | DVP-04-WORK and SRB-PER-001 have their own rules |
| `workbench/` | Seat bracket labels, sliders and assistant prompt |

**Reusable as it is:** run manifests with file hashes, engineer gates, evidence that goes stale when inputs change, the solve queue, mesh quality checks, schema versioning, and M9's separate statuses.

**Watch for:** `AcceptanceCheck` is part of the `dvp_package` schema that the M9 to M13 team reads. Opening the metric list needs a version bump and a note to that team.

## 6. What to do next

### Phase 1, general core (built, see section 9)

| Step | Build | Done when |
|---|---|---|
| 1 | Project file and family pack loader. Move C5's data out of code into the first pack, formed bolted brackets | C5 matches the reference |
| 2 | Interface roles: fixed, loaded, datum, contact, keep-out. Any number of each | C5 matches. No floor or track names in the M5 and M8 core |
| 3 | Features that carry their own tags, so rules and mesh sets apply to any number of holes and bends | C5 matches. DFM checks every hole found |
| 4 | Failure modes, load cases and tests as pack data | C5 gives the same 10 modes, 8 cases and 94 links |
| 5 | Named result probes, with the small M9 reading change | The saved C5 `.dat` files in the `M4-M8` folder still give the values in the reference M9 report, with no new solves |
| 6 | Second bracket: two fixed bolts, one loaded face | Decks pass preflight and one linear solve is read correctly, with no core code change |
| 7 | A test that fails if a core module mentions a seat, a track, C5 or an `SRB-` ID | The test passes |

C5 keeps its current fused-gusset shape, so results can be compared like for like. New templates should be bent by construction.

### Later (proposed)
- **Phase 2:** agents for M6 and M7. The code is built, but no local model has passed the trial. See section 12.
- **Phase 3:** agents for M4, M5 and M8. A third bracket goes from project file to checked decks through five gates.

## 7. Open questions for upstream

| Question | Needed for | Until answered |
|---|---|---|
| Which real part is the second bracket? | Step 6 | Use a plain L-shaped equipment bracket, with invented values marked as assumptions |
| Where should the new code be stored on GitHub? | First push | Keep it local. Recommended: a new private repository, `M4-M8-General` |
| Who can supply the full SRB-REQ-001 Rev B text? | Phase 2 | Do not write requirement text |
| Which graphics card will run a local model? | Phase 2 | No model choice |
| Must all part data stay local, or only partner data? | Phase 2 | Treat all part data as local only |
| Who can supply coupon data for the steel? | Crash cases, permanent set | Keep both open |

## 8. Where things are

- `README.md`: how each stage works. `examples/c5/README.md`: how to rebuild C5.
- `docs/m9-m13-handoff.md`: the files that downstream modules read.
- `docs/general/PLAN.md`: proposed architecture, family packs, agents, gates and local model options.
- The project files also hold the pipeline modules PDF (M0 to M20), if upstream uploaded it.

## 9. Phase 1 as built

**Verified on 22 December 2026, on upstream's laptop**

- The seat riser runs M4 to M8 from `inputs/srb_req_001.json`. All 14 compared C5 files match `baseline/c5`, apart from the approved plan additions (`dvp_package` 1.1.0, interface list, named probes).
- The eight saved C5 solver outputs, read through the named probes, give the same values and outcomes as the reference M9 report. No C5 case was solved again.
- C1 to C5 match `baseline/general`, apart from one decision. upstream decided that locating holes count in the hole-to-bend check. C4 now fails it, 8.40 mm against 9.50 mm, and C2, which failed before, now reports 9.75 mm against 11.00 mm.
- The L-bracket in `projects/equipment_bracket` runs M4 to M8, passes its forming rules, and all three decks pass preflight.
- One L-bracket case was solved, `EQB-DVP-02-SHOCK-Z`, 584 N down with an 11.97 N m moment. The bolt reactions add up to 584.0 N. M9 reads the same values as a direct read of the output file.
- The workbench opens both projects, and starts a run of either.

**L-bracket result. Every input is an assumption, so this tests the software and not a design.**

| Quantity | Value | Limit | Reading |
|---|---|---|---|
| Peak von Mises stress, M8 | 878 MPa | below 355 MPa | FAIL, screening only |
| Highest stress 2 mm or more outside the clamp edge | about 270 MPa | | Not a check |
| Hand estimate, full base width in bending | 228 MPa | | Not a check |
| Coarse M5 stress, 99.5th percentile | 122 MPa | below 355 MPa | Pass |
| Loaded face movement | 0.71 mm | none stated | Reported |

The peak sits exactly at the edge of an 8 mm rigid bolt clamp. A rigid edge makes that stress depend on the mesh, so it is not a strength figure. It is not proof of strength either. The M5 pass and the M8 fail differ because M5 leaves out the top 0.5% of elements.

**Seat requirements.** All 94 are linked to a planned check, test or review. Only three have a numeric simulation limit: SRB-PER-001, SRB-PER-005 and SRB-PER-006. Ten more appear in screening cases with no configured limit. The rest rely on tests, system analyses, inspections and document reviews, which have not been done.

**Open, not changed in code**

- The Action Priority formula in M6 was a demonstration rule. Section 14 replaced it.
- C5's first mode may fall to about 19.7 Hz at the minimum sheet thickness of 2.57 mm, against 20 Hz. This is an estimate, not a solve.
- C5's 12 mm clamp radius was larger than standard hardware for its bolt. Section 14 changed it to 10 mm.
- The bend is meshed with about three elements across its arc. Refine it before quoting a bend stress.
- The old Streamlit page, `app.py`, still works on C5 only.

**Final check:** all 108 tests pass. C5 was rebuilt without solving, and both comparisons match. The author reviewed the whole change. Nobody else has reviewed it.

**Choices made during the build, for upstream to overrule**

| Choice | Why | If it is wrong |
|---|---|---|
| Family pack loading is in its own file, `core/family.py` | Schemas can check a shape without loading a project | One extra file |
| L-bracket values come from the separate research thread, at 584 N | upstream asked for researched values | The L-bracket numbers change |
| A check with no measurement stays open, so 6 rules can be open instead of 4 | Bend radius and hole size are now read from the part | None, it is stricter |
| Permanent set from an elastic model is never judged, in any case | It always returns to zero | None, it is stricter |
| Bolt spacing uses 2.4 times the hole diameter in both directions | It is the larger EN 1993-1-8 value | Slightly strict along the load |
| Physical tests carry an empty probe list | Every case in the plan has the same shape | Six empty lists to remove |
| Step 6 changed two core files, although the plan said none: `core/project.py` for workbench text and `coarse_fea.py` for speed | The coarse screen was very slow on a large loaded face | M5 numbers move by about 0.0002% |
| M5 numbers of C1 to C5 are compared to 0.001%, before 0.0001% | The saved first mode repeats only to about 0.0002% | A smaller drift goes unseen |
| `scripts/run_project.py` was added to run any project | The C5 script could not | One extra script |
| The assumption label of the DFMEA files is in the file name | A label field would change C5's output | A renamed file loses its label |

**Small things left**

- Restart the workbench after editing a project file, because it keeps the loaded copy.
- The test sheet download is now called `working-load-test-draft.md`.

## 10. Shapes described as sheets (branch `sheet-description`)

upstream approved this on 22 December 2026 as the standard way to add brackets. `docs/general/ADD_A_BRACKET.md` explains how. C1 to C5 keep their own code.

`core/sheet.py` builds the solid, the measured features, the tagged faces and the flat pattern from one description in `family.yaml`. It covers flat panels with cut corners, bends of any angle below 180 degrees, round holes, slots, bend relief, welds between touching panels, ribs and round embosses on a flat panel, and ribs across a bend.

**Verified**

- `plain_L` is now a description. It is the same solid as the old code at three sets of dimensions, with the same features, tags and forming results. The old code is kept in `tests/coded_plain_l.py` for this check.
- Volumes of a Z bracket, of bends at 30, 45, 60 and 120 degrees, of slots and of relief notches agree with hand calculations.
- `angled_tab`, with a 40 degree tab, a slotted bolt hole and relief, runs M4 to M8 without solving, and its three decks pass preflight. The sizes and loads are invented for the test.

- `L_side_gussets`, an L with two bent, tapered gussets, was added as data only. It runs M4 to M8 without solving, and its three decks pass preflight.
- A bend too short for 3 elements at the normal size gets a finer mesh. In `angled_tab`, bends of 10, 20, 30, 45 and 60 degrees now get 3 or 4 elements across. Before, those below 60 got 1 or 2. C5's bends are long enough, so its mesh is unchanged.

- `L_welded_gussets` has the same gussets, reaching the upright and welded to it. It runs M4 to M8 without solving, and its three decks pass preflight.

**What the gussets do, from the M5 screen.** Invented sizes, 42 mm high and 28 mm long, 3 mm sheet. No solve.

| | Plain L | Bent gussets | Welded gussets |
|---|---|---|---|
| Mass, limit 400 g | 315.1 g | 359.5 g | 395.6 g |
| Vertical stiffness | 3.61 kN/mm | 3.83 kN/mm | 5.53 kN/mm |
| Fore-aft stiffness | 0.838 kN/mm | 0.830 kN/mm | 2.92 kN/mm |
| First mode | 120 Hz | 120 Hz | 196 Hz |

**What a rib in the base does, from the M5 screen.** `L_ribbed`: one rib 33 mm long and 18 mm wide between the bolts, 3 mm sheet. Invented sizes, no solve. Both depths run M4 to M8, and their three decks pass preflight.

| | Plain L | 3 mm rib | 5 mm rib |
|---|---|---|---|
| Mass | 315.1 g | 316.4 g | 317.4 g |
| Vertical stiffness | 3.61 kN/mm | 3.92 kN/mm | 4.02 kN/mm |
| Fore-aft stiffness | 0.838 kN/mm | 0.883 kN/mm | 0.896 kN/mm |
| First mode | 120 Hz | 124 Hz | 125 Hz |
| Average stretch of the sheet at the rib | - | 10.7% | 19.0% |

Supplier sheets give S355MC a minimum elongation of 23% (A5) at 3 mm and 19% (A80) below 3 mm. The average stretch of the 5 mm rib is close to that, and its walls stretch more, so it may split. The volumes of ribs and embosses agree with hand calculations.

**What a rib across the bend does, from the M5 screen.** `L_bend_rib`: one rib in the middle of the bend, reach 12 mm, 3 mm sheet. Invented sizes, no solve. Both widths run M4 to M8, and their three decks pass preflight.

| | Plain L | 24 mm wide | 36 mm wide |
|---|---|---|---|
| Mass | 315.1 g | 314.9 g | 313.3 g |
| Vertical stiffness | 3.61 kN/mm | 3.83 kN/mm | 3.82 kN/mm |
| Fore-aft stiffness | 0.838 kN/mm | 1.203 kN/mm | 1.196 kN/mm |
| First mode | 120 Hz | 138 Hz | 138 Hz |
| M5 stress, limit 355 MPa | 122 MPa | 128 MPa | 125 MPa |
| Growth of the sheet straight across the rib | - | 33% | 15% |

The wide rib gives the same stiffness for less than half the stretch. The volume agrees with a sum over sections worked out by hand, and the outline agrees with the solid for bends up and down, at 45, 90 and 120 degrees and on every edge.

**Choices to review**

| Choice | Why | If wrong |
|---|---|---|
| Reach of a rib across a bend at most 4t | Shop advice for the flat side of a 45 degree gusset, from search extracts. The wording is unclear, and it is read here as the reach from the end of the bend | Longer ribs, which are stiffer, are refused |
| 8t from such a rib to a hole, 8t + R to an edge | The same shop advice | Parts with closer holes are refused |
| A rib or emboss keeps the full sheet thickness | Real thinning needs a forming simulation or supplier data | Mass, stiffness and strength come out too high |
| Rib depth at most 3t; 3t to holes and edges, 3t + R to bends | Shop advice from search extracts, for steel in general. Edge advice runs from 2t upwards | A strong steel can split at less than 3t |
| 3t between two pressed shapes | Engineering judgement | Shapes that fit closer are refused |
| A tapered flange is measured at its shortest side | The press tool has to hold the whole bend | Pointed gussets fail the flange rule |
| A weld joins the full thickness over the whole contact | The simplest join. Every output lists it as an assumption | Stiffness is too high for a smaller weld |
| Weld length at least 30 mm | EN 1993-1-8 gives no load to a shorter fillet weld. Read as search extracts, not in the standard | Short welds fail that a shop would accept |
| Relief width at least 1.5t | Shop advice runs from 0.5t to 1.5t. Taken from search extracts, not from a standard | Good parts with a narrow notch fail |
| Relief depth at least t + R from the start of the bend | Shop advice gives t + R from the bend line, which asks for less | Notches slightly deeper than needed |
| A flange that needs relief and has none fails | A missing notch must not pass | None |
| A bolt in a slot is measured at the nearest end of its travel | It is the worst position | Slightly strict |
| The bolt edge rule of 1.2 d also applies to slotted bolt holes | The pack has no separate rule | It may be too low for a slot. Check it against the standard |
| The pack is now version 0.2.0 | It has new shapes and rules | None |

**Open**

- The flat size needs a K-factor for the sheet and press. None is stated, so the L-bracket blank is a range, 134.0 to 135.1 mm by 100 mm.
- Shallow bends make large models. `angled_tab` has 110,000 nodes at 60 degrees, 213,000 at 20 and 443,000 at 10. None of these has been solved.
- Tool access is not evaluated beside a bend of more than 90 degrees.
- Weld strength is not checked. Three failure modes and one inspection cover welds. Their ratings, the weld size, the ISO 5817 quality level and the sample count are open.
- Splitting and thinning at a rib or emboss are not checked. The depth tolerance, least thickness, sample count and ratings are open.
- A rib across a bend meets the flat sheet at a sharp corner in the model, so stress there is not reliable. A real tool leaves a radius.
- A hole inside an emboss, and hems, are not covered.
- The rule of 3 elements across a radius checks the straight sides of a rib, not its round ends or a round emboss.
- The loaded face of the control-unit bracket is modelled as rigid, so a rib on the upright would show no gain there.

## 11. The requirements document

SRB-REQ-001 Rev B was compared with the pipeline on 22 December 2026. `REQUIREMENTS_CHECK.md` has every requirement and the decisions left to upstream.

- **Verified:** 94 of 96 requirements match. The cost ones, SRB-CST-002 and SRB-CST-003, are absent.
- **Verified:** the document's wording and assumptions load from `projects/seat_riser/requirement_wording.json` and show in the workbench. They change no number.
- **Verified in the M5 screen only:** with the hole and slot that SRB-INT-008 asks for, C5 reaches 20.6 Hz, and 18.5 Hz at 2.57 mm, against 20 Hz.
- **Verified:** C6 (`C6_located_L_3p0`), approved by upstream, runs M4 to M8, and all 8 decks were solved and read by M9. Three cases pass, the working load stays incomplete because permanent set needs a plastic curve, and the four crash cases are screening only. `REQUIREMENTS_CHECK.md` has the numbers. The M5 screen gives 23.8 Hz, and 21.0 Hz at 2.72 mm. Run it with `python -m scripts.run_project seat_riser --concept C6_located_L_3p0 --out runs/<name>`.
- **Verified:** a seat concept without the locating hole and slot fails M4, by upstream's decision (`locators_required` in the project file). C3 and C5 fail it, so `run_project seat_riser` needs `--concept` or `--all-concepts`. The C5 rebuild and the C1 to C5 comparison turn this gate off, because their reference is older.
- **Verified, on an assumed thickness:** C6 at 2.72 mm passes the same checks. Its first mode is 20.97 Hz against 20 Hz. Repeat it with `python -m scripts.run_project seat_riser --concept C6_located_L_3p0 --assume-thickness 2.72 --solve all --fast --out runs/<name>`. The run records the assumption in `workbench_request.json`. It took 20 to 25 minutes.
- **Proposed, not approved:** minimum thickness as the rule for all decks, and the cost requirements.

## 12. Phase 2, AI drafts for M6 and M7

upstream approved `PHASE2_BUILD_PLAN.md` on 22 December 2026, with the AI running only on his laptop. It is built on branch `phase2-ai-drafts`. **No model has passed the trial, so there is no real AI draft yet.**

**Verified**

- One connection to the model (`modules/agents/model_client.py`). A `local_only` project refuses any address outside this computer.
- Code checks every drafted line: exact quotes, every figure, unit and standard, links, ratings and results. Each check was switched off in turn, and tests failed each time.
- The review page (`/drafts` in the workbench) approves, edits or rejects one line at a time. A refused line cannot be approved. An approval lapses if the line or its sources change.
- `run_project ... --with-approved <file>` adds approved lines to a run, unrated. In a C6 run with sample lines, all 8 decks were identical and the 10 existing rows unchanged. With the option off, C5 and C6 match their references. The M6 gate stays closed until a person rates the new rows.
- `knowledge/recalls.json` holds 247 public US recall records. None is accepted, so none can be cited. Accept one with `python -m scripts.fetch_recalls accept <number> --engineer <name> --note <why>`.

**The model trial (`scripts/try_models.py`)**

| Mark | Needed in every round | Qwen3.5 4B, 3 rounds | Qwen3.5 9B, 1 round |
|---|---|---|---|
| Replies that can be read | all | all | all |
| Existing failure modes found again | 8 of 10 | 5, 6, 6 | 5 |
| Requirements sorted correctly | 10 of 12 | 7, 8, 6 | 7 |
| Lines accepted first time | 70% | 83%, 68%, 75% | 20% |

- The marks and the answer key were committed before any model ran, and did not change. The ten modes are a comparison, not the truth: no expert has approved them.
- A first attempt was stopped after 2 of 19 groups and not scored, because the reply format allowed any number of lines. The 9B trial was stopped after round 1, because one failed round already decides it.
- The 4B often gave the wrong failure, such as yielding for the vibration requirements. The 9B often copied the right wording but quoted too few words to cover its figures.

- For diagnosis only, not a pass: with every refused line counted, the 9B's one round reaches 8 of 10 modes and 10 of 12 sorted. The 4B stays at 5 or 6 modes and 7 or 8 sorted.

**Proposed, not approved:** let code attach the quotes, keep the 9B on the laptop, write a new answer key first, and repeat the trial with the same marks.

**Open:** which model to use. The answer is upstream's. The answer key has now been seen, so a changed prompt or task needs a new key that is written before the next trial.

**Not run:** a real DFMEA or test-plan draft, and any new solve.

## 13. Where each input comes from

upstream asked on 22 December 2026 for every module to rest on engineering evidence and not on AI.

**Verified**

- `basis.yaml` in the family pack and in each project names the source of every rule, limit, score weight, failure mode, load case, test and simulation setting. `core/basis.py` lists the items from the project itself, so a new one without a record shows as "No record", and a test fails.
- The software works out the level. **Backed** needs a regulation, standard, steel-maker data, measured study, field record or handbook that was opened and covers this very item. A guide, a study of another part, a search extract or a value the requirements document calls assumed gives **Partly backed** at most. **Differs from source** means the pipeline does not do what its source says.
- The seat riser has 86 items since section 14: 18 backed, 40 partly backed, 24 with no source and 4 that differ. The second bracket has 69: 18, 29, 19 and 3.
- Every run now saves `engineering_basis.json` and `engineering_basis.md`. The workbench shows the same at `/basis`. No existing result changes.
- **M5:** in the C1 to C6 run with the old inputs only C6 passes the must-have checks, so the weights compared nothing. For passing concepts 56% of the score is always the same, and only mass and stress can separate them (`modules/m5_screening/scoring.py`).
- **M6:** the demonstration priority formula, used until section 14, disagreed with the published AIAG and VDA table for 276 of the 1,000 rating combinations. With the starting ratings, DFMEA-06 and DFMEA-08 would go from Low to Medium and DFMEA-04 from Medium to Low (`modules/m6_dfmea/priority_table.py`). Two copies of the table were read, not the handbook itself.
- **M7:** the largest sample in the plan is 5. If none fails, that shows 63% reliability at 90% confidence. 22 are needed for 90% (`modules/m7_dvp/samples.py`).

upstream approved the five changes proposed here on 22 December 2026. Section 14 has them.

**Open:** the sources that only upstream or the vehicle maker can give are the stiffness limits, the mass target, the fatigue forces, the 30 g of LC7, the 13 kN share of LC4, the bolt preload and the plastic curve.

## 14. The five changes and the research library

upstream asked for all five changes on 22 December 2026. They are built on `phase2-ai-drafts`.

| Change | Where | Effect on the seat riser |
|---|---|---|
| Published AIAG and VDA priority table | `modules/m6_dfmea/priority_table.py` | DFMEA-06 and DFMEA-08 go from Low to Medium, DFMEA-04 from Medium to Low. The engineer still enters the priority |
| Failure mode for a wrong or misplaced bracket | `DFMEA-11`, linked to DVP-18-FITUP and SRB-ASM-002 | 11 failure modes. No severity or starting ratings: the engineer sets them |
| Weld nut to edge, at least 3 mm | `weld_nut_to_edge` in `dfm_rules.yaml`, nut size under `dfm.weld_nuts` in the project file | C4 and C6 fail with 2.19 mm |
| Seat weight in LC4 | `force` of LC4 in `load_cases.yaml` | From 9,192 N forward and 9,192 N up to 9,928 N and 10,296 N. Still screening only |
| Clamp the size of an M10 washer | `clamp_radius_mm` in `project.yaml`, 12 to 10 mm | C6 falls from 23.8 Hz to 19.6 Hz against 20 Hz, so it fails |

**Verified, without solving**

- A rebuild with the old inputs (`with_saved_inputs`) gives the saved C5 and C6 results. Only the note about the priority table differs, and that is recorded in `decisions.json`.
- With today's inputs, C1 to C6 all fail M4 or M5. C7 (`C7_located_L_3p2`, made the main concept in section 15) passes: 290.8 g, first mode 22.8 Hz, stiffness 9.0 and 5.5 kN/mm. It is C6 in 3.2 mm sheet, 42 mm wide, with a longer top flange and the locators moved clear of the washer. At 2.92 mm the screen gives 20.03 Hz, which leaves no real margin.
- C7 runs M4 to M8. All 8 decks pass preflight.

**Correction:** section 13 used to give 2.94 kN as the seat's part of LC4. That is the whole seat. One foot's share is 736 N forward and 1,104 N up, with the rigid-body rule of assumption A5 that LC1 already uses.

**Assumptions behind these**

- The 10 mm clamp is an M10 washer. The requirements name the bolt but not its head or washer. A flange bolt seats on up to 10.9 mm, and C6 then reaches 21.5 Hz.
- The weld nut is 17 mm across flats (DIN 929, from supplier tables). It is measured from a corner, because its direction is not fixed. From a flat side, C6 has 3.5 mm.
- The 3 mm comes from one welding guide, not from a vehicle maker's standard.

**Checks:** `python -m scripts.run_c5_example` and `run_project seat_riser --all-concepts --saved-inputs` were rebuilt and compared with the references. The full suite has 288 tests.

**CalculiX:** only C7 has been solved with the new clamp and LC4. See section 15. The saved C5 and C6 results describe the old inputs.

**Research library:** `knowledge/library/` lists every source found so far, for seat brackets and other vehicle brackets. The papers and 1,433 US recalls are in `Desktop\VAIPER Research Library` on upstream's laptop. Search it with `python -m scripts.library find "<words>"`. Most sources are leads that nobody has read yet, and each one says so.

## 15. C7 is the main concept, solved in CalculiX (replaced by C7b, section 16)

upstream made C7 the main concept on 23 December 2026 and asked for its 8 load cases. `reference_concept` in the project file is now C7. The saved checks keep C5 (`saved_reference`). Run `c7-full`: all 8 decks completed on the current model.

| Check | C7 at 3.2 mm | Limit | Outcome |
|---|---|---|---|
| Vertical stiffness | 8.47 kN/mm | 5 or more | Pass |
| Fore-aft stiffness | 5.26 kN/mm | 2 or more | Pass |
| First mode | 22.36 Hz | 20 or more | Pass, single-foot screening |
| Working-load peak stress | 50.8 MPa | below 355 | Pass, but the number depends on the mesh |
| Permanent set | Not evaluated | 0.1 mm or less | **Open**, needs a plastic curve |
| LC1, LC2, LC4, LC7 | Completed | None | **Screening only**, not strength results |

**Mesh check** (`python -m scripts.mesh_check runs/<name> --size <mm>`, linear and modal cases only)

| Element size | Nodes | Vertical | Fore-aft | First mode | Working-load peak |
|---|---|---|---|---|---|
| 2.1 mm | 100,112 | 8.56 | 5.30 | 22.40 Hz | 44.6 MPa |
| 1.6 mm, the standard deck | 176,394 | 8.47 | 5.26 | 22.36 Hz | 50.8 MPa |
| 1.35 mm | 244,838 | 8.48 | 5.26 | 22.32 Hz | 55.6 MPa |

Stiffness and first mode change by about 1% at most, so they do not depend on the mesh. The peak stress still rises, so it is not a settled value. It stays about six times under the limit.

**Thin sheet: fails.** At an assumed minimum thickness of 2.92 mm the first mode is 19.71 Hz against 20 Hz (run `c7-thin`, this one case only). The coarse screen had given 20.03 Hz. By straight-line estimate the limit is reached at about 2.95 mm. The ordered tolerance is not known, and the 20 Hz applies to the whole seat, by assumption A15.

**Settings:** CalculiX 2.24 with PARDISO, 8 threads, and the whole load in one increment, because the model is elastic without contact. Bolt preload, slip and contact are not modelled.

## 16. C7 settled for real sheet thickness: C7b

On 23 December 2026 upstream said there is no supplier tolerance and asked to use the usual one and settle C7.

**Tolerance.** SRB-REQ-001 Rev B gives no number. SRB-MAT-008 asks for "minimum thickness within the steel standard's tolerance". IS 1852:1985, clause 8.2.2, for strip over 3 up to 5 mm thick:

| Coil width | Tolerance | Thinnest 3.2 mm sheet |
|---|---|---|
| Up to 1250 mm | 0.25 mm either way | 2.95 mm |
| Up to 1550 mm | 0.30 mm | 2.90 mm |
| Above 1550 mm | 0.35 mm | 2.85 mm |

EN 10051 as two mills' tables give it, for this strength: 0.25 to 0.31 mm. The coil width is not known, so 2.85 mm is used. It stays an **assumption** until a supplier confirms it. IS 5986:2011 sends sheet dimensions to IS 1730, which was not read, and flats to IS 1852. Only the 1985 edition of IS 1852 was read.

**Change.** C7 falls to about 19.3 Hz at 2.85 mm in the coarse screen. `C7b_sloped_L_3p2` is C7 with a 38.6 mm wide foot (was 42), 104 mm long (was 82.8), the locators 42 mm out and 8.7 mm to each side, and side walls 45 mm high at the web that slope to 12 mm. Picture: `c7-before-after.png`. C7 stays in the list as a record.

**Results.** All 8 decks completed at each thickness, on the current model, in runs `c7b-thin` and `c7b-full`.

| Check | 2.85 mm | 3.2 mm | Limit | Outcome |
|---|---|---|---|---|
| Mass, CAD | 231.4 g | 257.2 g | 300 g or less | Pass. About 283 g at 3.55 mm, before a nut of about 9 g and the coating |
| Vertical stiffness | 7.91 kN/mm | 10.75 kN/mm | 5 or more | Pass |
| Fore-aft stiffness | 5.12 kN/mm | 7.05 kN/mm | 2 or more | Pass |
| First mode | 20.64 Hz | 24.14 Hz | 20 or more | Pass, single-foot screening |
| Working-load peak stress | 50.8 MPa | 37.4 MPa | below 355 | Pass, but the number depends on the mesh |
| Permanent set | Not evaluated | Not evaluated | 0.1 mm or less | **Open**, needs a plastic curve |
| LC1, LC2, LC4, LC7 | Completed | Completed | None | **Screening only**, not strength results |

**Mesh check at 2.85 mm.** A 1.2 mm mesh (298,585 nodes) against the standard one (213,804 nodes) gives 20.62 against 20.64 Hz, 7.89 against 7.91 kN/mm and 5.12 kN/mm for both. The working-load peak stress rises from 50.8 to 54.4 MPa.

**Open**
- **Forming.** The side walls are fused blocks, as in C5 to C7, so there is no true flat pattern. Nobody has shown that C7b can be stamped from one sheet. A toolmaker, or a redraw as a sheet description, has to settle this.
- `gusseted_L_sloped` is a coded variant of the C6 and C7 builder, not a sheet description, which is the standard for new shapes.
- The locating hole and slot are 17.4 mm apart, was 21, so they hold the foot's angle less tightly.
- The first mode still rests on the 10 mm washer radius, and on 20 Hz being a whole-seat limit (A15).

**A mesh fault found on the way.** With walls 48.6 mm high, their top edge ran into the top bend and left a sliver, and the mesh failed the quality check. That run is not used. At 45 mm the mesh passes.

## 17. C8: C7b redrawn as a bent strip with two welded side plates

On 23 December 2026 upstream approved redrawing C7b as bent sheet with welded side walls and solving it again. **C8 is a candidate. C7b stays the main concept until he chooses.** Picture: `c8-welded-plates.png`.

**It departs from a requirement.** SRB-MFG-001 (a "must") sets the route: progressive die, projection welding of the nuts, e-coat. C8 needs two extra plates, six welds and a fixture. SRB-CST-002 also limits the price to ₹50 a foot, and no cost was worked out. Using C8 needs a change or a deviation that the customer agrees to. This was found after welding had been recommended to upstream.

**Shape.** `Z_side_plates` in `family.yaml` is a sheet description, not code. `stands_at` is new in `core/sheet.py`: a separate flat plate that is welded on.

| Piece | Blank |
|---|---|
| Strip with two bends | 32.2 mm wide, 150.4 to 152.7 mm long. A range, because no K-factor is stated |
| Side plates, two | Cut from 101 by 51.8 mm |

- The strip's 32.2 mm leaves the 32 mm bolt tool (A22) 0.1 mm on each side.
- The locating hole and slot are in line, 14 mm apart. Side by side, as in C7b, they are too close to the edge of the strip. It is a draft layout, as before.
- A plate overlaps half of the pad and top flange edges, a half-open corner joint. The welds are modelled as solid metal over that contact.

**Bent walls were tried first and dropped.** With the side walls bent up from the same blank and welded to the web, the hole-to-bend rule pushes the walls out to 46 mm overall. In the coarse screen that gave 18.2 to 18.8 Hz at 2.85 mm, for 274 to 314 g nominal.

**Results.** All 8 decks completed at each thickness, on the current model, in runs `c8-thin` and `c8-nominal`. The run `c8-full` was cut off and is not used.

| Check | 2.85 mm | 3.2 mm | Limit | Outcome |
|---|---|---|---|---|
| Mass, CAD | 230.8 g | 258.3 g | 300 g or less | Pass. 285.6 g at 3.55 mm, before a nut of about 9 g, the weld metal and the coating |
| Vertical stiffness | 7.76 kN/mm | 10.27 kN/mm | 5 or more | Pass |
| Fore-aft stiffness | 5.02 kN/mm | 6.71 kN/mm | 2 or more | Pass |
| First mode | 20.58 Hz | 23.72 Hz | 20 or more | Pass, single-foot screening |
| Working-load peak stress | 42.1 MPa | 37.1 MPa | below 355 | Pass, but the number depends on the mesh |
| Permanent set | Not evaluated | Not evaluated | 0.1 mm or less | **Open**, needs a plastic curve |
| LC1, LC2, LC4, LC7 | Completed | Completed | None | **Screening only**, not strength results |

**Mesh check at 2.85 mm.** A 1.2 mm mesh (231,467 nodes) against the standard one (160,229) gives 20.49 against 20.58 Hz, 7.70 against 7.76 kN/mm and 4.99 against 5.02 kN/mm. The working-load peak stress rises from 42.1 to 51.4 MPa.

**Open**
- Weld strength, weld size, heat distortion and access for the weld gun are not checked. The web welds sit inside a 32 mm channel.
- DFMEA-12 to 14 (weld crack, bad fusion, distortion) and test DVP-20-WELD appear only for a concept with structural welds. They have no ratings, and the test limits are assumptions.
- The thin-sheet margin on the first mode is about 0.5 Hz, on a 20 Hz limit that applies to the whole seat (A15).

## 18. Run folders removed on 23 December 2026

upstream approved removing old results to free space. The C6 and C7 solver runs (`c6-full`, `c6-thin`, `c7-full`, `c7-thin`), the old test runs and the 4B AI model are gone. Their numbers stay in this document and in `baseline/`, but their stress fields need a new solve. `c7b-thin`, `c7b-full`, `c8-thin` and `c8-nominal` are kept, with Windows file compression on. The 9B model is kept.

## 19. Workbench panels and the priority table page, 23 December 2026

- The workbench side panels were blank for C7b and C8, because some of their dimensions had no slider range. Both are fixed, and a test checks every shape.
- `DFMEA_PRIORITY_TABLE.md` shows the priority table for review (`python -m scripts.export_priority_table`). A third copy, on fmearatings.com, differs in 14 of 100 cells and would make DFMEA-05 to 10 High instead of Medium. **Open:** check the table against the licensed handbook.
- `ENGINEERING_BASIS_SEAT_RISER.md` is a copy of the 91 inputs and their sources, from the run `all-concepts` (no solves).
- The workbench now names each saved run, shows the CalculiX results beside their limits on the first screen and in **Physics**, and explains the empty Drafts page.
- `examples/seat_riser/` holds three saved runs without the raw solver output. `python -m scripts.example_runs` unpacks them. The README is the set-up guide.

## 20. New workbench screens, 23 December 2026

upstream asked for a review of the workbench screens and approved the new version. Only `workbench/static/` and the documents changed, not the pipeline, the server or any result.

- M4 to M8 are in one bar under the header, each with its state in words. The names Design, Physics, Basis and Drafts are gone: use the stage names, **Sources** and **AI drafts**.
- The green dots on the stages are gone, because they meant only that output existed.
- Exploratory and screening-only warnings sit beside the results. **Still open in this run** lists unfinished work.
- **Checked:** all 297 tests, and one gated run of the equipment bracket through every approval in the browser. **Not checked:** the buttons that start a CalculiX solve.
- **Fixed the same day:** the M5 ranking note could read "31% to -0%". A failed report for a whole activity now shows Failed on each criterion row that has no report of its own. A pass for a whole activity still does not pass a criterion.
- **Fixed the same day:** `run_c5_example` and `run_project --saved-inputs` crashed while writing the sources page, the last file of a run, because the saved inputs leave out DFMEA-11 to 14. The page now lists only the modes those inputs kept. The full tests had missed it, because none wrote that page with saved inputs. One does now.

## 21. Seat-only version, 23 December 2026

upstream asked for the work to rest only on the RFQ they received, and confirmed that it is `SRB-REQ-001` Rev B. upstream checked this version and approved it for `main` the same day. No input value, limit or saved result changed, and nothing was solved.

- **Checked:** `inputs/srb_req_001.json` is the same file as at the starting point, and the wording file matches the document. The replacement RFQ drafted on 22 December 2026 was never used.
- **Test bracket:** `projects/equipment_bracket` has `test_only: true`. The workbench does not offer it. The software tests and the command line still use it.
- **Sources:** `not_from_document` in the seat's `basis.yaml` lists each item whose value the RFQ does not give. Sources, `engineering_basis.md` and `ENGINEERING_BASIS_SEAT_RISER.md` show it as "Not from the RFQ".
- **Example:** `c7b-thin`, the run at 2.85 mm, is now in `examples/seat_riser/`.
- **Open:** SRB-CST-002 and SRB-CST-003 are not in the pipeline. The document says it was written from a 2-page customer RFQ, and tags 13 of its 96 requirements to it. Those 2 pages are not on file.
- **Run:** all 303 tests pass. The C5 rebuild reports MATCH in both comparisons, without solving.
