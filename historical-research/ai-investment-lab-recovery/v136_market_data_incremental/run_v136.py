from pathlib import Path
import argparse, sys, time
from datetime import date, timedelta
import pandas as pd

REQUIRED = ['Date','Open','High','Low','Close','Volume']


def normalize_columns(df):
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = [c[0] if isinstance(c, tuple) else c for c in df.columns]
    df = df.copy()
    # tolerate case variations from Yahoo / existing files
    ren = {str(c).strip().lower(): c for c in df.columns}
    mapping = {}
    for want in REQUIRED:
        key = want.lower()
        if key in ren:
            mapping[ren[key]] = want
    return df.rename(columns=mapping)


def ticker_for(file_stem, market_hint=None):
    # Existing filenames are canonical project tickers. India symbols are .NS on Yahoo.
    if market_hint == 'US':
        return file_stem
    if market_hint == 'India':
        return file_stem + '.NS'
    # Prefer explicit universe candidate mapping when available; caller normally supplies it.
    return file_stem


def load_market_map(root):
    out = {}
    cand = root / 'v10expand' / 'data' / 'universe_candidates.csv'
    if cand.exists():
        try:
            c = pd.read_csv(cand)
            for _, r in c.iterrows():
                t = str(r.get('ticker','')).strip()
                m = str(r.get('market','')).strip()
                if t and m in ('India','US'):
                    out[t] = m
        except Exception:
            pass
    # fallback from approved universe
    for p in [root/'outputs'/'v10_approved_universe.csv']:
        if p.exists():
            try:
                c=pd.read_csv(p)
                for _,r in c.iterrows():
                    t=str(r.get('ticker','')).strip()
                    m=str(r.get('market','')).strip()
                    if t and m in ('India','US'):
                        out[t]=m
            except Exception:
                pass
    return out


def update_one(path, market, dry_run=False):
    import yfinance as yf
    ticker = ticker_for(path.stem, market)
    old = pd.read_csv(path)
    old = normalize_columns(old)
    if 'Date' not in old.columns:
        return {'ticker':path.stem,'market':market,'status':'invalid_schema','old_rows':len(old),'new_rows':0,'latest_before':'','latest_after':''}
    old['Date'] = pd.to_datetime(old['Date'], errors='coerce').dt.tz_localize(None)
    old = old.dropna(subset=['Date']).copy()
    latest = old['Date'].max()
    start = (latest + pd.Timedelta(days=1)).date().isoformat()
    today = date.today().isoformat()
    if start > today:
        return {'ticker':path.stem,'market':market,'status':'already_current','old_rows':len(old),'new_rows':0,'latest_before':latest.date().isoformat(),'latest_after':latest.date().isoformat()}
    if dry_run:
        return {'ticker':path.stem,'market':market,'status':'dry_run','old_rows':len(old),'new_rows':0,'latest_before':latest.date().isoformat(),'latest_after':latest.date().isoformat(),'requested_start':start}
    df = yf.download(ticker, start=start, end=(date.today()+timedelta(days=1)).isoformat(), auto_adjust=False, progress=False, threads=False, group_by='column')
    if df is None or len(df)==0:
        return {'ticker':path.stem,'market':market,'status':'no_new_data','old_rows':len(old),'new_rows':0,'latest_before':latest.date().isoformat(),'latest_after':latest.date().isoformat()}
    df = normalize_columns(df.reset_index())
    if 'Date' not in df.columns:
        return {'ticker':path.stem,'market':market,'status':'download_invalid_schema','old_rows':len(old),'new_rows':0,'latest_before':latest.date().isoformat(),'latest_after':latest.date().isoformat()}
    df['Date'] = pd.to_datetime(df['Date'], errors='coerce').dt.tz_localize(None)
    df = df.dropna(subset=['Date'])
    new = df[df['Date'] > latest].copy()
    if new.empty:
        return {'ticker':path.stem,'market':market,'status':'no_new_rows','old_rows':len(old),'new_rows':0,'latest_before':latest.date().isoformat(),'latest_after':latest.date().isoformat()}
    # Preserve existing rows; only append dates not already present.
    combined = pd.concat([old, new], ignore_index=True, sort=False)
    combined = combined.drop_duplicates(subset=['Date'], keep='first').sort_values('Date')
    combined['Date'] = combined['Date'].dt.strftime('%Y-%m-%d')
    combined.to_csv(path, index=False)
    latest_after = pd.to_datetime(combined['Date']).max().date().isoformat()
    return {'ticker':path.stem,'market':market,'status':'updated','old_rows':len(old),'new_rows':len(new),'latest_before':latest.date().isoformat(),'latest_after':latest_after}


def main():
    ap=argparse.ArgumentParser(description='V1.36 incremental market-data updater')
    ap.add_argument('root', nargs='?', default='.')
    ap.add_argument('--scope', choices=['all','approved'], default='approved', help='all existing CSVs or approved-universe tickers')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--sleep', type=float, default=0.15)
    args=ap.parse_args()
    root=Path(args.root).resolve(); data=root/'v10expand'/'data'; out=root/'outputs'/'v136_market_data_incremental'; out.mkdir(parents=True,exist_ok=True)
    if not data.exists(): raise SystemExit(f'Missing data directory: {data}')
    market_map=load_market_map(root)
    files=[]
    if args.scope=='approved':
        approved=root/'outputs'/'v10_approved_universe.csv'
        if not approved.exists(): raise SystemExit(f'Missing approved universe: {approved}')
        u=pd.read_csv(approved)
        for _,r in u.iterrows():
            t=str(r.get('ticker','')).strip(); m=str(r.get('market','')).strip()
            p=data/f'{t}.csv'
            if t and m in ('India','US') and p.exists(): files.append((p,m))
    else:
        for p in sorted(data.glob('*.csv')):
            if p.name.lower() in {'universe_candidates.csv'}: continue
            files.append((p, market_map.get(p.stem,'')))
    # fallback classification for missing market: don't guess silently
    files=[x for x in files if x[1] in ('India','US')]
    print('=== V1.36 INCREMENTAL MARKET-DATA UPDATE ===')
    print(f'ROOT: {root}')
    print(f'SCOPE: {args.scope} | FILES: {len(files)} | DRY_RUN: {args.dry_run}')
    results=[]
    import importlib.util
    for i,(p,m) in enumerate(files,1):
        try:
            r=update_one(p,m,args.dry_run)
        except Exception as e:
            r={'ticker':p.stem,'market':m,'status':'error:'+str(e)[:160],'old_rows':0,'new_rows':0,'latest_before':'','latest_after':''}
        results.append(r)
        print(f"[{i}/{len(files)}] {m} {p.stem}: {r['status']} +{r['new_rows']} rows -> {r['latest_after']}")
        if args.sleep: time.sleep(args.sleep)
    pd.DataFrame(results).to_csv(out/'v136_update_manifest.csv',index=False)
    if results:
        rr=pd.DataFrame(results)
        print('\nSUMMARY')
        print(rr.groupby(['market','status']).size().to_string())
        print('Total new rows:', int(rr['new_rows'].sum()))
        print('Latest data by market:')
        for m in ['India','US']:
            vals=[x for x in rr.loc[rr.market==m,'latest_after'].tolist() if x]
            print(m, max(vals) if vals else '')
    print(f'OUTPUTS: {out}')
    return 0

if __name__=='__main__': sys.exit(main())
