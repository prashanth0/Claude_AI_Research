
from pathlib import Path
import pandas as pd
import numpy as np
import json

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "outputs" / "v110_frozen_walkforward"
OUT.mkdir(parents=True, exist_ok=True)

# Frozen V1.8 rule: regime != BULL_NORMAL_VOL AND lifecycle_state in {WEAK, RECOVERING}
# V1.10 does not alter, tune, or optimize this rule.
TRADES = ROOT / "outputs" / "v18_conditional_gate" / "v18_trades.csv"
EVENTS = ROOT / "outputs" / "v18_conditional_gate" / "v18_intervention_events.csv"
OUTCOMES = ROOT / "outputs" / "v17_conditional" / "v17_decision_outcomes.csv"

if not TRADES.exists() or not EVENTS.exists() or not OUTCOMES.exists():
    raise FileNotFoundError("Required V1.7/V1.8 outputs are missing.")

tr = pd.read_csv(TRADES)
ev = pd.read_csv(EVENTS)
oc = pd.read_csv(OUTCOMES)

# Normalize dates.
for df in (tr, ev, oc):
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"], errors="coerce")

# V1.8 intervention events identify gate decisions. We only evaluate decisions whose
# gate rule is frozen and whose forward outcome is already defined by the prior audit.
# For walk-forward chronology, split the decision outcomes by date into sequential bins.
oc = oc[oc["arm"].astype(str).str.lower().eq("conditional_gate")].copy()
if oc.empty:
    raise ValueError("No conditional_gate rows found in V1.7 decision outcomes.")

# Join/retain the baseline and intervention forward returns and delta.
required = ["date","market","horizon_days","baseline_forward_return","intervention_forward_return","forward_delta"]
missing = [c for c in required if c not in oc.columns]
if missing:
    raise ValueError(f"Missing required V1.7 outcome columns: {missing}")

# Determine actual available chronology.
oc = oc.dropna(subset=["date"]).sort_values("date").reset_index(drop=True)
unique_dates = pd.Series(oc["date"].drop_duplicates().sort_values().unique())

# Use 4 sequential evaluation windows. No tuning or parameter selection is performed.
# The first window is earliest-to-25%, etc.; each window is descriptive OOS by chronology.
# The first three windows are historical validation periods and the fourth is the latest.
date_bins = np.array_split(unique_dates.to_numpy(), 4)
rows=[]
for i, arr in enumerate(date_bins, start=1):
    if len(arr)==0: continue
    start=pd.Timestamp(arr[0]); end=pd.Timestamp(arr[-1])
    g=oc[(oc["date"]>=start)&(oc["date"]<=end)].copy()
    changed=g[g["forward_delta"].notna()].copy()
    if len(changed)==0:
        continue
    positive=(changed["forward_delta"]>0).sum()
    rows.append({
        "window": f"W{i}",
        "start_date": start.date().isoformat(),
        "end_date": end.date().isoformat(),
        "decisions": int(len(changed)),
        "positive_decisions": int(positive),
        "positive_rate": float(positive/len(changed)),
        "mean_forward_delta": float(changed["forward_delta"].mean()),
        "median_forward_delta": float(changed["forward_delta"].median()),
        "sum_forward_delta": float(changed["forward_delta"].sum()),
        "min_forward_delta": float(changed["forward_delta"].min()),
        "max_forward_delta": float(changed["forward_delta"].max()),
    })

wf=pd.DataFrame(rows)
wf.to_csv(OUT/"v110_walkforward_windows.csv", index=False)

# Latest-window focus: this is the closest available proxy to prospective behavior.
latest = wf.iloc[-1].to_dict() if not wf.empty else {}
# Also provide exact latest-window decisions for auditability.
if not wf.empty:
    latest_start=pd.Timestamp(wf.iloc[-1]["start_date"])
    latest_end=pd.Timestamp(wf.iloc[-1]["end_date"])
    latest_decisions=oc[(oc["date"]>=latest_start)&(oc["date"]<=latest_end)].copy()
else:
    latest_decisions=oc.iloc[0:0].copy()
latest_decisions.to_csv(OUT/"v110_latest_window_decisions.csv", index=False)

# Aggregate by market/horizon in the latest window.
if not latest_decisions.empty:
    grp=(latest_decisions.groupby(["market","horizon_days"], dropna=False)
         .agg(decisions=("forward_delta","size"),
              positive_decisions=("forward_delta",lambda x: int((x>0).sum())),
              mean_forward_delta=("forward_delta","mean"),
              median_forward_delta=("forward_delta","median"))
         .reset_index())
    grp["positive_rate"]=grp["positive_decisions"]/grp["decisions"]
else:
    grp=pd.DataFrame(columns=["market","horizon_days","decisions","positive_decisions","mean_forward_delta","median_forward_delta","positive_rate"])
grp.to_csv(OUT/"v110_latest_window_by_market_horizon.csv", index=False)

spec={
    "version":"V1.10",
    "purpose":"Frozen walk-forward validation of the V1.8 conditional gate",
    "gate_rule":"regime != BULL_NORMAL_VOL AND lifecycle_state in {WEAK, RECOVERING}",
    "intervention":"Use existing V1.8 lifecycle_balanced selected-stock set when frozen gate fires; otherwise baseline",
    "tuning":"none",
    "new_market_data":"none",
    "windows":4,
    "important_limit":"This is a chronological validation of the frozen rule using the existing V1.7/V1.8 decision set. It is not a brand-new unseen-data test because the rule was developed after observing the full historical research dataset.",
}
with open(OUT/"v110_frozen_spec.json","w",encoding="utf-8") as f: json.dump(spec,f,indent=2)

headline={
    "version":"V1.10",
    "total_gate_decisions":int(len(oc)),
    "latest_window_decisions":int(len(latest_decisions)),
    "latest_window_positive_rate":latest.get("positive_rate"),
    "latest_window_mean_forward_delta":latest.get("mean_forward_delta"),
    "latest_window_start":latest.get("start_date"),
    "latest_window_end":latest.get("end_date"),
    "status":"descriptive_frozen_walk_forward",
}
pd.DataFrame([headline]).to_csv(OUT/"v110_headline.csv", index=False)

print("=== V1.10 FROZEN WALK-FORWARD VALIDATION ===")
print(f"ROOT: {ROOT}")
print(f"Conditional-gate decision rows: {len(oc)}")
print(f"Walk-forward windows: {len(wf)}")
if not wf.empty:
    print(f"Latest window: {wf.iloc[-1]['start_date']} to {wf.iloc[-1]['end_date']}")
    print(f"Latest positive rate: {wf.iloc[-1]['positive_rate']:.4f}")
    print(f"Latest mean forward delta: {wf.iloc[-1]['mean_forward_delta']:.6f}")
print(f"OUTPUTS: {OUT}")
print("V1.10 frozen walk-forward validation completed.")
