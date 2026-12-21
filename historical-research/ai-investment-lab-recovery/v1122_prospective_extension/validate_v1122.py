
from pathlib import Path
import pandas as pd,json
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"outputs"/"v1122_prospective_extension"
print("=== V1.12.2 VALIDATION ===")
req=["v1122_freshness_audit.csv","v1122_existing_prospective_records.csv",
     "v1122_future_dates_needing_refresh.csv","v1122_frozen_spec.json"]
for f in req: assert (OUT/f).exists(),f
print(f"[PASS] {len(req)} outputs present")
s=json.loads((OUT/"v1122_frozen_spec.json").read_text())
assert s["gate_frozen"] is True
assert s["lifecycle_extrapolation"] is False
print("[PASS] Frozen gate verified")
f=pd.read_csv(OUT/"v1122_freshness_audit.csv").iloc[0]
assert str(f["lifecycle_extrapolation_performed"]).lower()=="false"
print("[PASS] No lifecycle extrapolation")
print("[PASS] V1.12.2 validation PASSED")
