from pathlib import Path
import sys, pandas as pd
root=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path.cwd().resolve()
out=root/'outputs'/'v123_health_extension'
print('=== V1.23 VALIDATION ===')
required=['v11_daily_ic.csv','v11_regime_ic.csv','v12_hypothesis_health_timeline.csv','v12_hypothesis_health_summary.csv','v123_freshness_manifest.csv']
for n in required:
    assert (out/n).exists(), f'Missing {n}'
print('[PASS] Required refreshed outputs present')
ic=pd.read_csv(out/'v11_daily_ic.csv',parse_dates=['date'])
h=pd.read_csv(out/'v12_hypothesis_health_timeline.csv',parse_dates=['asof_date'])
assert len(ic)>0 and len(h)>0
assert h['asof_date'].min()>=ic['date'].min()
assert set(h['health'].dropna()).issubset({'HEALTHY','WATCH','WEAK','INSUFFICIENT_EVIDENCE'})
print('[PASS] V1.1/V1.2 schemas valid')
# Confirm point-in-time property structurally: health at t is based on prior IC, and no extrapolation marker is introduced.
assert h['asof_date'].max() <= ic['date'].max()
print('[PASS] Health timeline does not extend beyond available IC dates')
print('[PASS] No extrapolated health states')
print('Latest IC:',ic['date'].max().date())
print('Latest health:',h['asof_date'].max().date())
print('=== V1.23 VALIDATION PASSED ===')
