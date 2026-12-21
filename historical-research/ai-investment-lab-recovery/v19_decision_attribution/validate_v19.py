
from pathlib import Path
import json
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "outputs" / "v19_decision_attribution"

required = [
    "v19_selection_change_detail.csv",
    "v19_stock_attribution.csv",
    "v19_stock_attribution_summary.csv",
    "v19_condition_summary.csv",
    "v19_headline.csv",
    "v19_frozen_spec.json",
]

print("=== V1.9 DECISION ATTRIBUTION VALIDATION ===")
print(f"ROOT: {ROOT}")

missing = [x for x in required if not (OUT / x).exists()]
if missing:
    raise SystemExit(f"Missing V1.9 outputs: {missing}")

detail = pd.read_csv(OUT / "v19_selection_change_detail.csv")
headline = pd.read_csv(OUT / "v19_headline.csv")
spec = json.loads((OUT / "v19_frozen_spec.json").read_text(encoding="utf-8"))

if len(detail) != 13:
    raise SystemExit(f"Expected 13 selection-changing decisions, found {len(detail)}.")

if len(headline) != 1:
    raise SystemExit("Headline output malformed.")

if spec["expected_selection_changing_decisions"] != 13:
    raise SystemExit("Frozen V1.9 specification mismatch.")

print("[PASS] Six V1.9 output files present")
print("[PASS] Exactly 13 V1.8 selection-changing decisions audited")
print("[PASS] Frozen V1.9 specification verified")
print("[PASS] V1.9 validation PASSED")
