from pathlib import Path
for p in ["run_v10_expand.py", "src/universe_expander.py", "src/__init__.py"]:
    if not Path(p).exists(): raise SystemExit(f"MISSING: {p}")
    compile(Path(p).read_text(encoding="utf-8"), p, "exec")
print("OK: run_v10_expand.py")
print("OK: src\\universe_expander.py")
print("OK: src\\__init__.py")
print("V1.0 universe expansion validation passed.")
