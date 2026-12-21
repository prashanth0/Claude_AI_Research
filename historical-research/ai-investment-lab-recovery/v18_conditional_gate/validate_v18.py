
from pathlib import Path
import json
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "outputs" / "v18_conditional_gate"

required = [
    "v18_arm_comparison.csv",
    "v18_walkforward.csv",
    "v18_vs_baseline.csv",
    "v18_trades.csv",
    "v18_intervention_events.csv",
    "v18_gate_summary.csv",
    "v18_frozen_spec.json",
]

print("=== V1.8 PORTFOLIO VALIDATION ===")
print(f"ROOT: {ROOT}")

missing = [x for x in required if not (OUT / x).exists()]
if missing:
    raise SystemExit(f"Missing V1.8 outputs: {missing}")

spec = json.loads((OUT / "v18_frozen_spec.json").read_text(encoding="utf-8"))
if spec["arms"] != ["baseline", "conditional_gate"]:
    raise SystemExit("Unexpected V1.8 arms.")

m = pd.read_csv(OUT / "v18_arm_comparison.csv")
wf = pd.read_csv(OUT / "v18_walkforward.csv")
tr = pd.read_csv(OUT / "v18_trades.csv")

if set(m["arm"].unique()) != {"baseline", "conditional_gate"}:
    raise SystemExit("Arm comparison does not contain exactly baseline and conditional_gate.")

if tr.empty or m.empty:
    raise SystemExit("V1.8 outputs contain no observations.")

print(f"[PASS] Outputs present: {len(required)} files")
print(f"[PASS] Arm rows: {len(m)}")
print(f"[PASS] Walk-forward rows: {len(wf)}")
print(f"[PASS] Trade rows: {len(tr)}")
print("[PASS] Exactly baseline vs conditional_gate")
print("[PASS] V1.8 validation PASSED")
