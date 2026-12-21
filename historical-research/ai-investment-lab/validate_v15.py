from pathlib import Path
import ast, sys, pandas as pd

ROOT = Path(__file__).resolve().parent
required = ["README.md","config_v15.py","run_v15.py","src/lifecycle.py"]
missing = [x for x in required if not (ROOT/x).exists()]
if missing:
    print("ERROR: Missing files:", missing)
    sys.exit(1)

for p in [ROOT/"config_v15.py", ROOT/"run_v15.py", ROOT/"src/lifecycle.py"]:
    try:
        ast.parse(p.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"ERROR: Syntax failure in {p}: {e}")
        sys.exit(1)

print("OK: V1.5 Python validation passed.")
