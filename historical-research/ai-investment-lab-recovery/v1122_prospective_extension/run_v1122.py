
from pathlib import Path
import pandas as pd, json, numpy as np

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"outputs"/"v1122_prospective_extension"
OUT.mkdir(parents=True,exist_ok=True)

CUTOFF=pd.Timestamp("2026-07-24")

# Existing authoritative inputs
ic=pd.read_csv(ROOT/"outputs"/"v11_daily_ic.csv")
health=pd.read_csv(ROOT/"outputs"/"v12_hypothesis_health_timeline.csv")
lc=pd.read_csv(ROOT/"outputs"/"v15_lifecycle_events.csv")
tr=pd.read_csv(ROOT/"outputs"/"v15_trades.csv")

for df,c in [(ic,"date"),(health,"asof_date"),(lc,"date"),(tr,"date")]:
    df[c]=pd.to_datetime(df[c],errors="coerce")

ic_end=ic["date"].max()
health_end=health["asof_date"].max()
lc_end=lc["date"].max()
market_end=None
data_dir=ROOT/"v10expand"/"data"
dates=[]
for p in data_dir.glob("*.csv"):
    try:
        d=pd.read_csv(p,usecols=[0])
        dates.extend(pd.to_datetime(d.iloc[:,0],errors="coerce").dropna().tolist())
    except: pass
if dates: market_end=max(dates)

# Never extrapolate lifecycle beyond the health/lifecycle support date.
supported_end=min(x for x in [health_end,lc_end] if pd.notna(x))

# Existing post-cutoff decisions are authoritative prospective observations.
pros=tr[tr["date"]>=CUTOFF+pd.Timedelta(days=1)].copy()

# Compare market data freshness with signal/lifecycle freshness.
freshness=pd.DataFrame([{
    "historical_cutoff":CUTOFF.date().isoformat(),
    "market_data_latest":market_end.date().isoformat() if market_end is not None else None,
    "v11_ic_latest":ic_end.date().isoformat(),
    "v12_health_latest":health_end.date().isoformat(),
    "v15_lifecycle_latest":lc_end.date().isoformat(),
    "frozen_gate_supported_through":supported_end.date().isoformat(),
    "existing_post_cutoff_trade_latest":pros["date"].max().date().isoformat() if len(pros) else None,
    "market_data_extension_available_beyond_lifecycle":bool(market_end is not None and market_end>supported_end),
    "lifecycle_extrapolation_performed":False,
    "status":"REFRESH_REQUIRED_FOR_DATES_AFTER_LIFECYCLE_SUPPORT"
}])
freshness.to_csv(OUT/"v1122_freshness_audit.csv",index=False)

# Existing prospective records only, with support status.
p=pros.copy()
p["lifecycle_supported"]=p["date"]<=supported_end
p["eligible_for_frozen_gate_audit"]=p["lifecycle_supported"]
p.to_csv(OUT/"v1122_existing_prospective_records.csv",index=False)

# Identify rebalance dates after the current prospective records that could be
# evaluated once V1.2/V1.1 are extended, without fabricating them.
future_dates=sorted(set(tr["date"].dropna()) | set(ic["date"].dropna()))
future_dates=[d for d in future_dates if d>CUTOFF and d>pros["date"].max()] if len(pros) else []
pd.DataFrame({"candidate_date":future_dates}).to_csv(OUT/"v1122_future_dates_needing_refresh.csv",index=False)

spec={
 "version":"V1.12.2",
 "purpose":"Prospective data-extension readiness and freshness audit",
 "historical_cutoff":"2026-07-24",
 "gate":"regime != BULL_NORMAL_VOL AND lifecycle_state in {WEAK, RECOVERING}",
 "gate_frozen":True,
 "market_data_latest":market_end.date().isoformat() if market_end else None,
 "health_latest":health_end.date().isoformat(),
 "lifecycle_latest":lc_end.date().isoformat(),
 "lifecycle_extrapolation":False,
 "rule":"Do not generate post-lifecycle-support gate decisions until V1.1/V1.2 inputs are extended."
}
(OUT/"v1122_frozen_spec.json").write_text(json.dumps(spec,indent=2))

print("=== V1.12.2 PROSPECTIVE DATA-EXTENSION AUDIT ===")
print(f"Market data latest: {market_end.date() if market_end else 'N/A'}")
print(f"V1.1 IC latest: {ic_end.date()}")
print(f"V1.2 health latest: {health_end.date()}")
print(f"Lifecycle latest: {lc_end.date()}")
print(f"Frozen-gate support through: {supported_end.date()}")
print(f"Existing post-cutoff trade records: {len(pros)}")
print(f"Latest existing prospective trade: {pros['date'].max().date() if len(pros) else 'N/A'}")
print("Lifecycle extrapolation performed: False")
print(f"OUTPUTS: {OUT}")
print("V1.12.2 readiness audit completed.")
