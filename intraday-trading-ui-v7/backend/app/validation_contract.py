"""Executable, provider-independent contracts for hypothesis validation."""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from typing import Mapping, Sequence


SCHEMA = "v7-validation-spec-v1"
SYNTHETIC_ONLY = "SYNTHETIC_ONLY"
FROZEN = "FROZEN"
LIFECYCLE = (
    "UNVALIDATED",
    "VALIDATION_SPECIFICATION_READY",
    "EVIDENCE_UNAVAILABLE",
    "EVALUATION_ELIGIBLE",
    "EVALUATION_COMPLETED",
    "SUPPORTED_UNDER_TESTED_CONDITIONS",
    "NOT_SUPPORTED",
    "INCONCLUSIVE",
    "INVALID_EVALUATION",
)


def canonical_digest(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256(raw.encode("utf-8")).hexdigest()


def _required_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} is required")
    return value.strip()


def _time(value: datetime | date | str) -> datetime:
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, date):
        result = datetime.combine(value, datetime.min.time())
    elif isinstance(value, str):
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        raise ValueError("Expected ISO date or datetime")
    if result.tzinfo is None:
        result = result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


@dataclass(frozen=True)
class ValidationSpec:
    hypothesis_id: str
    hypothesis_version: int
    universe: tuple[str, ...]
    membership_rule: str
    predictor: tuple[str, ...]
    predictor_definition: str
    outcome_definition: str
    frequency: str
    research_horizon: int
    evidence_availability_rule: str
    benchmark: str
    null_hypothesis: str
    training_fraction: float
    validation_fraction: float
    holdout_fraction: float
    walk_forward_windows: int
    missing_data_policy: str
    confounder_controls: tuple[str, ...]
    transaction_cost_bps: float
    slippage_bps: float
    multiple_testing_control: str
    falsification_criteria: str
    purge_periods: int
    embargo_periods: int
    authorization: str = SYNTHETIC_ONLY
    schema: str = SCHEMA

    def __post_init__(self) -> None:
        for field in (
            "hypothesis_id",
            "membership_rule",
            "predictor_definition",
            "outcome_definition",
            "frequency",
            "evidence_availability_rule",
            "benchmark",
            "null_hypothesis",
            "missing_data_policy",
            "multiple_testing_control",
            "falsification_criteria",
        ):
            _required_text(getattr(self, field), field)
        if self.hypothesis_version < 1 or not self.universe or any(not item for item in self.universe):
            raise ValueError("A canonical hypothesis identity and non-empty universe are required")
        if len(set(self.universe)) != len(self.universe) or not self.predictor or any(not item for item in self.predictor):
            raise ValueError("Universe and predictor entries must be unique and non-empty")
        if self.research_horizon < 1 or self.walk_forward_windows < 1:
            raise ValueError("Horizon and walk-forward windows must be positive")
        if self.training_fraction <= 0 or self.validation_fraction <= 0 or self.holdout_fraction <= 0:
            raise ValueError("All split fractions must be positive")
        if abs(self.training_fraction + self.validation_fraction + self.holdout_fraction - 1) > 1e-12:
            raise ValueError("Training, validation and holdout fractions must sum to one")
        if self.purge_periods < 0 or self.embargo_periods < 0:
            raise ValueError("Purge and embargo periods cannot be negative")
        if self.transaction_cost_bps < 0 or self.slippage_bps < 0:
            raise ValueError("Cost assumptions cannot be negative")
        if not self.confounder_controls or any(not item for item in self.confounder_controls):
            raise ValueError("Explicit confounder controls are required")
        if self.authorization != SYNTHETIC_ONLY:
            raise ValueError("Only synthetic framework verification is authorized")
        if self.schema != SCHEMA:
            raise ValueError("Unsupported validation schema")

    def fingerprint(self) -> str:
        return canonical_digest(asdict(self))

    def contract(self) -> dict:
        data = asdict(self)
        data["universe"] = list(data["universe"])
        data["predictor"] = list(data["predictor"])
        data["confounder_controls"] = list(data["confounder_controls"])
        data["fingerprint"] = self.fingerprint()
        return data


@dataclass(frozen=True)
class FrozenSpec:
    spec: ValidationSpec
    fingerprint: str
    status: str = FROZEN

    @classmethod
    def freeze(cls, spec: ValidationSpec) -> "FrozenSpec":
        digest = spec.fingerprint()
        return cls(spec=spec, fingerprint=digest)

    def __post_init__(self) -> None:
        if self.status != FROZEN or self.fingerprint != self.spec.fingerprint():
            raise ValueError("Frozen validation specification is invalid")

    def verify(self) -> bool:
        return self.status == FROZEN and self.fingerprint == self.spec.fingerprint()

    def assert_unchanged(self, candidate: ValidationSpec) -> None:
        if candidate.fingerprint() != self.fingerprint:
            raise ValueError("Validation specification changed after it was frozen")

    def contract(self) -> dict:
        return {"status": self.status, "fingerprint": self.fingerprint, "spec": self.spec.contract()}


def from_proposal(hypothesis_id: str, version: int, proposal: Mapping[str, object]) -> ValidationSpec:
    required = (
        "universe",
        "membership",
        "predictor",
        "calculation",
        "outcome",
        "frequency",
        "sessions",
        "availability",
        "benchmark",
        "null",
        "missing",
        "controls",
        "costs",
        "multiplicity",
        "falsification",
    )
    missing = [key for key in required if not proposal.get(key)]
    if missing:
        raise ValueError(f"Incomplete validation proposal: {', '.join(missing)}")
    universe = proposal["universe"]
    universes = tuple([universe]) if isinstance(universe, str) else tuple(universe)
    predictors = tuple(proposal["predictor"])
    controls = tuple(proposal["controls"])
    return ValidationSpec(
        hypothesis_id=hypothesis_id,
        hypothesis_version=version,
        universe=universes,
        membership_rule=str(proposal["membership"]),
        predictor=predictors,
        predictor_definition=str(proposal["calculation"]),
        outcome_definition=str(proposal["outcome"]),
        frequency=str(proposal["frequency"]),
        research_horizon=int(proposal["sessions"]),
        evidence_availability_rule=str(proposal["availability"]),
        benchmark=str(proposal["benchmark"]),
        null_hypothesis=str(proposal["null"]),
        training_fraction=0.60,
        validation_fraction=0.20,
        holdout_fraction=0.20,
        walk_forward_windows=3,
        missing_data_policy=str(proposal["missing"]),
        confounder_controls=controls,
        transaction_cost_bps=0.0,
        slippage_bps=0.0,
        multiple_testing_control=str(proposal["multiplicity"]),
        falsification_criteria=str(proposal["falsification"]),
        purge_periods=int(proposal["sessions"]),
        embargo_periods=1,
    )


def split_indices(n: int, spec: ValidationSpec) -> dict[str, list[int]]:
    if n < 10:
        raise ValueError("Insufficient observations for training, validation and holdout")
    train_end = int(n * spec.training_fraction)
    validation_end = train_end + int(n * spec.validation_fraction)
    holdout_start = validation_end
    first = list(range(0, train_end))
    second = list(range(train_end, validation_end))
    third = list(range(holdout_start, n))
    purge = max(spec.purge_periods, spec.embargo_periods)
    if purge:
        first = [index for index in first if index < train_end - purge]
        second = [index for index in second if index < validation_end - purge]
        second = [index for index in second if index >= train_end + purge]
        third = [index for index in third if index >= holdout_start + purge]
    if not all((first, second, third)):
        raise ValueError("Purging and embargo leave an empty evaluation split")
    return {"training": first, "validation": second, "holdout": third}


def eligible_at_prefix(
    records: Sequence[Mapping[str, object]], cutoff: datetime | date | str
) -> list[dict]:
    """Return point-in-time records without admitting future information."""
    horizon = _time(cutoff)
    eligible = []
    for record in records:
        row = dict(record)
        available = row.get("available_at")
        observation = row.get("observed_at")
        if available is None or observation is None:
            raise ValueError("Every observation requires observed_at and available_at")
        available_at = _time(available)
        observed_at = _time(observation)
        if available_at < observed_at:
            raise ValueError("Evidence cannot be available before its observation")
        membership_start = _time(row["membership_start"]) if row.get("membership_start") else None
        membership_end = _time(row["membership_end"]) if row.get("membership_end") else None
        if membership_start and membership_start > observed_at:
            continue
        if membership_end and membership_end < observed_at:
            continue
        if available_at <= horizon and observed_at <= horizon:
            eligible.append(row)
    if eligible != sorted(eligible, key=lambda row: (_time(row["observed_at"]), str(row.get("id", "")))):
        eligible.sort(key=lambda row: (_time(row["observed_at"]), str(row.get("id", ""))))
    return eligible


def reject_holdout_reuse(
    frozen: FrozenSpec,
    *,
    holdout_fingerprint: str,
    prior_holdout_fingerprints: Sequence[str],
) -> None:
    if not frozen.verify() or holdout_fingerprint in prior_holdout_fingerprints:
        raise ValueError("Untouched holdout was reused or the specification is invalid")


def outcome_ready_at(record: Mapping[str, object]) -> datetime:
    """Validate explicit predictor and realized-outcome chronology."""
    fields = ("observed_at", "available_at", "outcome_end", "outcome_available_at")
    if any(record.get(field) is None for field in fields):
        raise ValueError("Outcome evaluation requires explicit maturity metadata")
    observed, predictor, end, available = (_time(record[field]) for field in fields)
    if predictor < observed:
        raise ValueError("Evidence cannot be available before its observation")
    if end <= observed or available < end:
        raise ValueError("Invalid outcome chronology")
    if predictor > observed:
        raise ValueError("Predictor must be available by outcome start")
    return max(predictor, available)


def eligible_outcomes_at_prefix(records, cutoff):
    """Return mature outcomes; predictor-only eligibility remains unchanged."""
    horizon = _time(cutoff)
    mature = [row for row in records if outcome_ready_at(row) <= horizon]
    return eligible_at_prefix(mature, cutoff)
