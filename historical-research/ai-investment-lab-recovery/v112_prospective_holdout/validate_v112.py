
from pathlib import Path
import pandas as pd, json

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "v112_prospective_holdout"

print("=== V1.12 PROSPECTIVE HOLDOUT VALIDATION ===")
required = [
    "v112_frozen_spec.json",
    "v112_holdout_manifest.csv",
    "v112_prospective_decisions.csv",
    "v112_headline.csv"
]
for f in required:
    assert (OUT/f).exists(), f"Missing {f}"
print("[PASS] Required V1.12 files present")

spec = json.loads((OUT/"v112_frozen_spec.json").read_text(encoding="utf-8"))
assert spec["frozen"] is True
assert spec["retuning_allowed"] is False
assert spec["historical_outcomes_may_change_gate"] is False
assert spec["historical_cutoff"] == "2026-07-24"
assert spec["prospective_start"] == "2026-07-25"
assert spec["gate"]["regime_exclusion"] == "BULL_NORMAL_VOL"
assert set(spec["gate"]["allowed_lifecycle_states"]) == {"WEAK","RECOVERING"}
print("[PASS] Frozen gate and cutoff verified")

d = pd.read_csv(OUT/"v112_prospective_decisions.csv")
assert len(d) == 0
print("[PASS] Prospective file contains no contaminated historical outcomes")
print("[PASS] V1.12 prospective holdout validation PASSED")
