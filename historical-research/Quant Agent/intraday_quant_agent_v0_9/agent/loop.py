import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .analyst import ResearchAnalyst
from .researcher import Researcher
from .runner import ExperimentRunner
from .debugger import DeterministicDebugger
from .fixer import SafeFixer
from .memory import ResearchMemory
from .models import ExperimentManifest
from .ledger import append_run


class ResearchLoop:
    """V0.6 controlled closed-loop research orchestrator.

    The loop is deliberately bounded:
      analyze -> propose -> materialize new experiment -> execute ->
      analyze -> repeat

    It never edits a parent experiment. Planning-only proposals are not
    executed. Demo mode can materialize a clearly synthetic validation fixture
    so the orchestration can be tested without pretending it is market evidence.
    """

    def __init__(self, root: Path, max_cycles: int = 2):
        self.root = Path(root).resolve()
        self.max_cycles = max_cycles
        self.memory = ResearchMemory(self.root)
        self.analyst = ResearchAnalyst(self.root)
        self.researcher = Researcher(self.root)
        self.runner = ExperimentRunner(self.root)
        self.debugger = DeterministicDebugger()
        self.fixer = SafeFixer(self.root)

    def _load_manifest_for_experiment(self, experiment_id):
        for p in (self.root / "config").glob("*.json"):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            if data.get("experiment_id") == experiment_id:
                return data, p
        raise ValueError(f"No manifest found for experiment: {experiment_id}")

    def _materialize_demo_child(self, proposal, parent_manifest):
        """Create a clearly labelled synthetic child for loop testing only."""
        child_id = proposal.proposal_id
        manifest_path = self.root / "config" / f"{child_id}.json"

        # A closed-loop orchestration test should be executable. This child is
        # synthetic by design and is never represented as market evidence.
        research = dict(parent_manifest.get("research", {}))
        research.update({
            "parent_experiment_id": proposal.parent_experiment_id,
            "hypothesis": proposal.hypothesis,
            "proposal_id": child_id,
            "proposal_type": proposal.change_type,
            "synthetic_fixture": True,
            "validation": {
                "out_of_sample": True,
                "regime_test": True,
                "sensitivity": True,
                "realistic_costs": True,
                "leakage_checks": True,
                "benchmark": True
            }
        })
        data = {
            "experiment_id": child_id,
            "name": "V0.6 SYNTHETIC CLOSED-LOOP VALIDATION ONLY",
            "frozen": True,
            "entrypoint": "workspace/closed_loop_demo.py",
            "timeout_seconds": 30,
            "expected_outputs": ["workspace/closed_loop_demo_output.csv"],
            "command": ["python", "workspace/closed_loop_demo.py"],
            "repairable_files": [],
            "max_repair_attempts": 0,
            "research": research
        }
        manifest_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return manifest_path

    def _execute_manifest(self, manifest_path):
        manifest = ExperimentManifest.load(manifest_path)
        if not self.memory.experiment_exists(manifest.experiment_id):
            self.memory.record_experiment(manifest)

        run_stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        run_id = f"{manifest.experiment_id}_{run_stamp}"
        run_dir = self.root / "results" / run_id
        run_dir.mkdir(parents=True, exist_ok=True)

        final_status = "FAILED"
        for attempt in range(1, manifest.max_repair_attempts + 2):
            result = self.runner.run(manifest)
            (run_dir / f"attempt_{attempt}_stdout.txt").write_text(
                result.stdout or "", encoding="utf-8"
            )
            (run_dir / f"attempt_{attempt}_stderr.txt").write_text(
                result.stderr or "", encoding="utf-8"
            )
            diagnosis = self.debugger.diagnose(result.stderr, result.stdout)

            if result.status == "COMPLETED":
                final_status = "COMPLETED"
                self.memory.record_result(
                    manifest.experiment_id, run_id, result,
                    final_status=final_status
                )
                break

            if attempt > manifest.max_repair_attempts:
                self.memory.record_result(
                    manifest.experiment_id, run_id, result,
                    diagnosis=diagnosis, final_status=final_status
                )
                break

            repair = self.fixer.repair_undefined_name(
                diagnosis, manifest.repairable_files
            )
            self.memory.record_result(
                manifest.experiment_id, run_id, result,
                diagnosis=diagnosis,
                repair_applied=repair.applied,
                final_status="RECOVERING"
            )
            append_run(self.root / "ledger" / "research_runs.csv", {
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
                break

        return run_id, final_status

    def run(self, start_experiment_id, demo=False):
        current_id = start_experiment_id
        history = []

        for cycle in range(1, self.max_cycles + 1):
            print("=" * 60)
            print(f"V0.6 CLOSED-LOOP RESEARCH — CYCLE {cycle}/{self.max_cycles}")
            print("=" * 60)
            print(f"Current experiment: {current_id}")

            analysis = self.analyst.analyze(current_id)
            print(f"Analyst verdict    : {analysis.verdict}")

            proposal = self.researcher.propose(current_id)
            print(f"Research proposal  : {proposal.proposal_id}")
            print(f"Change type        : {proposal.change_type}")

            parent_manifest, _ = self._load_manifest_for_experiment(current_id)

            if not demo:
                # Normal mode stops at a planning-only proposal. This prevents
                # the agent from fabricating implementation details.
                proposal_path = self.root / "proposals" / f"{proposal.proposal_id}.json"
                self.researcher.save(proposal, proposal_path)
                print("ACTION             : proposal saved; implementation required")
                history.append({
                    "cycle": cycle,
                    "experiment_id": current_id,
                    "verdict": analysis.verdict,
                    "proposal_id": proposal.proposal_id,
                    "executed": False
                })
                break

            child_manifest = self._materialize_demo_child(
                proposal, parent_manifest
            )
            print(f"Demo child manifest : {child_manifest.relative_to(self.root)}")

            child_id = proposal.proposal_id
            run_id, final_status = self._execute_manifest(child_manifest)
            print(f"Child run status    : {final_status}")

            child_analysis = self.analyst.analyze(child_id)
            print(f"Child verdict       : {child_analysis.verdict}")

            history.append({
                "cycle": cycle,
                "experiment_id": current_id,
                "verdict": analysis.verdict,
                "proposal_id": child_id,
                "executed": True,
                "run_id": run_id,
                "child_status": final_status,
                "child_verdict": child_analysis.verdict
            })

            current_id = child_id

            # Stop a demo chain after a successful cycle if it reaches a
            # validated-gates verdict; otherwise the cycle budget controls it.
            if child_analysis.verdict == "ROBUST_CANDIDATE_REQUIRES_REVIEW":
                print("STOP REASON        : validation gates present; human review required")
                break

        out = self.root / "results" / "v06_loop_summary.json"
        out.write_text(json.dumps({
            "start_experiment_id": start_experiment_id,
            "max_cycles": self.max_cycles,
            "demo_mode": demo,
            "history": history
        }, indent=2), encoding="utf-8")
        print()
        print(f"Loop summary       : {out.relative_to(self.root)}")
        return history
