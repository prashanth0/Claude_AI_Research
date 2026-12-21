from pathlib import Path
from src.research import run_lab

ROOT=Path(__file__).resolve().parent
if __name__=="__main__":
    run_lab(ROOT/"data", ROOT/"outputs")
