from pathlib import Path
import py_compile

required = [
    Path("run_v10.py"),
    Path("validate_v10.py"),
    Path("src/features.py"),
    Path("src/research_v091_baseline.py"),
    Path("src/v1_foundation.py"),
]
for p in required:
    if not p.exists():
        raise FileNotFoundError(p)
    py_compile.compile(str(p), doraise=True)
    print(f"OK: {p}")
print("V1.0 syntax validation passed.")
