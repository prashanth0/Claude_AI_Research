from pathlib import Path
import ast
files=['run_v14.py','validate_v14.py','src/recovery_study.py']
for f in files:
    ast.parse(Path(f).read_text(encoding='utf-8'))
print('OK: V1.4 Health Timing & Recovery Study Python validation passed.')
