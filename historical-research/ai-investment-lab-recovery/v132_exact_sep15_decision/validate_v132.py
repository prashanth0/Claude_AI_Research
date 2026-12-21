import os,sys,pandas as pd
ROOT=os.path.abspath(sys.argv[1]) if len(sys.argv)>1 else os.getcwd()
OUT=os.path.join(ROOT,"outputs","v132_exact_sep15_decision")
req=["v132_sep15_decision.csv","v132_sep15_decision_summary.csv","v132_validation_manifest.csv"]
print("=== V1.32 VALIDATION ===")
for f in req: assert os.path.exists(os.path.join(OUT,f)),f
d=pd.read_csv(os.path.join(OUT,"v132_sep15_decision.csv"))
m=pd.read_csv(os.path.join(OUT,"v132_validation_manifest.csv")).iloc[0]
assert len(d)==6
assert d["market"].nunique()==2
assert sorted(d["horizon_days"].unique().tolist())==[20,40,60]
assert d["decision_date"].eq("2026-09-15").all()
assert d["strict_point_in_time"].astype(str).str.lower().eq("true").all()
assert d["retuning"].astype(str).str.lower().eq("false").all()
assert d["extrapolation"].astype(str).str.lower().eq("false").all()
print("[PASS] Six exact market/horizon decision rows")
print("[PASS] Frozen point-in-time constraints verified")
print("Gate allowed:",int(m["gate_allowed_count"]),"/",int(m["rows"]))
print("Selection changes:",int(m["selection_change_count"]),"/",int(m["rows"]))
print("Mature forward outcomes:",int(m["forward_outcomes_matured"]),"/",int(m["rows"]))
print("=== V1.32 VALIDATION PASSED ===")
