from pathlib import Path
import ast,re,json
import pandas as pd, numpy as np

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"outputs"/"v125_prospective_refresh"
OUT.mkdir(parents=True,exist_ok=True)
CUTOFF=pd.Timestamp("2026-07-24"); START=pd.Timestamp("2026-07-25")

def norm(x):
    return re.sub(r"[^A-Z0-9]+","_",str(x).strip().upper()).strip("_")
def key(x):
    return re.sub(r"[^A-Z0-9]+","",str(x).upper())
def parse_selected(x):
    if pd.isna(x): return []
    s=str(x).strip()
    try:
        v=ast.literal_eval(s)
        if isinstance(v,(list,tuple,set)): return list(v)
    except Exception: pass
    s=s.strip("[]()")
    if "|" in s: return [z.strip().strip("'\"") for z in s.split("|") if z.strip()]
    if "," in s: return [z.strip().strip("'\"") for z in s.split(",") if z.strip()]
    return [s.strip("'\"")] if s else []

def gate_allowed(regime,state):
    return norm(regime)!="BULL_NORMAL_VOL" and norm(state) in {"WEAK","RECOVERING"}

def load_prices():
    aliases={}
    for p in (ROOT/"v10expand"/"data").glob("*.csv"):
        try: d=pd.read_csv(p)
        except Exception: continue
        cols={str(c).lower():c for c in d.columns}
        dc=cols.get("date"); cc=cols.get("close") or cols.get("adj close")
        if not dc or not cc: continue
        z=pd.DataFrame({"date":pd.to_datetime(d[dc],errors="coerce"),
                        "close":pd.to_numeric(d[cc],errors="coerce")}).dropna().sort_values("date").drop_duplicates("date")
        if not z.empty: aliases[key(p.stem)]=z
    return aliases

def portfolio_forward(selected,start_date,horizon,prices):
    series=[]
    for s in selected:
        k=key(s)
        if k not in prices: continue
        z=prices[k].set_index("date")["close"].sort_index()
        idx=z.index[z.index>start_date][:horizon]
        if len(idx)<horizon: return np.nan
        if start_date in z.index:
            x=pd.concat([z.loc[[start_date]],z.loc[idx]])
        else:
            x=z.loc[z.index>=start_date].iloc[:horizon+1]
        r=x.pct_change().dropna()
        if len(r)<horizon: return np.nan
        series.append(r.iloc[:horizon].rename(k))
    if not series: return np.nan
    daily=pd.concat(series,axis=1,sort=False).mean(axis=1,skipna=True).dropna()
    if len(daily)<horizon: return np.nan
    return float((1+daily.iloc[:horizon]).prod()-1)

def main():
    trades=pd.read_csv(ROOT/"outputs"/"v15_trades.csv")
    lc=pd.read_csv(ROOT/"outputs"/"v124_lifecycle_refresh"/"v124_lifecycle_events.csv")
    trades["date"]=pd.to_datetime(trades["date"],errors="coerce")
    lc["date"]=pd.to_datetime(lc["date"],errors="coerce")
    base=trades[(trades.arm=="baseline")&(trades.date>=START)].copy()
    bal=trades[trades.arm=="lifecycle_balanced"].copy()
    rows=[]
    for _,b in base.iterrows():
        m=b.market; h=int(b.horizon_days); dt=b.date
        x=lc[(lc.market==m)&(lc.horizon_days==h)&(lc.date==dt)&
             (lc.protocol.astype(str).str.lower()=="balanced")]
        state=norm(x.lifecycle_state.iloc[0]) if not x.empty else ""
        br=bal[(bal.market==m)&(bal.horizon_days==h)&(bal.date==dt)]
        bs=parse_selected(b.selected)
        oldsel=parse_selected(br.iloc[0].selected) if not br.empty else bs
        allowed=gate_allowed(b.regime,state)
        gs=oldsel if allowed else bs
        changed=set(map(key,gs))!=set(map(key,bs))
        rows.append({"date":dt,"market":m,"horizon_days":h,"regime":str(b.regime),
                     "refreshed_lifecycle_state":state,"gate_allowed":allowed,
                     "baseline_selected":json.dumps(bs),"balanced_reference_selected":json.dumps(oldsel),
                     "gate_selected":json.dumps(gs),"selection_changed":changed})
    dec=pd.DataFrame(rows).sort_values(["date","market","horizon_days"])
    prices=load_prices()
    outs=[]
    for _,r in dec.iterrows():
        bs=json.loads(r.baseline_selected); gs=json.loads(r.gate_selected); h=int(r.horizon_days)
        br=portfolio_forward(bs,r.date,h,prices); gr=portfolio_forward(gs,r.date,h,prices)
        d=gr-br if pd.notna(gr) and pd.notna(br) else np.nan
        outs.append({**r.to_dict(),"baseline_forward_return":br,"gate_forward_return":gr,
                     "forward_delta":d,"positive_delta":bool(pd.notna(d) and d>0),
                     "forward_observation_available":bool(pd.notna(d))})
    out=pd.DataFrame(outs)
    out.to_csv(OUT/"v125_prospective_outcomes.csv",index=False)
    changed=out[out.selection_changed & out.forward_observation_available].copy()
    headline=pd.DataFrame([{
        "population":"all_available_decisions","decisions":len(out),
        "positive_decisions":int(out.positive_delta.sum()),"positive_rate":float(out.positive_delta.mean()) if len(out) else np.nan,
        "mean_forward_delta":float(out.forward_delta.mean()) if len(out) else np.nan
    },{
        "population":"selection_changing_available","decisions":len(changed),
        "positive_decisions":int(changed.positive_delta.sum()),"positive_rate":float(changed.positive_delta.mean()) if len(changed) else np.nan,
        "mean_forward_delta":float(changed.forward_delta.mean()) if len(changed) else np.nan
    }])
    headline.to_csv(OUT/"v125_headline.csv",index=False)
    changed.to_csv(OUT/"v125_selection_changing_detail.csv",index=False)
    latest=dec.date.max() if len(dec) else pd.NaT
    manifest=pd.DataFrame([{
        "historical_cutoff":"2026-07-24","prospective_start":"2026-07-25",
        "market_data_latest":max([pd.to_datetime(pd.read_csv(p).iloc[:,0],errors="coerce").max() for p in (ROOT/"v10expand"/"data").glob("*.csv") if len(pd.read_csv(p))],default=pd.NaT),
        "refreshed_lifecycle_latest":lc.date.max(),
        "existing_post_cutoff_decision_latest":latest,
        "prospective_decisions_loaded":len(dec),
        "forward_observations_available":int(out.forward_observation_available.sum()),
        "selection_changing_decisions":int(out.selection_changed.sum()),
        "selection_changing_with_forward":len(changed),
        "new_decision_dates_after_existing_latest":0,
        "status":"REFRESHED_EXISTING_DECISION_READOUT"
    }])
    manifest.to_csv(OUT/"v125_coverage.csv",index=False)
    spec={"version":"V1.25","historical_cutoff":"2026-07-24","prospective_start":"2026-07-25",
          "gate":"regime != BULL_NORMAL_VOL AND lifecycle_state in {WEAK, RECOVERING}",
          "lifecycle_source":"V1.24 refreshed lifecycle",
          "selection_source":"existing V1.5 trade records; no new decision dates fabricated",
          "retuning":False,"extrapolation":False,
          "interpretation":"Refreshes the existing prospective decisions. It does not claim new prospective decision coverage beyond the existing V1.5 trade schedule."}
    (OUT/"v125_frozen_spec.json").write_text(json.dumps(spec,indent=2))
    print("=== V1.25 PROSPECTIVE REFRESH ===")
    print(f"ROOT: {ROOT}")
    print(f"Refreshed lifecycle latest: {lc.date.max().date()}")
    print(f"Existing prospective decision rows: {len(dec)}")
    print(f"Latest existing prospective decision: {latest.date() if pd.notna(latest) else None}")
    print(f"Forward observations available: {int(out.forward_observation_available.sum())}")
    print(f"Selection-changing decisions: {int(out.selection_changed.sum())}")
    print(f"Selection-changing with forward outcomes: {len(changed)}")
    if len(changed):
        print(f"Positive selection-changing decisions: {int(changed.positive_delta.sum())}")
        print(f"Positive rate: {changed.positive_delta.mean():.4f}")
        print(f"Mean forward delta: {changed.forward_delta.mean():.6f}")
    print("NOTE: No new decision dates are fabricated; extending decision coverage requires a refreshed V1.5 schedule.")
    print(f"OUTPUTS: {OUT}")
    print("V1.25 prospective refresh completed.")
if __name__=="__main__": main()
