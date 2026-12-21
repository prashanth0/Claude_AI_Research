import os,sys,glob,pandas as pd,numpy as np
from pathlib import Path
ROOT=Path(sys.argv[1] if len(sys.argv)>1 else os.getcwd()).resolve()
OUT=ROOT/"outputs"/"v133_forward_outcome_maturity"; OUT.mkdir(parents=True,exist_ok=True)
D=pd.Timestamp("2026-09-15"); CUTOFF=pd.Timestamp("2026-07-24")
print("=== V1.33 FORWARD OUTCOME MATURITY AUDIT ==="); print("ROOT:",ROOT)
src=ROOT/"outputs"/"v132_exact_sep15_decision"/"v132_sep15_decision.csv"; assert src.exists(),"Missing V1.32 decision file"
d=pd.read_csv(src); d=d[(d["decision_date"]=="2026-09-15") & (d["selection_changed"]==True)].copy()
d["frozen_decision"]=True
files=glob.glob(str(ROOT/"v10expand"/"data"/"*.csv")); latest=[]
for f in files:
    try:
        x=pd.read_csv(f,usecols=["Date"]); dates=pd.to_datetime(x["Date"],errors="coerce").dropna().sort_values().drop_duplicates()
        latest.append((os.path.basename(f),dates.max(),dates[dates>D].tolist()))
    except: pass
market_latest=max([x[1] for x in latest],default=pd.NaT)
rows=[]
for _,r in d.iterrows():
    h=int(r["horizon_days"]); tickers=sorted(set([x for x in str(r["balanced_selected"]).split("|") if x]+[x for x in str(r["baseline_selected"]).split("|") if x]))
    counts=[]
    for t in tickers:
        key=''.join(c for c in str(t).upper() if c.isalnum())
        matches=[q for q in latest if ''.join(c for c in q[0].rsplit(".",1)[0].upper() if c.isalnum())==key]
        if matches: counts.append(len(matches[0][2]))
    mature=bool(counts) and len(counts)==len(tickers) and min(counts)>=h
    rows.append({"decision_date":"2026-09-15","market":r["market"],"horizon_days":h,"selection_changed":True,"frozen_decision":True,"market_data_latest":market_latest.date().isoformat() if pd.notna(market_latest) else None,"min_post_decision_sessions_available":min(counts) if counts else 0,"required_sessions":h,"outcome_status":"MATURE" if mature else "NOT_MATURE","forward_delta":np.nan,"decision_cutoff":"2026-07-24","retuning":False,"extrapolation":False})
out=pd.DataFrame(rows); out.to_csv(OUT/"v133_maturity_status.csv",index=False)
m=pd.DataFrame([{"frozen_selection_changes":len(out),"mature_outcomes":int((out.outcome_status=="MATURE").sum()),"not_mature":int((out.outcome_status=="NOT_MATURE").sum()),"market_data_latest":market_latest.date().isoformat() if pd.notna(market_latest) else None,"all_decisions_frozen":True,"no_outcome_inference":True,"no_retuning":True,"no_extrapolation":True}]); m.to_csv(OUT/"v133_maturity_manifest.csv",index=False)
print(out.to_string(index=False)); print(m.to_string(index=False)); print("OUTPUTS:",OUT); print("V1.33 forward outcome maturity audit completed.")
