import csv
import json
from pathlib import Path
from datetime import datetime, timezone

EXPERIMENT_FIELDS = [
    "experiment_id", "parent_experiment_id", "name", "status",
    "hypothesis", "market", "universe", "timeframe",
    "start_date", "end_date", "features", "target",
    "cost_model", "expected_outputs", "frozen", "created_utc"
]

RESULT_FIELDS = [
    "experiment_id", "run_id", "status", "return_code",
    "duration_seconds", "error_type", "error_message",
    "diagnosis_category", "repair_applied", "final_status",
    "recorded_utc"
]

class ResearchMemory:
    """V0.3 persistent research memory.

    Stores experiment definitions and run outcomes in simple, inspectable
    JSON/CSV files. No database or third-party package is required.
    """

    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.memory_dir = self.root / "memory"
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        self.experiments_csv = self.memory_dir / "experiments.csv"
        self.results_csv = self.memory_dir / "experiment_results.csv"
        self.lineage_csv = self.memory_dir / "lineage.csv"
        self._ensure_csv(self.experiments_csv, EXPERIMENT_FIELDS)
        self._ensure_csv(self.results_csv, RESULT_FIELDS)
        self._ensure_csv(
            self.lineage_csv,
            ["experiment_id", "parent_experiment_id", "relation", "created_utc"]
        )

    @staticmethod
    def _ensure_csv(path, fields):
        if not path.exists():
            with path.open("w", newline="", encoding="utf-8") as f:
                csv.DictWriter(f, fieldnames=fields).writeheader()

    @staticmethod
    def _now():
        return datetime.now(timezone.utc).isoformat()

    def experiment_exists(self, experiment_id):
        with self.experiments_csv.open(newline="", encoding="utf-8") as f:
            return any(row["experiment_id"] == experiment_id
                       for row in csv.DictReader(f))

    def record_experiment(self, manifest):
        if self.experiment_exists(manifest.experiment_id):
            raise ValueError(
                f"Experiment ID already exists: {manifest.experiment_id}. "
                "Create a new ID instead of mutating research history."
            )

        meta = getattr(manifest, "research", {}) or {}
        row = {
            "experiment_id": manifest.experiment_id,
            "parent_experiment_id": meta.get("parent_experiment_id", ""),
            "name": manifest.name,
            "status": "CREATED",
            "hypothesis": meta.get("hypothesis", ""),
            "market": meta.get("market", ""),
            "universe": meta.get("universe", ""),
            "timeframe": meta.get("timeframe", ""),
            "start_date": meta.get("start_date", ""),
            "end_date": meta.get("end_date", ""),
            "features": json.dumps(meta.get("features", [])),
            "target": meta.get("target", ""),
            "cost_model": meta.get("cost_model", ""),
            "expected_outputs": json.dumps(manifest.expected_outputs),
            "frozen": str(manifest.frozen),
            "created_utc": self._now(),
        }
        with self.experiments_csv.open("a", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=EXPERIMENT_FIELDS).writerow(row)

        parent = row["parent_experiment_id"]
        if parent:
            with self.lineage_csv.open("a", newline="", encoding="utf-8") as f:
                csv.DictWriter(f, fieldnames=[
                    "experiment_id", "parent_experiment_id", "relation", "created_utc"
                ]).writerow({
                    "experiment_id": manifest.experiment_id,
                    "parent_experiment_id": parent,
                    "relation": "DERIVED_FROM",
                    "created_utc": self._now(),
                })

    def record_result(self, experiment_id, run_id, result, diagnosis=None,
                      repair_applied=False, final_status=None):
        with self.results_csv.open("a", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=RESULT_FIELDS).writerow({
                "experiment_id": experiment_id,
                "run_id": run_id,
                "status": result.status,
                "return_code": result.return_code,
                "duration_seconds": f"{result.duration_seconds:.6f}",
                "error_type": result.error_type or "",
                "error_message": result.error_message or "",
                "diagnosis_category": diagnosis.category if diagnosis else "",
                "repair_applied": str(repair_applied),
                "final_status": final_status or "",
                "recorded_utc": self._now(),
            })

    def summary(self):
        experiments = list(csv.DictReader(
            self.experiments_csv.open(newline="", encoding="utf-8")
        ))
        results = list(csv.DictReader(
            self.results_csv.open(newline="", encoding="utf-8")
        ))
        lineage = list(csv.DictReader(
            self.lineage_csv.open(newline="", encoding="utf-8")
        ))
        return {
            "experiments": experiments,
            "results": results,
            "lineage": lineage,
            "counts": {
                "experiments": len(experiments),
                "runs": len(results),
                "lineage_edges": len(lineage),
            }
        }
