import os,sys,pandas as pd
ROOT=os.path.abspath(sys.argv[1]) if len(sys.argv)>1 else os.getcwd()
OUT=os.path.join(ROOT,'outputs','v134_prospective_outcome')
print('=== V1.34 VALIDATION ===')
req=['v134_prospective_outcomes.csv','v134_prospective_summary.csv','v134_validation_manifest.csv']
for f in req: assert os.path.exists(os.path.join(OUT,f)), f
d=pd.read_csv(os.path.join(OUT,'v134_prospective_outcomes.csv'))
assert len(d)==6
assert d['decision_date'].eq('2026-09-15').all()
assert d['selection_changed'].sum()==3
assert d['decision_cutoff'].eq('2026-07-24').all()
assert d['strict_point_in_time'].astype(str).str.lower().eq('true').all()
assert d['retuning'].astype(str).str.lower().eq('false').all()
assert d['extrapolation'].astype(str).str.lower().eq('false').all()
assert d['outcome_status'].isin(['MATURE','NOT_MATURE']).all()
for _,r in d[d.outcome_status=='MATURE'].iterrows():
    assert pd.notna(r.forward_delta)
for _,r in d[d.outcome_status=='NOT_MATURE'].iterrows():
    assert pd.isna(r.forward_delta)
print('[PASS] Six frozen September 15 decisions retained')
print('[PASS] Three frozen selection-changing decisions retained')
print('[PASS] No partial forward outcome reported')
print('[PASS] No retuning / no extrapolation')
print('Mature outcomes:',int((d.outcome_status=='MATURE').sum()))
print('Not mature:',int((d.outcome_status=='NOT_MATURE').sum()))
print('=== V1.34 VALIDATION PASSED ===')
