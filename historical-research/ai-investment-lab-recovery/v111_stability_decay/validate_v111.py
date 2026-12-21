
from pathlib import Path
import pandas as pd, json, sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "v111_stability_decay"

required = [
"v111_decision_detail.csv","v111_by_window.csv","v111_by_market.csv",
"v111_by_horizon.csv","v111_by_market_horizon.csv","v111_by_regime.csv",
"v111_by_lifecycle.csv","v111_market_horizon_window.csv",
"v111_regime_window.csv","v111_lifecycle_window.csv",
"v111_market_horizon_regime.csv","v111_market_horizon_lifecycle.csv",
"v111_latest_market_horizon.csv","v111_latest_regime.csv",
"v111_latest_lifecycle.csv","v111_headline.csv","v111_frozen_spec.json"
]
print("=== V1.11 STABILITY / DECAY ATTRIBUTION VALIDATION ===")
for f in required:
    assert (OUT/f).exists(), f"Missing {f}"
print(f"[PASS] {len(required)} V1.11 output files present")

d = pd.read_csv(OUT/"v111_decision_detail.csv")
assert len(d) > 0
print(f"[PASS] Decision detail rows: {len(d)}")

assert set(pd.read_csv(OUT/"v111_by_window.csv")["window"].dropna().astype(str)).issubset({"W1","W2","W3","W4"}) or len(pd.read_csv(OUT/"v111_by_window.csv")) == 4
print("[PASS] Chronological window breakdown present")

spec = json.loads((OUT/"v111_frozen_spec.json").read_text(encoding="utf-8"))
assert spec["gate"]["frozen"] is True
assert spec["strategy_tuning"] is False
assert spec["new_market_data_download"] is False
print("[PASS] Frozen gate / no-tuning specification verified")

print("[PASS] V1.11 validation PASSED")
