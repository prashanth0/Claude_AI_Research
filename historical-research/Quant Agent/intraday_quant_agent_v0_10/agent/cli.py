import argparse
from pathlib import Path

from .controller import AutonomousResearchController


def main():
    parser = argparse.ArgumentParser(
        description="Intraday Quant Agent V0.10 Autonomous Research Controller"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser(
        "run-v35",
        help="Run the bounded autonomous V35 research controller."
    )
    p.add_argument("--workspace", required=True)
    p.add_argument("--v09-root", required=True)
    p.add_argument("--timeout", type=int, default=900)

    args = parser.parse_args()

    if args.command == "run-v35":
        controller = AutonomousResearchController(
            controller_root=Path(__file__).resolve().parents[1],
            workspace=Path(args.workspace),
            v09_root=Path(args.v09_root),
            timeout=args.timeout,
        )
        controller.run_once()


if __name__ == "__main__":
    main()
