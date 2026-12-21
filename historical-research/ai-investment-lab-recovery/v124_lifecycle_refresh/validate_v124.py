from pathlib import Path
import sys
import pandas as pd

ROOT=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path(__file__).resolve().parents[1]
OUT=ROOT/'outputs'/'v124_lifecycle_refresh'
print('=== V1.24 VALIDATION ===')
req=['v124_lifecycle_events.csv','v124_freshness_manifest.csv','v124_lifecycle_state_counts.csv']
for f in req:
    assert (OUT/f).exists(), f'Missing {f}'
print('[PASS] Required outputs present')
life=pd.read_csv(OUT/'v124_lifecycle_events.csv')
man=pd.read_csv(OUT/'v124_freshness_manifest.csv').iloc[0]
required={'market','horizon_days','hypothesis','date','health_state','ic','lifecycle_state','recovery_step','protocol','weight_multiplier'}
assert required.issubset(life.columns), sorted(required-set(life.columns))
print('[PASS] Lifecycle schema valid')
assert set(life['protocol'].dropna().unique())=={'conservative','balanced','fast'}
print('[PASS] Three frozen recovery protocols present')
ic_latest=pd.to_datetime(man['input_ic_latest']); health_latest=pd.to_datetime(man['input_health_latest']); life_latest=pd.to_datetime(man['lifecycle_latest'])
assert life_latest <= health_latest <= ic_latest
print('[PASS] Lifecycle does not extend beyond refreshed health/IC support')
assert str(man['extrapolation_performed']).lower()=='false'
print('[PASS] No lifecycle extrapolation')
assert len(life)>0
print(f"Latest lifecycle: {life_latest.date()}")
print(f"Rows: {len(life)}")
print('=== V1.24 VALIDATION PASSED ===')
