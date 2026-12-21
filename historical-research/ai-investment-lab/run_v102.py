from pathlib import Path
from src.universe_quality_gate import run_quality_gate

if __name__ == '__main__':
    raise SystemExit(run_quality_gate(Path('.')))
