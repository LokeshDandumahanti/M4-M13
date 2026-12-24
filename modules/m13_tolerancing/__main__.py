"""M13 tolerancing and drawing: python -m modules.m13_tolerancing runs/<run> studies/<project>_tolerancing.yaml [--concept ID]"""

import argparse
from pathlib import Path

from modules.m13_tolerancing.stack import REPORT, run


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("tolerancing", type=Path, help="Tolerancing file, for example studies/<project>_tolerancing.yaml")
    parser.add_argument("--concept", help="Concept in the run (default: the one M8 meshed)")
    parser.add_argument("--no-drawing", action="store_true", help="Skip the PDF and DXF drawing")
    args = parser.parse_args()
    report = run(args.run, args.tolerancing, concept_id=args.concept, with_drawing=not args.no_drawing)
    for p in report["hole_positions"]:
        print(f"[M13] {p['feature']:18s} {p['status']}  {100 * p['share_within_tolerance']:.2f}% within "
              f"Ø{p['position_tolerance_dia_mm']:g}, p99 radial {p['radial_error_p99_mm']} mm, bends {p['bends_between']}"
              + (f", bend tolerance needed ±{p['bend_tolerance_needed_deg']}°" if p["bend_tolerance_needed_deg"] else ""))
    for line in report["requirements"]:
        print(f"      {line['req_id']:12s} {line['status']:8s} {line['evidence'][:120]}")
    print(f"Wrote {args.run / 'm13_tolerancing' / REPORT} and {', '.join(report['files'].values())}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
