
from pathlib import Path
import json
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "outputs" / "v17_conditional"

required = [
    "v17_intervention_events.csv",
    "v17_decision_outcomes.csv",
    "v17_arm_summary.csv",
    "v17_condition_summary.csv",
    "v17_regime_summary.csv",
    "v17_decision_matrix.csv",
    "v17_gate.csv",
    "v17_frozen_spec.json",
]

print("=== V1.7 INPUT/OUTPUT VALIDATION ===")
print(f"ROOT: {ROOT}")

missing = [x for x in required if not (OUT / x).exists()]
if missing:
    raise SystemExit(f"Missing V1.7 outputs: {missing}")

spec = json.loads((OUT / "v17_frozen_spec.json").read_text(encoding="utf-8"))
expected_arms = [
    "baseline",
    "conditional_balanced",
    "conditional_conservative",
    "conditional_gate",
]
if spec["arms"] != expected_arms:
    raise SystemExit("Frozen arm specification mismatch.")

detail = pd.read_csv(OUT / "v17_decision_outcomes.csv")
events = pd.read_csv(OUT / "v17_intervention_events.csv")
summary = pd.read_csv(OUT / "v17_arm_summary.csv")

if set(detail["arm"].unique()) != set(expected_arms):
    raise SystemExit("Unexpected arms in decision outcomes.")

if len(detail) != len(events) * 4:
    raise SystemExit(
        f"Detail/event cardinality mismatch: detail={len(detail)}, "
        f"events={len(events)}"
    )

if summary["arm"].nunique() != 4:
    raise SystemExit("Expected four V1.7 arms in summary.")

print(f"[PASS] Outputs present: {len(required)} files")
print(f"[PASS] Decision rows: {len(events)}")
print(f"[PASS] Decision outcome rows: {len(detail)}")
print("[PASS] Four frozen V1.7 arms")
print("[PASS] V1.7 validation PASSED")
