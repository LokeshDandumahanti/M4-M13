# VAIPER General · from bracket requirements to a CAE package

VAIPER takes a stamped or sheet-metal bracket from its requirements to 3D concepts, a screened choice, a risk list (DFMEA), a test plan and ready-to-run CalculiX models. These are modules M4 to M8. Tools compute every number, checks decide, and an engineer approves.

The part is the rear-inboard foot of a driver-seat riser. Its requirements come only from the received RFQ, `SRB-REQ-001` Rev B. Where the RFQ gives no value, **Sources** marks ours "Not from the RFQ".

![C7b, the main concept, beside C7](docs/general/c7-before-after.png)

## M9–M13 on this PC

Open [M9–M13](http://127.0.0.1:8876/downstream) for CAE assessment, optimisation studies,
sheet-metal DfM, assembly checks, tolerancing and drawing preparation. See the
[local implementation notes](docs/m9-m13-local-implementation.md) for supported calculations,
review gates, command-line usage and the engineering inputs still required.
upstream’s attributed implementation is integrated at [upstream M9–M13](http://127.0.0.1:8876/verify),
using the same source runs. See [integration and provenance](docs/upstream-integration.md).

## Set up

You need Windows, about 2 GB of free disk space, [Git](https://git-scm.com/) and [uv](https://docs.astral.sh/uv/getting-started/installation/). uv installs Python 3.12 for you. In PowerShell, from the folder you downloaded or cloned:

```powershell
uv sync --locked --python 3.12 --extra cad --extra cae --extra ui
uv run --no-sync python -m scripts.example_runs
uv run --no-sync python -m workbench.server
```

Then open http://127.0.0.1:8876. The first command downloads the CAD and meshing libraries, so it can take a few minutes. The second unpacks four saved runs, so there is something to look at straight away. Leave the third running while you use the page.

No AI model is needed. CalculiX is needed only to solve new cases, not to view the saved results: `uv run --no-sync python -m scripts.setup_calculix` installs it on Windows.

## What to look at first

Choose a run in the list at the top of the page. **Guide**, at the top right, explains the stages and what each label means.

| Run | What it shows |
|---|---|
| `c7b-full` | C7b, the main concept, with all 8 load cases solved |
| `c7b-thin` | C7b in 2.85 mm sheet, solved. The RFQ asks for minimum thickness. The 2.85 mm is our assumption |
| `c8-nominal` | C8, the same foot as a bent strip with two welded side plates, solved |
| `all-concepts` | All 9 concepts compared in **M5 Screening**, not solved |

The bar under the header opens each stage from M4 to M8, and **Sources** lists where each input comes from. The raw CalculiX output is left out of these runs, because it is over 200 MB for each solved run. See [the example notes](examples/seat_riser/README.md).

## Where the project stands

| Check | C7b, 2.85 mm sheet | C7b, 3.2 mm sheet | C8, 2.85 mm sheet | C8, 3.2 mm sheet | Limit |
|---|---|---|---|---|---|
| First mode (screening) | 20.6 Hz | 24.1 Hz | 20.6 Hz | 23.7 Hz | at least 20 |
| Vertical stiffness | 7.9 kN/mm | 10.7 kN/mm | 7.8 kN/mm | 10.3 kN/mm | at least 5 |
| Fore-aft stiffness | 5.1 kN/mm | 7.0 kN/mm | 5.0 kN/mm | 6.7 kN/mm | at least 2 |
| Mass | 231 g | 257 g | 231 g | 258 g | at most 300 |

- **This is a demonstrator, not a released design.** Many inputs are assumptions. The 2.85 mm sheet is one of them, taken from a standard's tolerance.
- **Crash strength and permanent bending are not proven.** The crash cases are screening only until there is a measured stress-strain curve for the steel.
- **C7b is not shown to be stampable from one sheet. C8 is easier to make, but it departs from `SRB-MFG-001`,** which asks for a progressive die with only the nuts welded.
- **The failure-mode ratings are starting points.** The priority table needs a check against the licensed handbook: [DFMEA priority table](docs/general/DFMEA_PRIORITY_TABLE.md).
- **No local AI model has passed its trial,** so there are no AI drafts in the results.

## Documents

| Document | Read it for |
|---|---|
| [Handoff](docs/general/HANDOFF.md) | Everything verified, open and decided, in date order |
| [Add a bracket](docs/general/ADD_A_BRACKET.md) | Describing a new bracket without code |
| [Engineering basis](docs/general/ENGINEERING_BASIS_SEAT_RISER.md) | The source of each of the seat riser's 91 inputs |
| [Requirements check](docs/general/REQUIREMENTS_CHECK.md) | The requirements document against the pipeline |
| [M9 to M13 handover note](docs/m9-m13-handover-note.md) | One page: every output file, its version and what changed since C5 |
| [M9 to M13 handoff](docs/m9-m13-handoff.md) | Which files the next modules can rely on |
| [Plan](docs/general/PLAN.md), [phase 1](docs/general/PHASE1_BUILD_PLAN.md), [phase 2](docs/general/PHASE2_BUILD_PLAN.md) | The proposed architecture and the two build plans |
| [Research library](knowledge/library/README.md) | The catalogue of sources |

Part data lives in `projects/<id>/`, the rules and shapes for formed, bolted brackets in `families/formed_bolted_bracket/`, and the code in `core/` and `modules/` names no part. The rest of this page describes the workbench and each module in detail.

## Use the workbench

Select **Run M4–M8…** in the header, choose the part and whether to stop for your review after each stage, then select **Start run**. At M5, a gated run lets the engineer choose the concept that feeds M6 and M8. **Needs changes** records the feedback and holds the run. **End this run** preserves the completed outputs and allows a new revision.

Choose a concept in **Shape**. Orbit its STEP-derived geometry, use **View from** for standard views, or switch to **Load path**. Move a slider or ask **Assistant** to `raise height to 62 mm`, inspect the draft, and select **Run M4–M8…**. The workbench runs the pipeline in a new folder linked to the source run. If M5 selects a different concept after re-screening, the risk and CAE outputs follow that selection.

The command-line demo and original Streamlit interface are also available.

```powershell
uv run --no-sync python orchestrator.py
uv run --no-sync streamlit run app.py
uv run --no-sync python -m unittest discover -s tests -v
```

### Run from the command line

```powershell
uv run --no-sync python -m scripts.run_project seat_riser --out runs/<name>
```

This runs M4 to M8 without solving. Add `--solve <case ID>` to run one CalculiX case. In the workbench, choose the part in the window that **Run M4–M8…** opens. To add a bracket of the same family, copy a folder in `projects/` and edit its files. A project marked `test_only` is invented data for the software tests, and the workbench does not offer it. A shape that no template covers is described as flat panels, bends and holes in the family pack, without code: see [Add a bracket](docs/general/ADD_A_BRACKET.md).

### AI drafts

**AI drafts** opens the page where an engineer approves, edits or rejects AI-drafted failure modes and tests, one at a time. Make a draft with `scripts.draft`, and add approved lines to a run with `scripts.run_project ... --with-approved <file>`. No local model has passed the trial yet, so there is no real draft. See section 12 of `docs/general/HANDOFF.md`.

### Assistant

**Assistant** reads the selected run’s parameters, M4 findings, M5 screening, DFMEA, test plan, mesh report, and saved solver activity. Explicit dimension edits populate the sliders and trigger a local CAD preview.

The assistant works without a model, using fixed rules for dimension changes. `./Start-VAIPER.ps1` starts the workbench, and a local Qwen2.5 model too if you have put the llama.cpp runtime and that model under `runs/local-llm/`. With another OpenAI-compatible local endpoint, point the workbench at that service.

```powershell
$env:VAIPER_LLM_PROVIDER = 'local'
$env:VAIPER_LLM_BASE_URL = 'http://127.0.0.1:8899/v1'
$env:VAIPER_LLM_MODEL = 'vaiper-local'
uv run --no-sync python -m workbench.server
```

Set `VAIPER_LLM_API_KEY` if the local endpoint requires a bearer token.

Alternatively use the default local Ollama connection and set `VAIPER_LLM_MODEL` to an installed model. To use OpenRouter as in the TE workbench, set `VAIPER_LLM_PROVIDER=openrouter`, `VAIPER_LLM_MODEL` to the desired model ID and `OPENROUTER_API_KEY` in the server environment. OpenRouter receives the current chat and the relevant run context, so it works only for a project whose `project.yaml` sets `data_policy: cloud_allowed`. The default, `local_only`, allows no address outside this computer. The chat labels its rules fallback when the model cannot respond.

**Results** shows the CAD dimensions, mass, and manufacturability. Expand **Named holes and faces** to highlight a feature in the preview. **Compare outline** captures a comparison outline for the current concept. Use **M7 Verification** to search the RTM by requirement or activity ID, and **M8 Simulation** for the check of the solver files, solver results, and deck downloads. Press **Escape** to close the assistant and return focus to its button.

## How the stages fit together

```mermaid
flowchart TD
    SPEC["SRB-REQ-001 Rev B"] --> M4["M4 · Generate bracket concepts"]
    M4 -->|"STEP models and DFM findings"| M5["M5 · Screen and select"]
    M5 -->|"Selected concept"| M6["M6 · Draft the DFMEA"]
    M6 -->|"Risk controls and detection tests"| M7["M7 · Build the verification plan"]
    M7 -->|"CAE load cases"| M8["M8 · Prepare solver inputs"]
    M5 -->|"Selected CAD and interface tags"| M8
    M8 -->|"Mesh, node sets and decks"| M9["M9 · Solve and assess"]
```

| Stage | What it takes in | What it does | What to inspect before proceeding |
| --- | --- | --- | --- |
| **M4 · Requirements to CAD** | [Bracket specification](inputs/srb_req_001.json), including LC4, envelope and DFM rules | Runs a 2D SIMP load-path study and builds a parametric STEP model of each concept in the project file (nine for the seat riser). Checks geometry against configured DFM rules and attaches interface selectors. | Check the model, dimensions, mass, tool access and flagged DFM rules. STEP and selector metadata live in `m4_concepts/`. |
| **M5 · Screen and select** | M4 candidates and DFM findings, plus the structural proxy | Ranks concepts using mass, DFM, stress, stiffness and first-mode estimates. The gated run carries the engineer’s selection forward. | Review the trade-offs and record the reason for any override. See `m5_screening/screening_result.json`. |
| **M6 · Draft the DFMEA** | Selected concept and bracket requirements | Drafts failure modes, effects, causes, prevention and detection controls. Flags proposed special characteristics and links risks to verification cases. | Open **M6 Risks → Review** for an individual mode. Record ratings, actions, ownership, due dates and related M7 evidence. Review history is saved alongside the draft under `m6_dfmea/`. |
| **M7 · Plan verification** | Requirements, configured load cases and DFMEA detection links | Produces eight single-foot CAE cases, six physical test plans, additional verification activities, and a 94-requirement traceability matrix (RTM). | Check fixtures, load application, acceptance criteria and requirement coverage. See `m7_dvp/dvp_package.json` and `rtm_v1.sdoc`. |
| **M8 · Prepare the CAE model** | Selected STEP and interface tags, M7 CAE cases and the [CAE SOP](inputs/cae_sop.yaml) | Uses Gmsh to produce a C3D10 mesh and node sets, checks configured mesh limits, and writes one CalculiX deck per CAE case. | Review mesh metrics, interface sets and any SOP deviations. Keep the `_mesh.inp` and `_sets.inp` includes beside each exported deck. See `m8_cae/`. |

## Stage internals

### M4 · Generate and check bracket concepts

```mermaid
flowchart TD
    S["Rear-inboard dimensions and LC4 sizing load"] --> G["Discretize the X–Z design area"]
    S --> T["Instantiate the concepts in the project file"]
    G --> E["Solve plane-stress displacements"]
    E --> D["Filter sensitivities and update material densities"]
    D --> Q{"SIMP iteration budget reached?"}
    Q -->|"No"| E
    Q -->|"Yes"| P["Write the load-path PNG"]
    T --> C["Build and fillet sheet-metal sections with holes and slots"]
    C --> M["Measure mass and envelope and attach interface tags"]
    M --> F{"Configured DFM checks pass?"}
    F -->|"Yes"| O["Export STEP and add the DFM result to the M5 input"]
    F -->|"No"| W["Export with violations for M5 screening"]
    P --> O
```

Changing a slider or asking the assistant for an explicit dimension change regenerates the active concept and its DFM report as a draft. **Solve** creates a linked run with that draft among the candidates. The 2D topology result is a reference image. The CAD geometry comes from the parametric templates.

### M5 · Screen, rank, and select

```mermaid
flowchart TD
    A["Read M4 artifacts and DFM results"] --> B["Screen working-load stress, stiffness, and first mode"]
    A --> C["Score DFM, mass, and structure"]
    B --> C
    C --> E{"All screening gates clear?"}
    E -->|"Yes"| F["Rank eligible concepts by score"]
    E -->|"No"| H["Flag failed gates or show missing results"]
    F --> R["Recommend the highest eligible concept"]
    H --> J
    R --> J{"Run mode"}
    J -->|"Demo"| K["Carry forward the recommendation"]
    J -->|"Engineer gates"| L["Record selected concept and override rationale"]
    K --> M["Send selected concept to M6 and its STEP and tags to M8"]
    L --> M
```

The built-in coarse C3D10 model screens working-load stress, stiffness and the single-foot first mode. The weights are 25% DFM, 31.25% mass and 43.75% structure. Eligibility takes precedence over score. The matrix shows each check and its margin. M5 uses unrounded values for decisions and compares a 3.6 mm target mesh with the 4.0 mm baseline when a structural result is within 5% of its limit and the other checks are passing or similarly close. The comparison flags outcome changes for review. The baseline still determines eligibility and ranking. Skipped structural analyses have no score. A demo run stops before M6 if no concept is eligible. An engineer can record an override and rationale in a gated run.

### M6 · Turn design risks into verification hooks

Open a failure mode’s review to see provisional 1–10 severity, occurrence and detection ratings and the reasoning behind them. These project-specific starting estimates use the draft effects and controls. A complete set of ratings gives a suggested priority from the published AIAG and VDA table. Engineers can change every rating and enter their own Action Priority and its approved lookup reference. Choose **Draft** for work in progress and **Engineer reviewed** after reviewing all three ratings. Evidence becomes linkable once M7 has a matching saved record. The review keeps a revision history and the original generated DFMEA draft.

```mermaid
flowchart TD
    C["Read selected concept ID and sheet thickness"] --> T["Instantiate the seat-bracket DFMEA rows"]
    T --> X["Bind functions to requirement IDs"]
    X --> F["Describe failure mode, effect, and cause"]
    F --> P["Attach prevention and detection controls"]
    P --> S["Mark safety or fit/function characteristics"]
    S --> R{"All three S/O/D ratings supplied?"}
    R -->|"No"| W["Mark Action Priority pending review"]
    R -->|"Yes"| H["Assign Action Priority using the repository helper"]
    W --> E["Export DFMEA JSON and CSV"]
    H --> E
    E --> V["Hand linked DVP IDs and requirement IDs to M7"]
```

The default generator leaves occurrence and detection pending. The workbench exposes draft rows, their evidence links, and the gate decision. The original Streamlit interface provides the rating editor for the CLI demo run.

### M7 · Assemble verification cases and their traceability

```mermaid
flowchart TD
    R["Load the requirement document ID"] --> C["Build eight single-foot CAE cases"]
    R --> P["Plan rig and external verification activities"]
    C --> D["Attach fixture tags, load vectors, and acceptance criteria"]
    P --> I["Attach sample counts, instrumentation, and acceptance criteria"]
    D --> L["Index requirements by linked DVP ID"]
    I --> L
    F["Read linked DVP and requirement IDs from M6"] --> L
    L --> E["Write DVP JSON and StrictDoc RTM"]
    E --> N["Hand CAE cases to M8"]
```

The RTM uses SRB-REQ-001 Rev B sections 4–14 for requirement IDs and section 15 for verification intent. The pipeline PDF defines module responsibilities and the demonstrator boundary. The catalog excludes the two commercial requirements from the active project, and retains the mass and nesting requirements. Each active requirement has a planned route. Test execution, evidence and approvals are still pending. M7 rejects unknown requirement IDs and broken DFMEA detection links.

| Area | Current implementation | Evidence still needed |
| --- | --- | --- |
| M4 CAD and DFM | Parameterized rear-inboard foot, nominal CAD mass and envelope, partial sheet-metal and tool access checks | OEM interface STEP and vehicle datums, full KOZ sweep, complete stamped geometry and locator features, weld nut and finish mass, bend relief, 3D nutrunner path and toolmaker review |
| M5 ranking | Working-load stress, directional stiffness and single-foot modal proxy | Multi-case coarse CAE and correlated seat and fixture stiffness |
| M6 DFMEA | Requirements-based risk draft with links to actual DVP activities | Workshop ratings and concept-specific causes, process risk review and partner lessons learned |
| LC1/2 and LC7 | Rev B section 5 rigid-body reactions from A5, used in static single-foot decks | Both seat positions, correct vehicle axes, pulse and track-lock behaviour, and fracture and retention evidence |
| LC3 and A14 misuse | Seat-back R-point moment and cushion/seat-back actuator loads routed to system verification | OEM fixture and seat geometry to resolve load reactions and measure residual set |
| LC4 | 13 kN sizing estimate at an assumed 45° for the rear-inboard foot | Confirm A4, actual load vector and seat inertia, current standard amendments, fixture and bolt/weld/contact behaviour |
| LC5 and LC6 | Traced to external vehicle verification | Vehicle CAE and tests under the applicable approval and robustness protocols |
| M8 | Repeatable mesh and deck build with tagged regions | Validated material to failure, minimum tolerance gauge, modelled and correlated joints, mesh convergence, and match to the actual test fixture |

Rev B section 15 lists 19 outline activities. Its outline groups several requirements under PPAP and omits direct routes for several individual requirements. The generated plan retains the outline's intent and adds explicit routes for those gaps. LC3 is listed under linear FEA in the outline. The repository routes it to the installed seat because the R-point moment cannot be transferred to one foot without the seat model. The Amd. 2 citation in the LC4 source row supplies the draft load basis. The applicable IS 15139 amendment and test setup remain under SRB-REG-007 review before release.

### M8 · Mesh, check, and write per-case inputs

`DVP-04-WORK` verification requires a reviewed assembly built with the minimum sheet thickness, approved coupon data, and the installed bolt, weld-nut, and fixture definitions. The saved demonstrator deck uses nominal CAD and idealized couplings. Use the **Working-load verification** card in M8 or check the engineering inputs from the project root.

```powershell
.\.venv\Scripts\python.exe -m modules.m8_cae_prep.working_load runs/your-run-id
```

Record the approved input values and references in `inputs/cae_sop.yaml`. Once the thickness basis is available, add `--export-cad <folder>` to export a lower-gauge bracket for the assembly. Check its mounting datums against the fixture CAD before meshing.

Save the reviewed main deck as `m8_cae/working_load_assembly/working_load.inp` inside the saved run. Put its includes beside the deck. Use three static steps for preload seating, the 250 N downward working load, and unloading while retaining the installed clamp. Request displacement output with `*NODE PRINT` on the same single track node in `NSET_TRACK_SEATED_REF`, `NSET_TRACK_REF`, and `NSET_TRACK_UNLOAD_REF` in those steps. Apply the working force to that node and request bracket stress output in the working-load step. The Workbench calculates residual set from the seated baseline.

In **M8 Simulation → What the working-load check still needs**, enter the engineer and review reference and register the assembly. The review records the input hashes and is invalidated by changes to the deck, includes, SOP, or DVP. Under **Run CalculiX**, choose the working-load case with the exploratory option clear. Review the numerical result and record the two analysis criteria and physical rig evidence in M7 before requesting sign-off for `SRB-PER-001`. **M7 → Working-load rig test** provides the draft data sheet.

**M4 → Concepts** shows the locating-feature status for `SRB-INT-008`. The gusseted L can export a separate provisional STEP with the specified locator and slot sizes. Use the mating drawing to confirm their positions and orientation before revising the engineering model.

```mermaid
flowchart TD
    A["Load selected STEP, interface tags, and CAE SOP"] --> B["Import the solid into Gmsh"]
    B --> C["Refine near tagged holes and slots and generate C3D10 tets"]
    C --> D["Map tagged surface nodes into CalculiX sets"]
    D --> E{"Mesh metrics and required connection sets clear?"}
    E -->|"Yes"| F["Record configured SOP pass"]
    E -->|"No"| H["Record and explain mesh or set deviations"]
    F --> J["Write common mesh and node-set includes"]
    H --> J
    J --> K["Add material, bolt couplings, and constraints"]
    L["Read M7 CAE analysis types and force vectors"] --> M["Write a static, nonlinear, or modal deck per case"]
    K --> M
    M --> N["Export decks and mesh report for M9"]
```

Minimum SICN and inverse gamma are the mesh quality measures used here. The report records the configured checks, including the required connection sets. A failed mesh check stays visible in the gate summary. All deck exports share the same mesh and node-set include files.

## Read a baseline run

1. **M4** generates the concepts for the same rear-inboard foot. A default run uses only the main concept, C7b. Add `--all-concepts` to `scripts.run_project` to compare all nine.
2. **M5** ranks the concepts using DFM, mass and structural estimates.
3. **M6 → M7** produces the selected bracket’s risk draft and traces the verification plan back to requirements such as `SRB-SAF-003`.
4. **M8** produces eight solver decks. The workbench displays the mesh report and provides the two include files used by the decks.

Workbench runs are stored in `runs/run-*/`. The CLI demo writes to `runs/full_m4_m8_demo/`. Audit entries are in `ai_log.jsonl`, named workbench decisions are in `engineer_reviews.json`, and the orchestrator’s gate summary is in `gate_approvals.json` after a full run. The command-line demo records automatic demo gates.

### Record verification evidence

Use **View criteria** beside a requirement in M7 to see each check's limit, result, status, and supporting record. Solver checks and physical rig checks appear separately. A physical report can target a single criterion. Requirement closure still uses a reviewed whole-activity report.

Open **M7 Verification → Record a test or analysis report** on a completed run. Pick the planned activity and requirement, enter the report reference, measured result, and applicable limit, and save the outcome. Add the report URL if available. A passing activity remains **Evaluated** at requirement level until a reviewer explicitly confirms the evidence covers the whole requirement. A current failure takes precedence over a pass.

Use **M8 Simulation → Run CalculiX** to queue a saved case or all saved cases. The queue shows each case’s solver status, elapsed time, log, and linked RTM status. **Cancel queue** stops the active case and leaves the remaining cases pending for **Resume unfinished cases**. Resume keeps finished cases and requires the same plan and model inputs. The run preserves evidence, input hashes, and available CalculiX output files.

In **M7 → Requirements traceability**, exploratory results from the current model stay **Evaluated**. If the deck, mesh, or node sets change, the previous solve remains in history as **Earlier model** and affected solver criteria show **Rerun needed** until there is current evidence. Records linked to an earlier version of the DVP remain visible with an **Earlier plan** label.

**M8 Simulation → Check of the solver files** lists a pass or fail for every planned deck. It checks include and node references, floor grounding, track freedom, conflicting boundary conditions, overlapping rigid or equation dependencies, and loads applied to constrained DOFs. Workbench repeats the relevant check before starting CalculiX and blocks a failed deck. The downloadable report records input hashes at check time. Stability, convergence, and fixture validity still require separate review.

The Workbench marks a saved preflight result **Recheck needed** if any deck or include it checked has changed. In M7, the single-foot modal and static crash-sizing decks are labeled **Screening only**. Use the linked installed-system or physical verification activity for requirement sign-off.

## Analysis boundary

M5 reports coarse structural screening estimates. M8 checks the configured mesh and connection-set criteria and prepares solver inputs. **M9 owns solver execution, result interpretation and pass/fail against the verification criteria.** Vehicle approval, physical validation and production release are outside this implementation. The demo uses sizing assumptions, nominal CAD gauge and idealized bolt couplings. Nonlinear decks omit plasticity until measured coupon data is supplied.

CalculiX is optional for deck generation. `python -m scripts.setup_calculix` installs CalculiX 2.24 with the PARDISO solver into `.tools/` on Windows. The runner uses `CCX_BIN`, then `ccx` on `PATH`, then that build. `python -m modules.m9_results runs/<run-id>` writes the M9 case report from saved solver evidence. See the [C5 example](examples/c5/README.md). Ollama is optional. Without it, supported dimension instructions and screening explanations use deterministic fallbacks.

## Where to make changes

| What to change | Where |
| --- | --- |
| Requirements, material targets, or CAE SOP | `inputs/` |
| Parametric templates and checks | `modules/m4_concepts/` |
| Screening, risk draft, test plan and solver decks | `modules/m5_screening/` through `modules/m8_cae_prep/` |
| Shared data contracts | `schemas/pipeline.py` |
| Stage ordering and workbench | `orchestrator.py` and `workbench/` |

