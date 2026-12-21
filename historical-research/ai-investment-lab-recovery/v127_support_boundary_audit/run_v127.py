import os, sys, json, glob
import pandas as pd
import numpy as np

ROOT = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.getcwd()
OUT = os.path.join(ROOT, "outputs", "v127_support_boundary_audit")
os.makedirs(OUT, exist_ok=True)

DATA = os.path.join(ROOT, "v10expand", "data")
IC = os.path.join(ROOT, "outputs", "v123_health_extension", "v11_daily_ic.csv")

print("=== V1.27 V1.1 SUPPORT-BOUNDARY AUDIT ===")
print("ROOT:", ROOT)

files = glob.glob(os.path.join(DATA, "*.csv"))
latest = None
rows=[]
for f in files:
    try:
        df=pd.read_csv(f, usecols=["Date"])
        d=pd.to_datetime(df["Date"], errors="coerce").max()
        if pd.notna(d):
            rows.append((os.path.basename(f), d))
            latest = d if latest is None or d>latest else latest
    except Exception:
        pass

latest = pd.Timestamp(latest) if latest is not None else pd.NaT
print("Market-data latest:", latest.date() if pd.notna(latest) else None)

ic=pd.read_csv(IC)
date_col = "date" if "date" in ic.columns else ("asof_date" if "asof_date" in ic.columns else None)
if date_col:
    ic_dates=pd.to_datetime(ic[date_col], errors="coerce")
    ic_latest=ic_dates.max()
    print("Refreshed V1.1 IC latest:", ic_latest.date() if pd.notna(ic_latest) else None)
else:
    ic_latest=pd.NaT
    print("Could not identify IC date column.")

# Inspect the original source files for explicit forward horizon/window constants.
src_candidates = [
    os.path.join(ROOT,"v123_health_extension","src","research_v103.py"),
    os.path.join(ROOT,"v15_portfolio_final","src","research_v103.py"),
]
hits=[]
patterns=["HORIZON","FORWARD","forward","horizon","SHIFT","shift","END","START"]
for f in src_candidates:
    if os.path.exists(f):
        txt=open(f,encoding="utf-8").read()
        for p in patterns:
            if p in txt:
                hits.append({"file":os.path.relpath(f,ROOT),"pattern":p})
source_audit=pd.DataFrame(hits).drop_duplicates()
source_audit.to_csv(os.path.join(OUT,"v127_source_pattern_audit.csv"),index=False)

# Compare the dates in IC to available market-data maximum.
summary = pd.DataFrame([{
    "market_data_latest": latest.date().isoformat() if pd.notna(latest) else None,
    "refreshed_ic_latest": ic_latest.date().isoformat() if pd.notna(ic_latest) else None,
    "calendar_day_gap": int((latest-ic_latest).days) if pd.notna(latest) and pd.notna(ic_latest) else None,
    "new_ic_dates_after_sep02": int((ic_dates.dt.normalize() > pd.Timestamp("2026-09-02")).sum()) if date_col else None,
    "diagnostic_only": True,
    "methodology_changed": False,
    "new_decisions_created": False
}])
summary.to_csv(os.path.join(OUT,"v127_support_summary.csv"),index=False)

# Inspect recent IC date coverage.
if date_col:
    recent=pd.DataFrame({"date":sorted(ic_dates.dropna().dt.normalize().unique())})
    recent=recent[recent["date"]>=pd.Timestamp("2026-08-20")]
    recent.to_csv(os.path.join(OUT,"v127_recent_ic_dates.csv"),index=False)

print("OUTPUTS:", OUT)
print(summary.to_string(index=False))
print("V1.27 diagnostic completed. No formulas, health states, lifecycle states, or decision dates were modified.")
