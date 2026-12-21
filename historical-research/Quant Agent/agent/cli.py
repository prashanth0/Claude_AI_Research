
import argparse
from pathlib import Path
import json

from .models import ExperimentManifest
from .runner import ExperimentRunner
from .ledger import ResearchLedger

def main():
    parser = argparse.ArgumentParser(
        prog="intraday-quant-agent",
        description="Autonomous Intraday Quant Research Agent V0.1"
    )
    sub = parser.add_subparsers(dest="action", required=True)

    run = sub.add_parser("run", help="Run a frozen experiment")
    run.add_argument("--manifest", required=True)

    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]

    if args.action == "run":
        manifest_path = (root / args.manifest).resolve()
        manifest = ExperimentManifest.load(manifest_path)

        print("=" * 60)
        print("AUTONOMOUS INTRADAY QUANT RESEARCH AGENT V0.1")
        print("=" * 60)
        print(f"Experiment : {manifest.experiment_id}")
        print(f"Name       : {manifest.name}")
        print(f"Frozen     : {manifest.frozen}")
        print(f"Entrypoint : {manifest.entrypoint}")
        print()

        runner = ExperimentRunner(root)
        result = runner.run(manifest)

        ledger = ResearchLedger(root / "ledger" / "research_runs.csv")
        ledger.append(result)

        print(f"STATUS     : {result.status}")
        print(f"Duration   : {result.duration_seconds}s")
        print(f"Return code: {result.return_code}")
        print(f"Run result : results/{result.run_id}/run_result.json")

        if result.missing_outputs:
            print("Missing outputs:")
            for item in result.missing_outputs:
                print(f"  - {item}")

if __name__ == "__main__":
    main()
