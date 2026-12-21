import argparse
from pathlib import Path
import json

from .controller import AutonomousGuardedController


def main():
    parser = argparse.ArgumentParser(description="Intraday Quant Agent V0.12")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser(
        "run-v35-guarded",
        help="Run the guarded autonomous V35 prospective pipeline."
    )
    p.add_argument("--workspace", required=True)
    p.add_argument("--v09-root", required=True)
    p.add_argument("--collector-root", required=True)
    p.add_argument("--collector-python")
    p.add_argument("--collector-timeout", type=int, default=900)

    args = parser.parse_args()

    result = AutonomousGuardedController(
        workspace=args.workspace,
        v09_root=args.v09_root,
        collector_root=args.collector_root,
        collector_python=args.collector_python,
        collector_timeout=args.collector_timeout,
    ).run()

    print("=" * 72)
    print("AUTONOMOUS PROSPECTIVE GUARD V0.12")
    print("=" * 72)
    print(f"Run ID             : {result.run_id}")
    print(f"Workspace          : {result.workspace}")
    print(f"Collector root     : {result.collector_root}")
    print(f"Guard status       : {result.guard_status}")
    for step in result.steps:
        print(f"{step['name']:<20}: {step['status']}")
    print(f"Prospective dates  : {', '.join(result.prospective_dates or []) or 'NONE'}")
    print(f"Maturity gate      : {result.maturity_gate}")
    print(f"Mode               : {result.mode}")
    print(f"Hypothesis allowed : {result.hypothesis_allowed}")
    print(f"Decision            : {result.decision}")
    out = Path(__file__).resolve().parents[1] / "results" / f"{result.run_id}.json"
    print(f"Controller record  : {out}")
    print("=" * 72)


if __name__ == "__main__":
    main()
