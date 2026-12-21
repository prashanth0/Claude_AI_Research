
from pathlib import Path
import ast

for p in [Path("run_v08.py"), Path("src/features.py"), Path("src/research_v08.py")]:
    ast.parse(p.read_text())
    print("OK:", p)
print("V0.8 source syntax validation passed.")
