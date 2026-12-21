import argparse
from datetime import datetime
from pathlib import Path

from .models import ExperimentManifest
from .runner import ExperimentRunner
from .debugger import DeterministicDebugger
from .fixer import SafeFixer
from .ledger import append_run
from .memory import ResearchMemory
from .analyst import ResearchAnalyst
from .researcher import Researcher
from .loop import ResearchLoop

def print_memory(memory):
    s = memory.summary()
    print("=" * 60)
    print("RESEARCH MEMORY V0.3")
    print("=" * 60)
    print(f"Experiments   : {s['counts']['experiments']}")
    print(f"Runs          : {s['counts']['runs']}")
    print(f"Lineage edges : {s['counts']['lineage_edges']}")
    print()
    for e in s["experiments"]:
        print(
            f"{e['experiment_id']} | parent={e['parent_experiment_id'] or '-'} "
            f"| status={e['status']} | frozen={e['frozen']}"
        )
    print()
    for edge in s["lineage"]:
        print(f"{edge['parent_experiment_id']} -> {edge['experiment_id']}")

def run_experiment(manifest_path, root):
    manifest = ExperimentManifest.load(manifest_path)
    memory = ResearchMemory(root)

    if not memory.experiment_exists(manifest.experiment_id):
        memory.record_experiment(manifest)

    run_stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_id = f"{manifest.experiment_id}_{run_stamp}"
    run_dir = root / "results" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    runner = ExperimentRunner(root)
    debugger = DeterministicDebugger()
    fixer = SafeFixer(root)

    print("=" * 60)
    print("AUTONOMOUS INTRADAY QUANT RESEARCH AGENT V0.4")
    print("=" * 60)
    print(f"Experiment : {manifest.experiment_id}")
    print(f"Name       : {manifest.name}")
    print(f"Frozen     : {manifest.frozen}")
    print(f"Parent     : {manifest.research.get('parent_experiment_id', '') or '-'}")
    print(f"Max repairs: {manifest.max_repair_attempts}")
    print()

    for attempt in range(1, manifest.max_repair_attempts + 2):
        print(f"--- ATTEMPT {attempt} ---")
        result = runner.run(manifest)

        (run_dir / f"attempt_{attempt}_stdout.txt").write_text(result.stdout or "", encoding="utf-8")
        (run_dir / f"attempt_{attempt}_stderr.txt").write_text(result.stderr or "", encoding="utf-8")

        diagnosis = debugger.diagnose(result.stderr, result.stdout)

        if result.status == "COMPLETED":
            print("STATUS     : COMPLETED")
            memory.record_result(manifest.experiment_id, run_id, result, final_status="COMPLETED")
            break

        print(f"STATUS     : {result.status}")
        if result.stderr:
            print("ERROR      :", result.stderr.strip().splitlines()[-1])

        if attempt > manifest.max_repair_attempts:
            print("NO MORE REPAIR ATTEMPTS.")
            memory.record_result(
                manifest.experiment_id, run_id, result,
                diagnosis=diagnosis, final_status="FAILED"
            )
            break

        print(f"DIAGNOSIS  : {diagnosis.message}")
        repair = fixer.repair_undefined_name(diagnosis, manifest.repairable_files)
        print(f"REPAIR     : {repair.message}")

        memory.record_result(
            manifest.experiment_id, run_id, result,
            diagnosis=diagnosis,
            repair_applied=repair.applied,
            final_status="RECOVERING"
        )

        append_run(root / "ledger" / "research_runs.csv", {
            "experiment_id": manifest.experiment_id,
            "attempt": attempt,
            "status": result.status,
            "duration_seconds": f"{result.duration_seconds:.3f}",
            "return_code": result.return_code,
            "error_type": result.error_type,
            "error_message": result.error_message,
            "diagnosis_category": diagnosis.category,
            "diagnosis_message": diagnosis.message,
            "repair_applied": repair.applied,
            "repair_message": repair.message,
        })

        if not repair.applied:
            print("SELF-REPAIR STOPPED: no safe supported repair.")
            break

        print("RERUN      : starting repaired experiment...")

    print()
    print(f"Run artifacts: {run_dir.relative_to(root)}")
    print("Research memory:")
    print(f"  {(root/'memory'/'experiments.csv').relative_to(root)}")
    print(f"  {(root/'memory'/'experiment_results.csv').relative_to(root)}")
    print(f"  {(root/'memory'/'lineage.csv').relative_to(root)}")

def main():
    parser = argparse.ArgumentParser(
        description="Autonomous Intraday Quant Research Agent V0.4"
    )
    sub = parser.add_subparsers(dest="action", required=True)

    run_parser = sub.add_parser("run")
    run_parser.add_argument("--manifest", required=True)

    sub.add_parser("memory").add_argument("view", choices=["summary"])

    analyze = sub.add_parser("analyze")
    analyze.add_argument("--experiment", required=True)

    propose = sub.add_parser("propose")
    propose.add_argument("--experiment", required=True)
    propose.add_argument("--manifest", required=False)

    loop = sub.add_parser("loop")
    loop.add_argument("--experiment", required=True)
    loop.add_argument("--max-cycles", type=int, default=2)
    loop.add_argument("--demo", action="store_true")

    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]

    if args.action == "run":
        run_experiment((root / args.manifest).resolve(), root)
    elif args.action == "memory":
        print_memory(ResearchMemory(root))
    elif args.action == "analyze":
        analyst = ResearchAnalyst(root)
        analysis = analyst.analyze(args.experiment)
        analyst.print_report(analysis)
        out = root / "results" / f"{args.experiment}_analysis_v041.json"
        analyst.save(analysis, out)
        print()
        print(f"Analysis JSON: {out.relative_to(root)}")
    elif args.action == "loop":
        if args.max_cycles < 1 or args.max_cycles > 10:
            raise ValueError("--max-cycles must be between 1 and 10")
        loop = ResearchLoop(root, max_cycles=args.max_cycles)
        loop.run(args.experiment, demo=args.demo)
    elif args.action == "propose":
        researcher = Researcher(root)
        proposal = researcher.propose(args.experiment)
        researcher.print_proposal(proposal)
        out = root / "results" / f"{proposal.proposal_id}_proposal_v05.json"
        researcher.save(proposal, out)
        print()
        print(f"Proposal JSON: {out.relative_to(root)}")

        if args.manifest:
            manifest_path = (root / args.manifest).resolve()
            source = json.loads(manifest_path.read_text(encoding="utf-8"))
            generated = researcher.create_manifest(proposal, source)
            manifest_out = root / "config" / f"{proposal.proposal_id}.json"
            manifest_out.write_text(json.dumps(generated, indent=2), encoding="utf-8")
            print(f"Planning manifest: {manifest_out.relative_to(root)}")

if __name__ == "__main__":
    main()
