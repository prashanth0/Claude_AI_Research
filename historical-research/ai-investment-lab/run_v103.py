from pathlib import Path
import pandas as pd
from src.research_v103 import (
    Engine, metrics, HORIZONS, TOP_NS, COSTS, REBALANCES, END,
    BENCHMARKS, load_data
)

ROOT = Path('.')


def _canon(value):
    return ''.join(ch for ch in str(value).upper() if ch.isalnum())


def approved_universe(root):
    candidates = [
        root / 'outputs' / 'v10_approved_universe.csv',
        root / 'v10expand' / 'outputs' / 'v10_approved_universe.csv',
    ]
    for p in candidates:
        if not p.exists():
            continue
        df = pd.read_csv(p)
        cols = {str(c).lower(): c for c in df.columns}
        tcol, mcol = cols.get('ticker'), cols.get('market')
        if tcol and mcol:
            out = df[[mcol, tcol]].rename(
                columns={mcol: 'market', tcol: 'ticker'}
            ).drop_duplicates()
            out['market'] = out['market'].astype(str).str.strip()
            out['ticker'] = out['ticker'].astype(str).str.strip()
            return out
    raise FileNotFoundError(
        'Cannot find V1.0.2 approved universe. '
        'Expected outputs/v10_approved_universe.csv. Run V1.0.2 first.'
    )


def preflight(root, uni, frames):
    print('\nV1.0.3.1 DATA PREFLIGHT')
    print('-' * 50)

    if uni.empty:
        raise RuntimeError('Approved universe is empty. V1.0.2 must produce approved securities.')

    missing_bench = [b for b in BENCHMARKS if b not in frames]
    if missing_bench:
        available = sorted(frames.keys())[:30]
        raise RuntimeError(
            f'Missing benchmark data: {missing_bench}. '
            f'Available canonical symbols include: {available}. '
            'Expected benchmark files such as NIFTY50.csv and SP500.csv '
            '(case-insensitive; common Yahoo aliases are also supported).'
        )

    counts = []
    for market in ('India', 'US'):
        rows = uni[uni.market.str.casefold() == market.casefold()]
        loaded = [t for t in rows.ticker if _canon(t) in frames]
        counts.append((market, len(rows), len(loaded)))
        print(f'{market}: approved={len(rows)} loaded={len(loaded)}')
        if len(rows) == 0:
            raise RuntimeError(f'No approved securities found for market={market}.')
        if len(loaded) < max(1, int(len(rows) * 0.95)):
            missing = [str(t) for t in rows.ticker if _canon(t) not in frames][:20]
            raise RuntimeError(
                f'Data preflight failed for {market}: only {len(loaded)}/{len(rows)} '
                f'approved securities loaded (<95%). Missing examples: {missing}'
            )

    total_approved = sum(x[1] for x in counts)
    total_loaded = sum(x[2] for x in counts)
    print(f'Total: approved={total_approved} loaded={total_loaded}')
    print('Data gate PASSED.\n')
    return counts


def run():
    root = ROOT
    out = root / 'outputs'
    out.mkdir(exist_ok=True)

    uni = approved_universe(root)
    frames = load_data(root)
    preflight(root, uni, frames)

    results, wf, reb = [], [], []

    market_benchmarks = [('India', 'NIFTY50'), ('US', 'SP500')]
    for market, bench in market_benchmarks:
        rows = uni.loc[
            uni.market.str.casefold() == market.casefold(), 'ticker'
        ].astype(str)
        tickers = [t for t in rows if _canon(t) in frames]
        print(f'{market}: {len(tickers)} approved securities with usable files')

        eng = Engine(frames, [_canon(t) for t in tickers], bench)

        for h in HORIZONS:
            for topn in TOP_NS:
                for cost in COSTS:
                    print(f'Core {market}: H={h} top={topn} cost={cost}bps')
                    e, tr = eng.backtest(h, topn, cost, h)
                    if e.empty:
                        raise RuntimeError(
                            f'Empty backtest result for {market}, H={h}, top={topn}, cost={cost}. '
                            'The run is stopped rather than writing misleading empty CSVs.'
                        )
                    results.append({
                        'market': market, 'strategy': 'V091_EVIDENCE_REGIME',
                        'matrix': 'core', 'horizon_days': h, 'top_n': topn,
                        'cost_bps': cost, 'rebalance_days': h,
                        'start_date': e.index.min().date(),
                        'end_date': e.index.max().date(),
                        'rebalance_count': len(tr), **metrics(e)
                    })

        for h in HORIZONS:
            for rebalance in REBALANCES:
                print(f'Rebalance {market}: H={h} top=5 cost=10 reb={rebalance}d')
                e, tr = eng.backtest(h, 5, 10, rebalance)
                if e.empty:
                    raise RuntimeError(
                        f'Empty rebalance result for {market}, H={h}, rebalance={rebalance}.'
                    )
                reb.append({
                    'market': market, 'strategy': 'V091_EVIDENCE_REGIME',
                    'horizon_days': h, 'top_n': 5, 'cost_bps': 10,
                    'rebalance_days': rebalance,
                    'start_date': e.index.min().date(),
                    'end_date': e.index.max().date(),
                    'rebalance_count': len(tr), **metrics(e)
                })

        for year in (2023, 2024, 2025, 2026):
            s = pd.Timestamp(f'{year}-01-01')
            en = END if year == 2026 else pd.Timestamp(f'{year}-12-31')
            yeng = Engine(frames, [_canon(t) for t in tickers], bench, s, en)
            for h in HORIZONS:
                e, tr = yeng.backtest(h, 5, 10, h)
                if e.empty:
                    raise RuntimeError(
                        f'Empty walk-forward result for {market}, year={year}, H={h}.'
                    )
                wf.append({
                    'market': market, 'validation_year': year,
                    'strategy': 'V091_EVIDENCE_REGIME', 'horizon_days': h,
                    'top_n': 5, 'cost_bps': 10, 'rebalance_days': h,
                    'start_date': e.index.min().date(),
                    'end_date': e.index.max().date(),
                    'rebalance_count': len(tr), **metrics(e)
                })

    pd.DataFrame(results).to_csv(out / 'v103_core_matrix.csv', index=False)
    pd.DataFrame(reb).to_csv(out / 'v103_rebalance_sensitivity.csv', index=False)
    pd.DataFrame(wf).to_csv(out / 'v103_walkforward.csv', index=False)

    check = []
    market_benchmarks = [('India', 'NIFTY50'), ('US', 'SP500')]
    for market, bench in market_benchmarks:
        rows = uni[uni.market.str.casefold() == market.casefold()]
        check.append({
            'market': market,
            'approved_count': int(len(rows)),
            'loaded_count': int(sum(1 for t in rows.ticker if _canon(t) in frames))
        })
    pd.DataFrame(check).to_csv(out / 'v103_universe_check.csv', index=False)

    print('V1.0.3.1 complete.')
    print('Created: v103_core_matrix.csv, v103_rebalance_sensitivity.csv, '
          'v103_walkforward.csv, v103_universe_check.csv')


if __name__ == '__main__':
    run()
