
from pathlib import Path
import pandas as pd, json

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"outputs"/"v112_prospective_holdout"

print("=== V1.12 PROSPECTIVE OUTCOME VALIDATION ===")
required=[
"v112_frozen_spec.json","v112_prospective_outcomes.csv",
"v112_prospective_headline.csv","v112_prospective_by_market_horizon.csv",
"v112_selection_changing_detail.csv","v112_coverage.csv"
]
for f in required:
    assert (OUT/f).exists(), f"Missing {f}"
print(f"[PASS] {len(required)} V1.12 outcome files present")

spec=json.loads((OUT/"v112_frozen_spec.json").read_text())
assert spec["gate_frozen"] is True
assert spec["retuning"] is False
assert spec["historical_cutoff"]=="2026-07-24"
assert spec["prospective_start"]=="2026-07-25"
print("[PASS] Frozen gate and cutoff verified")

d=pd.read_csv(OUT/"v112_prospective_outcomes.csv")
assert (pd.to_datetime(d["date"]) >= pd.Timestamp("2026-07-25")).all()
print("[PASS] All decisions are post-cutoff")

c=pd.read_csv(OUT/"v112_coverage.csv")
assert int(c.loc[0,"selection_changing_with_forward_observation"]) <= int(c.loc[0,"prospective_decisions_loaded"])
print("[PASS] Prospective coverage integrity verified")

print("[PASS] V1.12 prospective outcome validation PASSED")
