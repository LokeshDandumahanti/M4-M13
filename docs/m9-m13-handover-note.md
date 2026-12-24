# Handover note: M4 to M8 outputs for M9 to M13

23 December 2026. It compares `main` (pipeline code at `153d29a`) with the C5-only version you had (`M4-M8-Pipeline-Revised`, `d461c45`).

**In short:** the main bracket is now C7b, not C5. One versioned format changed, the test plan, and the older M9 reads it. Code that loads concept parameters with the older Python model will fail.

## What it is based on

Only the received RFQ, `SRB-REQ-001` Rev B. Where the RFQ gives no value, the pipeline uses one of ours, and **Sources** in the workbench marks it "Not from the RFQ". The ones that matter most to you:

| Our value | What the RFQ says |
|---|---|
| 10 mm clamp radius at each bolt | Names the M10 bolt, not its head or washer |
| 2.85 mm as the thinnest 3.2 mm sheet | Asks for minimum thickness, without a number. Ours is from IS 1852 |
| 45 degree direction of the 13 kN belt load in LC4 | Forward and upward along the belt line, without an angle |

Not covered yet: the RFQ's price and tooling requirements, SRB-CST-002 and SRB-CST-003.

## Get it

Clone `main`, follow the set-up in the [README](../README.md), then run `uv run --no-sync python -m scripts.example_runs`. This unpacks four runs into `runs/`: `c7b-full` (main concept in 3.2 mm sheet, solved), `c7b-thin` (the same in 2.85 mm sheet, solved), `c8-nominal` (alternative, solved) and `all-concepts` (not solved).

## Every output file in a run

Only four formats carry a version number. "None" means the file has no version field, so check its content.

| File | Version | Change since C5 |
|---|---|---|
| `run_manifest.json` | None | Adds a `project` block |
| `gate_approvals.json`, `ai_log.jsonl`, `workbench_request.json` | None | Same fields where JSON |
| `engineering_basis.json`, `.md` | None | **New.** Source of each input |
| `m4_concepts/m4_summary.json`, `<concept>_metadata.json` | None | **Parameter names depend on the shape.** C7b adds 4 and drops 3. Two new tagged regions: `locating_hole_B`, `locating_slot_C` |
| `m4_concepts/<concept>_features.json` | None | **New.** Holes and bends with positions in mm |
| `m4_concepts/<concept>_flat.json` | None | **New**, only for shapes described as sheets, such as C8. Flat blank data |
| `m4_concepts/<concept>.step`, `load_path.png` | None | New geometry |
| `m5_screening/screening_result.json` | None | Same fields |
| `m6_dfmea/<concept>_dfmea.json`, `.csv`, `_dfmea_method.json` | None | Adds DFMEA-11, and DFMEA-12 to 14 for C8. **`severity` can now be empty** |
| `m7_dvp/dvp_package.json` | **1.1.0**, was 1.0.0 | Adds `interfaces` and `probes`. `metric` is now a probe name, not one of six fixed names. C8 adds `DVP-20-WELD` |
| `m7_dvp/rtm_v1.sdoc` | None | Same 94 requirements |
| `m8_cae/deck_manifest.json` | 1.0.0 | Same fields |
| `m8_cae/mesh_report.json`, `preflight_report.json` | None | Same fields |
| `m8_cae/<concept>_<case>.inp`, `_mesh.inp`, `_sets.inp` | None | Same 8 cases and node-set names, plus sets for the two locating features |
| `verification_evidence/<id>.json` | 1.0.0 | `execution` lists solver settings changed for a faster solve. `<id>.inp` is the deck as solved |
| `m9_results/m9_report.json` | 1.0.0 | Same fields |

Two inputs also changed, so do not compare C7b with old C5 results as if only the shape differed. The clamp radius is 10 mm, was 12 mm. The LC4 load is 9,928 N in X and 10,296 N in Z, was 9,192 N in each, because it now includes the seat's weight.

## Does the older M9 work with C7b?

**Yes, for the version in `d461c45`.** It gave the same report as the present M9 for `c7b-full` and `c8-nominal`, apart from the time stamp. The new test plans also pass the 1.0.0 JSON Schema. Any M9 code you have written since then is not tested.

- It works because the seat riser keeps the six old result names. Another bracket can use other names, so read results by probe name, as `modules/m9_results` on `main` does.
- The older `ConceptParameters` model rejects C7b and C8, because it allows only the four old shape names. Use `schemas/pipeline.py` from `main`. This matters most for M10.

## Solver files

- **In the repository:** CAD, mesh, node sets, all 8 decks and the values read from the solver. That is enough to run M9's report or to solve again.
- **Not in the repository:** raw `.dat` files, 326 MB for `c7b-full` and 237 MB for `c8-nominal`. upstream can copy them. You need them only to read raw output yourself.
- **Not kept at all:** `.frd` files, the full stress and displacement fields. For those, solve again: `uv run --no-sync python -m scripts.run_project seat_riser --solve all --fast --out runs/<name>`. CalculiX set-up is in the README.

## Limits to respect

- **LC1, LC2, LC4 and LC7 are screening only.** `m9_report.json` does contain stresses for them, from a model that cannot yield. Never report them as strength results.
- **A missing result is not a pass.** Permanent set reads 0.0 mm but is `NOT_EVALUATED`, so the working-load case is `INCOMPLETE`.
- **The first mode is also screening.** It is for a single foot, and the 20 Hz limit applies to the whole seat.
- **Use `c7b-thin` for checks at minimum thickness (SRB-MAT-008).** Its first mode is 20.6 Hz against 20 Hz. `c7b-full` and `c8-nominal` use 3.2 mm sheet. The concept in `c7b-thin` is named `C7b_sloped_L_3p2_at_2p85`.
- **C7b may change to C8** if welded side plates are allowed. C7b is not shown to be stampable from one sheet.
- **No stage has engineer approval yet** in the saved runs, and the DFMEA ratings are incomplete.

More detail: [M9 to M13 handoff](m9-m13-handoff.md), [full project handoff](general/HANDOFF.md).
