
from pathlib import Path
import pandas as pd, json

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "v112_prospective_holdout"
OUT.mkdir(parents=True, exist_ok=True)

# Frozen research boundary: last date contained in the completed V1.8/V1.11
# decision history. No decision/outcome dated on or before this boundary is
# eligible for the prospective holdout.
HOLDOUT_START = pd.Timestamp("2026-07-25")
HISTORICAL_END = pd.Timestamp("2026-07-24")

spec = {
    "version": "V1.12",
    "purpose": "Prospective out-of-sample validation of the frozen conditional lifecycle gate",
    "historical_cutoff": "2026-07-24",
    "prospective_start": "2026-07-25",
    "gate": {
        "regime_exclusion": "BULL_NORMAL_VOL",
        "allowed_lifecycle_states": ["WEAK", "RECOVERING"],
        "rule": "regime != BULL_NORMAL_VOL AND lifecycle_state in {WEAK, RECOVERING}"
    },
    "frozen": True,
    "retuning_allowed": False,
    "historical_outcomes_may_change_gate": False,
    "primary_population": "prospective decisions where the frozen gate changes selected-stock set",
    "secondary_population": "all prospective decision dates",
    "primary_metrics": [
        "selection_change_rate",
        "positive_forward_delta_rate",
        "mean_forward_delta",
        "median_forward_delta",
        "cagr",
        "sharpe",
        "max_drawdown",
        "transaction_costs",
        "turnover"
    ],
    "minimum_reporting": {
        "market": ["India", "US"],
        "horizon_days": [20, 40, 60],
        "window": "calendar chronology",
        "regime": True,
        "lifecycle_state": True
    },
    "important_rule": "No gate, threshold, lifecycle definition, arm, or selection rule may be modified after prospective data is observed."
}

(OUT/"v112_frozen_spec.json").write_text(json.dumps(spec, indent=2), encoding="utf-8")

# Create a human-readable run manifest and a blank append-only decision schema.
manifest = pd.DataFrame([{
    "historical_cutoff": HISTORICAL_END.date().isoformat(),
    "prospective_start": HOLDOUT_START.date().isoformat(),
    "status": "FROZEN — awaiting prospective observations",
    "gate": spec["gate"]["rule"],
    "retuning_allowed": False
}])
manifest.to_csv(OUT/"v112_holdout_manifest.csv", index=False)

columns = [
    "date","market","horizon_days","regime","lifecycle_state",
    "gate_allowed","baseline_selected","intervention_selected",
    "selection_changed","baseline_forward_return","intervention_forward_return",
    "forward_delta","positive"
]
pd.DataFrame(columns=columns).to_csv(OUT/"v112_prospective_decisions.csv", index=False)

# A concise readiness report.
pd.DataFrame([{
    "historical_cutoff": HISTORICAL_END.date().isoformat(),
    "prospective_start": HOLDOUT_START.date().isoformat(),
    "gate_frozen": True,
    "prospective_observations_present": 0,
    "status": "READY_FOR_PROSPECTIVE_COLLECTION",
    "next_action": "Append only decisions dated on/after 2026-07-25; do not alter frozen gate."
}]).to_csv(OUT/"v112_headline.csv", index=False)

print("=== V1.12 PROSPECTIVE HOLDOUT FREEZE ===")
print(f"ROOT: {ROOT}")
print("Historical cutoff: 2026-07-24")
print("Prospective start: 2026-07-25")
print("Frozen gate: regime != BULL_NORMAL_VOL AND lifecycle_state in {WEAK, RECOVERING}")
print("Retuning allowed: False")
print("Prospective observations currently loaded: 0")
print(f"OUTPUTS: {OUT}")
print("V1.12 prospective holdout protocol frozen.")
