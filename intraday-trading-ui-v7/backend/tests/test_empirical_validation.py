from dataclasses import replace
from math import isclose

import pytest

from app import empirical_validation as stats
from app import validation_lab
from app.validation_contract import FrozenSpec


def test_independent_statistical_references():
    assert stats.pearson([1, 2, 3, 4], [2, 4, 6, 8]) == pytest.approx(1)
    assert stats.pearson([1, 2, 3, 4], [8, 6, 4, 2]) == pytest.approx(-1)
    assert stats.spearman([1, 2, 3, 4], [1, 4, 9, 16]) == pytest.approx(1)
    assert stats.forward_returns([100, 105, 110], 1) == [pytest.approx(0.05), pytest.approx(0.0476190476), None]
    assert stats.benchmark_relative([0.04, -0.01], [0.03, -0.02]) == pytest.approx([0.01, 0.01])
    assert stats.pearson([1, 2], [2, 4]) is None


def test_correlation_interval_and_holm_are_bounded():
    inference = stats.correlation_inference(0.5, 100)
    assert inference["applicable"]
    assert 0 < inference["interval"][0] < 0.5 < inference["interval"][1] < 1
    assert 0 <= inference["p_value"] <= 1
    adjusted = stats.holm([0.01, 0.04, 0.03])
    assert [row["adjusted_p_value"] for row in adjusted] == pytest.approx([0.03, 0.06, 0.06])
    with pytest.raises(ValueError, match="finite probabilities"):
        stats.holm([-0.1])


def test_economic_reference_and_invalid_turnover():
    result = stats.economic_metrics(
        [0.10, -0.05],
        benchmark=[0.02, 0.02],
        turnover=[1, 0.5],
        transaction_cost_bps=10,
        slippage_bps=5,
    )
    assert result["gross_total_return"] == pytest.approx(0.045)
    assert result["net_total_return"] == pytest.approx((1.0985 * 0.94925) - 1)
    assert result["transaction_cost_total"] == pytest.approx(0.00225)
    assert result["maximum_drawdown"] < 0
    assert result["execution_feasible"] is None
    with pytest.raises(ValueError, match="Turnover"):
        stats.economic_metrics([0.1], turnover=[1, 2])


def test_positive_negative_null_and_small_fixtures_are_separated():
    positive = validation_lab.evaluate_fixture("positive")
    negative = validation_lab.evaluate_fixture("negative")
    null = validation_lab.evaluate_fixture("null")
    small = validation_lab.evaluate_fixture("small")
    assert positive["status"] == "SUPPORTED_UNDER_TESTED_CONDITIONS"
    assert positive["holdout"]["pearson"]["correlation"] > 0.4
    assert negative["holdout"]["pearson"]["correlation"] < -0.4
    assert negative["status"] == "NOT_SUPPORTED"
    assert null["status"] == "NOT_SUPPORTED"
    assert small["status"] == "INCONCLUSIVE"
    assert not small["holdout"]["observed"]
    assert all(value["classification"] == "SYNTHETIC_ONLY" for value in (positive, negative, null, small))


def test_missing_null_placebo_regime_and_overfit_have_limitations():
    missing = validation_lab.evaluate_fixture("missing")
    overfit = validation_lab.evaluate_fixture("training-holdout-failure")
    regime = validation_lab.evaluate_fixture("regime")
    assert missing["holdout"]["missing_count"] > 0
    assert missing["holdout"]["sample_count"] > stats.MIN_STATISTICAL_SAMPLE
    assert overfit["training"]["pearson"]["correlation"] > 0.5
    assert overfit["holdout"]["pearson"]["correlation"] == pytest.approx(0, abs=0.25)
    assert overfit["status"] != "SUPPORTED_UNDER_TESTED_CONDITIONS"
    assert regime["status"] == "NOT_SUPPORTED"
    assert 0 <= overfit["null_comparison"]["percentile"] <= 1
    confounded = validation_lab.evaluate_fixture("confounded")
    assert confounded["holdout"]["pearson"]["correlation"] > 0.6
    assert abs(confounded["holdout"]["controlled"]["correlation"]) < 0.3
    assert confounded["status"] == "NOT_SUPPORTED"
    assert regime["regime_sensitivity"]


def test_transaction_cost_fixture_eliminates_gross_performance():
    result = validation_lab.evaluate_fixture("costs-eliminate-performance")
    assert result["economic"]["gross_total_return"] > 0
    assert result["economic"]["net_total_return"] < result["economic"]["gross_total_return"]
    assert result["economic"]["net_total_return"] < 0
    assert not result["economically_useful_under_fixture"]
    assert result["status"] == "NOT_SUPPORTED"
    assert "not" in result["limitation"].lower()


def test_leakage_tampering_and_purged_windows_are_rejected():
    with pytest.raises(ValueError, match="available before"):
        validation_lab.evaluate_fixture("future-leakage")
    frozen = validation_lab.contract()
    with pytest.raises(ValueError, match="changed"):
        frozen.assert_unchanged(replace(frozen.spec, walk_forward_windows=2))
    with pytest.raises(ValueError, match="invalid"):
        FrozenSpec(frozen.spec, "0" * 64)
    result = validation_lab.evaluate_fixture("overlap")
    assert result["walk_forward"]
    assert result["bias_controls"]["overlapping_outcomes"]
    assert result["bias_controls"]["overlap_policy"].startswith("Greedy")


def test_fixture_catalog_and_seed_reproducibility():
    assert len(validation_lab.catalog()["fixtures"]) == 14
    first = validation_lab.evaluate_fixture("positive", seed=77)
    second = validation_lab.evaluate_fixture("positive", seed=77)
    assert first == second
