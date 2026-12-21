from dataclasses import dataclass, field
from typing import List, Optional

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
            raise ValueError("V0.2 requires frozen=true.")
        if data.get("max_repair_attempts", 1) < 0:
            raise ValueError("max_repair_attempts cannot be negative.")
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
        )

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
