import argparse
import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from .models import ExperimentManifest
from .runner import ExperimentRunner
from .debugger import DeterministicDebugger
from .fixer import SafeFixer
from .ledger import append_run

def main():
    parser = argparse.ArgumentParser(description="Autonomous Intraday Quant Research Agent V0.2")
    sub = parser.add_subparsers(dest="action", required=True)

    run_parser = sub.add_parser("run")
    run_parser.add_argument("--manifest", required=True)

    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]

    if args.action == "run":
        manifest_path = (root / args.manifest).resolve()
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest = ExperimentManifest.from_dict(data)

        run_stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        run_dir = root / "results" / f"{manifest.experiment_id}_{run_stamp}"
        run_dir.mkdir(parents=True, exist_ok=True)

        runner = ExperimentRunner(root)
        debugger = DeterministicDebugger()
        fixer = SafeFixer(root)

        print("=" * 60)
        print("AUTONOMOUS INTRADAY QUANT RESEARCH AGENT V0.2")
        print("=" * 60)
        print(f"Experiment : {manifest.experiment_id}")
        print(f"Name       : {manifest.name}")
        print(f"Frozen     : {manifest.frozen}")
        print(f"Max repairs: {manifest.max_repair_attempts}")
        print()

        for attempt in range(1, manifest.max_repair_attempts + 2):
            print(f"--- ATTEMPT {attempt} ---")
            result = runner.run(manifest)

            (run_dir / f"attempt_{attempt}_stdout.txt").write_text(result.stdout or "", encoding="utf-8")
            (run_dir / f"attempt_{attempt}_stderr.txt").write_text(result.stderr or "", encoding="utf-8")

            diagnosis = debugger.diagnose(result.stderr, result.stdout)
            repair_applied = False
            repair_message = ""

            if result.status == "COMPLETED":
                print("STATUS     : COMPLETED")
                append_run(root/"ledger"/"research_runs.csv", {
                    "experiment_id": manifest.experiment_id,
                    "attempt": attempt,
                    "status": result.status,
                    "duration_seconds": f"{result.duration_seconds:.3f}",
                    "return_code": result.return_code,
                    "error_type": result.error_type,
                    "error_message": result.error_message,
                    "diagnosis_category": "",
                    "diagnosis_message": "",
                    "repair_applied": False,
                })
                break

            print(f"STATUS     : {result.status}")
            if result.stderr:
                print("ERROR      :", result.stderr.strip().splitlines()[-1])

            if attempt > manifest.max_repair_attempts:
                append_run(root/"ledger"/"research_runs.csv", {
                    "experiment_id": manifest.experiment_id,
                    "attempt": attempt,
                    "status": result.status,
                    "duration_seconds": f"{result.duration_seconds:.3f}",
                    "return_code": result.return_code,
                    "error_type": result.error_type,
                    "error_message": result.error_message,
                    "diagnosis_category": diagnosis.category,
                    "diagnosis_message": diagnosis.message,
                })
                print("NO MORE REPAIR ATTEMPTS.")
                break

            print(f"DIAGNOSIS  : {diagnosis.message}")

            repair = fixer.repair_undefined_name(diagnosis, manifest.repairable_files)
            repair_applied = repair.applied
            repair_message = repair.message
            print(f"REPAIR     : {repair_message}")

            append_run(root/"ledger"/"research_runs.csv", {
                "experiment_id": manifest.experiment_id,
                "attempt": attempt,
                "status": result.status,
                "duration_seconds": f"{result.duration_seconds:.3f}",
                "return_code": result.return_code,
                "error_type": result.error_type,
                "error_message": result.error_message,
                "diagnosis_category": diagnosis.category,
                "diagnosis_message": diagnosis.message,
                "repair_applied": repair_applied,
                "repair_message": repair_message,
            })

            if not repair_applied:
                print("SELF-REPAIR STOPPED: no safe supported repair.")
                break

            print("RERUN     : starting repaired experiment...")
        else:
            print("FAILED: unexpected control-flow state.")

        print()
        print(f"Run artifacts: {run_dir.relative_to(root)}")
        print(f"Ledger       : {(root/'ledger'/'research_runs.csv').relative_to(root)}")

if __name__ == "__main__":
    main()
