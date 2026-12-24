# C6 reference results

Outputs of run `c6-full` on upstream's laptop, on 22 December 2026, before any AI drafting was added.
A run without AI lines and with the saved inputs must reproduce them. On 22 December 2026 upstream changed the clamp size, LC4,
the failure modes and a forming rule, so these results no longer describe the present design.

```powershell
uv run --no-sync python -m scripts.run_project seat_riser --all-concepts --saved-inputs --out runs/<name>
uv run --no-sync python -m scripts.compare_general_baseline runs/<name> --c6
```

- Use `--all-concepts`. The reference screened all six concepts and took the one M5 recommends, which is C6.
- A run without solves reports `m9_results/m9_report.json` as NOT RUN. That is not a match.
- The mesh, node sets, DFMEA table, RTM and load-path image are kept as hashes in `c6_run_files.json`.
- LC1, LC2, LC4 and LC7 are screening only. Their stresses are not strength results.
- Do not edit these files. If a C6 result has to change on purpose, record why and get upstream's OK first.
