import json
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

from .analyst import ResearchAnalyst
from .memory import ResearchMemory
from .models import ExperimentManifest

@dataclass
class ResearchProposal:
    parent_experiment_id: str
    proposal_id: str
    title: str
    rationale: str
    hypothesis: str
    change_type: str
    proposed_changes: list[str]
    required_validation: list[str]
    guardrails: list[str]
    source_verdict: str
    researcher_mode: str = "rule_based_v0.5"

class Researcher:
    """V0.5 next-hypothesis generator.

    V0.5 intentionally starts with a deterministic researcher. It turns the
    evidence-gated analyst output into a new, immutable experiment proposal.
    No proposal is automatically executed and no existing experiment is edited.
    """

    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.memory = ResearchMemory(self.root)
        self.analyst = ResearchAnalyst(self.root)

    def _next_id(self, parent_id: str) -> str:
        base = f"{parent_id}_NEXT"
        candidate = base
        i = 2
        while self.memory.experiment_exists(candidate):
            candidate = f"{base}_{i}"
            i += 1
        return candidate

    def propose(self, experiment_id: str) -> ResearchProposal:
        analysis = self.analyst.analyze(experiment_id)
        if analysis.verdict in {"EXECUTION_FAILED", "EXECUTION_ONLY"}:
            change_type = "VALIDATION_FIRST"
            title = "Define and validate the missing research evidence"
            rationale = (
                "The source experiment does not yet provide enough evidence "
                "for a performance conclusion. The next experiment should "
                "strengthen the research protocol rather than tune the signal."
            )
            hypothesis = (
                "The observed experiment can be evaluated on an explicitly "
                "unseen period with predefined validation gates."
            )
            changes = [
                "Define an untouched out-of-sample period before execution.",
                "Record realistic cost, spread and slippage assumptions.",
                "Add a benchmark/no-signal comparison.",
                "Record leakage and survivorship checks.",
            ]
        elif analysis.verdict in {"INSUFFICIENT_EVIDENCE", "PROMISING_BUT_UNPROVEN"}:
            change_type = "ROBUSTNESS_TEST"
            title = "Test whether the observed effect survives validation"
            rationale = (
                "The source contains performance information, but one or more "
                "critical validation gates are missing. The next experiment "
                "should test robustness instead of optimizing the original result."
            )
            hypothesis = (
                "The observed effect remains economically meaningful on unseen "
                "data, across market regimes, under realistic costs, and across "
                "reasonable parameter variations."
            )
            changes = [
                "Freeze the source hypothesis and parameters.",
                "Evaluate on a genuinely unseen period.",
                "Add regime-level performance breakdowns.",
                "Run reasonable parameter/top-N sensitivity.",
                "Use realistic transaction costs, spread and slippage.",
                "Compare against a simple benchmark/no-signal baseline.",
            ]
        else:
            change_type = "CHALLENGE_TEST"
            title = "Challenge the candidate with an independent robustness test"
            rationale = (
                "All declared validation gates are present. The next step is "
                "not to optimize the candidate, but to challenge it with an "
                "independent test that could falsify the apparent edge."
            )
            hypothesis = (
                "The candidate effect remains stable under an independent "
                "challenge specification and does not depend on a narrow "
                "parameter choice or a single market regime."
            )
            changes = [
                "Use a new frozen challenge period or walk-forward split.",
                "Perturb reasonable parameters without selecting the best one.",
                "Measure performance by market regime.",
                "Stress transaction costs and slippage.",
                "Compare with benchmark and simpler alternatives.",
            ]

        proposal_id = self._next_id(experiment_id)
        required = [
            "Unseen out-of-sample evaluation",
            "Realistic costs/spread/slippage",
            "Market-regime analysis",
            "Parameter/top-N sensitivity",
            "Leakage/survivorship checks",
            "Benchmark/no-signal comparison",
        ]
        guardrails = [
            "Create a new experiment ID; never modify the parent.",
            "Keep the parent hypothesis and frozen parameters immutable.",
            "Do not execute live trades.",
            "Do not call a positive result proof of profitability.",
            "Do not select parameters based on the new test's outcome.",
        ]

        return ResearchProposal(
            parent_experiment_id=experiment_id,
            proposal_id=proposal_id,
            title=title,
            rationale=rationale,
            hypothesis=hypothesis,
            change_type=change_type,
            proposed_changes=changes,
            required_validation=required,
            guardrails=guardrails,
            source_verdict=analysis.verdict,
        )

    def save(self, proposal: ResearchProposal, output_path: Path):
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(asdict(proposal), indent=2), encoding="utf-8")

    def create_manifest(self, proposal: ResearchProposal, source_manifest: dict[str, Any]) -> dict[str, Any]:
        """Create a NEW frozen manifest from a proposal.

        It deliberately does not copy the source command/entrypoint as an
        executable research experiment. It creates a planning manifest that
        requires a future implementation step.
        """
        research = dict(source_manifest.get("research", {}))
        research.update({
            "parent_experiment_id": proposal.parent_experiment_id,
            "hypothesis": proposal.hypothesis,
            "validation": {
                "out_of_sample": False,
                "regime_test": False,
                "sensitivity": False,
                "realistic_costs": False,
                "leakage_checks": False,
                "benchmark": False,
            },
            "proposal_id": proposal.proposal_id,
            "proposal_type": proposal.change_type,
        })
        return {
            "experiment_id": proposal.proposal_id,
            "name": proposal.title,
            "frozen": True,
            "entrypoint": "workspace/TO_BE_IMPLEMENTED.py",
            "timeout_seconds": 300,
            "expected_outputs": [],
            "command": ["python", "workspace/TO_BE_IMPLEMENTED.py"],
            "repairable_files": [],
            "max_repair_attempts": 0,
            "research": research,
            "planning_only": True,
        }

    def print_proposal(self, proposal: ResearchProposal):
        print("=" * 60)
        print("AI RESEARCHER V0.5")
        print("=" * 60)
        print(f"Parent       : {proposal.parent_experiment_id}")
        print(f"Proposal ID  : {proposal.proposal_id}")
        print(f"Source       : {proposal.source_verdict}")
        print(f"Change type  : {proposal.change_type}")
        print(f"Title        : {proposal.title}")
        print()
        print("RATIONALE")
        print(f"  {proposal.rationale}")
        print()
        print("HYPOTHESIS")
        print(f"  {proposal.hypothesis}")
        print()
        print("PROPOSED CHANGES")
        for x in proposal.proposed_changes:
            print(f"  + {x}")
        print()
        print("REQUIRED VALIDATION")
        for x in proposal.required_validation:
            print(f"  - {x}")
        print()
        print("GUARDRAILS")
        for x in proposal.guardrails:
            print(f"  ! {x}")
