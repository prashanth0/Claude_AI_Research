import csv
import json
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

@dataclass
class Analysis:
    experiment_id: str
    verdict: str
    evidence_level: str
    evidence: list[str]
    concerns: list[str]
    robustness_checks: list[str]
    next_questions: list[str]
    metrics: dict[str, Any]
    analyst_mode: str = "evidence_gated_v0.4.1"

class ResearchAnalyst:
    """V0.4.1 evidence-gated research analyst.

    Key rule:
    Successful code execution is NOT evidence of a trading edge.

    A real performance verdict requires explicit performance metrics plus
    appropriate validation metadata. Missing gates force a conservative verdict.
    """

    PERFORMANCE_KEYS = {
        "cagr", "sharpe", "max_drawdown", "win_rate",
        "total_return", "annualized_volatility"
    }

    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.memory = self.root / "memory"

    def _read_rows(self, path: Path):
        if not path.exists():
            return []
        with path.open(newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def _experiment(self, experiment_id):
        rows = [r for r in self._read_rows(self.memory / "experiments.csv")
                if r.get("experiment_id") == experiment_id]
        return rows[-1] if rows else None

    def _latest_result(self, experiment_id):
        rows = [r for r in self._read_rows(self.memory / "experiment_results.csv")
                if r.get("experiment_id") == experiment_id]
        return rows[-1] if rows else None

    def _find_output_metrics(self, experiment_id, exp):
        """Find a CSV output declared by the experiment and parse metric/value rows."""
        metrics = {}
        outputs = exp.get("expected_outputs", "")
        if not outputs:
            # V0.3 memory does not currently persist expected_outputs, so inspect
            # the manifest if it can be found under config.
            config_dir = self.root / "config"
            for p in config_dir.glob("*.json"):
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if data.get("experiment_id") == experiment_id:
                    outputs = json.dumps(data.get("expected_outputs", []))
                    break

        try:
            output_list = json.loads(outputs) if outputs else []
        except Exception:
            output_list = []

        for rel in output_list:
            path = self.root / rel
            if not path.exists() or path.suffix.lower() != ".csv":
                continue
            try:
                with path.open(newline="", encoding="utf-8") as f:
                    rows = list(csv.reader(f))
                if not rows:
                    continue
                header = [x.strip().lower() for x in rows[0]]
                if "metric" in header and "value" in header:
                    mi, vi = header.index("metric"), header.index("value")
                    for row in rows[1:]:
                        if len(row) <= max(mi, vi):
                            continue
                        key = row[mi].strip().lower()
                        try:
                            metrics[key] = float(row[vi])
                        except ValueError:
                            metrics[key] = row[vi]
            except Exception:
                continue
        return metrics

    @staticmethod
    def _float(row, key):
        try:
            return float(row.get(key, ""))
        except (TypeError, ValueError):
            return None

    def analyze(self, experiment_id: str) -> Analysis:
        exp = self._experiment(experiment_id)
        result = self._latest_result(experiment_id)
        if not exp:
            raise ValueError(f"Experiment not found in research memory: {experiment_id}")

        evidence, concerns, robustness, next_questions = [], [], [], []
        metrics = self._find_output_metrics(experiment_id, exp)
        execution_status = (result or {}).get("status", "")

        if execution_status == "COMPLETED":
            evidence.append("The experiment completed and its expected outputs were validated.")
        elif execution_status:
            concerns.append(f"The latest recorded run status is {execution_status}.")
        else:
            concerns.append("No run result is recorded for this experiment.")

        hypothesis = exp.get("hypothesis", "")
        target = exp.get("target", "")
        features = exp.get("features", "")
        cost_model = exp.get("cost_model", "")

        if hypothesis:
            evidence.append(f"Hypothesis recorded: {hypothesis}")
        else:
            concerns.append("No explicit hypothesis is recorded.")
        if target:
            evidence.append(f"Target recorded: {target}")
        else:
            concerns.append("No explicit target is recorded.")
        if features:
            evidence.append(f"Features recorded: {features}")
        else:
            concerns.append("No features are recorded.")
        if cost_model:
            evidence.append(f"Cost model recorded: {cost_model}")
        else:
            concerns.append("No transaction-cost model is recorded.")

        if metrics:
            evidence.append("Explicit performance metrics were found in a declared experiment output.")
            for key, value in metrics.items():
                if key in self.PERFORMANCE_KEYS:
                    evidence.append(f"Metric {key} = {value}")
        else:
            concerns.append("No explicit trading-performance metrics were found in the recorded experiment output.")

        # V0.4.1 requires validation gates before any positive research verdict.
        robustness.extend([
            "Unseen out-of-sample evaluation.",
            "Multiple market-regime evaluation.",
            "Parameter/top-N sensitivity.",
            "Realistic transaction costs, spread and slippage.",
            "Sample-size and return-concentration checks.",
            "Look-ahead, survivorship and data-leakage checks.",
            "Benchmark or no-signal comparison."
        ])

        if exp.get("frozen") == "True":
            evidence.append("Experiment definition is frozen.")
        else:
            concerns.append("Experiment definition is not frozen.")

        # Optional metadata gates can be supplied in the manifest's research block.
        # V0.3 memory currently stores core fields; for future compatibility we
        # also inspect the manifest directly.
        validation = {}
        config_dir = self.root / "config"
        for p in config_dir.glob("*.json"):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            if data.get("experiment_id") == experiment_id:
                validation = data.get("research", {}).get("validation", {}) or {}
                break

        gates = {
            "out_of_sample": bool(validation.get("out_of_sample")),
            "regime_test": bool(validation.get("regime_test")),
            "sensitivity": bool(validation.get("sensitivity")),
            "realistic_costs": bool(validation.get("realistic_costs")),
            "leakage_checks": bool(validation.get("leakage_checks")),
            "benchmark": bool(validation.get("benchmark")),
        }

        passed_gate_names = [k for k, v in gates.items() if v]
        missing_gate_names = [k for k, v in gates.items() if not v]

        if passed_gate_names:
            evidence.append("Validation metadata supplied: " + ", ".join(passed_gate_names))
        concerns.append(
            "Validation gates not demonstrated: " + ", ".join(missing_gate_names)
        )

        repaired = (result or {}).get("repair_applied") == "True"
        if repaired:
            concerns.append(
                "The experiment required automatic code repair; repaired code should be reviewed before using its research output as final evidence."
            )

        # Conservative verdict ladder.
        if execution_status != "COMPLETED":
            verdict = "EXECUTION_FAILED"
            evidence_level = "NONE"
        elif not metrics:
            verdict = "EXECUTION_ONLY"
            evidence_level = "EXECUTION"
        elif repaired:
            verdict = "INSUFFICIENT_EVIDENCE"
            evidence_level = "PERFORMANCE_UNVERIFIED"
        elif missing_gate_names:
            verdict = "PROMISING_BUT_UNPROVEN"
            evidence_level = "PERFORMANCE_PARTIAL"
        else:
            verdict = "ROBUST_CANDIDATE_REQUIRES_REVIEW"
            evidence_level = "VALIDATED_GATES_PRESENT"

        next_questions.extend([
            "What is the exact economic target and decision horizon?",
            "Does the effect survive realistic costs, spread and slippage?",
            "Does it persist on data that was not used to design the hypothesis?",
            "Does it persist across different market regimes?",
            "Is it robust to reasonable parameter/top-N changes?",
            "Could leakage, survivorship bias or multiple testing explain the result?",
            "How does it compare with a simple benchmark or no-signal baseline?"
        ])

        return Analysis(
            experiment_id=experiment_id,
            verdict=verdict,
            evidence_level=evidence_level,
            evidence=evidence,
            concerns=concerns,
            robustness_checks=robustness,
            next_questions=next_questions,
            metrics=metrics,
        )

    def save(self, analysis: Analysis, output_path: Path):
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(asdict(analysis), indent=2), encoding="utf-8")

    def print_report(self, analysis: Analysis):
        print("=" * 60)
        print("AI RESEARCH ANALYST V0.4.1")
        print("=" * 60)
        print(f"Experiment : {analysis.experiment_id}")
        print(f"Mode       : {analysis.analyst_mode}")
        print(f"VERDICT    : {analysis.verdict}")
        print(f"EVIDENCE   : {analysis.evidence_level}")
        print()
        print("EVIDENCE")
        for x in analysis.evidence:
            print(f"  + {x}")
        print()
        print("CONCERNS")
        for x in analysis.concerns:
            print(f"  ! {x}")
        print()
        print("ROBUSTNESS GATES")
        for x in analysis.robustness_checks:
            print(f"  - {x}")
        print()
        print("NEXT RESEARCH QUESTIONS")
        for x in analysis.next_questions:
            print(f"  ? {x}")
        if analysis.metrics:
            print()
            print("PARSED METRICS")
            for k, v in analysis.metrics.items():
                print(f"  {k}: {v}")
