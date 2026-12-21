from dataclasses import dataclass, field
from typing import List, Optional, Dict, Any
import json
from pathlib import Path

@dataclass
class ExperimentManifest:
    experiment_id: str
    name: str
    frozen: bool
    entrypoint: str
    timeout_seconds: int
    expected_outputs: List[str]
    command: List[str]
    repairable_files: List[str] = field(default_factory=list)
    max_repair_attempts: int = 1
    research: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data):
        required = [
            "experiment_id", "name", "frozen", "entrypoint",
            "timeout_seconds", "expected_outputs", "command"
        ]
        missing = [x for x in required if x not in data]
        if missing:
            raise ValueError(f"Missing manifest fields: {missing}")
        if not data["frozen"]:
            raise ValueError("V0.3 requires frozen=true.")
        return cls(
            experiment_id=data["experiment_id"],
            name=data["name"],
            frozen=bool(data["frozen"]),
            entrypoint=data["entrypoint"],
            timeout_seconds=int(data["timeout_seconds"]),
            expected_outputs=list(data["expected_outputs"]),
            command=list(data["command"]),
            repairable_files=list(data.get("repairable_files", [])),
            max_repair_attempts=int(data.get("max_repair_attempts", 1)),
            research=dict(data.get("research", {})),
        )

    @classmethod
    def load(cls, path: Path):
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))

@dataclass
class RunResult:
    status: str
    return_code: Optional[int]
    duration_seconds: float
    stdout: str
    stderr: str
    expected_outputs_found: List[str]
    missing_outputs: List[str]
    timed_out: bool = False
    error_type: Optional[str] = None
    error_message: Optional[str] = None
