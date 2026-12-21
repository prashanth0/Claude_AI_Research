import os,sys,ast,re,json
from pathlib import Path
import pandas as pd, numpy as np

ROOT=Path(sys.argv[1] if len(sys.argv)>1 else os.getcwd()).resolve()
OUT=ROOT/"outputs"/"v132_exact_sep15_decision"
OUT.mkdir(parents=True,exist_ok=True)
D=pd.Timestamp("2026-09-15")
CUTOFF=pd.Timestamp("2026-07-24")

# Import the ORIGINAL V1.5 engine directly.
sys.path.insert(0,str(ROOT/"v15_portfolio_final"))
from src.research_v103 import Engine, BENCHMARKS, load_data
from src.portfolio_v15 import V15Engine
from config_v15 import TOP_N, COST_BPS, RECOVERY_PROTOCOLS, START, END
from src.lifecycle import build_lifecycle, state_multiplier

print("=== V1.32 EXACT SEPTEMBER 15 DECISION RECONSTRUCTION ===")
print("ROOT:",ROOT)
print("Decision:",D.date())
print("Historical cutoff:",CUTOFF.date())

approved=pd.read_csv(ROOT/"outputs"/"v10_approved_universe.csv")
health=pd.read_csv(ROOT/"outputs"/"v123_health_extension"/"v12_hypothesis_health_timeline.csv")
ic=pd.read_csv(ROOT/"outputs"/"v123_health_extension"/"v11_daily_ic.csv")
life=pd.read_csv(ROOT/"outputs"/"v124_lifecycle_refresh"/"v124_lifecycle_events.csv")
# Preserve original V1.5 lifecycle engine semantics: date must be datetime.
if "date" in life.columns:
    life["date"] = pd.to_datetime(life["date"], errors="coerce")
if "asof_date" in life.columns:
    life["asof_date"] = pd.to_datetime(life["asof_date"], errors="coerce")

# Ensure refreshed lifecycle has protocol rows. Use the already validated V1.24 stream.
if "protocol" not in life.columns:
    parts=[]
    for name,protocol in RECOVERY_PROTOCOLS.items():
        x=build_lifecycle(health,ic,protocol)
        x["protocol"]=name
        x["weight_multiplier"]=[state_multiplier(s,st,protocol) for s,st in zip(x.lifecycle_state,x.recovery_step)]
        parts.append(x)
    life=pd.concat(parts,ignore_index=True)

frames=load_data(ROOT)
all_decisions=[]
engine_meta=[]

def ticker_key(x):
    return ''.join(ch for ch in str(x).upper() if ch.isalnum())

def dominant_state(g):
    vals=g["lifecycle_state"].astype(str).str.upper().str.replace(r"[^A-Z0-9]+","_",regex=True).str.strip("_")
    vc=vals.value_counts()
    return vc.index[0] if len(vc) else ""

def forward_return(selected, horizon):
    """Require the full horizon after D; otherwise NaN (no partial outcome)."""
    rows=[]
    for t in selected:
        k=ticker_key(t)
        if k not in frames: continue
        d=frames[k]
        idx=pd.DatetimeIndex(d.index).sort_values()
        if D not in idx: continue
        p=idx.get_loc(D)
        p=p.start if isinstance(p,slice) else p
        target=p+horizon
        if target>=len(d): continue
        a=float(d.iloc[p].close); b=float(d.iloc[target].close)
        if a>0: rows.append(b/a-1)
    return float(np.mean(rows)) if len(rows)>=1 else np.nan, len(rows)

for benchmark,market in BENCHMARKS.items():
    tickers=[]
    for t in approved.loc[approved.market==market,"ticker"].astype(str):
        k=ticker_key(t)
        if k in frames: tickers.append(k)
    if not tickers:
        raise RuntimeError(f"No tickers for {market}")
    print(f"Preparing exact V1.5 research engine for {market}: {len(tickers)} securities",flush=True)
    base=Engine(frames,tickers,benchmark,start=START,end=END)
    engine=V15Engine(frames,tickers,benchmark,health,life,protocol=None,prepared_engine=base)

    for horizon in [20,40,60]:
        # Exact baseline selection
        engine.set_protocol(None)
        reg_base, hw_base, st_base, mult_base=engine.weights_for_arm(D,horizon,"baseline")
        scores_base=engine.scores(D,hw_base)
        cand_base=sorted(scores_base.items(),key=lambda z:z[1],reverse=True)
        base_sel=[t for t,s in cand_base if np.isfinite(s) and s>0][:TOP_N]

        # Exact balanced lifecycle selection
        engine.set_protocol(RECOVERY_PROTOCOLS["balanced"])
        reg_bal, hw_bal, st_bal, mult_bal=engine.weights_for_arm(D,horizon,"lifecycle_balanced")
        scores_bal=engine.scores(D,hw_bal)
        cand_bal=sorted(scores_bal.items(),key=lambda z:z[1],reverse=True)
        bal_sel=[t for t,s in cand_bal if np.isfinite(s) and s>0][:TOP_N]

        # V1.7 frozen conditional-gate state: dominant balanced lifecycle state
        lpre=life[
            (life["market"]==market)&
            (life["horizon_days"]==horizon)&
            (life["protocol"].astype(str).str.lower()=="balanced")&
            (pd.to_datetime(life["date"])<D)
        ].copy()
        latest=lpre["date"].max() if not lpre.empty else pd.NaT
        latestg=lpre[lpre["date"]==latest] if pd.notna(latest) else lpre
        state=dominant_state(latestg) if not latestg.empty else ""
        gate_allowed=(str(reg_base).upper()!="BULL_NORMAL_VOL" and state in {"WEAK","RECOVERING"})
        changed=set(map(ticker_key,base_sel))!=set(map(ticker_key,bal_sel))

        # Full forward horizon is not expected to be mature yet; calculate only if complete.
        br,n_b=forward_return(base_sel,horizon)
        ir,n_i=forward_return(bal_sel,horizon)
        delta=(ir-br) if pd.notna(br) and pd.notna(ir) else np.nan

        row={
          "decision_date":D.date().isoformat(),"market":market,"horizon_days":horizon,
          "regime":reg_base,"latest_lifecycle_date":latest.date().isoformat() if pd.notna(latest) else None,
          "lifecycle_state_dominant":state,"gate_allowed":gate_allowed,
          "baseline_selected":"|".join(base_sel),"balanced_selected":"|".join(bal_sel),
          "selection_changed":changed,"baseline_forward_return":br,
          "balanced_forward_return":ir,"forward_delta":delta,
          "baseline_stocks_with_full_horizon":n_b,"balanced_stocks_with_full_horizon":n_i,
          "strict_point_in_time":True,"retuning":False,"extrapolation":False
        }
        all_decisions.append(row)
        print(f"{market} H{horizon}: regime={reg_base}, state={state}, gate={gate_allowed}, selection_changed={changed}",flush=True)

df=pd.DataFrame(all_decisions)
df.to_csv(OUT/"v132_sep15_decision.csv",index=False)

summary=df[["market","horizon_days","regime","lifecycle_state_dominant","gate_allowed","selection_changed","baseline_forward_return","balanced_forward_return","forward_delta"]].copy()
summary.to_csv(OUT/"v132_sep15_decision_summary.csv",index=False)

# Gate-level compact result
pd.DataFrame([{
 "decision_date":D.date().isoformat(),
 "rows":len(df),
 "gate_allowed_count":int(df.gate_allowed.sum()),
 "selection_change_count":int(df.selection_changed.sum()),
 "forward_outcomes_matured":int(df.forward_delta.notna().sum()),
 "latest_lifecycle_used":str(df.latest_lifecycle_date.max()),
 "strict_point_in_time":True,
 "retuning":False,
 "extrapolation":False
}]).to_csv(OUT/"v132_validation_manifest.csv",index=False)

print("OUTPUTS:",OUT)
print("Gate allowed:",int(df.gate_allowed.sum()),"/",len(df))
print("Selection changes:",int(df.selection_changed.sum()),"/",len(df))
print("Mature forward outcomes:",int(df.forward_delta.notna().sum()),"/",len(df))
print("V1.32 exact decision reconstruction completed.")
