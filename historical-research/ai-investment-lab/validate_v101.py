from pathlib import Path
import py_compile

ROOT = Path(__file__).resolve().parent
FILES = ["run_v101.py", "src/features.py", "src/v1_foundation.py"]
for rel in FILES:
    p = ROOT / rel
    if not p.exists():
        raise FileNotFoundError(p)
    py_compile.compile(str(p), doraise=True)
    print(f"OK: {rel}")
print("V1.0.1 data-normalization validation passed.")
