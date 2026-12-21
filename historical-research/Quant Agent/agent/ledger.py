
from pathlib import Path
import csv

FIELDS = [
    "run_id", "experiment_id", "status", "started_at",
    "finished_at", "duration_seconds", "return_code"
]

class ResearchLedger:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(self, result):
        exists = self.path.exists()
        with self.path.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=FIELDS)
            if not exists:
                writer.writeheader()
            writer.writerow({
                "run_id": result.run_id,
                "experiment_id": result.experiment_id,
                "status": result.status,
                "started_at": result.started_at,
                "finished_at": result.finished_at,
                "duration_seconds": result.duration_seconds,
                "return_code": result.return_code,
            })
