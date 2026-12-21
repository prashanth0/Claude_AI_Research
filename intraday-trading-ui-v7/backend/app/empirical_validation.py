"""Deterministic synthetic statistical and economic verification."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import math
from random import Random
from statistics import NormalDist, fmean, stdev
from typing import Mapping, Sequence

from .validation_contract import FrozenSpec, canonical_digest, eligible_outcomes_at_prefix, outcome_ready_at, _time, split_indices


MIN_STATISTICAL_SAMPLE = 30
MIN_INFERENCE_SAMPLE = 4
Z_95 = 1.959963984540054


def finite_pair(x: Sequence[object], y: Sequence[object]) -> tuple[list[float], list[float]]:
    if len(x) != len(y):
        raise ValueError("Paired samples must have equal lengths")
    pairs = [(float(a), float(b)) for a, b in zip(x, y)
             if a is not None and b is not None and math.isfinite(float(a)) and math.isfinite(float(b))]
    return [a for a, _ in pairs], [b for _, b in pairs]


def pearson(x: Sequence[object], y: Sequence[object]) -> float | None:
    a, b = finite_pair(x, y)
    if len(a) < MIN_INFERENCE_SAMPLE:
        return None
    ma, mb = fmean(a), fmean(b)
    numerator = sum((u - ma) * (v - mb) for u, v in zip(a, b))
    denominator = math.sqrt(sum((u - ma) ** 2 for u in a) * sum((v - mb) ** 2 for v in b))
    return None if denominator == 0 else max(-1.0, min(1.0, numerator / denominator))


def _ranks(values: Sequence[float]) -> list[float]:
    ordered = sorted(enumerate(values), key=lambda pair: pair[1])
    ranks = [0.0] * len(values)
    start = 0
    while start < len(ordered):
        end = start + 1
        while end < len(ordered) and ordered[end][1] == ordered[start][1]:
            end += 1
        rank = (start + 1 + end) / 2
        for position in range(start, end):
            ranks[ordered[position][0]] = rank
        start = end
    return ranks


def spearman(x: Sequence[object], y: Sequence[object]) -> float | None:
    a, b = finite_pair(x, y)
    if len(a) < MIN_INFERENCE_SAMPLE:
        return None
    return pearson(_ranks(a), _ranks(b))


def correlation_inference(value: float | None, n: int, *, confidence: float = 0.95) -> dict:
    if value is None or n < MIN_INFERENCE_SAMPLE:
        return {
            "correlation": value,
            "n": n,
            "confidence": confidence,
            "interval": None,
            "p_value": None,
            "applicable": False,
            "reason": "Sample is too small or one variable has no variation.",
        }
    bounded = max(-0.999999999, min(0.999999999, value))
    z = math.atanh(bounded)
    critical = Z_95 if confidence == 0.95 else NormalDist().inv_cdf((1 + confidence) / 2)
    width = critical / math.sqrt(n - 3)
    interval = [math.tanh(z - width), math.tanh(z + width)]
    standard_error = 1 / math.sqrt(n - 3)
    p_value = 2 * (1 - NormalDist().cdf(abs(z) / standard_error))
    applicability = (
        "Fisher z interval; assumes independent observations, approximately bivariate normal data, "
        "and non-overlapping outcomes."
    )
    return {
        "correlation": value,
        "n": n,
        "confidence": confidence,
        "interval": interval,
        "p_value": min(1.0, max(0.0, p_value)),
        "applicable": n >= MIN_STATISTICAL_SAMPLE,
        "reason": "" if n >= MIN_STATISTICAL_SAMPLE else "Insufficient evidence for a stable inference.",
        "assumption": applicability,
    }


def effect_size(x: Sequence[object], y: Sequence[object]) -> dict:
    a, b = finite_pair(x, y)
    if len(a) < MIN_STATISTICAL_SAMPLE or len(set(a)) == 1:
        return {"kind": "standardized predictor slope", "value": None, "applicable": False}
    slope = pearson(a, b)
    return {"kind": "standardized linear association", "value": slope, "applicable": slope is not None}


def residualize(values: Sequence[float], controls: Sequence[float]) -> list[float]:
    if len(values) != len(controls) or len(values) < MIN_INFERENCE_SAMPLE:
        raise ValueError("Residualization requires aligned control observations")
    mean_x, mean_z = fmean(controls), fmean(values)
    denominator = sum((value - mean_x) ** 2 for value in controls)
    slope = 0.0 if denominator == 0 else sum(
        (control - mean_x) * (value - mean_z)
        for control, value in zip(controls, values)
    ) / denominator
    intercept = mean_z - slope * mean_x
    return [value - (intercept + slope * control) for control, value in zip(controls, values)]


def partial_correlation(
    x: Sequence[object],
    y: Sequence[object],
    controls: Sequence[object],
) -> dict:
    a, b, z = [], [], []
    for predictor, outcome, control in zip(x, y, controls):
        if predictor is None or outcome is None or control is None:
            continue
        values = tuple(float(item) for item in (predictor, outcome, control))
        if all(math.isfinite(item) for item in values):
            a.append(values[0])
            b.append(values[1])
            z.append(values[2])
    if len(a) < MIN_STATISTICAL_SAMPLE:
        return {"correlation": None, "sample_count": len(a), "applicable": False}
    controlled_x = residualize(a, z)
    controlled_y = residualize(b, z)
    return {
        "correlation": pearson(controlled_x, controlled_y),
        "sample_count": len(a),
        "applicable": True,
        "method": "Linear residual association controlling one declared numeric confounder.",
    }


def holm(p_values: Sequence[float]) -> list[dict]:
    rows = []
    for index, raw in enumerate(p_values):
        p_value = float(raw)
        if not 0 <= p_value <= 1 or not math.isfinite(p_value):
            raise ValueError("P-values must be finite probabilities")
        rows.append({"index": index, "p_value": p_value})
    running = 0.0
    for rank, row in enumerate(sorted(rows, key=lambda item: item["p_value"]), start=1):
        running = max(running, row["p_value"] * (len(rows) - rank + 1))
        row["adjusted_p_value"] = min(1.0, running)
    return sorted(rows, key=lambda item: item["index"])


def placebo_correlation(
    x: Sequence[object],
    y: Sequence[object],
    *,
    seed: int,
    repetitions: int = 256,
) -> dict:
    a, b = finite_pair(x, y)
    observed = pearson(a, b)
    if observed is None or len(a) < MIN_STATISTICAL_SAMPLE or repetitions < 1:
        return {"observed": observed, "distribution": [], "percentile": None, "applicable": False}
    rng = Random(seed)
    values = []
    shuffled = list(b)
    for _ in range(repetitions):
        rng.shuffle(shuffled)
        value = pearson(a, shuffled)
        if value is not None:
            values.append(value)
    absolute = sorted(abs(value) for value in values)
    rank = sum(value <= abs(observed) for value in absolute)
    return {
        "observed": observed,
        "distribution": values,
        "percentile": rank / len(absolute),
        "applicable": bool(absolute),
        "method": "Deterministic label permutation; not valid as proof of real predictability.",
    }


def forward_returns(prices: Sequence[float], horizon: int) -> list[float | None]:
    if horizon < 1 or not prices or any(value <= 0 for value in prices):
        raise ValueError("Forward returns require positive prices and a positive horizon")
    return [
        prices[index + horizon] / prices[index] - 1 if index + horizon < len(prices) else None
        for index in range(len(prices))
    ]


def benchmark_relative(returns: Sequence[float], benchmark: Sequence[float]) -> list[float]:
    if len(returns) != len(benchmark):
        raise ValueError("Return and benchmark series must be aligned")
    return [value - baseline for value, baseline in zip(returns, benchmark)]


def purged_walk_forward(n: int, spec) -> list[dict]:
    split = split_indices(n, spec.spec)
    holdout_start = split["holdout"][0]
    eligible = list(range(n))
    windows = spec.spec.walk_forward_windows
    validation = split["validation"]
    segment = max(1, len(validation) // windows)
    result = []
    for index in range(windows):
        start = validation[0] + index * segment
        end = validation[0] + min(len(validation), (index + 1) * segment)
        selected = [
            row for row in range(start, end)
            if row < holdout_start - spec.spec.purge_periods and row in eligible
        ]
        if selected:
            result.append({"window": index + 1, "indices": selected})
    if not result:
        raise ValueError("Walk-forward validation has no eligible windows")
    return result


def non_overlapping_indices(rows: Sequence[Mapping[str, object]], indices: Sequence[int]) -> list[int]:
    selected = []
    previous_end = None
    for index in indices:
        row = rows[index]
        outcome_end = row.get("outcome_end")
        observed = row["observed_at"]
        observed_at = _time(observed)
        if previous_end is None or observed_at >= previous_end:
            selected.append(index)
            previous_end = _time(outcome_end or observed_at)
    return selected


def economic_metrics(
    returns: Sequence[float],
    *,
    benchmark: Sequence[float] | None = None,
    turnover: Sequence[float] | None = None,
    transaction_cost_bps: float = 0,
    slippage_bps: float = 0,
    annualization: float = 252,
) -> dict:
    gross = [float(value) for value in returns]
    if any(not math.isfinite(value) for value in gross) or not gross:
        raise ValueError("Returns must be finite and non-empty")
    turns = [0.0] * len(gross) if turnover is None else [float(value) for value in turnover]
    if len(turns) != len(gross) or any(value < 0 for value in turns):
        raise ValueError("Turnover must align and cannot be negative")
    costs = [(transaction_cost_bps + slippage_bps) / 10_000 * value for value in turns]
    net = [value - cost for value, cost in zip(gross, costs)]
    gross_total = math.prod(1 + value for value in gross) - 1
    net_total = math.prod(1 + value for value in net) - 1
    wealth = []
    current = 1.0
    peak = 1.0
    max_drawdown = 0.0
    for value in net:
        current *= 1 + value
        wealth.append(current)
        peak = max(peak, current)
        max_drawdown = min(max_drawdown, current / peak - 1)
    volatility = stdev(net) * math.sqrt(annualization) if len(net) > 1 else None
    sharpe = (
        fmean(net) / stdev(net) * math.sqrt(annualization)
        if len(net) > 1 and stdev(net) > 0
        else None
    )
    benchmark_total = None
    active_return = None
    if benchmark is not None:
        if len(benchmark) != len(gross):
            raise ValueError("Benchmark must align")
        benchmark_total = math.prod(1 + float(value) for value in benchmark) - 1
        active_return = net_total - benchmark_total
    return {
        "observations": len(gross),
        "gross_total_return": gross_total,
        "net_total_return": net_total,
        "benchmark_total_return": benchmark_total,
        "active_return": active_return,
        "mean_net_return": fmean(net),
        "annualized_volatility": volatility,
        "sharpe": sharpe,
        "maximum_drawdown": max_drawdown,
        "turnover_mean": fmean(turns),
        "transaction_cost_total": sum(costs),
        "slippage_and_brokerage_bps": slippage_bps + transaction_cost_bps,
        "execution_feasible": None,
        "liquidity_limited": None,
        "exposure_concentration": None,
        "limitation": "Synthetic contract check only; no profitability or trading conclusion.",
    }


def _slice(rows: list[dict], indices: Sequence[int], field: str) -> list:
    return [rows[index].get(field) for index in indices]


def evaluate_synthetic(
    frozen: FrozenSpec,
    observations: Sequence[Mapping[str, object]],
    *,
    cutoff: str,
    evidence_fingerprint: str,
    seed: int = 0,
    universe_evidence=None,
    decision_schedule=None,
) -> dict:
    """Evaluate synthetic observations without exposing a genuine-evidence path."""
    spec = frozen.spec
    if not frozen.verify() or spec.authorization != "SYNTHETIC_ONLY":
        raise ValueError("Only a verified synthetic contract may be evaluated")
    from .universe_eligibility import RULE, UniverseEvidence
    from .universe_identity import RULE_V2, RULE_V3, CompleteUniverse, verify_scheduled_rows
    if spec.membership_rule.startswith(RULE_V3 + ':'):
        if type(universe_evidence) is not CompleteUniverse or spec.universe != (universe_evidence.evidence.universe_id,):
            raise ValueError("Complete point-in-time universe evidence required")
        verify_scheduled_rows(universe_evidence, decision_schedule, spec.membership_rule.split(':',1)[1], observations)
    elif decision_schedule is not None:
        raise ValueError('Schedule requires frozen V3 rule')
    elif spec.membership_rule == RULE_V2:
        if type(universe_evidence) is not CompleteUniverse or spec.universe != (universe_evidence.evidence.universe_id,):
            raise ValueError("Complete point-in-time universe evidence required")
        universe_evidence.verify_rows(observations)
    elif spec.membership_rule == RULE:
        if type(universe_evidence) is not UniverseEvidence or spec.universe != (universe_evidence.universe_id,):
            raise ValueError("Point-in-time universe evidence required")
        universe_evidence.verify_rows(observations)
    elif universe_evidence is not None:
        raise ValueError("Universe evidence requires explicit frozen membership rule")
    rows = eligible_outcomes_at_prefix(observations, cutoff)
    if len(rows) != len(observations):
        raise ValueError("Inputs outside the evidence cutoff were supplied")
    if len({str(row.get("id", index)) for index, row in enumerate(rows)}) != len(rows):
        raise ValueError("Duplicate experiment observations are not allowed")
    rows = sorted(rows, key=lambda row: (_time(row["observed_at"]), str(row.get("id", ""))))
    for row in rows:
        if "predictor" not in row or "outcome" not in row:
            raise ValueError("Every observation requires predictor and outcome values")
    try:
        split = split_indices(len(rows), spec)
        train_end = int(len(rows) * spec.training_fraction)
        validation_end = train_end + int(len(rows) * spec.validation_fraction)
        for name, boundary in (("training", train_end), ("validation", validation_end)):
            limit = _time(rows[boundary]["observed_at"])
            split[name] = [i for i in split[name] if outcome_ready_at(rows[i]) < limit]
        if not all(split.values()):
            raise ValueError("No mature partition evidence")
    except ValueError:
        return {
            "status": "INCONCLUSIVE",
            "classification": "SYNTHETIC_ONLY",
            "specification_fingerprint": frozen.fingerprint,
            "evidence_fingerprint": evidence_fingerprint,
            "sample_count": len(rows),
            "limitation": "Insufficient evidence for the frozen train, validation and holdout contract.",
            "holdout": {"observed": False},
        }
    def assess(indices: Sequence[int]) -> dict:
        indices = non_overlapping_indices(rows, indices)
        x = _slice(rows, indices, "predictor")
        y = _slice(rows, indices, "outcome")
        a, b = finite_pair(x, y)
        linear = correlation_inference(pearson(a, b), len(a))
        ranked = correlation_inference(spearman(a, b), len(a))
        controls = _slice(rows, indices, "control")
        controlled = (
            partial_correlation(x, y, controls)
            if controls and any(value is not None for value in controls)
            else None
        )
        return {
            "sample_count": len(a),
            "missing_count": len(indices) - len(a),
            "pearson": linear,
            "spearman": ranked,
            "effect_size": effect_size(a, b),
            "controlled": controlled,
        }
    training = assess(split["training"])
    validation = assess(split["validation"])
    holdout = assess(split["holdout"])
    holdout_observed = holdout["sample_count"] >= MIN_STATISTICAL_SAMPLE and holdout["pearson"]["applicable"]
    walk_forward = []
    for item in purged_walk_forward(len(rows), frozen):
        item["indices"] = [i for i in item["indices"] if i in split["validation"]]
        if not item["indices"]:
            continue
        result = assess(item["indices"])
        result["window"] = item["window"]
        result["purge_periods"] = spec.purge_periods
        result["source_indices"] = item["indices"]
        walk_forward.append(result)
    direction = "positive"
    observed = holdout["pearson"]["correlation"]
    holdout_controlled = holdout.get("controlled")
    decision_correlation = (
        holdout_controlled["correlation"]
        if holdout_controlled and holdout_controlled["applicable"]
        else holdout["pearson"]["correlation"]
    )
    outcome_values = [float(row["gross_return"]) for row in rows
                      if row.get("gross_return") is not None and math.isfinite(float(row["gross_return"]))]
    economics = (
        economic_metrics(
            outcome_values,
            turnover=[float(row.get("turnover", 0)) for row in rows if row.get("gross_return") is not None],
            transaction_cost_bps=spec.transaction_cost_bps,
            slippage_bps=spec.slippage_bps,
            benchmark=[
                float(row.get("benchmark_return", 0)) for row in rows
                if row.get("gross_return") is not None
            ],
        )
        if outcome_values
        else None
    )
    supported = (
        holdout_observed
        and observed is not None
        and decision_correlation is not None
        and holdout["pearson"]["interval"][0] > 0
        and decision_correlation > 0.2
        and (economics is None or economics["net_total_return"] > 0)
        and bool(walk_forward)
        and all(
            (
                window["controlled"]["correlation"]
                if window.get("controlled") and window["controlled"]["applicable"]
                else window["pearson"]["correlation"]
            )
            is not None
            and (
                window["controlled"]["correlation"]
                if window.get("controlled") and window["controlled"]["applicable"]
                else window["pearson"]["correlation"]
            ) > 0
            for window in walk_forward
        )
    )
    status = (
        "SUPPORTED_UNDER_TESTED_CONDITIONS"
        if supported
        else "INCONCLUSIVE"
        if not holdout_observed
        else "NOT_SUPPORTED"
    )
    result = {
        "status": status,
        "classification": "SYNTHETIC_ONLY",
        "specification_fingerprint": frozen.fingerprint,
        "evidence_fingerprint": evidence_fingerprint,
        "sample_count": len(rows),
        "training": training,
        "validation": validation,
        "holdout": holdout,
        "holdout_observed": holdout_observed,
        "walk_forward": walk_forward,
        "bias_controls": {
            "overlapping_outcomes": any(
                _time(rows[index]["outcome_end"]) >
                _time(rows[index + 1]["observed_at"])
                for index in range(len(rows) - 1)
            ),
            "overlap_policy": "Greedy non-overlapping outcomes within each split",
            "purge_periods": spec.purge_periods,
            "embargo_periods": spec.embargo_periods,
            "holdout_after_training_and_validation": bool(split["holdout"]),
            "prefix_invariant": None,
            "duplicate_observations": False,
        },
        "null_comparison": placebo_correlation(
            [row.get("predictor") for row in rows],
            [row.get("outcome") for row in rows],
            seed=seed,
        ),
        "economic": economics,
        "economically_useful_under_fixture": bool(
            economics is not None and economics["net_total_return"] > 0
        ),
        "regime_sensitivity": {
            regime: assess([index for index in split["holdout"] if rows[index].get("regime") == regime])
            for regime in sorted({str(row.get("regime")) for row in rows if row.get("regime") is not None})
            if len([index for index in split["holdout"] if rows[index].get("regime") == regime]) >= MIN_INFERENCE_SAMPLE
        },
        "expected_direction": direction,
        "limitation": "Synthetic software verification only; not market or profitability evidence.",
    }
    result["result_fingerprint"] = canonical_digest(result)
    return result


def fixture_fingerprint(observations: Sequence[Mapping[str, object]]) -> str:
    return sha256(
        json.dumps(observations, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
