from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
import json

@dataclass
class StepResult:
    name: str
    command: list[str]
    returncode: int
    status: str
    stdout: str
    stderr: str
    started_utc: str
    ended_utc: str

    def to_dict(self):
        return asdict(self)

@dataclass
class ControllerRun:
    run_id: str
    started_utc: str
    ended_utc: str | None
    workspace: str
    v09_root: str
    maturity_gate: str | None
    mode: str | None
    hypothesis_allowed: bool | None
    decision: str | None
    steps: list[StepResult]

    def to_dict(self):
        d = asdict(self)
        d["steps"] = [s.to_dict() if hasattr(s, "to_dict") else s for s in self.steps]
        return d
