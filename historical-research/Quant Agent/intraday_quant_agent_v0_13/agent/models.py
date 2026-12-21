from dataclasses import dataclass, asdict
from typing import Optional
import json

@dataclass
class StepResult:
    name: str
    status: str
    exit_code: int
    stdout: str
    stderr: str
    command: list
    duration_seconds: float

    def to_dict(self):
        return asdict(self)

@dataclass
class ControllerResult:
    run_id: str
    started_at: str
    workspace: str
    v09_root: str
    collector_root: Optional[str]
    maturity_gate: str
    mode: str
    hypothesis_allowed: bool
    decision: str
    steps: list
    notes: list
    guard_status: str = "NOT_APPLIED"
    prospective_dates: list = None
    stock_days_by_date: dict = None

    def to_dict(self):
        d = asdict(self)
        d["prospective_dates"] = self.prospective_dates or []
        d["stock_days_by_date"] = self.stock_days_by_date or {}
        return d

    def save(self, path):
        path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
