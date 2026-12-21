
from pathlib import Path
import pandas as pd, json

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "outputs" / "v111_stability_decay"
OUT = ROOT / "outputs" / "v1111_corrected"
OUT.mkdir(parents=True, exist_ok=True)

d = pd.read_csv(SRC / "v111_decision_detail.csv")
for c in ["forward_delta","baseline_forward_return","intervention_forward_return"]:
    if c in d.columns:
        d[c] = pd.to_numeric(d[c], errors="coerce")
d["positive"] = d["forward_delta"] > 0

# Boolean normalization
for c in ["gate_allowed","selection_changed"]:
    if c in d.columns:
        d[c] = d[c].astype(str).str.lower().isin(["true","1","yes"])

# Three clearly separated populations.
all_d = d.copy()
gate_d = d[d["gate_allowed"]].copy()
changed = d[d["selection_changed"]].copy()

def summary(frame, label):
    return {
        "population": label,
        "decisions": int(len(frame)),
        "positive_decisions": int(frame["positive"].sum()),
        "positive_rate": float(frame["positive"].mean()) if len(frame) else None,
        "mean_forward_delta": float(frame["forward_delta"].mean()) if len(frame) else None,
        "median_forward_delta": float(frame["forward_delta"].median()) if len(frame) else None,
        "selection_changes": int(frame["selection_changed"].sum()),
    }

headline = pd.DataFrame([
    summary(all_d, "all_decisions"),
    summary(gate_d, "gate_applied"),
    summary(changed, "selection_changing"),
])
headline.to_csv(OUT / "v1111_population_headline.csv", index=False)

def group_summary(frame, keys, filename):
    if len(frame) == 0:
        pd.DataFrame(columns=list(keys)+["decisions","positive_decisions","positive_rate","mean_forward_delta","median_forward_delta"]).to_csv(OUT/filename,index=False)
        return
    g = frame.groupby(keys, dropna=False)
    x = g.agg(
        decisions=("forward_delta","size"),
        positive_decisions=("positive","sum"),
        mean_forward_delta=("forward_delta","mean"),
        median_forward_delta=("forward_delta","median"),
        min_forward_delta=("forward_delta","min"),
        max_forward_delta=("forward_delta","max"),
        selection_changes=("selection_changed","sum")
    ).reset_index()
    x["positive_rate"] = x["positive_decisions"] / x["decisions"]
    x["selection_change_rate"] = x["selection_changes"] / x["decisions"]
    x.to_csv(OUT/filename,index=False)

# Primary population = the 13 selection-changing decisions.
group_summary(changed, ["window"], "v1111_changed_by_window.csv")
group_summary(changed, ["market"], "v1111_changed_by_market.csv")
group_summary(changed, ["horizon_days"], "v1111_changed_by_horizon.csv")
group_summary(changed, ["market","horizon_days"], "v1111_changed_by_market_horizon.csv")
group_summary(changed, ["regime"], "v1111_changed_by_regime.csv")
group_summary(changed, ["lifecycle_state"], "v1111_changed_by_lifecycle.csv")
group_summary(changed, ["market","horizon_days","window"], "v1111_changed_market_horizon_window.csv")
group_summary(changed, ["regime","window"], "v1111_changed_regime_window.csv")
group_summary(changed, ["lifecycle_state","window"], "v1111_changed_lifecycle_window.csv")

# Also provide all-decision and gate-applied window summaries for context.
group_summary(all_d, ["window"], "v1111_all_by_window.csv")
group_summary(gate_d, ["window"], "v1111_gate_by_window.csv")

changed.sort_values(["date","market","horizon_days"]).to_csv(OUT/"v1111_selection_changing_detail.csv", index=False)

spec = {
    "version":"V1.11.1",
    "purpose":"Corrected denominator stability/decay attribution",
    "primary_population":"selection_changing",
    "secondary_populations":["all_decisions","gate_applied"],
    "gate_frozen":True,
    "strategy_tuning":False,
    "new_market_data_download":False,
    "primary_metric":"forward_delta among actual selection-changing decisions",
    "note":"A positive rate over all 162 decisions is not equivalent to intervention effectiveness; the primary intervention denominator is the 13 decisions where selection changed."
}
(OUT/"v1111_frozen_spec.json").write_text(json.dumps(spec,indent=2),encoding="utf-8")

print("=== V1.11.1 CORRECTED STABILITY / DECAY ATTRIBUTION ===")
print(f"ROOT: {ROOT}")
print(f"All decisions: {len(all_d)}")
print(f"Gate-applied decisions: {len(gate_d)}")
print(f"Selection-changing decisions: {len(changed)}")
print(f"Selection-changing positive decisions: {int(changed['positive'].sum())}")
print(f"Selection-changing positive rate: {changed['positive'].mean():.4f}")
print(f"Selection-changing mean forward delta: {changed['forward_delta'].mean():.6f}")
print("OUTPUTS:", OUT)
print("V1.11.1 corrected audit completed.")
