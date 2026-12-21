
from pathlib import Path
import pandas as pd, json

ROOT=Path(__file__).resolve().parent.parent
OUT=ROOT/"outputs"/"v110_frozen_walkforward"
files=[
"v110_walkforward_windows.csv",
"v110_latest_window_decisions.csv",
"v110_latest_window_by_market_horizon.csv",
"v110_frozen_spec.json",
"v110_headline.csv",
]
print("=== V1.10 FROZEN WALK-FORWARD VALIDATION CHECK ===")
ok=True
for f in files:
    p=OUT/f
    if p.exists():
        print(f"[PASS] {f}")
    else:
        print(f"[FAIL] Missing {f}"); ok=False
spec=json.loads((OUT/"v110_frozen_spec.json").read_text(encoding="utf-8"))
if spec.get("gate_rule")=="regime != BULL_NORMAL_VOL AND lifecycle_state in {WEAK, RECOVERING}":
    print("[PASS] Frozen gate rule verified")
else:
    print("[FAIL] Frozen gate rule mismatch"); ok=False
wf=pd.read_csv(OUT/"v110_walkforward_windows.csv")
if len(wf)==4:
    print("[PASS] Four chronological windows")
else:
    print(f"[FAIL] Expected 4 windows, found {len(wf)}"); ok=False
head=pd.read_csv(OUT/"v110_headline.csv")
if len(head)==1:
    print("[PASS] Headline summary present")
else:
    print("[FAIL] Headline summary invalid"); ok=False
print("V1.10 validation", "PASSED" if ok else "FAILED")
raise SystemExit(0 if ok else 1)
