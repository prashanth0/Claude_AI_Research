import csv
from pathlib import Path
from datetime import datetime, timezone

FIELDS = [
    "timestamp_utc", "experiment_id", "attempt", "status",
    "duration_seconds", "return_code", "error_type",
    "error_message", "diagnosis_category", "diagnosis_message",
    "repair_applied", "repair_message"
]

def append_run(ledger_path: Path, record: dict):
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    exists = ledger_path.exists()
    with ledger_path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        if not exists:
            writer.writeheader()
        row = {key: record.get(key, "") for key in FIELDS}
        row["timestamp_utc"] = row["timestamp_utc"] or datetime.now(timezone.utc).isoformat()
        writer.writerow(row)
