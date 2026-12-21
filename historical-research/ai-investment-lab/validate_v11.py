from pathlib import Path
import py_compile
files = [Path('run_v11.py'), Path('src/signal_forensics.py')]
for p in files:
    py_compile.compile(str(p), doraise=True)
print('OK: V1.1 Signal Forensics Python validation passed.')
