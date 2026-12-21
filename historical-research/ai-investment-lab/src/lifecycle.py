from __future__ import annotations
import pandas as pd
import numpy as np

def prepare_inputs(health: pd.DataFrame, ic: pd.DataFrame):
    h = health.copy()
    # Actual V1.2 schema uses asof_date + health.
    if "asof_date" not in h.columns:
        raise ValueError("V1.2 health timeline must contain 'asof_date'.")
    if "health" not in h.columns:
        raise ValueError("V1.2 health timeline must contain 'health'.")
    h["asof_date"] = pd.to_datetime(h["asof_date"], errors="coerce")
    h = h.rename(columns={"asof_date":"date","health":"health_state"})
    h = h[["market","horizon_days","hypothesis","date","health_state"]].copy()

    x = ic.copy()
    if "date" not in x.columns:
        raise ValueError("V1.1 daily IC must contain 'date'.")
    x["date"] = pd.to_datetime(x["date"], errors="coerce")
    # V1.1 daily IC is wide by hypothesis: H01_* ... H08_*.
    # Keep market/horizon as identifiers and melt the actual hypothesis columns.
    hypothesis_cols = [c for c in x.columns if str(c).startswith("H") and "_" in str(c)]
    if hypothesis_cols:
        id_vars = [c for c in ["date", "n", "market", "horizon_days", "year"] if c in x.columns]
        x = x.melt(id_vars=id_vars, value_vars=hypothesis_cols,
                   var_name="hypothesis", value_name="ic")
    elif "hypothesis" not in x.columns:
        raise ValueError("Could not identify hypothesis columns in V1.1 daily IC. Expected H01_* ... H08_* columns.")
    return h, x

def build_lifecycle(health, ic, protocol):
    h, x = prepare_inputs(health, ic)

    # Convert V1.1 daily IC to long hypothesis/horizon observations.
    if "hypothesis" not in x.columns:
        raise ValueError("Could not identify hypothesis columns in V1.1 daily IC.")
    if "horizon_days" not in x.columns:
        raise ValueError("Could not identify horizon_days in V1.1 daily IC.")
    x["horizon_days"] = pd.to_numeric(x["horizon_days"], errors="coerce")
    x = x.dropna(subset=["date","horizon_days","hypothesis"])
    x = x[["date","horizon_days","hypothesis","ic"]].copy()

    # V1.1 daily IC is market-specific in its source layout; if market is absent,
    # use the health market independently by joining where possible.
    if "market" in x.columns:
        merged = h.merge(x, on=["market","horizon_days","hypothesis","date"], how="left")
    else:
        merged = h.merge(x, on=["horizon_days","hypothesis","date"], how="left")

    merged = merged.sort_values(["market","horizon_days","hypothesis","date"])
    outputs = []

    req = int(protocol["positive_streak_required"])
    weights = protocol["recovery_weight"]

    for _, g in merged.groupby(["market","horizon_days","hypothesis"], sort=False):
        g = g.copy()
        lifecycle = []
        steps = []
        streak = 0
        recovering = False
        step = 0

        for _, row in g.iterrows():
            health_state = str(row["health_state"])
            icv = row.get("ic", np.nan)

            if health_state == "WEAK":
                recovering = False
                streak = 0
                step = 0
                lifecycle.append("WEAK")
                steps.append(0)
                continue

            if recovering:
                if pd.notna(icv) and float(icv) > 0:
                    streak += 1
                else:
                    streak = 0

                if streak >= req:
                    step = min(step + 1, len(weights))
                    lifecycle.append("RECOVERING")
                    steps.append(step)
                    if step >= len(weights):
                        recovering = False
                else:
                    lifecycle.append("RECOVERING")
                    steps.append(step)
                continue

            # A transition out of WEAK starts the recovery watch.
            prev = lifecycle[-1] if lifecycle else None
            if prev == "WEAK" and health_state in ("WATCH","HEALTHY"):
                recovering = True
                streak = 1 if pd.notna(icv) and float(icv) > 0 else 0
                if streak >= req:
                    step = 1
                    lifecycle.append("RECOVERING")
                    steps.append(step)
                else:
                    lifecycle.append("WATCH")
                    steps.append(0)
                continue

            lifecycle.append(health_state)
            steps.append(0)

        g["lifecycle_state"] = lifecycle
        g["recovery_step"] = steps
        outputs.append(g)

    return pd.concat(outputs, ignore_index=True)

def multiplier(state, step, protocol):
    if state == "RECOVERING":
        w = protocol["recovery_weight"]
        return float(w[min(max(int(step),1),len(w))-1])
    return {
        "HEALTHY": 1.00,
        "WATCH": 0.70,
        "WEAK": 0.35,
        "INSUFFICIENT_EVIDENCE": 0.75,
    }.get(state, 0.75)
