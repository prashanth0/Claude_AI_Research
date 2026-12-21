import os,sys,pandas as pd,numpy as np

ROOT=os.path.abspath(sys.argv[1]) if len(sys.argv)>1 else os.getcwd()
OUT=os.path.join(ROOT,"outputs","v130_sep15_decision")
os.makedirs(OUT,exist_ok=True)
D=pd.Timestamp("2026-09-15")

print("=== V1.30 SEPTEMBER 15 FROZEN-GATE DECISION ===")
print("ROOT:",ROOT)

# Locate refreshed lifecycle and existing V1.5 trade mechanics.
lp=os.path.join(ROOT,"outputs","v124_lifecycle_refresh","v124_lifecycle_events.csv")
tp=os.path.join(ROOT,"outputs","v15_trades.csv")
assert os.path.exists(lp), "Missing refreshed lifecycle"
assert os.path.exists(tp), "Missing V1.5 trades"

life=pd.read_csv(lp)
trades=pd.read_csv(tp)

def dtcol(df):
    for c in ["date","asof_date","Date"]:
        if c in df.columns:return c
    return None
ld=dtcol(life); td=dtcol(trades)
life[ld]=pd.to_datetime(life[ld],errors="coerce")
trades[td]=pd.to_datetime(trades[td],errors="coerce")

# Strictly pre-decision lifecycle records.
pre=life[life[ld] < D].copy()
latest=pre[ld].max()
latest_rows=pre[pre[ld]==latest].copy()

# Identify lifecycle states/multipliers by market/horizon/protocol.
# V1.5 lifecycle events contain protocol and weight_multiplier; use the latest
# pre-decision row per market/horizon/hypothesis/protocol.
cols=[c for c in ["market","horizon_days","hypothesis","date","health_state","ic","lifecycle_state","recovery_step","protocol","weight_multiplier"] if c in latest_rows.columns]
latest_rows[cols].to_csv(os.path.join(OUT,"v130_latest_predecision_lifecycle.csv"),index=False)

# Frozen gate can only be evaluated where regime is available. We do not infer
# regime from future information. Look for a regime column in V1.5 trades;
# if absent, report that actual gate evaluation requires the original V1.5
# schedule engine, rather than fabricating regime.
regime_cols=[c for c in trades.columns if c.lower()=="regime"]
has_regime=bool(regime_cols)

# Check whether a September 15 trade already exists.
existing=trades[trades[td]==D].copy()

summary={
 "decision_date":D.date().isoformat(),
 "latest_lifecycle_before_decision":latest.date().isoformat() if pd.notna(latest) else None,
 "lifecycle_rows_predecision":len(pre),
 "existing_v15_trade_rows_on_decision_date":len(existing),
 "regime_available_in_existing_trades":has_regime,
 "strict_point_in_time":True,
 "retuning":False,
 "extrapolation":False,
 "actual_gate_evaluated":False,
 "selection_change_evaluated":False
}

# If an existing V1.5 row exists, preserve it as source evidence.
if not existing.empty:
    existing.to_csv(os.path.join(OUT,"v130_existing_sep15_trade_rows.csv"),index=False)
    summary["note"]="Existing September 15 V1.5 trade row found; no new row fabricated."
else:
    summary["note"]="No September 15 V1.5 trade row exists. This package stops before rebuilding the full schedule engine; it only verifies point-in-time lifecycle inputs."

pd.DataFrame([summary]).to_csv(os.path.join(OUT,"v130_decision_summary.csv"),index=False)

print(pd.DataFrame([summary]).to_string(index=False))
print("OUTPUTS:",OUT)
print("V1.30 completed.")
