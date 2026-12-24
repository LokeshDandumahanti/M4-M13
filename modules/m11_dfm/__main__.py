"""M11 sheet-metal manufacturability.

    python -m modules.m11_dfm check runs/<run> --study studies/<project>_dfm.yaml [--k-factor 0.4] [--shop shop.yaml]
    python -m modules.m11_dfm apply runs/<run> approved_fixes.yaml --out runs/<run>/m11_dfm/corrected
"""

import argparse
import json
from pathlib import Path

from modules.m11_dfm.check import REPORT, apply_fixes, check_run


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="Rule report, flat pattern DXF, springback and proposed fixes")
    check.add_argument("run", type=Path)
    check.add_argument("--concept", help="Concept in the run (default: the one M8 meshed)")
    check.add_argument("--k-factor", type=float, help="Stated K-factor; without it both ends of the range are unfolded")
    check.add_argument("--shop", type=Path, help="M0 shop capability profile with stocked_sheet_mm")
    check.add_argument("--study", type=Path, help="Requirement links and stated K-factor, for example studies/<project>_dfm.yaml")
    apply = sub.add_parser("apply", help="Rebuild with the fixes an engineer approved")
    apply.add_argument("run", type=Path)
    apply.add_argument("fixes", type=Path, help="YAML with approver and approved: [{parameter, to}]")
    apply.add_argument("--out", type=Path, required=True)
    apply.add_argument("--concept")
    args = parser.parse_args()

    if args.command == "check":
        report = check_run(args.run, concept_id=args.concept, k_factor=args.k_factor, shop_path=args.shop,
                           study_path=args.study)
        print(f"[M11] {report['concept_id']}: rules {report['summary']}, flat pattern {report['flat_pattern']['status']}, "
              f"{len(report['fixes'])} proposed fixes")
        for line in report["requirements"]:
            print(f"      {line['req_id']:12s} {line['status']:14s} {line['evidence']}")
        print(f"Wrote {args.run / 'm11_dfm' / REPORT}")
    else:
        print(json.dumps(apply_fixes(args.run, args.fixes, args.out, concept_id=args.concept), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
