from pathlib import Path
import ast

files = [
    Path("run_v091.py"),
    Path("src") / "features.py",
    Path("src") / "research_v09.py",
]
for p in files:
    ast.parse(p.read_text(encoding="utf-8"))
    print(f"OK: {p}")
print("V0.9.1 syntax validation passed.")
