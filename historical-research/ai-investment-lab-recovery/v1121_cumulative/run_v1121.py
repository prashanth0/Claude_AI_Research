
from pathlib import Path
import pandas as pd, json

ROOT=Path(__file__).resolve().parents[1]
SRC=ROOT/"outputs"/"v112_prospective_holdout"/"v112_prospective_outcomes.csv"
OUT=ROOT/"outputs"/"v1121_cumulative"
OUT.mkdir(parents=True,exist_ok=True)

d=pd.read_csv(SRC)
d["date"]=pd.to_datetime(d["date"],errors="coerce")
d=d[d["date"]>=pd.Timestamp("2026-07-25")].copy()
d["forward_delta"]=pd.to_numeric(d["forward_delta"],errors="coerce")
d["positive_delta"]=d["positive_delta"].astype(str).str.lower().isin(["true","1","yes"])
d["selection_changed"]=d["selection_changed"].astype(str).str.lower().isin(["true","1","yes"])
d["forward_observation_available"]=d["forward_observation_available"].astype(str).str.lower().isin(["true","1","yes"])

avail=d[d["forward_observation_available"]].copy()
changed=avail[avail["selection_changed"]].copy()

def summ(x,label):
    return {
        "population":label,
        "decisions":len(x),
        "positive_decisions":int(x["positive_delta"].sum()) if len(x) else 0,
        "positive_rate":float(x["positive_delta"].mean()) if len(x) else None,
        "mean_forward_delta":float(x["forward_delta"].mean()) if len(x) else None,
        "median_forward_delta":float(x["forward_delta"].median()) if len(x) else None,
        "min_forward_delta":float(x["forward_delta"].min()) if len(x) else None,
        "max_forward_delta":float(x["forward_delta"].max()) if len(x) else None
    }

pd.DataFrame([
    summ(avail,"all_available"),
    summ(avail[avail["gate_allowed"].astype(str).str.lower().isin(["true","1","yes"])],"gate_allowed"),
    summ(changed,"selection_changing")
]).to_csv(OUT/"v1121_headline.csv",index=False)

def group(x,keys,name):
    if len(x)==0:
        pd.DataFrame(columns=list(keys)+["decisions","positive_decisions","positive_rate","mean_forward_delta","median_forward_delta"]).to_csv(OUT/name,index=False); return
    g=x.groupby(keys,dropna=False).agg(
        decisions=("forward_delta","size"),
        positive_decisions=("positive_delta","sum"),
        positive_rate=("positive_delta","mean"),
        mean_forward_delta=("forward_delta","mean"),
        median_forward_delta=("forward_delta","median"),
        min_forward_delta=("forward_delta","min"),
        max_forward_delta=("forward_delta","max")
    ).reset_index()
    g.to_csv(OUT/name,index=False)

group(changed,["market"],"v1121_changed_by_market.csv")
group(changed,["horizon_days"],"v1121_changed_by_horizon.csv")
group(changed,["market","horizon_days"],"v1121_changed_by_market_horizon.csv")
group(changed,["regime"],"v1121_changed_by_regime.csv")
group(changed,["lifecycle_state"],"v1121_changed_by_lifecycle.csv")

# Chronological cumulative checkpoints.
changed=changed.sort_values("date")
check=[]
for i,row in changed.reset_index(drop=True).iterrows():
    x=changed.iloc[:i+1]
    check.append({
        "through_date":row["date"].date().isoformat(),
        "selection_changing_decisions":len(x),
        "positive_decisions":int(x["positive_delta"].sum()),
        "positive_rate":float(x["positive_delta"].mean()),
        "mean_forward_delta":float(x["forward_delta"].mean()),
        "median_forward_delta":float(x["forward_delta"].median())
    })
pd.DataFrame(check).to_csv(OUT/"v1121_cumulative_checkpoints.csv",index=False)

changed.to_csv(OUT/"v1121_selection_changing_detail.csv",index=False)

spec={
 "version":"V1.12.1",
 "purpose":"Cumulative prospective outcome audit",
 "cutoff":"2026-07-24",
 "prospective_start":"2026-07-25",
 "gate_frozen":True,
 "gate":"regime != BULL_NORMAL_VOL AND lifecycle_state in {WEAK, RECOVERING}",
 "primary_population":"post-cutoff decisions where selected-stock set changes",
 "historical_result_for_context":"13 selection-changing, 9 positive, +0.7985% mean forward delta",
 "retuning":False,
 "new_data_generation":False
}
(OUT/"v1121_frozen_spec.json").write_text(json.dumps(spec,indent=2))

print("=== V1.12.1 CUMULATIVE PROSPECTIVE AUDIT ===")
print(f"Prospective decision rows: {len(d)}")
print(f"Forward observations: {len(avail)}")
print(f"Selection-changing observations: {len(changed)}")
if len(changed):
    print(f"Positive selection-changing decisions: {int(changed['positive_delta'].sum())}")
    print(f"Positive rate: {changed['positive_delta'].mean():.4f}")
    print(f"Mean forward delta: {changed['forward_delta'].mean():.6f}")
    print(f"Latest prospective decision: {changed['date'].max().date()}")
print(f"OUTPUTS: {OUT}")
print("V1.12.1 cumulative audit completed.")
