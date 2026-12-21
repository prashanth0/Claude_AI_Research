from pathlib import Path
import sys, shutil, pandas as pd
from src.signal_forensics import run_forensics
from src.hypothesis_health import run_health

ROOT = Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path.cwd().resolve()
OUT = ROOT / "outputs" / "v123_health_extension"
OUT.mkdir(parents=True, exist_ok=True)
# V1.1/V1.2 source writes to ROOT/outputs, so preserve current artifacts first.
backup = ROOT / "outputs" / "v123_work"
backup.mkdir(parents=True, exist_ok=True)
existing = [p for p in (ROOT/"outputs").glob("v11_*.csv")] + [p for p in (ROOT/"outputs").glob("v12_*.csv")]
for p in existing:
    shutil.copy2(p, backup/p.name)

print("=== V1.23 HEALTH EXTENSION ===")
print("ROOT:", ROOT)
print("Running original V1.1 source against current market data...")
run_forensics(ROOT)
print("Running original V1.2 source against refreshed V1.1 outputs...")
run_health(ROOT)

# Capture refreshed outputs into isolated V1.23 folder.
files = [p for p in (ROOT/"outputs").glob("v11_*.csv")] + [p for p in (ROOT/"outputs").glob("v12_*.csv")]
for p in files:
    shutil.copy2(p, OUT/p.name)

# concise freshness manifest
rows=[]
for name in ["v11_daily_ic.csv","v12_hypothesis_health_timeline.csv","v12_hypothesis_health_summary.csv"]:
    p=OUT/name
    d=pd.read_csv(p)
    date_col = 'date' if 'date' in d.columns else 'asof_date'
    rows.append({'file':name,'rows':len(d),'min_date':str(pd.to_datetime(d[date_col]).min().date()),'max_date':str(pd.to_datetime(d[date_col]).max().date())})
pd.DataFrame(rows).to_csv(OUT/'v123_freshness_manifest.csv',index=False)
print("OUTPUTS:", OUT)
print(pd.DataFrame(rows).to_string(index=False))
print("V1.23 health extension completed.")
