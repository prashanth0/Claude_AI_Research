
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import List, Optional
import json

@dataclass
class ExperimentManifest:
    experiment_id: str
    name: str
    frozen: bool
    entrypoint: str
    timeout_seconds: int
    expected_outputs: List[str]
    command: List[str]

    @classmethod
    def load(cls, path: Path):
        data = json.loads(path.read_text(encoding="utf-8"))
        required = [
            "experiment_id", "name", "frozen", "entrypoint",
            "timeout_seconds", "expected_outputs", "command"
        ]
        missing = [x for x in required if x not in data]
        if missing:
            raise ValueError(f"Manifest missing required fields: {missing}")
        if not data["frozen"]:
            raise ValueError("V0.1 requires frozen=true for experiment execution.")
        return cls(**data)

    def to_dict(self):
        return asdict(self)

@dataclass
class RunResult:
    experiment_id: str
    run_id: str
    status: str
    return_code: Optional[int]
    timed_out: bool
    started_at: str
    finished_at: str
    duration_seconds: float
    stdout_file: str
    stderr_file: str
    missing_outputs: List[str]
    existing_outputs: List[str]
    workspace: str

    def to_dict(self):
        return asdict(self)
