from pathlib import Path
import py_compile

ROOT = Path(__file__).resolve().parent
FILES = ['run_v102.py', 'src/universe_quality_gate.py', 'src/__init__.py']
for rel in FILES:
    p = ROOT / rel
    if not p.exists():
        raise FileNotFoundError(p)
    py_compile.compile(str(p), doraise=True)
    print(f'OK: {rel}')
print('V1.0.2 Universe Quality Gate validation passed.')
