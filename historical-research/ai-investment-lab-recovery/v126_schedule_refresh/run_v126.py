from pathlib import Path
import pandas as pd, numpy as np, json, re

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'outputs' / 'v126_schedule_refresh'
OUT.mkdir(parents=True, exist_ok=True)
CUTOFF = pd.Timestamp('2026-07-24')
PROSPECTIVE_START = pd.Timestamp('2026-07-25')
LIFECYCLE_MAX = None


def key(x):
    return re.sub(r'[^A-Z0-9]+','',str(x).upper())


def load_union_dates():
    dates=set()
    data_dir=ROOT/'v10expand'/'data'
    for p in data_dir.glob('*.csv'):
        try:
            d=pd.read_csv(p,usecols=lambda c: str(c).lower()=='date')
            if d.shape[1]==0: continue
            dates.update(pd.to_datetime(d.iloc[:,0],errors='coerce').dropna().tolist())
        except Exception:
            continue
    return pd.DatetimeIndex(sorted(set(pd.Timestamp(x) for x in dates)))


def main():
    lc_path=ROOT/'outputs'/'v124_lifecycle_refresh'/'v124_lifecycle_events.csv'
    trades_path=ROOT/'outputs'/'v15_trades.csv'
    if not lc_path.exists(): raise FileNotFoundError(lc_path)
    if not trades_path.exists(): raise FileNotFoundError(trades_path)
    lc=pd.read_csv(lc_path)
    lc['date']=pd.to_datetime(lc['date'],errors='coerce')
    lifecycle_latest=lc['date'].max()
    union=load_union_dates()
    data_latest=union.max() if len(union) else pd.NaT
    trades=pd.read_csv(trades_path)
    trades['date']=pd.to_datetime(trades['date'],errors='coerce')
    existing=trades[(trades['date']>=PROSPECTIVE_START)].copy()
    existing_latest=existing['date'].max() if len(existing) else pd.NaT

    rows=[]
    for h in [20,40,60]:
        rb=union[(union>=pd.Timestamp('2023-01-01')) & (union<=data_latest)][::h]
        supported=rb[(rb>=PROSPECTIVE_START)&(rb<=lifecycle_latest)]
        new=supported[supported>existing_latest] if pd.notna(existing_latest) else supported
        next_sched=rb[rb>existing_latest][0] if len(rb[rb>existing_latest]) else pd.NaT
        rows.append({
            'horizon_days':h,
            'schedule_method':'V1.5 union_of_ticker_dates_then_dates[::horizon]',
            'data_latest':data_latest,
            'lifecycle_latest':lifecycle_latest,
            'existing_latest':existing_latest,
            'next_scheduled_rebalance':next_sched,
            'new_schedule_dates_supported_by_lifecycle':len(new),
            'new_dates': '|'.join(x.strftime('%Y-%m-%d') for x in new),
            'status':'NO_NEW_SUPPORTED_DATE' if len(new)==0 else 'NEW_SUPPORTED_DATES_FOUND'
        })
    schedule=pd.DataFrame(rows)
    schedule.to_csv(OUT/'v126_schedule_coverage.csv',index=False)

    candidate=pd.DataFrame()
    if len(schedule):
        all_new=[]
        for _,r in schedule.iterrows():
            if r['new_dates']:
                for d in r['new_dates'].split('|'):
                    all_new.append({'horizon_days':int(r.horizon_days),'date':pd.Timestamp(d)})
        candidate=pd.DataFrame(all_new)
    if candidate.empty:
        candidate=pd.DataFrame(columns=['horizon_days','date'])
    candidate.to_csv(OUT/'v126_new_supported_decision_dates.csv',index=False)

    blocked=[]
    for _,r in schedule.iterrows():
        if pd.notna(r.next_scheduled_rebalance) and r.next_scheduled_rebalance>lifecycle_latest:
            blocked.append({'horizon_days':int(r.horizon_days),'next_scheduled_rebalance':r.next_scheduled_rebalance,'lifecycle_latest':lifecycle_latest,'reason':'Lifecycle support ends before next V1.5 scheduled rebalance.'})
    pd.DataFrame(blocked,columns=['horizon_days','next_scheduled_rebalance','lifecycle_latest','reason']).to_csv(OUT/'v126_blocked_next_schedule.csv',index=False)

    spec={
        'version':'V1.26','historical_cutoff':'2026-07-24','prospective_start':'2026-07-25',
        'gate':'regime != BULL_NORMAL_VOL AND lifecycle_state in {WEAK, RECOVERING}',
        'schedule_rule':'Original V1.5 rule: union of all approved-ticker dates, filtered START..END, then dates[::horizon].',
        'lifecycle_source':'V1.24 refreshed lifecycle',
        'new_decision_dates_created':False,
        'retuning':False,'extrapolation':False,
        'purpose':'Determine whether the original V1.5 schedule creates any new prospective decision dates that are supported by the refreshed lifecycle.'
    }
    (OUT/'v126_frozen_spec.json').write_text(json.dumps(spec,indent=2))
    print('=== V1.26 PROSPECTIVE SCHEDULE REFRESH ===')
    print(f'ROOT: {ROOT}')
    print(f'Market-data union latest: {data_latest.date() if pd.notna(data_latest) else None}')
    print(f'Refreshed lifecycle latest: {lifecycle_latest.date() if pd.notna(lifecycle_latest) else None}')
    print(f'Existing prospective decision latest: {existing_latest.date() if pd.notna(existing_latest) else None}')
    print(f'New supported decision dates: {len(candidate)}')
    for _,r in schedule.iterrows():
        print(f"H{int(r.horizon_days)}: next scheduled={r.next_scheduled_rebalance.date() if pd.notna(r.next_scheduled_rebalance) else None}; supported new dates={int(r.new_schedule_dates_supported_by_lifecycle)}")
    if len(candidate)==0:
        print('RESULT: No new V1.5-scheduled prospective decision date is supported by the refreshed lifecycle.')
        print('The next V1.5 schedule date is beyond lifecycle support; no decision was fabricated.')
    print(f'OUTPUTS: {OUT}')
    print('V1.26 prospective schedule refresh completed.')

if __name__=='__main__': main()
