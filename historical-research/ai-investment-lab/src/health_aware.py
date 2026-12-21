from pathlib import Path
import numpy as np
import pandas as pd
from .research_v103 import Engine, HYPOTHESES, HORIZONS, BENCHMARKS, metrics, robust_z

# Pre-registered, non-optimized health multipliers.
HEALTH_MULTIPLIER = {
    'HEALTHY': 1.00,
    'WATCH': 0.70,
    'WEAK': 0.35,
    'INSUFFICIENT_EVIDENCE': 0.75,
}

class HealthAwareEngine(Engine):
    def __init__(self, frames, tickers, benchmark, health_df, start='2023-01-01', end='2026-09-28'):
        super().__init__(frames, tickers, benchmark, start=start, end=end)
        self.health_df = health_df.copy()
        self.health_df['asof_date'] = pd.to_datetime(self.health_df['asof_date'])
        self.health_df['horizon_days'] = self.health_df['horizon_days'].astype(int)
        self.health_df = self.health_df.sort_values('asof_date')

    def health_state(self, asof, horizon):
        d = self.health_df[(self.health_df['horizon_days'] == int(horizon)) & (self.health_df['asof_date'] < pd.Timestamp(asof))]
        if d.empty:
            return {h:'INSUFFICIENT_EVIDENCE' for h in HYPOTHESES}
        latest = d.groupby('hypothesis', as_index=False).tail(1)
        return dict(zip(latest['hypothesis'], latest['health']))

    def weights_health_aware(self, asof, horizon, prev=None):
        reg, base, rows = super().weights(asof, horizon, prev)
        states = self.health_state(asof, horizon)
        w = pd.Series(base, dtype=float)
        for h in HYPOTHESES:
            w[h] *= HEALTH_MULTIPLIER.get(states.get(h, 'INSUFFICIENT_EVIDENCE'), 0.75)
        if w.sum() <= 0:
            w[:] = 1.0 / len(w)
        else:
            w /= w.sum()
        # Reuse baseline cap from V0.9.1/V1.0.3; health layer only changes evidence weight.
        from .research_v103 import cap_weights
        w = cap_weights(w)
        return reg, {h: float(w[h]) for h in HYPOTHESES}, states

    def weights_equal(self, asof, horizon, prev=None):
        reg, _, rows = super().weights(asof, horizon, prev)
        w = {h: 1.0 / len(HYPOTHESES) for h in HYPOTHESES}
        return reg, w, rows

    def backtest_arm(self, horizon, topn=5, cost_bps=10, rebalance=None, arm='baseline'):
        if rebalance is None:
            rebalance = horizon
        dates=sorted(set().union(*[set(self.frames[t].index) for t in self.tickers]))
        dates=pd.DatetimeIndex([d for d in dates if self.start<=d<=self.end])
        rb=list(dates[::rebalance])
        if len(rb)<2:return pd.DataFrame(),[]
        b=self.frames[self.benchmark]; pre=b.loc[b.index<self.start,'vol_20'].dropna(); bvol=float(np.median(pre)) if len(pre) else np.nan
        capital=100000.; prev_pos={}; prev_hw=None; daily=[]; trades=[]; cost=cost_bps/10000
        for i in range(len(rb)-1):
            rbd,endd=rb[i],rb[i+1]
            if arm=='health_aware':
                reg,hw,health=self.weights_health_aware(rbd,horizon,prev_hw)
            elif arm=='equal_control':
                reg,hw,_=self.weights_equal(rbd,horizon,prev_hw); health={h:'CONTROL' for h in HYPOTHESES}
            else:
                reg,hw,_=self.weights(rbd,horizon,prev_hw); health={h:'BASELINE' for h in HYPOTHESES}
            prev_hw=hw
            sc=self.scores(rbd,hw); cand=sorted(sc.items(),key=lambda x:x[1],reverse=True)
            selected=[t for t,s in cand if np.isfinite(s) and s>0][:topn]
            ew=1/len(selected) if selected else 0; new={t:ew for t in selected}
            turnover=sum(abs(new.get(t,0)-prev_pos.get(t,0)) for t in set(new)|set(prev_pos)); tx=turnover*cost
            interval=dates[(dates>rbd)&(dates<=endd)]; value=capital*(1-tx); first=True
            for dt in interval:
                ret=0; used=0
                for t,wt in new.items():
                    d=self.frames[t]
                    if dt not in d.index: continue
                    p=d.index.get_loc(dt); p=p.start if isinstance(p,slice) else p
                    if p==0: continue
                    ret += wt*(float(d.iloc[p].close)/float(d.iloc[p-1].close)-1); used += 1
                if used: value*=1+ret
                daily.append({'date':dt,'equity':value,'daily_return':ret if used else 0.0,'selected_count':len(selected),'turnover':turnover if first else 0,'transaction_cost':tx if first else 0,'market':BENCHMARKS[self.benchmark],'arm':arm,'horizon_days':horizon,'top_n':topn,'cost_bps':cost_bps,'rebalance_days':rebalance,'regime':reg})
                first=False
            capital=value
            trades.append({'date':rbd,'turnover':turnover,'transaction_cost':tx,'selected':'|'.join(selected),'regime':reg,'arm':arm,'market':BENCHMARKS[self.benchmark],'horizon_days':horizon,'top_n':topn,'cost_bps':cost_bps,'rebalance_days':rebalance,'health_states':'|'.join(f'{h}:{health[h]}' for h in HYPOTHESES)})
            prev_pos=new
        e=pd.DataFrame(daily)
        return (e.drop_duplicates('date').set_index('date').sort_index() if not e.empty else e),trades

def run_v13(root='.'):
    root=Path(root); out=root/'outputs'; out.mkdir(exist_ok=True)
    approved=out/'v10_approved_universe.csv'
    health=out/'v12_hypothesis_health_timeline.csv'
    if not approved.exists(): raise FileNotFoundError(f'Missing {approved}. V1.0.2 must be complete.')
    if not health.exists(): raise FileNotFoundError(f'Missing {health}. Run V1.2 first.')
    u=pd.read_csv(approved)
    required={'market','ticker'}
    if not required.issubset(u.columns): raise ValueError(f'Approved universe missing {required-set(u.columns)}')
    h=pd.read_csv(health)
    rows=[]; trades=[]
    # Import data loader from V1.0.3 implementation.
    from .research_v103 import load_data
    frames=load_data(root)
    for benchmark,market in BENCHMARKS.items():
        tickers=[]
        for t in u.loc[u.market==market,'ticker'].astype(str):
            k=''.join(ch for ch in t.upper() if ch.isalnum())
            if k in frames: tickers.append(k)
        if not tickers: raise RuntimeError(f'No loaded approved securities for {market}')
        engine=HealthAwareEngine(frames,tickers,benchmark,h,start='2023-01-01',end='2026-09-28')
        for horizon in HORIZONS:
            for arm in ['baseline','equal_control','health_aware']:
                edf,tr=engine.backtest_arm(horizon,topn=5,cost_bps=10,rebalance=horizon,arm=arm)
                if edf.empty: continue
                m=metrics(edf)
                m.update({'market':market,'arm':arm,'horizon_days':horizon,'top_n':5,'cost_bps':10,'rebalance_days':horizon,'observations':len(edf)})
                rows.append(m); trades.extend(tr)
                edf.to_csv(out/f'v13_equity_{market}_{horizon}d_{arm}.csv')
    summary=pd.DataFrame(rows)
    summary.to_csv(out/'v13_arm_comparison.csv',index=False)
    pd.DataFrame(trades).to_csv(out/'v13_trades_and_health_states.csv',index=False)
    if not summary.empty:
        summary['year']=summary.get('year',np.nan)
    # Year slices are calculated from saved equity files for clean, comparable diagnostics.
    yr=[]
    for _,r in summary.iterrows():
        p=out/f"v13_equity_{r.market}_{int(r.horizon_days)}d_{r.arm}.csv"
        e=pd.read_csv(p,parse_dates=['date']).set_index('date')
        for year,g in e.groupby(e.index.year):
            mm=metrics(g)
            mm.update({'market':r.market,'arm':r.arm,'horizon_days':int(r.horizon_days),'top_n':5,'cost_bps':10,'rebalance_days':int(r.horizon_days),'year':int(year),'observations':len(g)})
            yr.append(mm)
    pd.DataFrame(yr).to_csv(out/'v13_walkforward.csv',index=False)
    print('V1.3 Health-Aware Walk-Forward Experiment complete.')
    print('Created:')
    for p in ['v13_arm_comparison.csv','v13_walkforward.csv','v13_trades_and_health_states.csv']:
        print(' -',p)
