from __future__ import annotations
import os, sys
from pathlib import Path
import pandas as pd
import numpy as np

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else os.getcwd()).resolve()
DECISION_DIR = ROOT / 'outputs' / 'v132_exact_sep15_decision'
OUT = ROOT / 'outputs' / 'v135_prospective_tracker'
DATA = ROOT / 'v10expand' / 'data'
if not DATA.exists(): DATA = ROOT / 'data'
OUT.mkdir(parents=True, exist_ok=True)
DECISION = pd.Timestamp('2026-09-15')
CUTOFF = pd.Timestamp('2026-07-24')
HORIZONS = [20, 40, 60]

def canon(x): return ''.join(ch for ch in str(x).upper() if ch.isalnum())

def parse_selected(x):
    if pd.isna(x) or not str(x).strip(): return []
    return [z for z in str(x).split('|') if z]

def load_prices(path):
    try: d = pd.read_csv(path)
    except Exception: return None
    cols={str(c).strip().lower():c for c in d.columns}
    dc=cols.get('date') or cols.get('datetime'); cc=cols.get('close') or cols.get('adj close')
    if not dc or not cc: return None
    d=d[[dc,cc]].copy(); d.columns=['date','close']
    d['date']=pd.to_datetime(d['date'],errors='coerce'); d['close']=pd.to_numeric(d['close'],errors='coerce')
    d=d.dropna().drop_duplicates('date').sort_values('date')
    return d.set_index('date')['close'] if not d.empty else None

def load_map():
    m={}
    for p in DATA.glob('*.csv'):
        k=canon(p.stem)
        if k: m[k]=p
    return m

def market_sessions(market, price_map, cache):
    # V1.35.1:
    # Prefer a benchmark file if present in the recovery root.
    # Otherwise derive the observable post-decision session calendar from
    # the frozen Sep-15 selections for THIS market only.
    # This is a maturity diagnostic; it does not alter frozen decisions.
    candidates = ['NIFTY50.csv','NIFTY_50.csv'] if market=='India' else ['SP500.csv','S&P500.csv','SP_500.csv']
    for name in candidates:
        p=ROOT/name
        if p.exists():
            s=load_prices(p)
            if s is not None:
                return s[s.index > DECISION].index

    dates = set()

    # Use the already-frozen V1.32 selections. Union their observed dates
    # after the decision date. This keeps India and US calendars separate
    # without introducing any new selection or market-membership logic.
    try:
        frozen = pd.read_csv(DECISION_DIR / 'v132_sep15_decision.csv')
        frozen['decision_date'] = pd.to_datetime(frozen['decision_date'], errors='coerce')
        frozen = frozen[
            (frozen['decision_date'] == DECISION) &
            (frozen['market'].astype(str) == str(market))
        ]

        selected = []
        for col in ['baseline_selected', 'balanced_selected']:
            if col in frozen.columns:
                for value in frozen[col].dropna().tolist():
                    selected.extend(parse_selected(value))

        for ticker in selected:
            k = canon(ticker)
            p = price_map.get(k)
            if k not in cache:
                cache[k] = load_prices(p) if p else None
            s = cache[k]
            if s is not None and len(s):
                dates.update(s[s.index > DECISION].index.tolist())
    except Exception:
        pass

    return pd.DatetimeIndex(sorted(dates))

def coverage(tickers, price_map, cache):
    details=[]
    for t in tickers:
        k=canon(t); p=price_map.get(k); s=None
        if k not in cache:
            cache[k]=load_prices(p) if p else None
        s=cache[k]
        n=0; latest=None
        if s is not None:
            x=s[s.index>DECISION]
            n=len(x); latest=x.index.max() if len(x) else None
        details.append((t,n,latest))
    return details

def main():
    print('=== V1.35 PROSPECTIVE MATURITY TRACKER ===')
    print('ROOT:',ROOT)
    f=DECISION_DIR/'v132_sep15_decision.csv'
    if not f.exists(): raise FileNotFoundError(f'Missing frozen V1.32 file: {f}')
    d=pd.read_csv(f); d['decision_date']=pd.to_datetime(d['decision_date'],errors='coerce')
    d=d[d.decision_date==DECISION].copy()
    if len(d)!=6: raise ValueError(f'Expected 6 frozen Sep 15 rows, found {len(d)}')
    if not d['strict_point_in_time'].astype(str).str.lower().eq('true').all(): raise ValueError('Invalid PIT flag')
    if not d['retuning'].astype(str).str.lower().eq('false').all(): raise ValueError('Retuning detected')
    if not d['extrapolation'].astype(str).str.lower().eq('false').all(): raise ValueError('Extrapolation detected')
    pm=load_map(); cache={}; rows=[]
    latest_all=None
    for p in pm.values():
        s=load_prices(p)
        if s is not None and len(s):
            z=s.index.max(); latest_all=z if latest_all is None or z>latest_all else latest_all
    for _,r in d.iterrows():
        market=r['market']; h=int(r['horizon_days'])
        base=parse_selected(r['baseline_selected']); bal=parse_selected(r['balanced_selected'])
        raw=market_sessions(market,pm,cache)
        raw_n=len(raw) if raw is not None else np.nan
        raw_latest=raw.max() if raw is not None and len(raw) else None
        bc=coverage(base,pm,cache); ic=coverage(bal,pm,cache)
        bmin=min([x[1] for x in bc],default=0); imin=min([x[1] for x in ic],default=0)
        mature_data = raw_n>=h if pd.notna(raw_n) else False
        rows.append({
          'decision_date':DECISION.date().isoformat(),'market':market,'horizon_days':h,
          'gate_allowed':bool(r['gate_allowed']),'selection_changed':bool(r['selection_changed']),
          'regime':r['regime'],'lifecycle_state_dominant':r['lifecycle_state_dominant'],
          'available_market_sessions':int(raw_n) if pd.notna(raw_n) else np.nan,
          'required_sessions':h,'market_session_status':'MATURE_WINDOW' if mature_data else 'WAITING',
          'market_data_latest':str(latest_all.date()) if latest_all is not None else None,
          'market_window_end':str(raw_latest.date()) if raw_latest is not None else None,
          'baseline_selected_count':len(base),'balanced_selected_count':len(bal),
          'baseline_min_ticker_sessions':bmin,'balanced_min_ticker_sessions':imin,
          'outcome_eligibility':'ELIGIBLE_TO_CALCULATE' if mature_data and bmin>=h and imin>=h else 'NOT_YET_ELIGIBLE',
          'forward_delta':np.nan,'outcome_status':'NOT_MATURE',
          'decision_cutoff':CUTOFF.date().isoformat(),'strict_point_in_time':True,'retuning':False,'extrapolation':False
        })
        print(f"{market} H{h}: market_sessions={raw_n}/{h}, baseline_min={bmin}, balanced_min={imin}, status=NOT_MATURE",flush=True)
    out=pd.DataFrame(rows); out.to_csv(OUT/'v135_maturity_tracker.csv',index=False)
    focus=out[out.selection_changed==True].copy(); focus.to_csv(OUT/'v135_gate_focus.csv',index=False)
    manifest=pd.DataFrame([{
      'decision_date':'2026-09-15','frozen_decisions':len(out),'selection_changing_decisions':int(out.selection_changed.sum()),
      'mature_outcomes':int((out.outcome_status=='MATURE').sum()),'market_data_latest':str(latest_all.date()) if latest_all is not None else None,
      'purpose':'Maturity and coverage diagnostics only; no outcome calculation',
      'source':'V1.32 frozen decisions','cutoff':'2026-07-24','no_retuning':True,'no_extrapolation':True,'no_partial_outcome':True
    }]); manifest.to_csv(OUT/'v135_manifest.csv',index=False)
    print('OUTPUTS:',OUT)
    print('Gate-focus rows:',len(focus))
    print('Mature outcomes:',int((out.outcome_status=='MATURE').sum()))
    print('V1.35 prospective maturity tracker completed.')
if __name__=='__main__': main()
