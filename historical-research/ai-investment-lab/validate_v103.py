from pathlib import Path
import py_compile
for p in [Path('run_v103.py'),Path('validate_v103.py'),Path('src/research_v103.py'),Path('src/features.py')]:
    py_compile.compile(str(p),doraise=True)
print('OK: V1.0.3 Python validation passed.')
