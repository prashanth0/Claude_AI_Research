from dataclasses import replace
from datetime import datetime, timezone

import pytest

from app.cross_hypotheses import Proposal, validation
from app.validation_contract import (
    FrozenSpec,
    eligible_at_prefix,
    from_proposal,
    reject_holdout_reuse,
    split_indices,
)


def proposal():
    return Proposal("XDEMO/Divergence", ("profitGrowth", "return"), 5)


def specification():
    return from_proposal(
        proposal().identity(),
        1,
        validation(
            proposal(),
            "Adjusted holdout interval lies entirely outside the proposed direction",
        ),
    )


def test_executable_contract_is_canonical_and_complete():
    value = validation(proposal(), "Adjusted holdout interval excludes zero")
    spec = from_proposal(proposal().identity(), 1, value)
    assert spec.universe == ("XDEMO/Divergence",)
    assert spec.predictor == ("profitGrowth", "return")
    assert spec.contract()["fingerprint"] == spec.fingerprint()
    assert value["executable"]["fingerprint"] == spec.fingerprint()
    assert spec.purge_periods == spec.research_horizon


def test_incomplete_or_genuine_contract_is_rejected():
    invalid = validation(proposal(), "Adjusted interval excludes zero")
    invalid.pop("benchmark")
    with pytest.raises(ValueError, match="Incomplete"):
        from_proposal(proposal().identity(), 1, invalid)
    with pytest.raises(ValueError, match="Only synthetic"):
        replace(specification(), authorization="ADMITTED")


def test_frozen_spec_rejects_parameter_changes():
    original = specification()
    frozen = FrozenSpec.freeze(original)
    frozen.assert_unchanged(original)
    with pytest.raises(ValueError, match="changed"):
        frozen.assert_unchanged(replace(original, transaction_cost_bps=5))
    damaged = dict(fingerprint="0" * 64, spec=original)
    with pytest.raises(ValueError, match="invalid"):
        FrozenSpec(**damaged)


def test_split_purges_both_boundaries_and_preserves_holdout():
    split = split_indices(100, specification())
    assert len(split["training"]) == 55
    assert split["validation"] == list(range(65, 75))
    assert split["holdout"] == list(range(85, 100))
    assert not set(split["training"]) & set(split["validation"])
    assert not set(split["validation"]) & set(split["holdout"])
    with pytest.raises(ValueError, match="Insufficient"):
        split_indices(9, specification())


def test_prefix_rejects_future_and_unavailable_evidence():
    cutoff = datetime(2025, 3, 1, tzinfo=timezone.utc)
    rows = [
        {
            "id": "past",
            "observed_at": "2025-02-01T00:00:00Z",
            "available_at": "2025-02-02T00:00:00Z",
            "membership_start": "2025-01-01T00:00:00Z",
        },
        {
            "id": "future-observation",
            "observed_at": "2025-03-02T00:00:00Z",
            "available_at": "2025-03-02T00:00:00Z",
        },
        {
            "id": "future-availability",
            "observed_at": "2025-02-20T00:00:00Z",
            "available_at": "2025-03-10T00:00:00Z",
        },
        {
            "id": "out-of-universe",
            "observed_at": "2025-02-15T00:00:00Z",
            "available_at": "2025-02-16T00:00:00Z",
            "membership_end": "2025-02-10T00:00:00Z",
        },
    ]
    assert [row["id"] for row in eligible_at_prefix(rows, cutoff)] == ["past"]
    rows.append(
        {"id": "bad", "observed_at": "2025-03-05T00:00:00Z", "available_at": "2025-03-01T00:00:00Z"}
    )
    with pytest.raises(ValueError, match="before"):
        eligible_at_prefix(rows, cutoff)


def test_holdout_reuse_is_rejected():
    frozen = FrozenSpec.freeze(specification())
    reject_holdout_reuse(frozen, holdout_fingerprint="new", prior_holdout_fingerprints=["old"])
    with pytest.raises(ValueError, match="reused"):
        reject_holdout_reuse(
            frozen,
            holdout_fingerprint="old",
            prior_holdout_fingerprints=["old"],
        )
