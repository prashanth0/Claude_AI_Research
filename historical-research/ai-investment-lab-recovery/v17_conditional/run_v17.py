
from __future__ import annotations

import ast
import json
import math
import re
from pathlib import Path

import numpy as np
import pandas as pd


# ---------------------------------------------------------------------------
# V1.7 FROZEN EXPERIMENT SPECIFICATION
# ---------------------------------------------------------------------------
# Arms:
#   baseline
#   conditional_balanced
#   conditional_conservative
#   conditional_gate
#
# Frozen gates:
#   conditional_balanced:
#       allow balanced lifecycle intervention when regime != BULL_NORMAL_VOL
#
#   conditional_conservative:
#       allow conservative lifecycle intervention when regime != BULL_NORMAL_VOL
#
#   conditional_gate:
#       allow balanced lifecycle intervention only when:
#           regime != BULL_NORMAL_VOL
#           AND lifecycle_state is WEAK or RECOVERING
#
# Lifecycle states are matched case-insensitively and normalized.
#
# No V1.5 files are modified. V1.7 derives new outputs only.
# ---------------------------------------------------------------------------

ARMS = [
    "baseline",
    "conditional_balanced",
    "conditional_conservative",
    "conditional_gate",
]
LIFECYCLE_PROTOCOL_FOR_ARM = {
    "conditional_balanced": "balanced",
    "conditional_conservative": "conservative",
    "conditional_gate": "balanced",
}
ALLOWED_CONDITIONAL_REGIME = lambda regime: normalize(regime) != "BULL_NORMAL_VOL"
GATE_STATES = {"WEAK", "RECOVERING"}

def normalize(x):
    return re.sub(r"[^A-Z0-9]+", "_", str(x).strip().upper()).strip("_")


def root_from_script():
    # script is expected at <recovery>\v17_conditional\run_v17.py
    return Path(__file__).resolve().parent.parent


def find_existing(root, name):
    candidates = [
        root / "outputs" / name,
        root / "v15_portfolio_final" / "outputs" / name,
    ]
    for p in candidates:
        if p.exists():
            return p
    raise FileNotFoundError(f"Missing required file: {name}")


def parse_listish(x):
    if pd.isna(x):
        return []
    if isinstance(x, list):
        return x
    s = str(x).strip()
    if not s:
        return []
    try:
        v = ast.literal_eval(s)
        if isinstance(v, (list, tuple, set)):
            return list(v)
    except Exception:
        pass
    # fallback for JSON-ish / pipe / comma-separated forms
    s = s.strip("[]()")
    if "|" in s:
        return [z.strip().strip("'\"") for z in s.split("|") if z.strip()]
    if "," in s:
        return [z.strip().strip("'\"") for z in s.split(",") if z.strip()]
    return [s.strip("'\"")]


def load_inputs(root):
    trades_path = find_existing(root, "v15_trades.csv")
    lifecycle_path = find_existing(root, "v15_lifecycle_events.csv")

    trades = pd.read_csv(trades_path)
    lifecycle = pd.read_csv(lifecycle_path)

    required_trade = {
        "date", "selected", "regime", "market", "arm", "horizon_days",
        "cost_bps", "rebalance_days", "transaction_cost"
    }
    missing = required_trade - set(trades.columns)
    if missing:
        raise ValueError(f"v15_trades.csv missing columns: {sorted(missing)}")

    required_lc = {
        "market", "horizon_days", "date", "lifecycle_state", "protocol"
    }
    missing = required_lc - set(lifecycle.columns)
    if missing:
        raise ValueError(
            f"v15_lifecycle_events.csv missing columns: {sorted(missing)}"
        )

    trades["date"] = pd.to_datetime(trades["date"], errors="coerce")
    lifecycle["date"] = pd.to_datetime(lifecycle["date"], errors="coerce")
    trades = trades.dropna(subset=["date"]).copy()
    lifecycle = lifecycle.dropna(subset=["date"]).copy()

    return trades, lifecycle, trades_path, lifecycle_path


def aggregate_lifecycle(lifecycle):
    # Multiple hypotheses can exist for the same portfolio-level date.
    # We do not arbitrarily choose one. We aggregate state information.
    x = lifecycle.copy()
    x["protocol"] = x["protocol"].astype(str).str.strip().str.lower()
    x = x[x["protocol"].isin(["balanced", "conservative", "fast"])].copy()
    x["state_norm"] = x["lifecycle_state"].map(normalize)

    rows = []
    keys = ["market", "horizon_days", "date", "protocol"]
    for key, g in x.groupby(keys, dropna=False):
        states = g["state_norm"].dropna().tolist()
        counts = pd.Series(states).value_counts() if states else pd.Series(dtype=int)
        dominant = counts.index[0] if len(counts) else ""
        state_mix = ";".join(
            f"{k}:{int(v)}" for k, v in counts.items()
        )
        rows.append({
            "market": key[0],
            "horizon_days": int(key[1]),
            "date": key[2],
            "protocol": key[3],
            "lifecycle_records": len(g),
            "lifecycle_state_dominant": dominant,
            "lifecycle_state_mix": state_mix,
            "lifecycle_state_count": len(counts),
            "mean_weight_multiplier": (
                pd.to_numeric(g["weight_multiplier"], errors="coerce").mean()
                if "weight_multiplier" in g else np.nan
            ),
            "mean_ic": (
                pd.to_numeric(g["ic"], errors="coerce").mean()
                if "ic" in g else np.nan
            ),
            "health_states": ";".join(
                f"{k}:{int(v)}"
                for k, v in g["health_state"].map(normalize).value_counts().items()
            ) if "health_state" in g else "",
        })

    return pd.DataFrame(rows)


def load_market_data(root):
    dirs = [
        root / "v10expand" / "data",
        root / "data",
    ]
    data_dir = next((d for d in dirs if d.exists()), None)
    if data_dir is None:
        raise FileNotFoundError("Could not locate v10expand\\data or data")

    files = list(data_dir.glob("*.csv"))
    if not files:
        raise FileNotFoundError(f"No market CSV files found in {data_dir}")

    cache = {}
    for p in files:
        try:
            df = pd.read_csv(p)
        except Exception:
            continue
        cols = {str(c).lower(): c for c in df.columns}
        date_col = cols.get("date")
        close_col = cols.get("close") or cols.get("adj close")
        if not date_col or not close_col:
            continue
        d = pd.DataFrame({
            "date": pd.to_datetime(df[date_col], errors="coerce"),
            "close": pd.to_numeric(df[close_col], errors="coerce"),
        }).dropna()
        if d.empty:
            continue
        d = d.sort_values("date").drop_duplicates("date")
        cache[p.stem.upper()] = d
        cache[p.name.upper()] = d
    return cache, data_dir


def ticker_key(x):
    return re.sub(r"[^A-Z0-9]+", "", str(x).upper())


def build_cache_aliases(cache):
    aliases = {}
    for k, v in cache.items():
        aliases[ticker_key(k)] = v
    return aliases


def portfolio_daily_returns(selected, start, end, aliases):
    tickers = []
    for s in selected:
        key = ticker_key(s)
        if key in aliases:
            tickers.append(key)
    if not tickers:
        return pd.Series(dtype=float)

    series = []
    for key in tickers:
        d = aliases[key]
        x = d[(d["date"] >= start) & (d["date"] <= end)].set_index("date")["close"]
        r = x.pct_change()
        r.name = key
        series.append(r)

    if not series:
        return pd.Series(dtype=float)

    df = pd.concat(series, axis=1, sort=False)
    # Equal weight across stocks with available returns on each day.
    return df.mean(axis=1, skipna=True).dropna()


def next_rebalance_dates(group):
    return group["date"].drop_duplicates().sort_values().tolist()


def regime_gate(regime):
    return normalize(regime) != "BULL_NORMAL_VOL"


def gate_allowed(arm, regime, lifecycle_state):
    if arm == "baseline":
        return False
    if arm in {"conditional_balanced", "conditional_conservative"}:
        return regime_gate(regime)
    if arm == "conditional_gate":
        return (
            regime_gate(regime)
            and normalize(lifecycle_state) in GATE_STATES
        )
    raise ValueError(arm)


def prepare_decisions(trades, lc_agg):
    # Baseline rows are the reference schedule.
    base = trades[trades["arm"].astype(str) == "baseline"].copy()
    base = base.sort_values(["market", "horizon_days", "date"])

    # Original V1.5 intervention rows are the source of the candidate
    # lifecycle-selected stock sets. We use only balanced/conservative.
    candidates = trades[
        trades["arm"].astype(str).isin(
            ["lifecycle_balanced", "lifecycle_conservative"]
        )
    ].copy()

    rows = []
    for _, b in base.iterrows():
        market = b["market"]
        horizon = int(b["horizon_days"])
        date = b["date"]

        next_dates = base[
            (base["market"] == market)
            & (base["horizon_days"] == horizon)
            & (base["date"] > date)
        ]["date"]
        if next_dates.empty:
            continue
        end_date = next_dates.min()

        lc_bal = lc_agg[
            (lc_agg["market"] == market)
            & (lc_agg["horizon_days"] == horizon)
            & (lc_agg["date"] == date)
            & (lc_agg["protocol"] == "balanced")
        ]
        lc_cons = lc_agg[
            (lc_agg["market"] == market)
            & (lc_agg["horizon_days"] == horizon)
            & (lc_agg["date"] == date)
            & (lc_agg["protocol"] == "conservative")
        ]

        cb = candidates[
            (candidates["market"] == market)
            & (candidates["horizon_days"] == horizon)
            & (candidates["date"] == date)
            & (candidates["arm"] == "lifecycle_balanced")
        ]
        cc = candidates[
            (candidates["market"] == market)
            & (candidates["horizon_days"] == horizon)
            & (candidates["date"] == date)
            & (candidates["arm"] == "lifecycle_conservative")
        ]

        regime = str(b["regime"])
        bal_state = (
            lc_bal.iloc[0]["lifecycle_state_dominant"]
            if not lc_bal.empty else ""
        )
        cons_state = (
            lc_cons.iloc[0]["lifecycle_state_dominant"]
            if not lc_cons.empty else ""
        )

        bal_selected = parse_listish(cb.iloc[0]["selected"]) if not cb.empty else []
        cons_selected = parse_listish(cc.iloc[0]["selected"]) if not cc.empty else []
        base_selected = parse_listish(b["selected"])

        rows.append({
            "date": date,
            "end_date": end_date,
            "market": market,
            "horizon_days": horizon,
            "regime": regime,
            "baseline_selected": base_selected,
            "balanced_selected": bal_selected,
            "conservative_selected": cons_selected,
            "balanced_lifecycle_state": bal_state,
            "conservative_lifecycle_state": cons_state,
            "balanced_allowed": gate_allowed("conditional_balanced", regime, bal_state),
            "conservative_allowed": gate_allowed("conditional_conservative", regime, cons_state),
            "gate_allowed": gate_allowed("conditional_gate", regime, bal_state),
            "baseline_transaction_cost": float(pd.to_numeric(
                b.get("transaction_cost", 0), errors="coerce"
            ) or 0),
            "cost_bps": float(pd.to_numeric(b.get("cost_bps", 0), errors="coerce") or 0),
        })
    return pd.DataFrame(rows)


def compute_forward_returns(decisions, aliases):
    out = []
    for _, r in decisions.iterrows():
        base_ret = portfolio_daily_returns(
            r["baseline_selected"], r["date"], r["end_date"], aliases
        )
        bal_ret = portfolio_daily_returns(
            r["balanced_selected"], r["date"], r["end_date"], aliases
        )
        cons_ret = portfolio_daily_returns(
            r["conservative_selected"], r["date"], r["end_date"], aliases
        )

        def compounded(s):
            if s.empty:
                return np.nan
            return float((1.0 + s).prod() - 1.0)

        rb = compounded(base_ret)
        rbal = compounded(bal_ret)
        rcon = compounded(cons_ret)

        rows = [
            ("baseline", rb, False, rb),
            (
                "conditional_balanced",
                rbal if r["balanced_allowed"] else rb,
                bool(r["balanced_allowed"]),
                rb,
            ),
            (
                "conditional_conservative",
                rcon if r["conservative_allowed"] else rb,
                bool(r["conservative_allowed"]),
                rb,
            ),
            (
                "conditional_gate",
                rbal if r["gate_allowed"] else rb,
                bool(r["gate_allowed"]),
                rb,
            ),
        ]

        for arm, intervention_ret, applied, baseline_ret in rows:
            selected = (
                r["baseline_selected"]
                if not applied
                else (
                    r["balanced_selected"]
                    if arm in {"conditional_balanced", "conditional_gate"}
                    else r["conservative_selected"]
                )
            )
            changed = (
                set(map(ticker_key, selected))
                != set(map(ticker_key, r["baseline_selected"]))
            )
            delta = (
                intervention_ret - baseline_ret
                if pd.notna(intervention_ret) and pd.notna(baseline_ret)
                else np.nan
            )
            out.append({
                "date": r["date"],
                "end_date": r["end_date"],
                "market": r["market"],
                "horizon_days": r["horizon_days"],
                "arm": arm,
                "regime": r["regime"],
                "lifecycle_state": (
                    r["balanced_lifecycle_state"]
                    if arm in {"conditional_balanced", "conditional_gate"}
                    else r["conservative_lifecycle_state"]
                ),
                "intervention_allowed": bool(
                    r["balanced_allowed"] if arm in {"conditional_balanced", "conditional_gate"}
                    else r["conservative_allowed"]
                ),
                "intervention_applied": bool(applied),
                "selection_changed": bool(changed),
                "baseline_forward_return": baseline_ret,
                "intervention_forward_return": intervention_ret,
                "forward_delta": delta,
                "selected_count": len(selected),
            })
    return pd.DataFrame(out)


def summarize(detail):
    nonbase = detail[detail["arm"] != "baseline"].copy()

    overall = []
    for arm, g in detail.groupby("arm"):
        d = g[g["arm"] != "baseline"] if arm != "baseline" else g
        overall.append({
            "arm": arm,
            "observations": len(g),
            "intervention_allowed": int(g["intervention_allowed"].sum()),
            "intervention_applied": int(g["intervention_applied"].sum()),
            "selection_changes": int(g["selection_changed"].sum()),
            "selection_change_rate": float(g["selection_changed"].mean()),
            "positive_delta_rate": float((g["forward_delta"] > 0).mean()),
            "mean_forward_delta": float(g["forward_delta"].mean()),
            "median_forward_delta": float(g["forward_delta"].median()),
        })

    by_condition = (
        nonbase.groupby(
            ["arm", "market", "horizon_days", "regime", "lifecycle_state"],
            dropna=False
        )
        .agg(
            observations=("forward_delta", "size"),
            intervention_applied=("intervention_applied", "sum"),
            selection_changes=("selection_changed", "sum"),
            positive_delta_rate=("forward_delta", lambda s: float((s > 0).mean())),
            mean_forward_delta=("forward_delta", "mean"),
            median_forward_delta=("forward_delta", "median"),
        )
        .reset_index()
    )

    regime = (
        nonbase.groupby(["arm", "regime"], dropna=False)
        .agg(
            observations=("forward_delta", "size"),
            intervention_applied=("intervention_applied", "sum"),
            selection_changes=("selection_changed", "sum"),
            positive_delta_rate=("forward_delta", lambda s: float((s > 0).mean())),
            mean_forward_delta=("forward_delta", "mean"),
        )
        .reset_index()
    )

    return pd.DataFrame(overall), by_condition, regime


def portfolio_metrics(detail, aliases):
    rows = []
    for arm in ARMS:
        g = detail[detail["arm"] == arm].sort_values(["market", "horizon_days", "date"])
        for (market, horizon), x in g.groupby(["market", "horizon_days"]):
            if x.empty:
                continue
            returns = []
            for _, r in x.iterrows():
                selected = (
                    r["baseline_selected"] if "baseline_selected" in r
                    else []
                )
                # detail stores only selected_count; reconstructing a full
                # portfolio time series here would duplicate V1.5 mechanics.
                # V1.7 therefore reports decision-level portfolio deltas in
                # this file and leaves full CAGR/Sharpe to the validator.
            rows.append({
                "market": market,
                "horizon_days": horizon,
                "arm": arm,
                "decision_observations": len(x),
                "intervention_applied": int(x["intervention_applied"].sum()),
                "selection_changes": int(x["selection_changed"].sum()),
                "mean_forward_delta": float(x["forward_delta"].mean()),
                "positive_delta_rate": float((x["forward_delta"] > 0).mean()),
            })
    return pd.DataFrame(rows)


def write_gate(detail, out):
    nonbase = detail[detail["arm"] != "baseline"]
    applicable = nonbase[nonbase["intervention_applied"]]
    min_obs = 20

    rows = []
    for arm, g in nonbase.groupby("arm"):
        applied = g[g["intervention_applied"]]
        rows.append({
            "arm": arm,
            "applied_observations": len(applied),
            "minimum_observation_threshold": min_obs,
            "sample_size_gate": bool(len(applied) >= min_obs),
            "mean_forward_delta": float(applied["forward_delta"].mean())
                if len(applied) else np.nan,
            "positive_delta_rate": float((applied["forward_delta"] > 0).mean())
                if len(applied) else np.nan,
            "decision_outcome_gate": bool(
                len(applied) >= min_obs
                and applied["forward_delta"].mean() > 0
            ),
        })
    gate = pd.DataFrame(rows)
    gate.to_csv(out / "v17_gate.csv", index=False)
    return gate


def main():
    root = root_from_script()
    out = root / "outputs" / "v17_conditional"
    out.mkdir(parents=True, exist_ok=True)

    print("=== V1.7 CONDITIONAL LIFECYCLE EXPERIMENT ===")
    print(f"ROOT: {root}")

    trades, lifecycle, trades_path, lifecycle_path = load_inputs(root)
    lc_agg = aggregate_lifecycle(lifecycle)
    decisions = prepare_decisions(trades, lc_agg)

    if decisions.empty:
        raise ValueError("No V1.7 decision rows could be constructed.")

    cache, data_dir = load_market_data(root)
    aliases = build_cache_aliases(cache)
    detail = compute_forward_returns(decisions, aliases)

    if len(detail) != len(decisions) * 4:
        raise ValueError(
            f"Unexpected detail row count: {len(detail)}; "
            f"expected {len(decisions) * 4}"
        )

    overall, by_condition, regime = summarize(detail)
    matrix = portfolio_metrics(detail, aliases)
    gate = write_gate(detail, out)

    decisions_export = decisions.copy()
    for c in [
        "baseline_selected", "balanced_selected", "conservative_selected"
    ]:
        decisions_export[c] = decisions_export[c].map(
            lambda x: json.dumps(x, ensure_ascii=False)
        )

    decisions_export.to_csv(out / "v17_intervention_events.csv", index=False)
    detail.to_csv(out / "v17_decision_outcomes.csv", index=False)
    overall.to_csv(out / "v17_arm_summary.csv", index=False)
    by_condition.to_csv(out / "v17_condition_summary.csv", index=False)
    regime.to_csv(out / "v17_regime_summary.csv", index=False)
    matrix.to_csv(out / "v17_decision_matrix.csv", index=False)

    spec = {
        "version": "V1.7",
        "arms": ARMS,
        "rules": {
            "conditional_balanced": "regime != BULL_NORMAL_VOL",
            "conditional_conservative": "regime != BULL_NORMAL_VOL",
            "conditional_gate": (
                "regime != BULL_NORMAL_VOL AND "
                "lifecycle_state in {WEAK, RECOVERING}"
            ),
        },
        "minimum_observation_threshold": 20,
        "source_trades": str(trades_path),
        "source_lifecycle": str(lifecycle_path),
        "data_directory": str(data_dir),
    }
    (out / "v17_frozen_spec.json").write_text(
        json.dumps(spec, indent=2), encoding="utf-8"
    )

    print(f"Decision rows: {len(decisions)}")
    print(f"V1.7 detail rows: {len(detail)}")
    print(
        "Intervention-applied rows: "
        f"{int(detail[detail.arm != 'baseline']['intervention_applied'].sum())}"
    )
    print(f"OUTPUTS: {out}")
    print("V1.7 conditional experiment completed.")
    print(
        "NOTE: This package preserves V1.5 source artifacts and produces "
        "new V1.7 outputs only."
    )


if __name__ == "__main__":
    main()
