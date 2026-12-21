from __future__ import annotations
import ast, os, re, sys
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else os.getcwd()).resolve()
IN = ROOT / 'outputs' / 'v132_exact_sep15_decision'
DATA = ROOT / 'v10expand' / 'data'
if not DATA.exists(): DATA = ROOT / 'data'
OUT = ROOT / 'outputs' / 'v134_prospective_outcome'
OUT.mkdir(parents=True, exist_ok=True)

DECISION = pd.Timestamp('2026-09-15')
CUTOFF = pd.Timestamp('2026-07-24')
REQUIRED = ['decision_date','market','horizon_days','selection_changed','baseline_selected','balanced_selected','regime','lifecycle_state_dominant']


def canon(x):
    return ''.join(ch for ch in str(x).upper() if ch.isalnum())


def parse_selected(x):
    if pd.isna(x) or not str(x).strip(): return []
    return [z for z in str(x).split('|') if z]


def load_price_map():
    out = {}
    for p in DATA.glob('*.csv'):
        k = canon(p.stem)
        if k: out[k] = p
    return out


def load_prices(path):
    d = pd.read_csv(path)
    cols = {str(c).strip().lower(): c for c in d.columns}
    date_col = cols.get('date') or cols.get('datetime')
    close_col = cols.get('close') or cols.get('adj close')
    if not date_col or not close_col: return None
    d = d[[date_col, close_col]].copy()
    d.columns = ['date','close']
    d['date'] = pd.to_datetime(d['date'], errors='coerce')
    d['close'] = pd.to_numeric(d['close'], errors='coerce')
    d = d.dropna().drop_duplicates('date').sort_values('date')
    return d.set_index('date')['close'] if not d.empty else None


def interval_return(selected, start, horizon, price_map, cache):
    """V1.7-style: equal-weight daily returns, compounded over the full horizon.
    End date is the horizon-th post-decision trading session common to the
    selected portfolio's available observations. No partial result is emitted.
    """
    daily = []
    used = []
    for ticker in selected:
        key = canon(ticker)
        if key not in price_map: continue
        if key not in cache: cache[key] = load_prices(price_map[key])
        s = cache[key]
        if s is None: continue
        x = s[s.index > start].copy()
        if x.empty: continue
        # Need at least horizon+1 prices so the first post-decision return is
        # from the decision close to the next trading close.
        if len(x) < horizon: continue
        x = x.iloc[:horizon]
        # prepend decision close so the first return is D -> first session.
        pre = s[s.index <= start]
        if pre.empty: continue
        x = pd.concat([pre.iloc[[-1]], x])
        r = x.pct_change().iloc[1:]
        r.name = key
        daily.append(r)
        used.append(key)
    if not daily: return np.nan, np.nan, 0, 0, None
    df = pd.concat(daily, axis=1, sort=False)
    port = df.mean(axis=1, skipna=True).dropna()
    if len(port) < horizon:
        return np.nan, np.nan, len(port), len(used), None
    # V1.7 uses daily equal-weight portfolio returns and compounds them.
    gross = float((1.0 + port).prod() - 1.0)
    end_date = port.index[-1]
    return gross, gross, len(port), len(used), end_date


def main():
    print('=== V1.34 PROSPECTIVE OUTCOME CALCULATION ===')
    print('ROOT:', ROOT)
    if not IN.exists(): raise FileNotFoundError(f'Missing frozen V1.32 directory: {IN}')
    src = pd.read_csv(IN / 'v132_sep15_decision.csv')
    missing = set(REQUIRED) - set(src.columns)
    if missing: raise ValueError(f'V1.32 decision file missing columns: {sorted(missing)}')
    src['decision_date'] = pd.to_datetime(src['decision_date'], errors='coerce')
    src = src[src['decision_date'] == DECISION].copy()
    if len(src) != 6: raise ValueError(f'Expected 6 frozen Sep 15 decisions, found {len(src)}')
    if not src['strict_point_in_time'].astype(str).str.lower().eq('true').all(): raise ValueError('Frozen V1.32 point-in-time flag invalid')
    if not src['retuning'].astype(str).str.lower().eq('false').all(): raise ValueError('Frozen V1.32 retuning flag invalid')
    if not src['extrapolation'].astype(str).str.lower().eq('false').all(): raise ValueError('Frozen V1.32 extrapolation flag invalid')

    price_map = load_price_map(); cache = {}
    latest = None
    for p in price_map.values():
        try:
            d = load_prices(p)
            if d is not None and not d.empty:
                z = d.index.max()
                latest = z if latest is None or z > latest else latest
        except Exception: pass
    rows=[]
    for _, r in src.iterrows():
        h=int(r['horizon_days'])
        base=parse_selected(r['baseline_selected'])
        bal=parse_selected(r['balanced_selected'])
        br,bgross,bdays,bstocks,bend=interval_return(base, DECISION, h, price_map, cache)
        ir,igross,idays,istocks,iend=interval_return(bal, DECISION, h, price_map, cache)
        mature = pd.notna(br) and pd.notna(ir) and bdays >= h and idays >= h
        delta = float(ir-br) if mature else np.nan
        rows.append({
            'decision_date': DECISION.date().isoformat(), 'market': r['market'], 'horizon_days': h,
            'regime': r['regime'], 'lifecycle_state_dominant': r['lifecycle_state_dominant'],
            'gate_allowed': bool(r.get('gate_allowed', False)), 'selection_changed': bool(r['selection_changed']),
            'baseline_selected': r['baseline_selected'], 'balanced_selected': r['balanced_selected'],
            'baseline_forward_return': br if mature else np.nan,
            'balanced_forward_return': ir if mature else np.nan,
            'forward_delta': delta,
            'baseline_sessions_observed': bdays, 'balanced_sessions_observed': idays,
            'baseline_stocks_with_full_horizon': bstocks, 'balanced_stocks_with_full_horizon': istocks,
            'baseline_end_date': bend.date().isoformat() if pd.notna(bend) else None,
            'balanced_end_date': iend.date().isoformat() if pd.notna(iend) else None,
            'outcome_status': 'MATURE' if mature else 'NOT_MATURE',
            'decision_cutoff': CUTOFF.date().isoformat(), 'strict_point_in_time': True,
            'retuning': False, 'extrapolation': False,
        })
        print(f"{r['market']} H{h}: sessions={min(bdays,idays)}/{h}, status={'MATURE' if mature else 'NOT_MATURE'}, delta={delta}", flush=True)
    d=pd.DataFrame(rows)
    d.to_csv(OUT/'v134_prospective_outcomes.csv', index=False)
    summary=(d.groupby(['market','horizon_days'],as_index=False).agg(
        selection_changed=('selection_changed','first'), outcome_status=('outcome_status','first'),
        baseline_forward_return=('baseline_forward_return','first'), balanced_forward_return=('balanced_forward_return','first'),
        forward_delta=('forward_delta','first'), baseline_sessions_observed=('baseline_sessions_observed','first'),
        balanced_sessions_observed=('balanced_sessions_observed','first')))
    summary.to_csv(OUT/'v134_prospective_summary.csv', index=False)
    manifest=pd.DataFrame([{
        'decision_date':'2026-09-15','frozen_rows':len(d),'frozen_selection_changes':int(d['selection_changed'].sum()),
        'mature_outcomes':int((d.outcome_status=='MATURE').sum()),'not_mature':int((d.outcome_status=='NOT_MATURE').sum()),
        'market_data_latest': str(latest.date()) if latest is not None else None,
        'method':'V1.7-style equal-weight daily returns compounded over full post-decision horizon',
        'source_selection':'V1.32 frozen selections only','decision_cutoff':'2026-07-24',
        'no_retuning':True,'no_extrapolation':True,'no_partial_outcome':True
    }])
    manifest.to_csv(OUT/'v134_validation_manifest.csv',index=False)
    print('OUTPUTS:', OUT)
    print(f"Mature outcomes: {int((d.outcome_status=='MATURE').sum())} / {len(d)}")
    print('V1.34 prospective outcome calculation completed.')

if __name__=='__main__': main()
