from pathlib import Path
import py_compile

files = [Path('run_v12.py'), Path('src/hypothesis_health.py')]
for p in files:
    py_compile.compile(str(p), doraise=True)
print('OK: V1.2 Hypothesis Health & Falsification Gate Python validation passed.')
