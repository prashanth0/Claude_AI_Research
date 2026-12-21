
from pathlib import Path
import argparse
import pandas as pd
import numpy as np

REQUIRED_ARMS = {
    "baseline", "health_aware",
    "lifecycle_conservative", "lifecycle_balanced", "lifecycle_fast"
}

def exact(root, name):
    candidates = [
        root / "outputs" / name,
        root / "v15_portfolio_final" / "outputs" / name,
    ]
    for p in candidates:
        if p.exists():
            return p
    return None

def main(root):
    root = Path(root).resolve()
    print("=== V1.5 DECISION IMPACT AUDIT (DETERMINISTIC BUILD) ===")
    print(f"ROOT: {root}")

    arm_path = exact(root, "v15_arm_comparison.csv")
    wf_path = exact(root, "v15_walkforward.csv")
    lifecycle_path = exact(root, "v15_lifecycle_events.csv")

    print(f"ARM COMPARISON: {arm_path}")
    print(f"LIFECYCLE LOG: {lifecycle_path}")
    print(f"WALK-FORWARD: {wf_path}")

    if not all([arm_path, wf_path, lifecycle_path]):
        raise FileNotFoundError(
            "Missing one or more exact V1.5 outputs. Required: "
            "v15_arm_comparison.csv, v15_walkforward.csv, v15_lifecycle_events.csv"
        )

    a = pd.read_csv(arm_path)
    w = pd.read_csv(wf_path)
    l = pd.read_csv(lifecycle_path)

    # Validate exact V1.5 arm matrix.
    if len(a) != 30:
        raise ValueError(f"Expected 30 V1.5 arm rows, found {len(a)}")
    if set(a["arm"].astype(str)) != REQUIRED_ARMS:
        raise ValueError(f"Unexpected arms: {sorted(a['arm'].astype(str).unique())}")

    # Validate lifecycle schema confirmed by the user's actual output.
    required_lifecycle = {
        "market","horizon_days","hypothesis","date","health_state","ic",
        "lifecycle_state","recovery_step","protocol","weight_multiplier"
    }
    missing = required_lifecycle - set(l.columns)
    if missing:
        raise ValueError(f"Lifecycle log missing columns: {sorted(missing)}")

    # Validate walk-forward matrix.
    if len(w) != 120:
        raise ValueError(f"Expected 120 V1.5 walk-forward rows, found {len(w)}")
    if set(w["arm"].astype(str)) != REQUIRED_ARMS:
        raise ValueError(f"Unexpected walk-forward arms: {sorted(w['arm'].astype(str).unique())}")

    # Lifecycle intervention statistics.
    # "Intervention" means multiplier differs from the neutral 1.0 weight.
    l["intervention"] = ~np.isclose(pd.to_numeric(l["weight_multiplier"], errors="coerce"), 1.0)
    l["date"] = pd.to_datetime(l["date"], errors="coerce")

    group_cols = ["market", "horizon_days", "protocol"]
    rows = []
    for keys, g in l.groupby(group_cols, dropna=False):
        market, horizon, protocol = keys
        rows.append({
            "market": market,
            "horizon_days": int(horizon),
            "protocol": protocol,
            "rows": len(g),
            "intervention_rate": g["intervention"].mean(),
            "mean_weight_multiplier": g["weight_multiplier"].mean(),
            "median_weight_multiplier": g["weight_multiplier"].median(),
            "min_weight_multiplier": g["weight_multiplier"].min(),
            "max_weight_multiplier": g["weight_multiplier"].max(),
            "healthy_share": (g["lifecycle_state"] == "HEALTHY").mean(),
            "watch_share": (g["lifecycle_state"] == "WATCH").mean(),
            "weak_share": (g["lifecycle_state"] == "WEAK").mean(),
            "recovering_share": (g["lifecycle_state"] == "RECOVERING").mean(),
            "insufficient_share": (g["lifecycle_state"] == "INSUFFICIENT_EVIDENCE").mean(),
            "mean_ic": pd.to_numeric(g["ic"], errors="coerce").mean(),
        })
    summary = pd.DataFrame(rows)

    # Portfolio performance deltas versus baseline for each lifecycle arm.
    metric_cols = ["total_return","cagr","annualized_volatility","sharpe","max_drawdown"]
    perf_rows = []
    for (market, horizon), g in a.groupby(["market","horizon_days"]):
        base = g[g["arm"] == "baseline"].iloc[0]
        for _, r in g[g["arm"] != "baseline"].iterrows():
            out = {
                "market": market,
                "horizon_days": int(horizon),
                "arm": r["arm"],
            }
            for m in metric_cols:
                out[m] = r[m]
                out[f"baseline_{m}"] = base[m]
                out[f"delta_{m}"] = r[m] - base[m]
            perf_rows.append(out)
    performance = pd.DataFrame(perf_rows)

    # Walk-forward deltas vs baseline, preserving year.
    wf_rows = []
    for keys, g in w.groupby(["market","horizon_days","year"]):
        market, horizon, year = keys
        base = g[g["arm"] == "baseline"].iloc[0]
        for _, r in g[g["arm"] != "baseline"].iterrows():
            out = {"market": market, "horizon_days": int(horizon),
                   "year": int(year), "arm": r["arm"]}
            for m in metric_cols:
                out[m] = r[m]
                out[f"baseline_{m}"] = base[m]
                out[f"delta_{m}"] = r[m] - base[m]
            wf_rows.append(out)
    walkforward = pd.DataFrame(wf_rows)

    # Gate: this audit can assess lifecycle intervention and performance,
    # but cannot infer stock-selection changes because the lifecycle log has
    # no selected-stock sets.
    gate = pd.DataFrame([{
        "arm_matrix_valid": True,
        "lifecycle_schema_valid": True,
        "walkforward_matrix_valid": True,
        "selection_change_rate_available": False,
        "selection_change_reason": "v15_lifecycle_events.csv contains lifecycle state/multiplier records but no selected-stock sets",
        "audit_status": "PASS_WITH_SELECTION_LIMITATION"
    }])

    outdir = root / "outputs"
    outdir.mkdir(parents=True, exist_ok=True)
    summary.to_csv(outdir / "v15_decision_impact_summary.csv", index=False)
    performance.to_csv(outdir / "v15_decision_impact_performance.csv", index=False)
    walkforward.to_csv(outdir / "v15_decision_impact_walkforward.csv", index=False)
    l.to_csv(outdir / "v15_decision_impact_detail.csv", index=False)
    gate.to_csv(outdir / "v15_decision_impact_gate.csv", index=False)

    print(f"[PASS] Arm matrix: {len(a)} rows / 5 arms")
    print(f"[PASS] Lifecycle log: {len(l):,} rows")
    print(f"[PASS] Walk-forward: {len(w)} rows")
    print("[PASS] Intervention and performance audit written.")
    print("[NOTE] Stock-selection change rate is NOT inferred; selected-stock sets were not recorded by V1.5.")
    print(f"OUTPUTS: {outdir}")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    main(Path(ap.parse_args().root))
