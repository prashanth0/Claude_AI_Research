from pathlib import Path
import pandas as pd, numpy as np

HYPOTHESES=[f'H0{i}_'+n for i,n in enumerate(['momentum20','momentum60','trend200','volume_momentum','lowvol_momentum','breakout_volume','trend_momentum','momentum_trend_volume'],1)]
HEALTH_ORDER={'INSUFFICIENT':0,'WEAK':1,'WATCH':2,'HEALTHY':3}

def load_inputs(root):
    out=Path(root)/'outputs'
    # prefer canonical V1.2/V1.1 names
    def pick(name, fallback_terms):
        p=out/name
        if p.exists(): return p
        cands=list(out.glob('*.csv'))
        for q in cands:
            if all(t.lower() in q.name.lower() for t in fallback_terms): return q
        return None
    health=pick('v12_hypothesis_health_timeline.csv',['health','timeline'])
    daily=pick('v11_daily_ic.csv',['daily','ic'])
    if health is None or daily is None:
        raise FileNotFoundError('V1.4 requires outputs/v12_hypothesis_health_timeline.csv and outputs/v11_daily_ic.csv')
    return pd.read_csv(health), pd.read_csv(daily)

def run(root):
    health,daily=load_inputs(root)
    health['asof_date']=pd.to_datetime(health['asof_date'])
    daily['date']=pd.to_datetime(daily['date'])
    rows=[]
    for (market,h), hg in health.groupby(['market','horizon_days']):
        hg=hg.sort_values('asof_date')
        for hyp,g in hg.groupby('hypothesis'):
            g=g.sort_values('asof_date').copy(); g['prev_health']=g['health'].shift(1)
            trans=g[(g['health']!=g['prev_health']) & g['prev_health'].notna()]
            ic=daily[(daily.market==market)&(daily.horizon_days==h)].sort_values('date')
            if hyp not in ic.columns: continue
            for _,r in trans.iterrows():
                d=r.asof_date; prev=r.prev_health; new=r.health
                fut=ic[ic.date>d][['date',hyp]].dropna()
                rec={'market':market,'horizon_days':h,'hypothesis':hyp,'transition_date':d,'from_health':prev,'to_health':new}
                for window in [1,2,3,5,10,20,40,60]:
                    x=fut.head(window)[hyp]
                    rec[f'forward_{window}obs_mean_ic']=x.mean() if len(x) else np.nan
                    rec[f'forward_{window}obs_positive_share']=(x>0).mean() if len(x) else np.nan
                # recovery: first subsequent state better than transition state
                post=g[g.asof_date>d]
                rec['recovered_within_63obs']=False
                rec['recovery_lag_obs']=np.nan
                if len(post):
                    target=HEALTH_ORDER.get(new,0)
                    better=post[post.health.map(lambda x: HEALTH_ORDER.get(x,0))>target]
                    if len(better):
                        rec['recovered_within_63obs']=True
                        rec['recovery_lag_obs']=int((post.index.get_loc(better.index[0])+1))
                rows.append(rec)
    events=pd.DataFrame(rows)
    if events.empty: raise RuntimeError('No health transitions found')
    summary=(events.groupby(['market','horizon_days','from_health','to_health'],dropna=False)
             .agg(transitions=('transition_date','count'), recovery_rate=('recovered_within_63obs','mean'),
                  mean_forward_10_ic=('forward_10obs_mean_ic','mean'),mean_forward_20_ic=('forward_20obs_mean_ic','mean'),
                  mean_forward_60_ic=('forward_60obs_mean_ic','mean'),mean_recovery_lag=('recovery_lag_obs','mean'))
             .reset_index())
    weak=events[events.to_health=='WEAK'].copy()
    weak_summary=(weak.groupby(['market','horizon_days','hypothesis']).agg(
        weak_entries=('transition_date','count'), recovery_rate=('recovered_within_63obs','mean'),
        forward_10_ic=('forward_10obs_mean_ic','mean'),forward_20_ic=('forward_20obs_mean_ic','mean'),
        forward_60_ic=('forward_60obs_mean_ic','mean')).reset_index())
    out=Path(root)/'outputs'; out.mkdir(exist_ok=True)
    events.to_csv(out/'v14_health_transition_events.csv',index=False)
    summary.to_csv(out/'v14_transition_summary.csv',index=False)
    weak_summary.to_csv(out/'v14_weak_recovery_summary.csv',index=False)
    pd.DataFrame([{'status':'OK','events':len(events),'weak_entries':len(weak),'note':'Observational study only; no weights or trades changed.'}]).to_csv(out/'v14_recovery_study_summary.csv',index=False)
    print('V1.4 Health Timing & Recovery Study complete.')
    print(f'Health transitions analyzed: {len(events)}')
    print(f'WEAK entries analyzed: {len(weak)}')
    print('Created: v14_health_transition_events.csv, v14_transition_summary.csv, v14_weak_recovery_summary.csv, v14_recovery_study_summary.csv')
