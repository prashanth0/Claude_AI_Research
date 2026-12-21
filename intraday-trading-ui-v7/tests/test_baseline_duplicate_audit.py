import importlib.util
from pathlib import Path

MODULE = Path(__file__).parents[1] / "backend" / "app" / "main.py"
spec = importlib.util.spec_from_file_location("v7_duplicate_audit_test", MODULE)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_rule_signature_ignores_dict_and_conjunctive_condition_order():
    a = {"base_v35": True, "additional": [
        {"feature": "rvol_20", "op": ">=", "value": 1.2},
        {"feature": "momentum_5m", "op": ">=", "value": 0.0},
    ]}
    b = {"additional": [
        {"value": 0.0, "op": ">=", "feature": "momentum_5m"},
        {"value": 1.2, "feature": "rvol_20", "op": ">="},
    ], "base_v35": True}
    assert mod._canonical_rule_signature(a) == mod._canonical_rule_signature(b)


def test_rule_signature_distinguishes_different_thresholds():
    a = {"additional": [{"feature": "rvol_20", "op": ">=", "value": 1.2}]}
    b = {"additional": [{"feature": "rvol_20", "op": ">=", "value": 1.5}]}
    assert mod._canonical_rule_signature(a) != mod._canonical_rule_signature(b)
