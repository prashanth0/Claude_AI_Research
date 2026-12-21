import os,sys,pandas as pd,numpy as np

ROOT=os.path.abspath(sys.argv[1]) if len(sys.argv)>1 else os.getcwd()
OUT=os.path.join(ROOT,"outputs","v129_point_in_time_feasibility")
os.makedirs(OUT,exist_ok=True)

DECISION=pd.Timestamp("2026-09-15")
CUTOFF=pd.Timestamp("2026-07-24")

print("=== V1.29 POINT-IN-TIME DECISION FEASIBILITY ===")
print("ROOT:",ROOT)
print("Decision date:",DECISION.date())
print("Historical cutoff:",CUTOFF.date())

# Inputs
icp=os.path.join(ROOT,"outputs","v123_health_extension","v11_daily_ic.csv")
hp=os.path.join(ROOT,"outputs","v123_health_extension","v12_hypothesis_health_timeline.csv")
lp=os.path.join(ROOT,"outputs","v124_lifecycle_refresh","v124_lifecycle_events.csv")

ic=pd.read_csv(icp)
health=pd.read_csv(hp)
life=pd.read_csv(lp)

def pick(df, names):
    for n in names:
        if n in df.columns:return n
    return None

icdate=pick(ic,["date","asof_date","Date"])
hdate=pick(health,["asof_date","date","Date"])
ldate=pick(life,["date","asof_date","Date"])
assert icdate and hdate and ldate

ic[icdate]=pd.to_datetime(ic[icdate],errors="coerce")
health[hdate]=pd.to_datetime(health[hdate],errors="coerce")
life[ldate]=pd.to_datetime(life[ldate],errors="coerce")

# Strict point-in-time: no information dated on/after decision date.
ic_pre=ic[ic[icdate] < DECISION].copy()
health_pre=health[health[hdate] < DECISION].copy()
life_pre=life[life[ldate] < DECISION].copy()

# Existing refreshed lifecycle events are the original mechanism's output.
# Determine latest available lifecycle date before the decision.
latest_life=life_pre[ldate].max() if not life_pre.empty else pd.NaT
latest_health=health_pre[hdate].max() if not health_pre.empty else pd.NaT
latest_ic=ic_pre[icdate].max() if not ic_pre.empty else pd.NaT

# Check whether there is a lifecycle record exactly for decision date (would not be allowed for strict PIT).
exact_life=int((life[ldate]==DECISION).sum())
exact_health=int((health[hdate]==DECISION).sum())
exact_ic=int((ic[icdate]==DECISION).sum())

summary=pd.DataFrame([{
 "decision_date":DECISION.date().isoformat(),
 "historical_cutoff":CUTOFF.date().isoformat(),
 "latest_ic_strictly_before_decision":latest_ic.date().isoformat() if pd.notna(latest_ic) else None,
 "latest_health_strictly_before_decision":latest_health.date().isoformat() if pd.notna(latest_health) else None,
 "latest_lifecycle_strictly_before_decision":latest_life.date().isoformat() if pd.notna(latest_life) else None,
 "ic_rows_before_decision":len(ic_pre),
 "health_rows_before_decision":len(health_pre),
 "lifecycle_rows_before_decision":len(life_pre),
 "exact_ic_on_decision_date":exact_ic,
 "exact_health_on_decision_date":exact_health,
 "exact_lifecycle_on_decision_date":exact_life,
 "strict_point_in_time":True,
 "retuning":False,
 "extrapolation":False
}])
summary.to_csv(os.path.join(OUT,"v129_point_in_time_summary.csv"),index=False)

# Export latest lifecycle records before decision for direct inspection.
if not life_pre.empty:
    latest_rows=life_pre[life_pre[ldate]==latest_life].copy()
    latest_rows.to_csv(os.path.join(OUT,"v129_latest_lifecycle_pre_decision.csv"),index=False)

# Export recent IC/health dates.
for df,dc,name in [(ic_pre,icdate,"v129_recent_ic_pre_decision.csv"),
                   (health_pre,hdate,"v129_recent_health_pre_decision.csv")]:
    x=df[[dc]].drop_duplicates().sort_values(dc)
    x=x[x[dc]>=DECISION-pd.Timedelta(days=60)]
    x.to_csv(os.path.join(OUT,name),index=False)

# Feasibility flag: this audit only establishes whether valid pre-decision inputs exist.
# It does not fabricate a new lifecycle state or decision.
feasible = pd.notna(latest_ic) and pd.notna(latest_health) and pd.notna(latest_life)
pd.DataFrame([{
 "decision_date":DECISION.date().isoformat(),
 "point_in_time_inputs_exist":bool(feasible),
 "new_decision_created":False,
 "gate_evaluated":False,
 "reason":"Inputs exist before decision; lifecycle state must be resolved with original V1.5 as-of semantics before a decision is emitted." if feasible else "Required pre-decision inputs unavailable."
}]).to_csv(os.path.join(OUT,"v129_feasibility_result.csv"),index=False)

print(summary.to_string(index=False))
print("Feasible pre-decision inputs:",bool(feasible))
print("No new decision was created.")
print("OUTPUTS:",OUT)
print("V1.29 point-in-time feasibility audit completed.")
