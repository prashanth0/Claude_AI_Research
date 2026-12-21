import os,sys,pandas as pd
ROOT=os.path.abspath(sys.argv[1]) if len(sys.argv)>1 else os.getcwd()
OUT=os.path.join(ROOT,"outputs","v130_sep15_decision")
req=["v130_decision_summary.csv","v130_latest_predecision_lifecycle.csv"]
print("=== V1.30 VALIDATION ===")
for f in req: assert os.path.exists(os.path.join(OUT,f)),f
s=pd.read_csv(os.path.join(OUT,"v130_decision_summary.csv")).iloc[0]
assert str(s["strict_point_in_time"]).lower()=="true"
assert str(s["retuning"]).lower()=="false"
assert str(s["extrapolation"]).lower()=="false"
print("[PASS] Required outputs present")
print("[PASS] Strict point-in-time / no retuning / no extrapolation")
print("Decision date:",s["decision_date"])
print("Latest lifecycle before decision:",s["latest_lifecycle_before_decision"])
print("Existing Sep 15 V1.5 trade rows:",int(s["existing_v15_trade_rows_on_decision_date"]))
print("Actual gate evaluated:",s["actual_gate_evaluated"])
print("=== V1.30 VALIDATION PASSED ===")
