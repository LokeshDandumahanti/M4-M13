"""M12 assembly and joining: python -m modules.m12_dfa runs/<run> studies/<project>_assembly.yaml [--concept ID]"""

import argparse
from pathlib import Path

from modules.m12_dfa.check import REPORT, check_run


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("assembly", type=Path, help="Assembly file, for example studies/<project>_assembly.yaml")
    parser.add_argument("--concept", help="Concept in the run (default: the one M8 meshed)")
    args = parser.parse_args()
    report = check_run(args.run, args.assembly, concept_id=args.concept)
    for a in report["tool_access"]:
        print(f"[M12] tool {a['hole']:18s} {a['status']}  interference {a['interference_mm3']} mm3, "
              f"largest clear Ø{a['largest_clear_diameter_mm']} mm")
    print(f"[M12] mistake-proofing {report['mistake_proofing']['status']}: {report['mistake_proofing'].get('findings')}")
    for line in report["requirements"]:
        print(f"      {line['req_id']:12s} {line['status']:14s} {line['evidence'][:110]}")
    print(f"Wrote {args.run / 'm12_dfa' / REPORT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
