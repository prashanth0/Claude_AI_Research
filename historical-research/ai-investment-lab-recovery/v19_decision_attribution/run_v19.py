
from __future__ import annotations

import json
import re
import ast
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parent.parent
INPUT_DIR = ROOT / "outputs" / "v18_conditional_gate"
OUT = ROOT / "outputs" / "v19_decision_attribution"


def key(x):
    return re.sub(r"[^A-Z0-9]+", "", str(x).upper())


def parse_selected(x):
    if pd.isna(x):
        return []
    if isinstance(x, list):
        return x
    s = str(x).strip()
    try:
        v = ast.literal_eval(s)
        if isinstance(v, (list, tuple, set)):
            return list(v)
    except Exception:
        pass
    s = s.strip("[]()")
    if "|" in s:
        return [z.strip().strip("'\"") for z in s.split("|") if z.strip()]
    if "," in s:
        return [z.strip().strip("'\"") for z in s.split(",") if z.strip()]
    return [s.strip("'\"")] if s else []


def load():
    events = pd.read_csv(INPUT_DIR / "v18_intervention_events.csv")
    outcomes = pd.read_csv(INPUT_DIR / "v18_trades.csv")

    events["date"] = pd.to_datetime(events["date"], errors="coerce")
    events["end_date"] = pd.to_datetime(events["end_date"], errors="coerce")

    for c in ["baseline_selected", "balanced_selected", "gate_selected"]:
        events[c] = events[c].map(parse_selected)

    outcomes["date"] = pd.to_datetime(outcomes["date"], errors="coerce")

    return events, outcomes


def main():
    OUT.mkdir(parents=True, exist_ok=True)

    events, outcomes = load()

    # Only actual gate interventions that changed the selected-stock set.
    changed = events[
        (events["gate_allowed"] == True)
        & (
            events["gate_selected"].map(lambda x: set(map(key, x)))
            != events["baseline_selected"].map(lambda x: set(map(key, x)))
        )
    ].copy()

    if len(changed) != 13:
        raise ValueError(
            f"Expected 13 actual V1.8 selection-changing gate decisions, "
            f"found {len(changed)}."
        )

    # Normalize set operations while retaining display tickers.
    records = []
    for _, r in changed.iterrows():
        base = {key(x): str(x) for x in r["baseline_selected"]}
        gate = {key(x): str(x) for x in r["gate_selected"]}

        added_keys = sorted(set(gate) - set(base))
        removed_keys = sorted(set(base) - set(gate))

        records.append({
            "date": r["date"],
            "end_date": r["end_date"],
            "market": r["market"],
            "horizon_days": int(r["horizon_days"]),
            "regime": r["regime"],
            "lifecycle_state": r["lifecycle_state"],
            "baseline_count": len(base),
            "gate_count": len(gate),
            "added_count": len(added_keys),
            "removed_count": len(removed_keys),
            "added_stocks": "|".join(gate[k] for k in added_keys),
            "removed_stocks": "|".join(base[k] for k in removed_keys),
            "selection_change_fraction": (
                len(set(gate) ^ set(base)) / max(len(base), 1)
            ),
        })

    detail = pd.DataFrame(records)

    # Attach V1.8 gate decision outcome.
    # v18_trades contains one row per arm/decision and records transaction cost.
    gate_trades = outcomes[
        outcomes["arm"].astype(str) == "conditional_gate"
    ].copy()

    keep = [
        "date", "market", "horizon_days", "regime", "lifecycle_state",
        "intervention_allowed", "selection_changed", "turnover",
        "transaction_cost"
    ]
    keep = [c for c in keep if c in gate_trades.columns]

    gate_trades = gate_trades[keep].drop_duplicates(
        ["date", "market", "horizon_days"]
    )

    detail = detail.merge(
        gate_trades,
        on=["date", "market", "horizon_days"],
        how="left",
        suffixes=("", "_trade")
    )

    # V1.8 intentionally did not export a per-decision forward_delta file.
    # The same 13 gate decisions were already audited in V1.7, where the
    # per-decision forward outcome was recorded. Reuse that audit rather than
    # inventing or reconstructing a new return calculation.
    decision_path = ROOT / "outputs" / "v17_conditional" / "v17_decision_outcomes.csv"
    if not decision_path.exists():
        raise FileNotFoundError(
            "V1.7 per-decision outcome file is required: "
            "outputs\\v17_conditional\\v17_decision_outcomes.csv"
        )

    d = pd.read_csv(decision_path)
    d["date"] = pd.to_datetime(d["date"], errors="coerce")
    d = d[d["arm"].astype(str) == "conditional_gate"].copy()

    dcols = [
        "date", "market", "horizon_days",
        "baseline_forward_return",
        "intervention_forward_return",
        "forward_delta",
        "intervention_applied",
        "selection_changed",
    ]
    missing = [c for c in dcols if c not in d.columns]
    if missing:
        raise ValueError(
            "V1.7 decision outcome file is missing required columns: "
            + ", ".join(missing)
        )

    d = d[dcols].drop_duplicates(["date", "market", "horizon_days"])

    detail = detail.merge(
        d,
        on=["date", "market", "horizon_days"],
        how="left",
        suffixes=("", "_outcome")
    )

    if detail["forward_delta"].isna().any():
        missing_rows = int(detail["forward_delta"].isna().sum())
        raise ValueError(
            f"Could not attach V1.7 forward_delta to {missing_rows} "
            "of the 13 V1.8 selection-changing decisions."
        )

    # Attribution summary by added/removed stock.
    stock_rows = []
    for _, r in detail.iterrows():
        delta = r.get("forward_delta", np.nan)
        for direction, field in [
            ("added", "added_stocks"),
            ("removed", "removed_stocks"),
        ]:
            vals = [
                x for x in str(r[field]).split("|")
                if x and x.lower() != "nan"
            ]
            for ticker in vals:
                stock_rows.append({
                    "date": r["date"],
                    "market": r["market"],
                    "horizon_days": r["horizon_days"],
                    "regime": r["regime"],
                    "lifecycle_state": r["lifecycle_state"],
                    "direction": direction,
                    "ticker": ticker,
                    "decision_forward_delta": delta,
                })

    stock_attribution = pd.DataFrame(stock_rows)

    if not stock_attribution.empty:
        stock_summary = (
            stock_attribution
            .groupby(["direction", "ticker"], dropna=False)
            .agg(
                appearances=("ticker", "size"),
                mean_decision_delta=("decision_forward_delta", "mean"),
                median_decision_delta=("decision_forward_delta", "median"),
                positive_decision_rate=(
                    "decision_forward_delta",
                    lambda s: float((s > 0).mean())
                ),
            )
            .reset_index()
            .sort_values(["direction", "appearances"], ascending=[True, False])
        )
    else:
        stock_summary = pd.DataFrame()

    # Condition summary for the 13 decisions only.
    condition_summary = (
        detail.groupby(
            ["market", "horizon_days", "regime", "lifecycle_state"],
            dropna=False
        )
        .agg(
            decisions=("date", "size"),
            mean_forward_delta=("forward_delta", "mean"),
            median_forward_delta=("forward_delta", "median"),
            positive_delta_rate=(
                "forward_delta",
                lambda s: float((s > 0).mean())
            ),
            mean_added_count=("added_count", "mean"),
            mean_removed_count=("removed_count", "mean"),
        )
        .reset_index()
    )

    headline = pd.DataFrame([{
        "selection_changing_decisions": len(detail),
        "positive_decision_count": int((detail["forward_delta"] > 0).sum()),
        "negative_decision_count": int((detail["forward_delta"] < 0).sum()),
        "zero_decision_count": int((detail["forward_delta"] == 0).sum()),
        "positive_decision_rate": float((detail["forward_delta"] > 0).mean()),
        "mean_forward_delta": float(detail["forward_delta"].mean()),
        "median_forward_delta": float(detail["forward_delta"].median()),
        "mean_added_count": float(detail["added_count"].mean()),
        "mean_removed_count": float(detail["removed_count"].mean()),
    }])

    detail.to_csv(OUT / "v19_selection_change_detail.csv", index=False)
    stock_attribution.to_csv(OUT / "v19_stock_attribution.csv", index=False)
    stock_summary.to_csv(OUT / "v19_stock_attribution_summary.csv", index=False)
    condition_summary.to_csv(OUT / "v19_condition_summary.csv", index=False)
    headline.to_csv(OUT / "v19_headline.csv", index=False)

    spec = {
        "version": "V1.9",
        "purpose": "Audit the 13 V1.8 conditional-gate decisions that changed stock selection.",
        "source": (
            "V1.8 selection-change events plus the existing V1.7 "
            "per-decision forward outcomes; no portfolio rerun."
        ),
        "expected_selection_changing_decisions": 13,
        "outputs": [
            "v19_selection_change_detail.csv",
            "v19_stock_attribution.csv",
            "v19_stock_attribution_summary.csv",
            "v19_condition_summary.csv",
            "v19_headline.csv",
            "v19_frozen_spec.json",
        ],
    }
    (OUT / "v19_frozen_spec.json").write_text(
        json.dumps(spec, indent=2), encoding="utf-8"
    )

    print("=== V1.9 DECISION ATTRIBUTION AUDIT ===")
    print(f"ROOT: {ROOT}")
    print(f"V1.8 selection-changing gate decisions: {len(detail)}")
    print(f"Positive decisions: {int((detail['forward_delta'] > 0).sum())}")
    print(f"Mean forward delta: {detail['forward_delta'].mean():.6f}")
    print(f"Mean stocks added: {detail['added_count'].mean():.2f}")
    print(f"Mean stocks removed: {detail['removed_count'].mean():.2f}")
    print(f"OUTPUTS: {OUT}")
    print("V1.9 decision attribution audit completed.")


if __name__ == "__main__":
    main()
