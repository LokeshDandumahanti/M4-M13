# VAIPER General

General version of the M4 to M8 bracket pipeline. Part data lives in `projects/<id>/`, family rules and shapes in `families/<id>/`, and the core names no part (`tests/test_core_has_no_part_names.py`). Read `docs/general/HANDOFF.md` first. `docs/general/PLAN.md` is the proposed architecture and is not approved in full.

## Rules
- This folder started as a copy of `M4-M8-Pipeline-Revised` at `d461c45` (tag `starting-point`). Never change that repository or the `M4-M8` folder.
- Scope is M4 to M8. Another team owns M9 to M13. Change M9 only to read results by probe name.
- Phase 1 (`docs/general/PHASE1_BUILD_PLAN.md`) is built on branch `phase1-build-plan`. Phase 2 (`docs/general/PHASE2_BUILD_PLAN.md`) is approved and built on branch `phase2-ai-drafts`, but no local model has passed its trial. Later phases are not approved.
- Only a person approves a drafted line or accepts a recall record. Do not lower the trial marks in `scripts/try_models.py` or tune its answer key.
- C7b, the stiffened C7, is the main seat concept (HANDOFF section 16). C8 is the same foot as a bent strip with two welded plates (section 17). It departs from SRB-MFG-001, so upstream decides. Check it at 2.85 mm as well as 3.2 mm. C5 stays only for the saved checks.
- New shapes are described as sheets in `family.yaml`, not coded: `docs/general/ADD_A_BRACKET.md`. C1 to C5 keep their own code.
- C5 must keep giving the results in `baseline/c5`, and C1 to C5 those in `baseline/general`, when built with the saved inputs (`run_c5_example`, or `run_project ... --saved-inputs`). Today's inputs give other results (HANDOFF section 14). Do not edit the saved results. Approved changes go in `baseline/dvp_1_1_0.json` and `baseline/general/decisions.json`.
- AI never supplies a result, a limit or an approval. A missing result is never a pass.
- LC1, LC2, LC4 and LC7 are screening only until there is approved plasticity data.
- Do not start CalculiX solves without asking.
- Look in the research library before searching the web: `python -m scripts.library find "<words>"`. Add what you find. A source there is never an approved limit.
- A changed shared schema needs a version bump in `schemas/versions.py` and `python -m scripts.export_schemas`.

## Commands (PowerShell, from this folder)
```powershell
uv sync --locked --python 3.12 --extra cad --extra cae --extra ui
uv run --no-sync python -m unittest discover -s tests                  # full suite, about 5 minutes
uv run --no-sync python -m scripts.run_c5_example --out runs/<name>    # M4 to M8 for C5, no solves
uv run --no-sync python -m scripts.compare_c5_baseline runs/<name>     # must report MATCH
uv run --no-sync python -m scripts.compare_general_baseline runs/<name> # C1 to C5 and the C5 run files
uv run --no-sync python -m scripts.run_project equipment_bracket --out runs/<name>  # any project. This one is invented, for software tests only
uv run --no-sync python -m scripts.run_project seat_riser --all-concepts --solve all --fast --out runs/<name>  # ask first: solves, about 15 minutes
uv run --no-sync python -m scripts.mesh_check runs/<name> --size 1.35     # ask first: solves, repeats the linear and modal cases
uv run --no-sync python -m workbench.server                            # http://127.0.0.1:8876
```

`runs/` and `.tools/` are ignored by Git. Run commands from the repository root, because the modules read `inputs/` by relative path.
