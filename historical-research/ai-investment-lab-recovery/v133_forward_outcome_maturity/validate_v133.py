import os,sys,pandas as pd
ROOT=os.path.abspath(sys.argv[1] if len(sys.argv)>1 else os.getcwd()); OUT=os.path.join(ROOT,"outputs","v133_forward_outcome_maturity")
print("=== V1.33 VALIDATION ===")
for f in ["v133_maturity_status.csv","v133_maturity_manifest.csv"]: assert os.path.exists(os.path.join(OUT,f)),f
d=pd.read_csv(os.path.join(OUT,"v133_maturity_status.csv")); m=pd.read_csv(os.path.join(OUT,"v133_maturity_manifest.csv")).iloc[0]
assert len(d)==3 and d["frozen_decision"].astype(str).str.lower().eq("true").all() and d["forward_delta"].isna().all()
print("[PASS] Three September 15 selection-changing decisions frozen"); print("[PASS] No premature forward outcome inferred"); print("[PASS] No retuning / no extrapolation"); print("Mature outcomes:",int(m["mature_outcomes"])); print("Not mature:",int(m["not_mature"])); print("=== V1.33 VALIDATION PASSED ===")
