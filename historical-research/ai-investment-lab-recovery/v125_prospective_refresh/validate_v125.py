from pathlib import Path
import pandas as pd,json
ROOT=Path(__file__).resolve().parents[1]; OUT=ROOT/"outputs"/"v125_prospective_refresh"
print("=== V1.25 VALIDATION ===")
req=["v125_prospective_outcomes.csv","v125_headline.csv","v125_selection_changing_detail.csv","v125_coverage.csv","v125_frozen_spec.json"]
for f in req: assert (OUT/f).exists(),f"Missing {f}"
spec=json.loads((OUT/"v125_frozen_spec.json").read_text())
assert spec["historical_cutoff"]=="2026-07-24"; assert spec["prospective_start"]=="2026-07-25"
assert spec["retuning"] is False and spec["extrapolation"] is False
o=pd.read_csv(OUT/"v125_prospective_outcomes.csv")
assert len(o)>0
c=pd.read_csv(OUT/"v125_coverage.csv").iloc[0]
assert int(c["new_decision_dates_after_existing_latest"])==0
print(f"[PASS] {len(req)} required outputs present")
print("[PASS] Frozen cutoff and gate verified")
print("[PASS] No lifecycle extrapolation or retuning")
print("[PASS] No new prospective decision dates fabricated")
print(f"Existing prospective decisions: {len(o)}")
print(f"Refreshed lifecycle latest: {c['refreshed_lifecycle_latest']}")
print(f"Latest existing prospective decision: {c['existing_post_cutoff_decision_latest']}")
print("=== V1.25 VALIDATION PASSED ===")
