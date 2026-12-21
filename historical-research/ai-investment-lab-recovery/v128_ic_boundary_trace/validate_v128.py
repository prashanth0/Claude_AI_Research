import os,sys,pandas as pd
ROOT=os.path.abspath(sys.argv[1]) if len(sys.argv)>1 else os.getcwd()
OUT=os.path.join(ROOT,"outputs","v128_ic_boundary_trace")
req=["v128_source_relevant_lines.csv","v128_date_constants.csv","v128_shift_calls.csv","v128_boundary_summary.csv"]
print("=== V1.28 VALIDATION ===")
for f in req:
    assert os.path.exists(os.path.join(OUT,f)), f"Missing {f}"
s=pd.read_csv(os.path.join(OUT,"v128_boundary_summary.csv")).iloc[0]
assert str(s["diagnostic_only"]).lower()=="true"
assert str(s["methodology_changed"]).lower()=="false"
print("[PASS] Source trace outputs present")
print("[PASS] Diagnostic-only / no methodology change")
print("Source:",s["source_file"])
print("IC latest:",s["ic_latest"])
print("Market latest:",s["market_latest"])
print("Gap days:",int(s["gap_days"]))
print("Shift calls found:",int(s["shift_call_count"]))
print("=== V1.28 VALIDATION PASSED ===")
