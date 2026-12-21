from pathlib import Path
import numpy as np
import pandas as pd

HYPOTHESES = [
    'H01_momentum20','H02_momentum60','H03_trend200','H04_volume_momentum',
    'H05_lowvol_momentum','H06_breakout_volume','H07_trend_momentum',
    'H08_momentum_trend_volume'
]
HORIZONS = (20, 40, 60)
RECENT_OBS = 63
LONG_OBS = 252
MIN_RECENT_OBS = 40
MIN_LONG_OBS = 126
NEGATIVE_IC_THRESHOLD = -0.02
POSITIVE_SHARE_THRESHOLD = 0.45
DEGRADATION_THRESHOLD = -0.02
STRESS_IC_THRESHOLD = -0.03
MIN_REGIME_OBS = 10


def _require_columns(df, cols, name):
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise ValueError(f'{name} is missing columns: {missing}')


def _health_label(recent_mean, recent_pos, long_mean, recent_n):
    if recent_n < MIN_RECENT_OBS:
        return 'INSUFFICIENT_EVIDENCE'
    weak = (
        np.isfinite(recent_mean) and recent_mean <= NEGATIVE_IC_THRESHOLD
        and np.isfinite(recent_pos) and recent_pos < POSITIVE_SHARE_THRESHOLD
    )
    improving = (
        np.isfinite(recent_mean) and np.isfinite(long_mean)
        and recent_mean >= long_mean + abs(DEGRADATION_THRESHOLD)
    )
    degrading = (
        np.isfinite(recent_mean) and np.isfinite(long_mean)
        and recent_mean <= long_mean + DEGRADATION_THRESHOLD
    )
    if weak and degrading:
        return 'WEAK'
    if degrading:
        return 'WATCH'
    if improving and recent_mean > 0:
        return 'HEALTHY'
    if np.isfinite(recent_mean) and recent_mean > 0:
        return 'HEALTHY'
    return 'WATCH'


def _point_in_time_health(ic_df):
    rows = []
    # Vectorized per market/horizon/hypothesis. Every rolling statistic is shifted
    # by one observation so the health state at date t never uses IC(t).
    for (market, horizon), g in ic_df.groupby(['market', 'horizon_days']):
        g = g.sort_values('date').reset_index(drop=True)
        for hyp in HYPOTHESES:
            vals = g[['date', hyp]].copy()
            vals[hyp] = pd.to_numeric(vals[hyp], errors='coerce')
            x = vals[hyp]
            prior = x.shift(1)
            recent_mean = prior.rolling(RECENT_OBS, min_periods=1).mean()
            long_mean = prior.rolling(LONG_OBS, min_periods=1).mean()
            recent_n = prior.rolling(RECENT_OBS, min_periods=1).count()
            long_n = prior.rolling(LONG_OBS, min_periods=1).count()
            recent_pos = (prior.gt(0).astype(float)).where(prior.notna()).rolling(RECENT_OBS, min_periods=1).mean()
            long_pos = (prior.gt(0).astype(float)).where(prior.notna()).rolling(LONG_OBS, min_periods=1).mean()
            degradation = recent_mean - long_mean
            labels = []
            for rm, rp, lm, rn, ln, deg in zip(recent_mean, recent_pos, long_mean, recent_n, long_n, degradation):
                if rn < MIN_RECENT_OBS:
                    labels.append('INSUFFICIENT_EVIDENCE')
                else:
                    weak = np.isfinite(rm) and rm <= NEGATIVE_IC_THRESHOLD and np.isfinite(rp) and rp < POSITIVE_SHARE_THRESHOLD
                    improving = np.isfinite(rm) and np.isfinite(lm) and rm >= lm + abs(DEGRADATION_THRESHOLD)
                    degrading = np.isfinite(rm) and np.isfinite(lm) and rm <= lm + DEGRADATION_THRESHOLD
                    if weak and degrading:
                        labels.append('WEAK')
                    elif degrading:
                        labels.append('WATCH')
                    elif (improving and rm > 0) or (np.isfinite(rm) and rm > 0):
                        labels.append('HEALTHY')
                    else:
                        labels.append('WATCH')
            part = pd.DataFrame({
                'market': market, 'horizon_days': int(horizon), 'hypothesis': hyp,
                'asof_date': vals['date'], 'recent_observations': recent_n.astype(int),
                'long_observations': long_n.astype(int), 'recent_mean_ic': recent_mean,
                'long_mean_ic': long_mean, 'recent_positive_ic_share': recent_pos,
                'long_positive_ic_share': long_pos, 'recent_minus_long_ic': degradation,
                'health': labels
            })
            rows.append(part)
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()

def _detection_events(timeline):
    rows = []
    for keys, g in timeline.groupby(['market','horizon_days','hypothesis']):
        g = g.sort_values('asof_date').reset_index(drop=True)
        weak_dates = g.loc[g['health'] == 'WEAK', 'asof_date']
        first_weak = weak_dates.iloc[0] if len(weak_dates) else pd.NaT
        watch_dates = g.loc[g['health'].isin(['WEAK','WATCH']), 'asof_date']
        first_watch = watch_dates.iloc[0] if len(watch_dates) else pd.NaT
        healthy_after = g.loc[g['asof_date'] >= first_weak, 'health'] if pd.notna(first_weak) else pd.Series(dtype=str)
        rows.append({
            'market': keys[0], 'horizon_days': int(keys[1]), 'hypothesis': keys[2],
            'first_watch_date': first_watch, 'first_weak_date': first_weak,
            'weak_observations': int((g['health'] == 'WEAK').sum()),
            'watch_or_weak_observations': int(g['health'].isin(['WATCH','WEAK']).sum()),
            'healthy_observations': int((g['health'] == 'HEALTHY').sum()),
            'insufficient_observations': int((g['health'] == 'INSUFFICIENT_EVIDENCE').sum()),
            'ever_weak': bool((g['health'] == 'WEAK').any()),
            'latest_health': g.iloc[-1]['health'] if len(g) else 'INSUFFICIENT_EVIDENCE',
            'latest_asof_date': g.iloc[-1]['asof_date'] if len(g) else pd.NaT,
            'latest_recent_mean_ic': g.iloc[-1]['recent_mean_ic'] if len(g) else np.nan,
            'latest_recent_positive_ic_share': g.iloc[-1]['recent_positive_ic_share'] if len(g) else np.nan,
            'latest_degradation': g.iloc[-1]['recent_minus_long_ic'] if len(g) else np.nan,
        })
    return pd.DataFrame(rows)


def _falsification_gate(ic_df, regime_df):
    rows = []
    # Current gate uses only observations available before the final observed date.
    final_date = ic_df['date'].max()
    for (market, horizon), g in ic_df.groupby(['market','horizon_days']):
        g = g.sort_values('date')
        for hyp in HYPOTHESES:
            vals = g[['date', hyp]].dropna()
            recent = vals[hyp].tail(RECENT_OBS)
            long = vals[hyp].tail(LONG_OBS)
            recent_mean = recent.mean() if len(recent) else np.nan
            long_mean = long.mean() if len(long) else np.nan
            recent_pos = (recent > 0).mean() if len(recent) else np.nan
            degradation = recent_mean - long_mean if len(recent) >= MIN_RECENT_OBS and len(long) >= MIN_LONG_OBS else np.nan
            weak = (
                len(recent) >= MIN_RECENT_OBS and len(long) >= MIN_LONG_OBS
                and recent_mean <= NEGATIVE_IC_THRESHOLD
                and recent_pos < POSITIVE_SHARE_THRESHOLD
                and degradation <= DEGRADATION_THRESHOLD
            )
            # Require persistence across the last two calendar years where available.
            recent_years = vals.loc[vals['date'].dt.year.isin([2025, 2026]), hyp]
            persistence_negative = (
                len(recent_years) >= MIN_RECENT_OBS and (recent_years <= 0).mean() >= 0.60
            )
            status = 'FALSIFICATION_CANDIDATE' if weak and persistence_negative else ('WATCH' if weak else 'NO_FALSIFICATION')
            rows.append({
                'market': market, 'horizon_days': int(horizon), 'hypothesis': hyp,
                'asof_date': final_date, 'recent_observations': len(recent),
                'long_observations': len(long), 'recent_mean_ic': recent_mean,
                'long_mean_ic': long_mean, 'recent_positive_ic_share': recent_pos,
                'recent_minus_long_ic': degradation,
                '2025_2026_observations': len(recent_years),
                '2025_2026_nonpositive_share': (recent_years <= 0).mean() if len(recent_years) else np.nan,
                'gate_status': status,
                'note': 'Candidate only; no hypothesis is automatically removed or down-weighted.'
            })
    return pd.DataFrame(rows)


def _regime_stress(regime_df):
    rows = []
    if regime_df.empty:
        return pd.DataFrame()
    _require_columns(regime_df, ['market','horizon_days','year','regime_type','regime','observations'], 'v11_regime_ic')
    for _, r in regime_df.iterrows():
        for hyp in HYPOTHESES:
            if hyp not in r.index:
                continue
            ic = r[hyp]
            if pd.isna(ic):
                continue
            stress = r['regime_type'] == 'vol_regime' and r['regime'] == 'HIGH_VOL' and int(r['observations']) >= MIN_REGIME_OBS and ic <= STRESS_IC_THRESHOLD
            rows.append({
                'market': r['market'], 'horizon_days': int(r['horizon_days']),
                'year': int(r['year']), 'regime_type': r['regime_type'],
                'regime': r['regime'], 'observations': int(r['observations']),
                'hypothesis': hyp, 'mean_ic': float(ic), 'stress_flag': bool(stress)
            })
    return pd.DataFrame(rows)


def run_health(root='.'):
    root = Path(root)
    out = root / 'outputs'
    out.mkdir(exist_ok=True)
    ic_path = out / 'v11_daily_ic.csv'
    reg_path = out / 'v11_regime_ic.csv'
    if not ic_path.exists():
        raise FileNotFoundError(f'Missing {ic_path}. Run V1.1 first.')
    ic = pd.read_csv(ic_path, parse_dates=['date'])
    _require_columns(ic, ['date','market','horizon_days',*HYPOTHESES], 'v11_daily_ic')
    reg = pd.read_csv(reg_path) if reg_path.exists() else pd.DataFrame()

    timeline = _point_in_time_health(ic)
    events = _detection_events(timeline)
    fals = _falsification_gate(ic, reg)
    stress = _regime_stress(reg)

    timeline.to_csv(out / 'v12_hypothesis_health_timeline.csv', index=False)
    events.to_csv(out / 'v12_hypothesis_detection_events.csv', index=False)
    fals.to_csv(out / 'v12_falsification_gate.csv', index=False)
    stress.to_csv(out / 'v12_regime_stress.csv', index=False)

    latest = timeline.sort_values('asof_date').groupby(['market','horizon_days','hypothesis'], as_index=False).tail(1)
    summary = latest[['market','horizon_days','hypothesis','asof_date','health','recent_observations','recent_mean_ic','long_mean_ic','recent_positive_ic_share','recent_minus_long_ic']].copy()
    summary.to_csv(out / 'v12_hypothesis_health_summary.csv', index=False)

    gate_counts = fals.groupby(['market','horizon_days','gate_status']).size().reset_index(name='hypotheses') if not fals.empty else pd.DataFrame()
    stress_counts = stress[stress['stress_flag']].groupby(['market','horizon_days','hypothesis']).size().reset_index(name='stress_cells') if not stress.empty else pd.DataFrame()
    pd.DataFrame([{
        'status':'complete', 'source':'V1.1 forensic outputs',
        'point_in_time_health':True, 'recent_window_observations':RECENT_OBS,
        'long_window_observations':LONG_OBS, 'minimum_recent_observations':MIN_RECENT_OBS,
        'minimum_long_observations':MIN_LONG_OBS,
        'note':'Diagnostic gate only. No strategy parameters, portfolio weights, or trading execution are changed.'
    }]).to_csv(out / 'v12_health_gate_summary.csv', index=False)

    print('V1.2 Hypothesis Health & Falsification Gate complete.')
    print('Created:')
    for p in ['v12_health_gate_summary.csv','v12_hypothesis_health_summary.csv','v12_hypothesis_health_timeline.csv','v12_hypothesis_detection_events.csv','v12_falsification_gate.csv','v12_regime_stress.csv']:
        print(' -', p)
    if not fals.empty:
        print('Falsification candidates:', int((fals['gate_status']=='FALSIFICATION_CANDIDATE').sum()))

if __name__ == '__main__':
    run_health('.')
