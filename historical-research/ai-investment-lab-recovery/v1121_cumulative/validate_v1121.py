
from pathlib import Path
import pandas as pd,json
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"outputs"/"v1121_cumulative"
print("=== V1.12.1 CUMULATIVE VALIDATION ===")
required=[
"v1121_headline.csv","v1121_cumulative_checkpoints.csv",
"v1121_selection_changing_detail.csv","v1121_changed_by_market.csv",
"v1121_changed_by_horizon.csv","v1121_changed_by_market_horizon.csv",
"v1121_changed_by_regime.csv","v1121_changed_by_lifecycle.csv",
"v1121_frozen_spec.json"]
for f in required: assert (OUT/f).exists(),f
print(f"[PASS] {len(required)} output files present")
d=pd.read_csv(OUT/"v1121_selection_changing_detail.csv")
assert (pd.to_datetime(d["date"])>=pd.Timestamp("2026-07-25")).all() if len(d) else True
print("[PASS] All evaluated decisions are post-cutoff")
s=json.loads((OUT/"v1121_frozen_spec.json").read_text())
assert s["gate_frozen"] and not s["retuning"]
print("[PASS] Frozen gate / no-retuning specification verified")
print("[PASS] V1.12.1 validation PASSED")
