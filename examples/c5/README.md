# Reproduce the C5 example

From the repository root, use Python 3.12 and install the locked dependencies. The example was checked with Python 3.12.13 on Windows. The version lock also selects the CAD, meshing, and numerical libraries.

```powershell
uv sync --locked --python 3.12 --extra cad --extra cae --extra ui
uv run --no-sync python -m scripts.run_c5_example
```

The command runs M4–M8 with only `C5_gusseted_L_2p8` as the candidate and writes a new `runs/c5-example/`. It takes several minutes and requires no model server or CalculiX executable. Expect one screening candidate, 10 DFMEA modes, 94 linked requirements, and eight decks. Check `m8_cae/preflight_report.json` for their constraint checks. Mesh face numbering, hashes, counts, and numerical outputs can vary with the platform and library version.

Start the [Workbench](http://127.0.0.1:8876) with `uv run --no-sync python -m workbench.server` and choose the new demo run. From the shell, use `--out runs/c5-example-2` for a separate run. The default and sample output directories are ignored by Git.

## Optional CalculiX run

Install CalculiX 2.24 with the PARDISO solver once. On Windows, the setup script downloads the official dhondt.de package and Intel's MKL runtime from PyPI, checks their pinned SHA-256 hashes, and unpacks them into the Git-ignored `.tools/` folder.

```powershell
uv run --no-sync python -m scripts.setup_calculix
```

The runner uses `CCX_BIN` first, then `ccx` on `PATH`, then the `.tools/` build. It sets the solver thread counts to the number of physical cores unless `OMP_NUM_THREADS`, `MKL_NUM_THREADS` or the `CCX_NPROC_*` variables are already set. Hyper-threads made the solves up to three times slower on an 8-core laptop.

Measured on the C5 mesh (228k nodes, 8 threads): linear static and modal decks run in about 90 s each with the build's default PaStiX solver. PaStiX crashes on the NLGEOM crash decks after the first increment, so `inputs/cae_sop.yaml` selects PARDISO for `nonlinear_static`. PARDISO was no faster for linear decks and about 2.7 times slower for the modal deck. Each nonlinear deck takes 30 to 35 minutes in the full run, so `--solve all` takes about two and a half hours. Solve one case, or all eight, and write the M9 report:

```powershell
uv run --no-sync python -m scripts.run_c5_example --out runs/c5-stiffness-example --solve DVP-04-STIFF-X
uv run --no-sync python -m scripts.run_c5_example --out runs/c5-all-cases --solve all
```

The optional solve uses the nominal exploratory deck. Its evidence JSON and available `.dat`, `.sta`, and `.frd` outputs are under `verification_evidence/`. Read the acceptance status and engineering validity in the JSON before interpreting the metrics. This example leaves engineering approval pending.

## M9 case report

`python -m modules.m9_results runs/<run-id>` reads the plan, the deck manifest and the saved solver evidence, then writes `m9_results/m9_report.json`. Each case keeps four statuses apart: whether the solver completed, whether the result still matches the current plan and deck inputs, whether the captured values meet the configured checks, and the model's engineering validity. A case without output stays `NOT_EVALUATED`. A value the solver did not print makes the case `INCOMPLETE`. Single-foot modal and crash-sizing cases are flagged as screening evidence.

## Small parser fixture

[`working-load-synthetic.dat`](working-load-synthetic.dat) is a hand-authored CalculiX-style excerpt using representative C5 values. It contains one loaded displacement vector, a 72.67 MPa stress example, and a zero unload reading. It is suitable for a fast M9 parser test. Real C5's elastic model cannot predict permanent set, so a zero unload reading from that model remains **Not evaluated** as evidence for the 0.1 mm residual limit.

```powershell
uv run --no-sync python -m unittest tests.test_c5_example -v
```

See [the M9–M13 integration notes](../../docs/m9-m13-handoff.md) for the output files and evidence contract.
