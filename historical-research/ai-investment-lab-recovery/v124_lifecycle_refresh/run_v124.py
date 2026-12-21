from pathlib import Path
import sys
import pandas as pd

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
OUT = ROOT / 'outputs' / 'v124_lifecycle_refresh'
SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC.parent))
from v124_lifecycle_refresh.src.lifecycle import build_lifecycle, state_multiplier
from v124_lifecycle_refresh.config_v15 import RECOVERY_PROTOCOLS

health_path = ROOT / 'outputs' / 'v123_health_extension' / 'v12_hypothesis_health_timeline.csv'
ic_path = ROOT / 'outputs' / 'v123_health_extension' / 'v11_daily_ic.csv'
if not health_path.exists(): raise FileNotFoundError(health_path)
if not ic_path.exists(): raise FileNotFoundError(ic_path)

print('=== V1.24 LIFECYCLE REFRESH ===')
print(f'ROOT: {ROOT}')
print('Using refreshed V1.1/V1.2 outputs and original V1.5 lifecycle implementation...')
health = pd.read_csv(health_path)
ic = pd.read_csv(ic_path)
parts=[]
for name, protocol in RECOVERY_PROTOCOLS.items():
    x=build_lifecycle(health, ic, protocol)
    x['protocol']=name
    x['weight_multiplier']=[state_multiplier(s, st, protocol) for s,st in zip(x.lifecycle_state,x.recovery_step)]
    parts.append(x)
lifecycle=pd.concat(parts, ignore_index=True)
OUT.mkdir(parents=True, exist_ok=True)
lifecycle.to_csv(OUT/'v124_lifecycle_events.csv', index=False)
# concise freshness manifest
manifest=pd.DataFrame([{
    'input_ic_latest': pd.to_datetime(ic['date'], errors='coerce').max().date().isoformat(),
    'input_health_latest': pd.to_datetime(health['asof_date'], errors='coerce').max().date().isoformat(),
    'lifecycle_latest': pd.to_datetime(lifecycle['date'], errors='coerce').max().date().isoformat(),
    'rows': len(lifecycle),
    'protocols': '|'.join(RECOVERY_PROTOCOLS.keys()),
    'extrapolation_performed': False,
}])
manifest.to_csv(OUT/'v124_freshness_manifest.csv', index=False)
# State counts for auditability
counts=(lifecycle.groupby(['protocol','market','horizon_days','lifecycle_state'], dropna=False).size().reset_index(name='rows'))
counts.to_csv(OUT/'v124_lifecycle_state_counts.csv', index=False)
print('OUTPUTS:', OUT)
print(manifest.to_string(index=False))
print('V1.24 lifecycle refresh completed.')
