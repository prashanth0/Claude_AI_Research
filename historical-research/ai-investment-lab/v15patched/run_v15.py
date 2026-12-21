from pathlib import Path
import sys

# Always run the V1.5 runner from the directory containing this file.
# This prevents an accidental import/execution of an older V1.5 script elsewhere.
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.portfolio_v15 import run_v15

if __name__ == "__main__":
    run_v15(ROOT)
