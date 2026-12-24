# Saved seat-riser runs

`uv run --no-sync python -m scripts.example_runs` unpacks these into `runs/`, where the workbench finds them. It never changes a run that is already there.

| File | Contents |
|---|---|
| `c7b-full.zip` | C7b in 3.2 mm sheet, all 8 CalculiX cases solved |
| `c7b-thin.zip` | C7b in 2.85 mm sheet, all 8 CalculiX cases solved. The RFQ asks for minimum thickness (SRB-MAT-008) but gives no number, so 2.85 mm is an assumption |
| `c8-nominal.zip` | C8 in 3.2 mm sheet, all 8 CalculiX cases solved |
| `all-concepts.zip` | All 9 concepts through M4 and M5, then C7b through M6 to M8. Not solved |

Each holds the CAD, screening, DFMEA, test plan, mesh, decks and the results read from the solver.

- **Left out:** the raw CalculiX output (`.dat` and `.frd`). The manifest still lists those files and their hashes. To get them again, solve the case.
- **Mesh check:** `c7b-thin` keeps the results of its finer-mesh check, without that check's model files.
- **Changed:** folder paths of the computer that made the run were shortened, and the manifest hash of each file changed that way was updated.
- `LC1`, `LC2`, `LC4` and `LC7` are screening cases. Do not quote their stresses as strength results.
