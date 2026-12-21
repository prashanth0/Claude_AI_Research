from __future__ import annotations
import numpy as np
import pandas as pd

from .research_v103 import HYPOTHESES, cap_weights


def prepare_health(health: pd.DataFrame) -> pd.DataFrame:
    h = health.copy()
    required = {"market", "horizon_days", "hypothesis", "asof_date", "health"}
    missing = required - set(h.columns)
    if missing:
        raise ValueError(f"V1.2 health timeline missing columns: {sorted(missing)}")
    h["asof_date"] = pd.to_datetime(h["asof_date"], errors="coerce")
    h["horizon_days"] = pd.to_numeric(h["horizon_days"], errors="coerce")
    h = h.dropna(subset=["asof_date", "horizon_days", "hypothesis"])
    return h[["market", "horizon_days", "hypothesis", "asof_date", "health"]].rename(
        columns={"asof_date": "date", "health": "health_state"}
    )


def prepare_ic(ic: pd.DataFrame) -> pd.DataFrame:
    x = ic.copy()
    if "date" not in x.columns:
        raise ValueError("V1.1 daily IC must contain a date column.")
    x["date"] = pd.to_datetime(x["date"], errors="coerce")
    x["horizon_days"] = pd.to_numeric(x["horizon_days"], errors="coerce")
    hyp_cols = [c for c in x.columns if str(c).startswith("H") and "_" in str(c)]
    if hyp_cols:
        ids = [c for c in ["date", "n", "market", "horizon_days", "year"] if c in x.columns]
        x = x.melt(id_vars=ids, value_vars=hyp_cols, var_name="hypothesis", value_name="ic")
    elif "hypothesis" not in x.columns:
        raise ValueError("Could not identify hypothesis columns in V1.1 daily IC.")
    return x


def build_lifecycle(health: pd.DataFrame, ic: pd.DataFrame, protocol: dict) -> pd.DataFrame:
    h = prepare_health(health)
    x = prepare_ic(ic)
    x = x[[c for c in ["date", "market", "horizon_days", "hypothesis", "ic"] if c in x.columns]]
    merged = h.merge(x, on=["market", "horizon_days", "hypothesis", "date"], how="left")
    merged = merged.sort_values(["market", "horizon_days", "hypothesis", "date"])

    req = int(protocol["positive_streak_required"])
    weights = protocol["recovery_weight"]
    outputs = []

    for _, g in merged.groupby(["market", "horizon_days", "hypothesis"], sort=False):
        g = g.copy()
        lifecycle, steps = [], []
        streak = 0
        recovering = False
        step = 0

        for _, row in g.iterrows():
            hs = str(row["health_state"])
            icv = row["ic"]
            positive = pd.notna(icv) and float(icv) > 0
            prev = lifecycle[-1] if lifecycle else None

            if hs == "WEAK":
                recovering = False
                streak = 0
                step = 0
                lifecycle.append("WEAK")
                steps.append(0)
                continue

            # Any prospective transition out of WEAK starts a recovery watch.
            # RECOVERING remains distinct until the protocol has observed enough
            # positive IC streaks to complete its recovery schedule.
            if not recovering and prev == "WEAK" and hs in ("WATCH", "HEALTHY"):
                recovering = True
                streak = 1 if positive else 0
                step = 1 if streak >= req else 0
                lifecycle.append("RECOVERING")
                steps.append(step)
                if step >= len(weights):
                    recovering = False
                continue

            if recovering:
                if positive:
                    streak += 1
                else:
                    streak = 0
                if streak >= req:
                    step = min(step + 1, len(weights))
                lifecycle.append("RECOVERING")
                steps.append(step)
                if step >= len(weights):
                    recovering = False
                continue

            lifecycle.append(hs)
            steps.append(0)

        g["lifecycle_state"] = lifecycle
        g["recovery_step"] = steps
        outputs.append(g)

    return pd.concat(outputs, ignore_index=True)


def state_multiplier(state: str, step: int, protocol: dict) -> float:
    if state == "RECOVERING":
        w = protocol["recovery_weight"]
        idx = min(max(int(step), 1), len(w)) - 1
        return float(w[idx])
    return {
        "HEALTHY": 1.00,
        "WATCH": 0.70,
        "WEAK": 0.35,
        "INSUFFICIENT_EVIDENCE": 0.75,
    }.get(state, 0.75)


def latest_states(lifecycle: pd.DataFrame, market: str, horizon: int, asof: pd.Timestamp, protocol: str | None = None) -> dict:
    d = lifecycle[
        (lifecycle.market == market)
        & (lifecycle.horizon_days == horizon)
        & (lifecycle.date < pd.Timestamp(asof))
    ]
    if protocol is not None and "protocol" in d.columns:
        d = d[d.protocol == protocol]
    if d.empty:
        return {h: "INSUFFICIENT_EVIDENCE" for h in HYPOTHESES}
    latest = d.sort_values("date").groupby("hypothesis", as_index=False).tail(1)
    out = dict(zip(latest.hypothesis, latest.lifecycle_state))
    return {h: out.get(h, "INSUFFICIENT_EVIDENCE") for h in HYPOTHESES}


def latest_health_states(health: pd.DataFrame, market: str, horizon: int, asof: pd.Timestamp) -> dict:
    h = prepare_health(health)
    d = h[(h.market == market) & (h.horizon_days == horizon) & (h.date < pd.Timestamp(asof))]
    if d.empty:
        return {x: "INSUFFICIENT_EVIDENCE" for x in HYPOTHESES}
    latest = d.sort_values("date").groupby("hypothesis", as_index=False).tail(1)
    out = dict(zip(latest.hypothesis, latest.health_state))
    return {x: out.get(x, "INSUFFICIENT_EVIDENCE") for x in HYPOTHESES}
