from pathlib import Path
import sys
import pandas as pd

def main():
    root=Path(sys.argv[1] if len(sys.argv)>1 else '.').resolve()
    out=root/'outputs'/'v136_market_data_incremental'
    mf=out/'v136_update_manifest.csv'
    assert mf.exists(), 'Missing v136_update_manifest.csv; run_v136.py first'
    m=pd.read_csv(mf)
    assert len(m)>0, 'No update rows recorded'
    assert set(m['market']).issubset({'India','US'}), 'Unexpected market values'
    assert (m['new_rows']>=0).all(), 'Negative new-row count'
    assert (m['old_rows']>=0).all(), 'Negative old-row count'
    # The updater only writes rows after latest_before and keeps old rows.
    assert not m['status'].astype(str).str.startswith('error:').any(), 'One or more updater errors occurred'
    assert not m['status'].eq('invalid_schema').any(), 'Invalid existing CSV schema'
    print('=== V1.36 VALIDATION ===')
    print('[PASS] Update manifest present')
    print('[PASS] Only India/US market records present')
    print('[PASS] No negative row counts')
    print('[PASS] No updater errors')
    print('[PASS] Existing schemas accepted')
    print('Files processed:', len(m))
    print('Rows added:', int(m['new_rows'].sum()))
    print('V1.36 validation passed')

if __name__=='__main__': main()
