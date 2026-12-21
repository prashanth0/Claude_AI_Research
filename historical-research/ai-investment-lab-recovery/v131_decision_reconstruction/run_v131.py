import os,sys,glob,re,json,pandas as pd,numpy as np

ROOT=os.path.abspath(sys.argv[1]) if len(sys.argv)>1 else os.getcwd()
OUT=os.path.join(ROOT,"outputs","v131_decision_reconstruction")
os.makedirs(OUT,exist_ok=True)
D=pd.Timestamp("2026-09-15")
CUTOFF=pd.Timestamp("2026-07-24")

print("=== V1.31 SEPTEMBER 15 DECISION RECONSTRUCTION ===")
print("ROOT:",ROOT)

# Original V1.5 decision implementation source
srcs=[
 os.path.join(ROOT,"v15_portfolio_final","run_v15.py"),
 os.path.join(ROOT,"v15_portfolio_final","src","research_v103.py"),
 os.path.join(ROOT,"v15_portfolio_final","src","lifecycle.py"),
 os.path.join(ROOT,"v15_portfolio_final","config_v15.py"),
]
present=[p for p in srcs if os.path.exists(p)]
assert present, "Original V1.5 sources not found"

# Inputs
approved=os.path.join(ROOT,"outputs","v10_approved_universe.csv")
life=os.path.join(ROOT,"outputs","v124_lifecycle_refresh","v124_lifecycle_events.csv")
ic=os.path.join(ROOT,"outputs","v123_health_extension","v11_daily_ic.csv")
health=os.path.join(ROOT,"outputs","v123_health_extension","v12_hypothesis_health_timeline.csv")
assert os.path.exists(approved)
assert os.path.exists(life)
assert os.path.exists(ic)
assert os.path.exists(health)

# Load approved universe
u=pd.read_csv(approved)
# Flexible ticker/market columns
market_col=next((c for c in ["market","Market"] if c in u.columns),None)
ticker_col=next((c for c in ["ticker","Ticker","symbol","Symbol"] if c in u.columns),None)
if market_col is None or ticker_col is None:
    raise ValueError("Approved universe schema missing market/ticker columns")

# Market data as-of decision: only rows with Date <= decision date.
data=[]
for f in glob.glob(os.path.join(ROOT,"v10expand","data","*.csv")):
    try:
        x=pd.read_csv(f)
        if "Date" not in x.columns: continue
        x["Date"]=pd.to_datetime(x["Date"],errors="coerce")
        x=x[x["Date"]<=D].copy()
        if not x.empty:
            data.append((os.path.basename(f),x["Date"].max()))
    except Exception:
        pass
data_df=pd.DataFrame(data,columns=["file","latest_asof"])
data_df.to_csv(os.path.join(OUT,"v131_market_data_asof_decision.csv"),index=False)

# Lifecycle strictly before decision.
l=pd.read_csv(life)
ld=next(c for c in ["date","asof_date","Date"] if c in l.columns)
l[ld]=pd.to_datetime(l[ld],errors="coerce")
lp=l[l[ld]<D].copy()
latest_life=lp[ld].max()
latest_rows=lp[lp[ld]==latest_life].copy()
latest_rows.to_csv(os.path.join(OUT,"v131_lifecycle_inputs_asof_decision.csv"),index=False)

# Extract original source snippets around schedule, weights, ranking, regime, and lifecycle.
snips=[]
for p in present:
    txt=open(p,encoding="utf-8").read().splitlines()
    for i,line in enumerate(txt,1):
        if any(k in line.lower() for k in ["rebalance","weights_for_arm","latest_states","latest_health_states","regime","top_n","selected","score","rank"]):
            snips.append({"file":os.path.relpath(p,ROOT),"line":i,"text":line})
pd.DataFrame(snips).drop_duplicates().to_csv(os.path.join(OUT,"v131_original_logic_trace.csv"),index=False)

# We do not silently invent the exact selection engine here. Instead, verify
# all required point-in-time inputs and report whether an exact reusable V1.5
# decision function is exposed by the recovered sources.
text="".join(open(p,encoding="utf-8").read() for p in present)
function_candidates=["weights_for_arm","backtest_arm","latest_states","latest_health_states"]
found={k:(k in text) for k in function_candidates}

result=pd.DataFrame([{
 "decision_date":D.date().isoformat(),
 "historical_cutoff":CUTOFF.date().isoformat(),
 "latest_lifecycle_before_decision":latest_life.date().isoformat() if pd.notna(latest_life) else None,
 "approved_universe_rows":len(u),
 "market_files_with_data_asof_decision":len(data_df),
 "original_functions_found":json.dumps(found),
 "strict_point_in_time":True,
 "retuning":False,
 "extrapolation":False,
 "selection_reconstructed":False,
 "reason":"V1.31 source/input reconstruction complete; exact selection execution is deferred unless the recovered V1.5 engine can be invoked without altering its historical data boundaries."
}])
result.to_csv(os.path.join(OUT,"v131_reconstruction_summary.csv"),index=False)

print(result.to_string(index=False))
print("OUTPUTS:",OUT)
print("V1.31 completed without fabricating a selection decision.")
