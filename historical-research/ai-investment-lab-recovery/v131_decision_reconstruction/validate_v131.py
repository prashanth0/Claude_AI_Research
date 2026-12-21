import os,sys,pandas as pd
ROOT=os.path.abspath(sys.argv[1]) if len(sys.argv)>1 else os.getcwd()
OUT=os.path.join(ROOT,"outputs","v131_decision_reconstruction")
req=["v131_market_data_asof_decision.csv","v131_lifecycle_inputs_asof_decision.csv","v131_original_logic_trace.csv","v131_reconstruction_summary.csv"]
print("=== V1.31 VALIDATION ===")
for f in req: assert os.path.exists(os.path.join(OUT,f)),f
s=pd.read_csv(os.path.join(OUT,"v131_reconstruction_summary.csv")).iloc[0]
assert str(s["strict_point_in_time"]).lower()=="true"
assert str(s["retuning"]).lower()=="false"
assert str(s["extrapolation"]).lower()=="false"
assert str(s["selection_reconstructed"]).lower()=="false"
print("[PASS] Required outputs present")
print("[PASS] Strict point-in-time / no retuning / no extrapolation")
print("Decision date:",s["decision_date"])
print("Latest lifecycle:",s["latest_lifecycle_before_decision"])
print("Approved universe rows:",int(s["approved_universe_rows"]))
print("Selection reconstructed:",s["selection_reconstructed"])
print("=== V1.31 VALIDATION PASSED ===")
