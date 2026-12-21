from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "outputs"

def main():
    required = ["v11_daily_ic.csv", "v12_hypothesis_health_timeline.csv", "v10_approved_universe.csv"]
    missing = [x for x in required if not (OUT / x).exists()]
    if missing:
        raise SystemExit("V1.5 input gate failed: missing " + ", ".join(missing))
    for f, cols in {
        "v11_daily_ic.csv": {"date", "market", "horizon_days"},
        "v12_hypothesis_health_timeline.csv": {"market", "horizon_days", "hypothesis", "asof_date", "health"},
        "v10_approved_universe.csv": {"market", "ticker"},
    }.items():
        got = set(pd.read_csv(OUT / f, nrows=1).columns)
        miss = cols - got
        if miss:
            raise SystemExit(f"{f} missing columns: {sorted(miss)}")
    print("V1.5 validation passed: required inputs and schemas are present.")
    print("Runner:", (ROOT / "run_v15.py").resolve())
    print("Project root expected:", ROOT)

if __name__ == "__main__":
    main()
