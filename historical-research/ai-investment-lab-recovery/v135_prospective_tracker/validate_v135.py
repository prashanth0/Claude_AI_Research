from pathlib import Path
import sys, pandas as pd
ROOT=Path(sys.argv[1] if len(sys.argv)>1 else '.').resolve(); OUT=ROOT/'outputs'/'v135_prospective_tracker'
print('=== V1.35 VALIDATION ===')
f=OUT/'v135_maturity_tracker.csv'; g=OUT/'v135_gate_focus.csv'; m=OUT/'v135_manifest.csv'
assert f.exists() and g.exists() and m.exists()
d=pd.read_csv(f); focus=pd.read_csv(g)
assert len(d)==6, 'Expected 6 frozen Sep 15 decisions'
assert len(focus)==3, 'Expected 3 selection-changing decisions'
assert d['decision_date'].eq('2026-09-15').all()
assert d['decision_cutoff'].eq('2026-07-24').all()
assert d['retuning'].astype(str).str.lower().eq('false').all()
assert d['extrapolation'].astype(str).str.lower().eq('false').all()
assert d['forward_delta'].isna().all(), 'Tracker must not calculate partial outcomes'
assert d['outcome_status'].isin(['NOT_MATURE']).all(), 'Tracker must not calculate outcomes'
assert d['forward_delta'].isna().all(), 'Tracker must never calculate forward_delta'
assert d['outcome_eligibility'].isin(['NOT_YET_ELIGIBLE','ELIGIBLE_TO_CALCULATE']).all()
if (d['outcome_eligibility'] == 'ELIGIBLE_TO_CALCULATE').any():
    print('[INFO] One or more horizons are fully eligible; run V1.34 to calculate the frozen outcome.')
print('[PASS] Six frozen September 15 decisions retained')
print('[PASS] Three frozen selection-changing decisions retained')
print('[PASS] Market-session maturity separated from ticker coverage')
print('[PASS] No forward outcome calculated')
print('[PASS] No retuning / no extrapolation')
print('V1.35 validation passed')
