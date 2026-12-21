
from pathlib import Path
import pandas as pd
import json
import ast

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "v111_stability_decay"

V17 = ROOT / "outputs" / "v17_conditional"
V18 = ROOT / "outputs" / "v18_conditional_gate"
V110 = ROOT / "outputs" / "v110_frozen_walkforward"

OUT.mkdir(parents=True, exist_ok=True)

gate = {
    "regime_exclusion": "BULL_NORMAL_VOL",
    "allowed_lifecycle_states": ["WEAK", "RECOVERING"],
    "rule": "regime != BULL_NORMAL_VOL AND lifecycle_state in {WEAK, RECOVERING}",
    "frozen": True
}

# V1.7 contains the decision-level outcomes and is the source for forward deltas.
d = pd.read_csv(V17 / "v17_decision_outcomes.csv")
d["date"] = pd.to_datetime(d["date"], errors="coerce")

# Keep only the frozen conditional_gate arm.
d = d[d["arm"].astype(str).eq("conditional_gate")].copy()

# Normalize likely numeric columns.
for c in ["forward_delta", "baseline_forward_return", "intervention_forward_return"]:
    if c in d.columns:
        d[c] = pd.to_numeric(d[c], errors="coerce")

# V1.10 provides the frozen chronological windows. Join by date where possible.
w = pd.read_csv(V110 / "v110_latest_window_decisions.csv")
w["date"] = pd.to_datetime(w["date"], errors="coerce")
window_cols = [c for c in w.columns if c not in d.columns or c == "date"]
if "window" in w.columns:
    d = d.merge(w[["date","window"]].drop_duplicates("date"), on="date", how="left")
else:
    # Reconstruct four chronological windows if the file does not expose the label.
    dates = sorted(d["date"].dropna().unique())
    groups = pd.qcut(pd.Series(dates), q=4, labels=["W1","W2","W3","W4"], duplicates="drop")
    mapping = dict(zip(dates, groups.astype(str)))
    d["window"] = d["date"].map(mapping)

# Prefer the actual V1.10 window labels when they are available through its full window file.
wf = pd.read_csv(V110 / "v110_walkforward_windows.csv")
# Handle common naming variants.
if "window" in wf.columns and "start_date" in wf.columns and "end_date" in wf.columns:
    wf["start_date"] = pd.to_datetime(wf["start_date"], errors="coerce")
    wf["end_date"] = pd.to_datetime(wf["end_date"], errors="coerce")
    def assign_window(x):
        for _, r in wf.iterrows():
            if pd.notna(x) and pd.notna(r["start_date"]) and pd.notna(r["end_date"]) and r["start_date"] <= x <= r["end_date"]:
                return r["window"]
        return None
    d["window"] = d["date"].apply(assign_window)

# Gate applicability and selection-change indicators.
if "gate_allowed" in d.columns:
    d["gate_allowed"] = d["gate_allowed"].astype(str).str.lower().isin(["true","1","yes"])
else:
    d["gate_allowed"] = True

if "selection_changed" in d.columns:
    d["selection_changed"] = d["selection_changed"].astype(str).str.lower().isin(["true","1","yes"])
else:
    # Use common alternatives.
    if "selection_change" in d.columns:
        d["selection_changed"] = d["selection_change"].astype(str).str.lower().isin(["true","1","yes"])
    else:
        d["selection_changed"] = False

d["positive"] = d["forward_delta"] > 0

# Main decision-level detail.
detail_cols = [c for c in [
    "date","market","horizon_days","regime","lifecycle_state",
    "gate_allowed","selection_changed","baseline_forward_return",
    "intervention_forward_return","forward_delta","positive","window"
] if c in d.columns]
detail = d[detail_cols].sort_values(["date","market","horizon_days"]).copy()
detail.to_csv(OUT / "v111_decision_detail.csv", index=False)

def summarize(frame, keys, name):
    g = frame.groupby(keys, dropna=False)
    out = g.agg(
        decisions=("forward_delta","size"),
        positive_decisions=("positive","sum"),
        mean_forward_delta=("forward_delta","mean"),
        median_forward_delta=("forward_delta","median"),
        min_forward_delta=("forward_delta","min"),
        max_forward_delta=("forward_delta","max"),
        selection_changes=("selection_changed","sum")
    ).reset_index()
    out["positive_rate"] = out["positive_decisions"] / out["decisions"]
    out["selection_change_rate"] = out["selection_changes"] / out["decisions"]
    out.to_csv(OUT / name, index=False)
    return out

# Required stability cuts.
summarize(d, ["window"], "v111_by_window.csv")
summarize(d, ["market"], "v111_by_market.csv")
summarize(d, ["horizon_days"], "v111_by_horizon.csv")
summarize(d, ["market","horizon_days"], "v111_by_market_horizon.csv")
summarize(d, ["regime"], "v111_by_regime.csv")
summarize(d, ["lifecycle_state"], "v111_by_lifecycle.csv")
summarize(d, ["market","horizon_days","window"], "v111_market_horizon_window.csv")
summarize(d, ["regime","window"], "v111_regime_window.csv")
summarize(d, ["lifecycle_state","window"], "v111_lifecycle_window.csv")
summarize(d, ["market","horizon_days","regime"], "v111_market_horizon_regime.csv")
summarize(d, ["market","horizon_days","lifecycle_state"], "v111_market_horizon_lifecycle.csv")

# Latest window specifically, based on V1.10's chronological window assignment.
latest_label = None
if "window" in wf.columns:
    latest_label = wf.sort_values("end_date")["window"].dropna().iloc[-1] if len(wf) else None
latest = d[d["window"].astype(str).eq(str(latest_label))].copy() if latest_label is not None else d.iloc[0:0].copy()
summarize(latest, ["market","horizon_days"], "v111_latest_market_horizon.csv")
summarize(latest, ["regime"], "v111_latest_regime.csv")
summarize(latest, ["lifecycle_state"], "v111_latest_lifecycle.csv")

# Diagnostic flags, deliberately descriptive rather than strategy recommendations.
overall = {
    "decision_rows": int(len(d)),
    "selection_changing_rows": int(d["selection_changed"].sum()),
    "positive_decisions": int(d["positive"].sum()),
    "positive_rate": float(d["positive"].mean()) if len(d) else None,
    "mean_forward_delta": float(d["forward_delta"].mean()) if len(d) else None,
    "median_forward_delta": float(d["forward_delta"].median()) if len(d) else None,
    "latest_window": str(latest_label) if latest_label is not None else None,
    "latest_decisions": int(len(latest)),
    "latest_positive_rate": float(latest["positive"].mean()) if len(latest) else None,
    "latest_mean_forward_delta": float(latest["forward_delta"].mean()) if len(latest) else None,
    "interpretation_guardrail": "Descriptive stability audit only; no gate retuning or causal per-stock attribution."
}
pd.DataFrame([overall]).to_csv(OUT / "v111_headline.csv", index=False)

with open(OUT / "v111_frozen_spec.json","w",encoding="utf-8") as f:
    json.dump({
        "version":"V1.11",
        "purpose":"Stability and decay attribution audit",
        "inputs":["V1.7 conditional decision outcomes","V1.10 frozen walk-forward outputs"],
        "gate":gate,
        "new_market_data_download":False,
        "strategy_tuning":False,
        "causal_claims":False,
        "analysis_cuts":["window","market","horizon","market_horizon","regime","lifecycle","regime_window","lifecycle_window"]
    }, f, indent=2)

print("=== V1.11 STABILITY / DECAY ATTRIBUTION AUDIT ===")
print(f"ROOT: {ROOT}")
print(f"Conditional-gate decision rows: {len(d)}")
print(f"Selection-changing decisions: {int(d['selection_changed'].sum())}")
print(f"Positive decisions: {int(d['positive'].sum())}")
print(f"Overall positive rate: {d['positive'].mean():.4f}")
print(f"Overall mean forward delta: {d['forward_delta'].mean():.6f}")
print(f"Latest window: {latest_label}")
print(f"Latest decisions: {len(latest)}")
if len(latest):
    print(f"Latest positive rate: {latest['positive'].mean():.4f}")
    print(f"Latest mean forward delta: {latest['forward_delta'].mean():.6f}")
print(f"OUTPUTS: {OUT}")
print("V1.11 stability/decay attribution audit completed.")
