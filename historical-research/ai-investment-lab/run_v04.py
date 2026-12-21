from pathlib import Path
from src.research_v04 import run_v04

ROOT = Path(__file__).resolve().parent

if __name__ == "__main__":
    run_v04(ROOT / "data", ROOT / "outputs")
