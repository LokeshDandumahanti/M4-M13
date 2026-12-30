"""M10 design optimisation.

    python -m modules.m10_optimisation study studies/<project>_m10.yaml --out runs/<name>/m10_optimisation
    python -m modules.m10_optimisation confirm runs/<name>/m10_optimisation --out runs/<new run>   # solves: ask first
    python -m modules.m10_optimisation confirm runs/<name>/m10_optimisation --out runs/<run 2> --thickness thinnest --low-memory
"""

import argparse
import json
from pathlib import Path

from modules.m10_optimisation.study import REPORT, confirm, run_study


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    study = sub.add_parser("study", help="Design of experiments, surrogate, robust optimum and trade-off set")
    study.add_argument("study", type=Path, help="Study file, for example studies/<project>_m10.yaml")
    study.add_argument("--out", type=Path, required=True, help="New output folder")
    study.add_argument("--verify", type=int, default=5, help="Candidates to check with M4 and M5, lightest first")
    check = sub.add_parser("confirm", help="Run M4 to M9 with every CalculiX case on the optimum")
    check.add_argument("study_out", type=Path, help="Folder written by the study command")
    check.add_argument("--out", type=Path, required=True, help="Run folder for the confirmation")
    check.add_argument("--resume", action="store_true", help="Keep the run and solve only the cases not completed")
    check.add_argument("--cases", nargs="*", help="Solve only these activity IDs")
    check.add_argument("--thickness", default="nominal",
                       help="nominal, thinnest (nominal minus the study's tolerance) or a value in mm")
    check.add_argument("--low-memory", action="store_true",
                       help="Solve static cases with CalculiX's iterative solver instead of PARDISO")
    args = parser.parse_args()

    if args.command == "study":
        if args.out.exists():
            parser.error(f"{args.out} already exists. Pass a new path with --out.")
        report = run_study(args.study, args.out, verify=args.verify)
        best = report["optimum"]
        print(f"[M10] optimum: {best['values']} at {best['mass_g']} g" if best else "[M10] no candidate passed")
    else:
        if args.out.exists() != args.resume:
            parser.error(f"{args.out} already exists; add --resume." if args.out.exists() else f"{args.out} does not exist to resume.")
        report = confirm(args.study_out, args.out, resume=args.resume, cases=args.cases,
                         thickness=args.thickness, low_memory=args.low_memory)
        print(json.dumps(report["confirmation"], indent=2))
    print(f"Wrote {(args.out if args.command == 'study' else args.study_out) / REPORT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
