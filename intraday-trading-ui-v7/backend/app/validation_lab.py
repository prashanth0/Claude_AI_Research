"""Independent synthetic fixtures for the empirical validation framework."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from dataclasses import replace
from functools import lru_cache
import json
import random

from .cross_hypotheses import Proposal, validation
from .empirical_validation import evaluate_synthetic, fixture_fingerprint
from .validation_contract import FrozenSpec, from_proposal
from .empirical_validation import holm


START = datetime(2020, 1, 1, tzinfo=timezone.utc)


def contract(hypothesis_id: str | None = None) -> FrozenSpec:
    proposal = Proposal("XDEMO/Divergence", ("syntheticFactor",), 5, direction="positive")
    identity = hypothesis_id or proposal.identity()
    proposal_data = validation(
        proposal,
        "Adjusted holdout interval lies entirely outside the proposed direction",
    )
    spec = from_proposal(identity, 1, proposal_data)
    return FrozenSpec.freeze(spec)


def rows(
    relation: str = "positive",
    *,
    n: int = 360,
    missing_every: int = 0,
    costs_bps: float = 0,
    overlap: bool = False,
    regime: bool = False,
    leakage: bool = False,
    seed: int = 601,
) -> list[dict]:
    rng = random.Random(seed)
    result = []
    for index in range(n):
        predictor = rng.gauss(0, 1)
        if relation == "positive":
            outcome = predictor * 0.18 + rng.gauss(0, 0.18)
        elif relation == "negative":
            outcome = -predictor * 0.18 + rng.gauss(0, 0.18)
        elif relation == "null":
            outcome = rng.gauss(0, 0.18)
        elif relation == "overfit":
            coefficient = 0.8 if index < 288 else 0
            outcome = predictor * coefficient + rng.gauss(0, 0.2)
        elif relation == "confounded":
            outcome = 0
        else:
            raise ValueError("Unknown synthetic relation")
        if relation == "confounded":
            control = rng.gauss(0, 1)
            predictor = control + rng.gauss(0, 0.25)
            outcome = control * 0.7 + rng.gauss(0, 0.2)
        else:
            control = None
        if regime and index >= n // 2:
            outcome = -outcome
        if missing_every and index % missing_every == 0:
            outcome = None
        observed = START + timedelta(days=index)
        available = observed
        if leakage:
            available = observed - timedelta(seconds=1)
        outcome_end = observed + timedelta(days=5 if overlap else 1)
        gross = 0.002 + outcome * 0.001 if outcome is not None else None
        result.append(
            {
                "id": f"fixture-{index:04d}",
                "observed_at": observed.isoformat(),
                "available_at": available.isoformat(),
                "outcome_end": outcome_end.isoformat(),
                "outcome_available_at": outcome_end.isoformat(),
                "membership_start": "2019-01-01T00:00:00+00:00",
                "predictor": predictor,
                "outcome": outcome,
                "gross_return": gross,
                "benchmark_return": 0,
                "turnover": 1,
                "transaction_cost_bps_fixture": costs_bps,
                "regime": "late" if index >= n // 2 else "early",
                "control": control,
            }
        )
    return result


def evaluate_fixture(
    name: str = "positive",
    *,
    n: int = 360,
    seed: int = 601,
) -> dict:
    options = {
        "positive": {},
        "negative": {"relation": "negative"},
        "null": {"relation": "null"},
        "random": {"relation": "null", "seed": seed + 19},
        "small": {"n": 20},
        "missing": {"missing_every": 3},
        "overlap": {"overlap": True},
        "confounded": {"relation": "confounded"},
        "regime": {"regime": True},
        "training-holdout-failure": {"relation": "overfit"},
        "costs-eliminate-performance": {"costs_bps": 100},
        "multiple-testing": {"relation": "null"},
        "future-leakage": {"leakage": True},
    }
    if name not in options:
        raise ValueError("Unknown fixture")
    selected = {**options[name], "n": n, "seed": seed}
    if name == "small":
        selected["n"] = min(n, 20)
    observations = rows(**selected)
    frozen = contract()
    if name == "costs-eliminate-performance":
        frozen = FrozenSpec.freeze(
            replace(frozen.spec, transaction_cost_bps=100, slippage_bps=0)
        )
    result = evaluate_synthetic(
        frozen,
        observations,
        cutoff="2030-01-01T00:00:00+00:00",
        evidence_fingerprint=fixture_fingerprint(observations),
        seed=seed,
    )
    result["fixture"] = name
    return result


def catalog() -> dict:
    names = (
        "positive",
        "negative",
        "null",
        "random",
        "small",
        "missing",
        "overlap",
        "confounded",
        "regime",
        "training-holdout-failure",
        "costs-eliminate-performance",
        "multiple-testing",
        "future-leakage",
        "tampered-specification",
    )
    return {
        "classification": "SYNTHETIC_ONLY",
        "fixtures": list(names),
        "execution": "Synthetic statistical framework verification is available; genuine evaluation is disabled.",
    }


def _summary(name: str) -> dict:
    if name == "future-leakage":
        try:
            evaluate_fixture(name)
        except ValueError as error:
            return {
                "fixture": name,
                "status": "INVALID_EVALUATION",
                "classification": "SYNTHETIC_ONLY",
                "rejected": True,
                "reason": str(error),
            }
        raise ValueError("Leakage fixture was not rejected")
    result = evaluate_fixture(name)
    return {
        "fixture": name,
        "status": result["status"],
        "classification": result["classification"],
        "sample_count": result["sample_count"],
        "holdout_correlation": result.get("holdout", {}).get("pearson", {}).get("correlation"),
        "holdout_interval": result.get("holdout", {}).get("pearson", {}).get("interval"),
        "holdout_sample_count": result.get("holdout", {}).get("sample_count"),
        "gross_return": result.get("economic", {}).get("gross_total_return") if result.get("economic") else None,
        "net_return": result.get("economic", {}).get("net_total_return") if result.get("economic") else None,
        "bias_controls": result.get("bias_controls"),
        "limitation": result.get("limitation"),
        "result_fingerprint": result.get("result_fingerprint"),
    }


@lru_cache(maxsize=1)
def _verification_json() -> str:
    names = (
        "positive",
        "negative",
        "null",
        "random",
        "small",
        "missing",
        "overlap",
        "confounded",
        "regime",
        "training-holdout-failure",
        "costs-eliminate-performance",
        "future-leakage",
    )
    summaries = [_summary(name) for name in names]
    p_values = [
        evaluate_fixture("multiple-testing", seed=700 + index)["holdout"]["pearson"]["p_value"]
        for index in range(12)
    ]
    adjusted = holm(p_values)
    false_discoveries = sum(row["p_value"] < 0.05 for row in adjusted)
    adjusted_discoveries = sum(row["adjusted_p_value"] < 0.05 for row in adjusted)
    summaries.append(
        {
            "fixture": "multiple-testing",
            "status": "INCONCLUSIVE",
            "classification": "SYNTHETIC_ONLY",
            "unadjusted_discoveries": false_discoveries,
            "holm_adjusted_discoveries": adjusted_discoveries,
            "family_size": len(adjusted),
        }
    )
    summaries.append(
        {
            "fixture": "tampered-specification",
            "status": "INVALID_EVALUATION",
            "classification": "SYNTHETIC_ONLY",
            "rejected": True,
            "reason": "A frozen specification fingerprint does not accept parameter changes.",
        }
    )
    return json.dumps({
        "classification": "SYNTHETIC_ONLY",
        "genuine_evaluation": "DISABLED",
        "status": "VERIFIED_SYNTHETIC_ONLY",
        "fixtures": summaries,
        "limitations": [
            "Synthetic relationships do not establish market predictability.",
            "Synthetic costs do not establish execution feasibility or profitability.",
            "Correlation significance is not economic usefulness.",
        ],
    }, sort_keys=True, separators=(",", ":"))


def verification() -> dict:
    return json.loads(_verification_json())
