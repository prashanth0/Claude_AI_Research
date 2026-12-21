import os, sys, re, glob, json, pandas as pd, numpy as np

ROOT=os.path.abspath(sys.argv[1]) if len(sys.argv)>1 else os.getcwd()
OUT=os.path.join(ROOT,"outputs","v128_ic_boundary_trace")
os.makedirs(OUT,exist_ok=True)

print("=== V1.28 EXACT V1.1 IC BOUNDARY TRACE ===")
print("ROOT:",ROOT)

candidates=[
 os.path.join(ROOT,"v123_health_extension","src","research_v103.py"),
 os.path.join(ROOT,"v15_portfolio_final","src","research_v103.py"),
]
source=None
for p in candidates:
    if os.path.exists(p):
        source=p
        break
if not source:
    raise FileNotFoundError("Original research_v103.py not found")

txt=open(source,encoding="utf-8").read()
lines=txt.splitlines()

# Capture source lines around date boundaries, return calculations, shifts, and IC.
keywords=["END","START","forward","shift(","corr","spearman","pearson","IC","ic","horizon","HORIZON","rolling"]
hits=[]
for i,line in enumerate(lines,1):
    if any(k in line for k in keywords):
        hits.append({"line":i,"text":line})
pd.DataFrame(hits).to_csv(os.path.join(OUT,"v128_source_relevant_lines.csv"),index=False)

# Extract explicit date constants and shift arguments.
date_hits=[]
for i,line in enumerate(lines,1):
    if re.search(r"(START|END)\s*=|Timestamp\(['\"]20\d\d-",line):
        date_hits.append({"line":i,"text":line})
pd.DataFrame(date_hits).to_csv(os.path.join(OUT,"v128_date_constants.csv"),index=False)

shift_hits=[]
for i,line in enumerate(lines,1):
    if re.search(r"\.shift\([^)]*\)",line):
        shift_hits.append({"line":i,"text":line})
pd.DataFrame(shift_hits).to_csv(os.path.join(OUT,"v128_shift_calls.csv"),index=False)

# Inspect refreshed IC and raw data support.
icpath=os.path.join(ROOT,"outputs","v123_health_extension","v11_daily_ic.csv")
ic=pd.read_csv(icpath)
datecol=next((c for c in ["date","asof_date","Date"] if c in ic.columns),None)
if not datecol:
    raise ValueError("No IC date column")
icd=pd.to_datetime(ic[datecol],errors="coerce").dropna()
ic_latest=icd.max()

datafiles=glob.glob(os.path.join(ROOT,"v10expand","data","*.csv"))
latest_by_file=[]
for f in datafiles:
    try:
        d=pd.read_csv(f,usecols=["Date"])
        mx=pd.to_datetime(d["Date"],errors="coerce").max()
        if pd.notna(mx):
            latest_by_file.append(mx)
    except Exception:
        pass
market_latest=max(latest_by_file) if latest_by_file else pd.NaT

summary=pd.DataFrame([{
 "source_file":os.path.relpath(source,ROOT),
 "ic_latest":ic_latest.date().isoformat(),
 "market_latest":market_latest.date().isoformat() if pd.notna(market_latest) else None,
 "gap_days":int((market_latest-ic_latest).days) if pd.notna(market_latest) else None,
 "explicit_end_mentions":sum("END" in x["text"] for x in date_hits),
 "shift_call_count":len(shift_hits),
 "diagnostic_only":True,
 "methodology_changed":False
}])
summary.to_csv(os.path.join(OUT,"v128_boundary_summary.csv"),index=False)

print("Source:",os.path.relpath(source,ROOT))
print(summary.to_string(index=False))
print("OUTPUTS:",OUT)
print("V1.28 diagnostic completed. No methodology or data were modified.")
