# C5 reference results

Outputs of run `c5-v3-20261222` on upstream's laptop. The general version must reproduce them.
Run `python -m scripts.compare_c5_baseline runs/<new C5 run>` to compare. `scripts.run_c5_example` uses the inputs of
that day. Add `--present-inputs` to see C5 with the changes that upstream approved on 22 December 2026.

- The 8 decks, plan, DFMEA, screening and mesh report come from M4 to M8.
- `m9_results/m9_report.json` holds the results of all 8 CalculiX solves.
- The mesh (20 MB), node sets and raw solver outputs are not here. They stay in
  `C:\Users\jackf\projects\IITM\M4-M8\runs\c5-v3-20261222`.
- Do not edit these files. If a C5 result has to change on purpose, record why and get upstream's OK first.
