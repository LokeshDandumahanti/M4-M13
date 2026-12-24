# Research library

The catalogue of every source found while researching M4 to M8, for seat brackets and for other vehicle brackets. The papers, their text, the reading notes and 1,433 US recalls are on upstream's laptop, in `Desktop\VAIPER Research Library`. Open `START_HERE.html` there to search them.

| File | What it holds |
|---|---|
| `sources.jsonl` | One source per line: link, topic, vehicle part, how far it was read, what it says, licence |
| `fmea_rows.jsonl` | Rows from published FMEAs of vehicle parts, with the ratings as printed |

```powershell
uv run --no-sync python -m scripts.library find "weld nut" --part "Seat"
uv run --no-sync python -m scripts.library find "washer" --text
uv run --no-sync python -m scripts.library add --title "..." --link https://... --topic "Bolts and joints" --says "..."
```

## Rules

- A source here is a lead or a reference. It is never an approved limit. The sources behind today's inputs are in the `basis.yaml` files.
- Only sources marked "Opened and read" were read. A search summary is not evidence.
- Never copy a rating from another part's FMEA. Many published rows are teaching examples.
- Before training a model, check `training_use`. "ask first" means that no licence was found. US government text is free to reuse. SimJEB is for non-commercial use only.
- Paid standards and handbooks are links only.
- 120 of the 341 saved PDFs are scans, mostly patents. `find --text` cannot see inside them.
- `used_for` names the item in `basis.yaml`. Sources in one record share the same summary.
