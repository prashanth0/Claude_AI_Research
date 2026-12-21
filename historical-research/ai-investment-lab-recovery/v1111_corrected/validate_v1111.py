
from pathlib import Path
import pandas as pd, json

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"outputs"/"v1111_corrected"
required=[
"v1111_population_headline.csv","v1111_selection_changing_detail.csv",
"v1111_changed_by_window.csv","v1111_changed_by_market.csv",
"v1111_changed_by_horizon.csv","v1111_changed_by_market_horizon.csv",
"v1111_changed_by_regime.csv","v1111_changed_by_lifecycle.csv",
"v1111_changed_market_horizon_window.csv","v1111_changed_regime_window.csv",
"v1111_changed_lifecycle_window.csv","v1111_all_by_window.csv",
"v1111_gate_by_window.csv","v1111_frozen_spec.json"
]
print("=== V1.11.1 CORRECTED VALIDATION ===")
for f in required:
    assert (OUT/f).exists(), f
print(f"[PASS] {len(required)} output files present")
d=pd.read_csv(OUT/"v1111_selection_changing_detail.csv")
assert len(d)==13, f"Expected 13 selection-changing decisions, got {len(d)}"
print("[PASS] Exactly 13 selection-changing decisions")
assert int(d["positive"].sum())==9, f"Expected 9 positive decisions, got {int(d['positive'].sum())}"
print("[PASS] Exactly 9 positive selection-changing decisions")
spec=json.loads((OUT/"v1111_frozen_spec.json").read_text())
assert spec["gate_frozen"] is True and spec["strategy_tuning"] is False and spec["new_market_data_download"] is False
print("[PASS] Frozen gate / no-tuning / no-download specification verified")
print("[PASS] V1.11.1 validation PASSED")
