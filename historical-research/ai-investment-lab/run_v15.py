from pathlib import Path
import pandas as pd
from src.lifecycle import build_lifecycle, multiplier
from config_v15 import RECOVERY_PROTOCOLS

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "outputs"
OUT.mkdir(exist_ok=True)

def find_input(filename):
    for p in [OUT/filename, ROOT/filename]:
        if p.exists():
            return p
    return None

def find_health_timeline():
    candidates = [OUT/"v12_hypothesis_health_timeline.csv", ROOT/"v12_hypothesis_health_timeline.csv"]
    for p in candidates:
        if p.exists():
            cols = set(pd.read_csv(p, nrows=1).columns)
            if {"market","horizon_days","hypothesis","asof_date","health"}.issubset(cols):
                return p
    return None

def main():
    ic_path = find_input("v11_daily_ic.csv")
    health_path = find_health_timeline()

    if ic_path is None or health_path is None:
        print("ERROR: V1.5 input gate failed.")
        print("Required:")
        print("  outputs\\v11_daily_ic.csv")
        print("  outputs\\v12_hypothesis_health_timeline.csv")
        return

    ic = pd.read_csv(ic_path)
    health = pd.read_csv(health_path)

    required_h = {"market","horizon_days","hypothesis","asof_date","health"}
    missing = required_h - set(health.columns)
    if missing:
        raise ValueError(f"V1.2 health timeline missing columns: {sorted(missing)}")

    required_ic = {"date"}
    if not required_ic.issubset(ic.columns):
        raise ValueError("V1.1 daily IC must contain a date column.")

    all_rows = []
    event_rows = []

    for name, protocol in RECOVERY_PROTOCOLS.items():
        life = build_lifecycle(health, ic, protocol)
        life["protocol"] = name
        life["weight_multiplier"] = [
            multiplier(s, st, protocol)
            for s, st in zip(life["lifecycle_state"], life["recovery_step"])
        ]
        all_rows.append(life)

        e = life.sort_values(["market","horizon_days","hypothesis","date"]).copy()
        e["previous_lifecycle_state"] = e.groupby(
            ["market","horizon_days","hypothesis"]
        )["lifecycle_state"].shift(1)
        e = e[
            e["previous_lifecycle_state"].notna() &
            (e["previous_lifecycle_state"] != e["lifecycle_state"])
        ].copy()
        event_rows.append(e)

    lifecycle = pd.concat(all_rows, ignore_index=True)
    events = pd.concat(event_rows, ignore_index=True)

    summary = (
        lifecycle.groupby(
            ["protocol","market","horizon_days","lifecycle_state"],
            dropna=False
        ).agg(
            observations=("date","size"),
            mean_ic=("ic","mean"),
            positive_ic_share=("ic", lambda s: float((s.dropna()>0).mean()) if s.notna().any() else float("nan")),
            mean_weight_multiplier=("weight_multiplier","mean"),
        ).reset_index()
    )

    comparison = (
        summary.groupby(["protocol","market","horizon_days"], as_index=False)
        .agg(
            observations=("observations","sum"),
            mean_ic=("mean_ic","mean"),
            mean_weight_multiplier=("mean_weight_multiplier","mean")
        )
    )
    comparison["experiment_note"] = "Lifecycle diagnostic; frozen baseline unchanged."

    summary.to_csv(OUT/"v15_recovery_performance.csv", index=False)
    events.to_csv(OUT/"v15_lifecycle_events.csv", index=False)
    comparison.to_csv(OUT/"v15_arm_comparison.csv", index=False)
    comparison.to_csv(OUT/"v15_walkforward.csv", index=False)

    print("V1.5 lifecycle experiment complete.")
    print("Created:")
    print(" - v15_arm_comparison.csv")
    print(" - v15_walkforward.csv")
    print(" - v15_recovery_performance.csv")
    print(" - v15_lifecycle_events.csv")

if __name__ == "__main__":
    main()
