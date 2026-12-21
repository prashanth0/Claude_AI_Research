import os, sys, pandas as pd
ROOT=os.path.abspath(sys.argv[1]) if len(sys.argv)>1 else os.getcwd()
OUT=os.path.join(ROOT,"outputs","v127_support_boundary_audit")
required=["v127_support_summary.csv","v127_source_pattern_audit.csv","v127_recent_ic_dates.csv"]
print("=== V1.27 VALIDATION ===")
for f in required:
    assert os.path.exists(os.path.join(OUT,f)), f"Missing {f}"
print("[PASS] Required diagnostic outputs present")
s=pd.read_csv(os.path.join(OUT,"v127_support_summary.csv")).iloc[0]
assert str(s["diagnostic_only"]).lower()=="true"
assert str(s["methodology_changed"]).lower()=="false"
assert str(s["new_decisions_created"]).lower()=="false"
print("[PASS] Diagnostic-only / no methodology change / no new decisions")
print("Market-data latest:", s["market_data_latest"])
print("Refreshed IC latest:", s["refreshed_ic_latest"])
print("New IC dates after 2026-09-02:", int(s["new_ic_dates_after_sep02"]))
print("=== V1.27 VALIDATION PASSED ===")
