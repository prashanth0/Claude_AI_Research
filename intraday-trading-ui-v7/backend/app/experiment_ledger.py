"""Append-only synthetic experiment ledger with immutable identities."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import uuid

from .validation_contract import FrozenSpec, LIFECYCLE, canonical_digest


@dataclass(frozen=True)
class Experiment:
    experiment_id: str
    hypothesis_id: str
    hypothesis_version: int
    specification_fingerprint: str
    evidence_fingerprint: str
    evaluation_period: dict[str, str]
    assumptions: list[str]
    result_status: str
    results: dict
    limitations: list[str]
    reproducibility: dict
    classification: str

    def identity(self) -> str:
        return canonical_digest(
            {
                "hypothesis_id": self.hypothesis_id,
                "hypothesis_version": self.hypothesis_version,
                "specification_fingerprint": self.specification_fingerprint,
                "evidence_fingerprint": self.evidence_fingerprint,
                "evaluation_period": self.evaluation_period,
            }
        )


class ExperimentLedger:
    def __init__(self, root: Path) -> None:
        if not root.is_absolute() or root.is_symlink() or ".." in root.parts:
            raise ValueError("Ledger root must be an explicit local directory")
        self.root = root
        self.path = root / "experiments.json"

    def read(self) -> list[dict]:
        if not self.path.exists():
            if self.root.exists() and self.root.is_symlink():
                raise ValueError("Ledger root cannot be a link")
            return []
        if self.path.is_symlink() or self.path.stat().st_size > 8 * 1024 * 1024:
            raise ValueError("Invalid ledger file")
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(payload, list):
            raise ValueError("Invalid experiment ledger")
        previous = "0" * 64
        for row in payload:
            expected = canonical_digest({key: value for key, value in row.items() if key != "digest"})
            if set(row) != {"sequence", "previous", "digest", "experiment"} or row["previous"] != previous or row["digest"] != expected:
                raise ValueError("Experiment ledger integrity failure")
            previous = row["digest"]
        return payload

    def record(
        self,
        frozen: FrozenSpec,
        result: dict,
        *,
        evaluation_period: dict[str, str],
        assumptions: list[str],
        limitations: list[str],
        reproducibility: dict,
    ) -> dict:
        if not frozen.verify() or frozen.spec.authorization != "SYNTHETIC_ONLY":
            raise ValueError("Only immutable synthetic contracts may enter this ledger")
        if result.get("classification") != "SYNTHETIC_ONLY" or result.get("specification_fingerprint") != frozen.fingerprint:
            raise ValueError("Experiment evidence does not match the frozen specification")
        if result.get("status") not in LIFECYCLE:
            raise ValueError("Unsupported experiment lifecycle state")
        if set(evaluation_period) != {"start", "end"} or not all(evaluation_period.values()):
            raise ValueError("Evaluation period requires start and end")
        identity = Experiment(
            experiment_id="pending",
            hypothesis_id=frozen.spec.hypothesis_id,
            hypothesis_version=frozen.spec.hypothesis_version,
            specification_fingerprint=frozen.fingerprint,
            evidence_fingerprint=str(result["evidence_fingerprint"]),
            evaluation_period=dict(evaluation_period),
            assumptions=list(assumptions),
            result_status=result["status"],
            results=dict(result),
            limitations=list(limitations),
            reproducibility=dict(reproducibility),
            classification="SYNTHETIC_ONLY",
        )
        experiment_id = identity.identity()
        experiment = dict(
            experiment_id=experiment_id,
            **{
                key: value
                for key, value in identity.__dict__.items()
                if key != "experiment_id"
            },
        )
        self.root.mkdir(parents=True, exist_ok=True)
        entries = self.read()
        if any(row["experiment"]["experiment_id"] == experiment_id for row in entries):
            raise ValueError("Duplicate experiment fingerprint")
        unsigned = {
            "sequence": len(entries) + 1,
            "previous": entries[-1]["digest"] if entries else "0" * 64,
            "experiment": experiment,
        }
        row = dict(unsigned, digest=canonical_digest(unsigned))
        temporary = self.root / (uuid.uuid4().hex + ".tmp")
        temporary.write_text(json.dumps([*entries, row], separators=(",", ":")), encoding="utf-8")
        temporary.replace(self.path)
        os.chmod(self.path, 0o600)
        return experiment

    def history(self, hypothesis_id: str | None = None) -> list[dict]:
        experiments = [row["experiment"] for row in self.read()]
        if hypothesis_id is None:
            return experiments
        return [item for item in experiments if item["hypothesis_id"] == hypothesis_id]
