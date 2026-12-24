"""Assess a run's CAE evidence: python -m modules.m9_results runs/<run-id>"""

import argparse
from pathlib import Path

from modules.m9_results.assess import REPORT_PATH, assess_run, format_report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="Run directory")
    args = parser.parse_args()
    report = assess_run(args.run)
    print(format_report(report))
    print(f"Wrote {args.run / REPORT_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
