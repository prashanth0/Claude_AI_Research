from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'outputs'

REQUIRED = {
    'v10_approved_universe.csv': {'market','ticker'},
    'v11_daily_ic.csv': {'date','market','horizon_days'},
    'v12_hypothesis_health_timeline.csv': {'market','horizon_days','hypothesis','asof_date','health'},
}

def main():
    print('=== V1.5 PORTFOLIO INPUT VALIDATOR ===')
    print(f'ROOT: {ROOT}')
    for name, cols in REQUIRED.items():
        p = OUT / name
        if not p.exists():
            raise SystemExit(f'MISSING INPUT: {p}')
        got = set(pd.read_csv(p, nrows=1).columns)
        miss = cols - got
        if miss:
            raise SystemExit(f'{name} missing columns: {sorted(miss)}')
        print(f'OK: {name}')
    data = ROOT / 'v10expand' / 'data'
    if not data.exists():
        raise SystemExit(f'MISSING MARKET DATA DIRECTORY: {data}')
    n = len(list(data.glob('*.csv')))
    if n < 50:
        raise SystemExit(f'MARKET DATA GATE FAILED: only {n} CSV files found under {data}')
    print(f'OK: market data files = {n}')
    legacy = [ROOT / 'data', ROOT.parent / 'data']
    benchmark_files = {}
    aliases = {'NIFTY50':['NIFTY50','NIFTY','NSEI'], 'SP500':['SP500','GSPC','SPX']}
    for b, stems in aliases.items():
        for base in [data] + legacy:
            if not base.exists():
                continue
            for f in base.glob('*.csv'):
                stem = ''.join(ch for ch in f.stem.upper() if ch.isalnum())
                if stem in {''.join(ch for ch in x.upper() if ch.isalnum()) for x in stems}:
                    benchmark_files[b] = f
                    break
            if b in benchmark_files:
                break
    for b in ['NIFTY50','SP500']:
        if b not in benchmark_files:
            raise SystemExit(f'MISSING BENCHMARK DATA: {b}. Checked v10expand/data, package data, and parent project data directories.')
        print(f'OK: benchmark {b} = {benchmark_files[b]}')
    print('V1.5 input validation PASSED.')

if __name__ == '__main__':
    main()
