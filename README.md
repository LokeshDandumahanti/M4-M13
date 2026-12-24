# M4–M13 engineering workbench

Local engineering workflow for parametric bracket design, screening, simulation, optimisation, manufacturing, assembly and tolerancing. Engineering decisions remain subject to review and physical validation.

## Run the app

Use Python 3.12 and uv. Install dependencies from the repository root:

```powershell
uv sync --locked --python 3.12 --extra cad --extra cae --extra ui
```

On Windows, double-click **Start-VAIPER.cmd**. It initializes the included locator proposal when missing and opens http://127.0.0.1:8876/. The launcher pauses local AI calls. An existing VAIPER instance on that port is reused.

Alternatively, start the server from the repository root:

```powershell
$env:VAIPER_DISABLE_LOCAL_AI = '1'
uv run --no-sync python -m workbench.server
```

## Modules

| Module | Purpose |
|---|---|
| M4 | Parametric concepts and geometry |
| M5 | Screening and candidate selection |
| M6 | Design risk analysis |
| M7 | Verification plan and traceability |
| M8 | Mesh and CalculiX setup |
| M9 | Nodal visualization, numerical verification and refinement evidence |
| M10 | Design of experiments, surrogate and design trade-offs |
| M11 | Manufacturing rules and process checks |
| M12 | Tool access, assembly and locating pattern checks |
| M13 | Tolerance estimates and draft drawings |

## Current quantitative evidence

- Corrected 1.6 mm mesh gives surface displacement 0.175055 mm, nodal stress p99 130.670 MPa and peak 446.395 MPa. The peak change remains 13.48%, outside the 5% convergence criterion.
- The 40-point optimisation recommends 248.58 g against 257.24 g, saving 3.37% in screening. Full FEA confirmation remains pending.
- The proposed M12 slot offset of +4 mm blocks the mirrored nominal locating pattern. It requires a matching mating-locator change and customer interface review.
- The proposed M13 operation drills the final track hole after forming. With assumed fixture and machining sigma of 0.04 mm each, it predicts 99.9935% within the unchanged diameter 0.5 mm position tolerance. Actual capability is unmeasured.

The lightweight example is in **examples/locator-tolerance-proposal**. Source sanitation changes report currency, so saved reports require regeneration and review. Their original solver hashes have not been restamped to claim a fresh solve. Changed geometry needs new FEA.

## Documents and datasets

The **deliverables** folder contains the updated workflow deck, metric slides, assumptions report, physical validation CSV template, proposal evidence and screenshots. The latest workflow deck includes the conditional M12/M13 improvements. Earlier metric slides describe earlier stage results.

The complete local Desktop package retains large raw FRD/DAT/STA evidence. Those files, Python environments, solver binaries, downloaded runtimes and scratch repositories are omitted from Git. Full nodal contour reproduction requires importing the raw evidence or running new solver cases. GPU setup remains paused.

## Verification record

Before the latest M12/M13 changes, 478 tests passed with no failures, errors or skips. Subsequently, 27 focused tests, M11–M13 integration assertions and headless checks passed. Sanitized package smoke checks passed. This publication also checks Python syntax and launcher syntax; 15 focused portability, geometry and process-model tests passed against the publishable tree. These records do not establish physical accuracy or release approval.

Run the full suite after installing dependencies:

```powershell
uv run --no-sync python -m unittest discover -s tests
```

More detailed implementation notes are in **docs/WORKBENCH-NOTES.md** and **docs/m9-m13-local-implementation.md**.

