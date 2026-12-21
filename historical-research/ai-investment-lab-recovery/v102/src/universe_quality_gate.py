from pathlib import Path
import json
import math
import pandas as pd
import numpy as np

INPUT_MANIFEST = Path('outputs') / 'v10_universe_manifest.csv'
DATA_DIR = Path('data')
OUTPUT_DIR = Path('outputs')

MIN_ROWS = 1500
OOS_START = pd.Timestamp('2023-01-01')
MAX_CALENDAR_GAP_DAYS = 15
MIN_PRE_OOS_ROWS = 200
REQUIRED_COLUMNS = ('date', 'open', 'high', 'low', 'close', 'volume')
VALID_MANIFEST_STATUSES = {'downloaded', 'existing'}
MARKETS = {'India', 'US'}


def _normalise_columns(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    if isinstance(out.columns, pd.MultiIndex):
        out.columns = [str(c[0]).strip() for c in out.columns]
    out.columns = [str(c).strip().lower() for c in out.columns]
    return out


def _read_price_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    df = _normalise_columns(df)
    rename = {}
    for c in df.columns:
        if c == 'adj close':
            rename[c] = 'adj_close'
    if rename:
        df = df.rename(columns=rename)
    if 'date' not in df.columns:
        # Some legacy files use Date as the first column and normalization above
        # should already have converted it. Keep this explicit for diagnostics.
        first = df.columns[0] if len(df.columns) else None
        if first and str(first).lower() == 'date':
            df = df.rename(columns={first: 'date'})
    return df


def _reason_join(reasons):
    return ';'.join(dict.fromkeys([str(x) for x in reasons if x]))


def inspect_security(row):
    market = str(row.get('market', '')).strip()
    ticker = str(row.get('ticker', '')).strip()
    manifest_status = str(row.get('status', '')).strip()
    manifest_rows = int(float(row.get('rows', 0) or 0))
    reasons = []
    warnings = []
    path = DATA_DIR / f'{ticker}.csv'

    result = {
        'market': market,
        'ticker': ticker,
        'manifest_status': manifest_status,
        'manifest_rows': manifest_rows,
        'file_exists': path.exists(),
        'actual_rows': 0,
        'first_date': '',
        'last_date': '',
        'pre_oos_rows': 0,
        'duplicate_dates': 0,
        'missing_required_columns': '',
        'missing_ohlcv_rows': 0,
        'invalid_price_rows': 0,
        'zero_volume_rows': 0,
        'max_calendar_gap_days': 0,
        'gap_count_gt_15d': 0,
        'manifest_rows_match': False,
        'research_20d_ok': False,
        'research_40d_ok': False,
        'research_60d_ok': False,
        'status': 'EXCLUDED',
        'exclusion_reason': '',
        'warnings': '',
    }

    if market not in MARKETS:
        reasons.append('unsupported_market')
    if manifest_status not in VALID_MANIFEST_STATUSES:
        reasons.append(f'manifest_status_{manifest_status or "missing"}')
    if not path.exists():
        reasons.append('data_file_missing')
        result['exclusion_reason'] = _reason_join(reasons)
        return result

    try:
        df = _read_price_csv(path)
    except Exception as exc:
        reasons.append('csv_read_error')
        result['exclusion_reason'] = _reason_join(reasons)
        result['warnings'] = str(exc)[:300]
        return result

    result['actual_rows'] = int(len(df))
    missing_cols = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    result['missing_required_columns'] = ','.join(missing_cols)
    if missing_cols:
        reasons.append('missing_required_columns')
        result['exclusion_reason'] = _reason_join(reasons)
        return result

    dates = pd.to_datetime(df['date'], errors='coerce')
    bad_dates = int(dates.isna().sum())
    if bad_dates:
        reasons.append('invalid_dates')
    df = df.assign(_date=dates)
    df = df[df['_date'].notna()].copy()
    df = df.sort_values('_date')

    result['duplicate_dates'] = int(df['_date'].duplicated(keep=False).sum())
    if result['duplicate_dates']:
        reasons.append('duplicate_dates')

    numeric_cols = ['open', 'high', 'low', 'close', 'volume']
    for c in numeric_cols:
        df[c] = pd.to_numeric(df[c], errors='coerce')
    result['missing_ohlcv_rows'] = int(df[numeric_cols].isna().any(axis=1).sum())
    if result['missing_ohlcv_rows']:
        reasons.append('missing_ohlcv_values')

    price_cols = ['open', 'high', 'low', 'close']
    invalid_price = (df[price_cols] <= 0).any(axis=1) | (df['high'] < df['low'])
    result['invalid_price_rows'] = int(invalid_price.sum())
    if result['invalid_price_rows']:
        reasons.append('invalid_prices')

    result['zero_volume_rows'] = int((df['volume'].fillna(0) <= 0).sum())
    if result['zero_volume_rows']:
        warnings.append('zero_or_missing_volume_days_present')

    if len(df):
        result['first_date'] = df['_date'].min().date().isoformat()
        result['last_date'] = df['_date'].max().date().isoformat()
        result['pre_oos_rows'] = int((df['_date'] < OOS_START).sum())
        gaps = df['_date'].diff().dt.days.dropna()
        if len(gaps):
            result['max_calendar_gap_days'] = int(gaps.max())
            result['gap_count_gt_15d'] = int((gaps > MAX_CALENDAR_GAP_DAYS).sum())
            if result['gap_count_gt_15d']:
                reasons.append('long_calendar_gap')

    result['manifest_rows_match'] = (manifest_rows == result['actual_rows'])
    if manifest_rows and not result['manifest_rows_match']:
        warnings.append('manifest_row_count_differs_from_file')

    if result['actual_rows'] < MIN_ROWS:
        reasons.append(f'insufficient_history_lt_{MIN_ROWS}_rows')
    if result['pre_oos_rows'] < MIN_PRE_OOS_ROWS:
        reasons.append(f'insufficient_pre_oos_history_lt_{MIN_PRE_OOS_ROWS}_rows')

    # All three research horizons use the same daily history file; the explicit
    # flags make the gate auditable and prevent a horizon from silently bypassing it.
    base_ok = (
        not reasons
        and result['actual_rows'] >= MIN_ROWS
        and result['pre_oos_rows'] >= MIN_PRE_OOS_ROWS
        and result['duplicate_dates'] == 0
        and result['missing_ohlcv_rows'] == 0
        and result['invalid_price_rows'] == 0
        and result['max_calendar_gap_days'] <= MAX_CALENDAR_GAP_DAYS
    )
    result['research_20d_ok'] = bool(base_ok)
    result['research_40d_ok'] = bool(base_ok)
    result['research_60d_ok'] = bool(base_ok)

    if base_ok:
        result['status'] = 'APPROVED'
        result['exclusion_reason'] = ''
    else:
        result['status'] = 'EXCLUDED'
        result['exclusion_reason'] = _reason_join(reasons)

    result['warnings'] = _reason_join(warnings)
    return result


def run_quality_gate(root: Path = Path('.')):
    global INPUT_MANIFEST, DATA_DIR, OUTPUT_DIR
    root = Path(root).resolve()
    OUTPUT_DIR = root / 'outputs'
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # V1.0 expansion is intentionally kept in its own v10expand folder.
    # Prefer the main project's manifest, then automatically discover the
    # expansion manifest under v10expand. This lets V1.0.2 run from the
    # main ai-investment-lab directory without manually moving files.
    required_manifest = {'market', 'ticker', 'status', 'rows', 'start', 'end'}
    manifest_candidates = [
        root / 'v10expand' / 'outputs' / 'v10_universe_manifest.csv',
        root / 'outputs' / 'v10_universe_manifest.csv',
    ]

    # Prefer a true V1.0 expansion manifest. The main outputs folder can also
    # contain the older V1.0.1 universe manifest, which has a different schema.
    INPUT_MANIFEST = None
    manifest = None
    rejected = []
    for candidate in manifest_candidates:
        if not candidate.exists():
            continue
        try:
            candidate_df = pd.read_csv(candidate, dtype=str).fillna('')
        except Exception as exc:
            rejected.append(f'{candidate}: csv_read_error={exc}')
            continue
        missing = sorted(required_manifest - set(candidate_df.columns))
        if not missing:
            INPUT_MANIFEST = candidate
            manifest = candidate_df
            break
        rejected.append(f'{candidate}: missing={missing}')

    if INPUT_MANIFEST is None:
        detail = ' | '.join(rejected)
        raise FileNotFoundError(
            'A V1.0 expansion manifest was not found. Expected a manifest with columns '
            "market,ticker,status,rows,start,end under v10expand\\outputs or outputs. "
            'Run V1.0 universe expansion first: python v10expand\\run_v10_expand.py. '
            f'Discovered files: {detail}'
        )

    # Expansion data normally lives in v10expand/data. If that does not exist,
    # fall back to the main project data directory.
    data_candidates = [
        INPUT_MANIFEST.parent.parent / 'data',
        root / 'v10expand' / 'data',
        root / 'data',
    ]
    DATA_DIR = next((p for p in data_candidates if p.exists()), root / 'data')

    records = [inspect_security(r) for _, r in manifest.iterrows()]
    quality = pd.DataFrame(records)
    quality = quality.sort_values(['market', 'ticker']).reset_index(drop=True)

    approved = quality[quality['status'] == 'APPROVED'].copy()
    excluded = quality[quality['status'] != 'APPROVED'].copy()

    approved_cols = [
        'market','ticker','actual_rows','first_date','last_date','pre_oos_rows',
        'duplicate_dates','max_calendar_gap_days','zero_volume_rows',
        'research_20d_ok','research_40d_ok','research_60d_ok'
    ]
    approved[approved_cols].to_csv(OUTPUT_DIR / 'v10_approved_universe.csv', index=False)
    excluded.to_csv(OUTPUT_DIR / 'v10_excluded_universe.csv', index=False)
    quality.to_csv(OUTPUT_DIR / 'v10_universe_quality.csv', index=False)

    summary_rows = []
    for market in sorted(MARKETS):
        q = quality[quality['market'] == market]
        summary_rows.append({
            'market': market,
            'manifest_candidates': int(len(q)),
            'approved': int((q.status == 'APPROVED').sum()),
            'excluded': int((q.status != 'APPROVED').sum()),
            'download_or_existing': int(q.manifest_status.isin(VALID_MANIFEST_STATUSES).sum()),
            'no_data_or_error': int((~q.manifest_status.isin(VALID_MANIFEST_STATUSES)).sum()),
            'min_approved_rows': int(q.loc[q.status == 'APPROVED','actual_rows'].min()) if (q.status == 'APPROVED').any() else 0,
            'median_approved_rows': float(q.loc[q.status == 'APPROVED','actual_rows'].median()) if (q.status == 'APPROVED').any() else 0,
            'max_gap_days_approved': int(q.loc[q.status == 'APPROVED','max_calendar_gap_days'].max()) if (q.status == 'APPROVED').any() else 0,
        })
    summary_rows.append({
        'market': 'ALL',
        'manifest_candidates': int(len(quality)),
        'approved': int(len(approved)),
        'excluded': int(len(excluded)),
        'download_or_existing': int(quality.manifest_status.isin(VALID_MANIFEST_STATUSES).sum()),
        'no_data_or_error': int((~quality.manifest_status.isin(VALID_MANIFEST_STATUSES)).sum()),
        'min_approved_rows': int(approved.actual_rows.min()) if len(approved) else 0,
        'median_approved_rows': float(approved.actual_rows.median()) if len(approved) else 0,
        'max_gap_days_approved': int(approved.max_calendar_gap_days.max()) if len(approved) else 0,
    })
    pd.DataFrame(summary_rows).to_csv(OUTPUT_DIR / 'v10_quality_summary.csv', index=False)

    config = {
        'version': '1.0.2',
        'purpose': 'Universe Quality Gate',
        'baseline': 'V0.9.1',
        'baseline_frozen': True,
        'research_only': True,
        'broker_execution_enabled': False,
        'input_manifest': 'outputs/v10_universe_manifest.csv',
        'min_rows': MIN_ROWS,
        'oos_start': OOS_START.date().isoformat(),
        'min_pre_oos_rows': MIN_PRE_OOS_ROWS,
        'max_calendar_gap_days': MAX_CALENDAR_GAP_DAYS,
        'required_columns': list(REQUIRED_COLUMNS),
        'horizons_days': [20, 40, 60],
        'next_gate': 'run_robustness_matrix_on_v10_approved_universe',
    }
    (OUTPUT_DIR / 'v10_quality_gate_config.json').write_text(json.dumps(config, indent=2), encoding='utf-8')

    print('V1.0.2 Universe Quality Gate complete.')
    print(f'  India: {int((approved.market == "India").sum())} approved / {int((quality.market == "India").sum())} candidates')
    print(f'  US:    {int((approved.market == "US").sum())} approved / {int((quality.market == "US").sum())} candidates')
    print(f'  ALL:   {len(approved)} approved / {len(quality)} candidates')
    print('Created:')
    for name in ('v10_approved_universe.csv','v10_excluded_universe.csv','v10_universe_quality.csv','v10_quality_summary.csv','v10_quality_gate_config.json'):
        print(f'  outputs/{name}')
    print('Next gate: robustness matrix using only v10_approved_universe.csv')
    return 0
