from pathlib import Path
import pandas as pd, json
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'outputs'/'v126_schedule_refresh'
required=['v126_schedule_coverage.csv','v126_new_supported_decision_dates.csv','v126_blocked_next_schedule.csv','v126_frozen_spec.json']
print('=== V1.26 VALIDATION ===')
for f in required:
    assert (OUT/f).exists(), f'Missing {f}'
print('[PASS] Required outputs present')
spec=json.loads((OUT/'v126_frozen_spec.json').read_text())
assert spec['historical_cutoff']=='2026-07-24'
assert spec['prospective_start']=='2026-07-25'
assert spec['new_decision_dates_created'] is False
assert spec['retuning'] is False and spec['extrapolation'] is False
print('[PASS] Frozen cutoff/gate/no-retuning/no-extrapolation specification verified')
s=pd.read_csv(OUT/'v126_schedule_coverage.csv')
new=pd.read_csv(OUT/'v126_new_supported_decision_dates.csv')
assert (s['new_schedule_dates_supported_by_lifecycle']>=0).all()
if not new.empty:
    assert pd.to_datetime(new['date']).le(pd.Timestamp(s['lifecycle_latest'].iloc[0])).all()
print('[PASS] New decision dates, if any, are within lifecycle support')
assert len(s)==3
print('[PASS] Three horizon schedules audited')
print(f"New supported decision dates: {len(new)}")
print('=== V1.26 VALIDATION PASSED ===')
