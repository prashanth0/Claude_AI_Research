import os,sys,pandas as pd
ROOT=os.path.abspath(sys.argv[1]) if len(sys.argv)>1 else os.getcwd()
OUT=os.path.join(ROOT,"outputs","v129_point_in_time_feasibility")
req=["v129_point_in_time_summary.csv","v129_feasibility_result.csv","v129_recent_ic_pre_decision.csv","v129_recent_health_pre_decision.csv"]
print("=== V1.29 VALIDATION ===")
for f in req: assert os.path.exists(os.path.join(OUT,f)),f
s=pd.read_csv(os.path.join(OUT,"v129_point_in_time_summary.csv")).iloc[0]
r=pd.read_csv(os.path.join(OUT,"v129_feasibility_result.csv")).iloc[0]
assert str(s["strict_point_in_time"]).lower()=="true"
assert str(s["retuning"]).lower()=="false"
assert str(s["extrapolation"]).lower()=="false"
assert str(r["new_decision_created"]).lower()=="false"
print("[PASS] Required outputs present")
print("[PASS] Strict point-in-time / no retuning / no extrapolation")
print("Decision date:",s["decision_date"])
print("Latest IC before decision:",s["latest_ic_strictly_before_decision"])
print("Latest health before decision:",s["latest_health_strictly_before_decision"])
print("Latest lifecycle before decision:",s["latest_lifecycle_strictly_before_decision"])
print("Pre-decision inputs exist:",r["point_in_time_inputs_exist"])
print("[PASS] V1.29 validation PASSED")
