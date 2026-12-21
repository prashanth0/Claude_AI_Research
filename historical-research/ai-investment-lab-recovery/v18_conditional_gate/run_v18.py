
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd


ARMS = ["baseline", "conditional_gate"]


def norm(x):
    return re.sub(r"[^A-Z0-9]+", "_", str(x).strip().upper()).strip("_")


def root_from_script():
    return Path(__file__).resolve().parent.parent


def find_file(root, name):
    candidates = [
        root / "outputs" / name,
        root / "v15_portfolio_final" / "outputs" / name,
    ]
    for p in candidates:
        if p.exists():
            return p
    raise FileNotFoundError(name)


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


def ticker_key(x):
    return re.sub(r"[^A-Z0-9]+", "", str(x).upper())


def load():
    root = root_from_script()
    trades = pd.read_csv(find_file(root, "v15_trades.csv"))
    lifecycle = pd.read_csv(find_file(root, "v15_lifecycle_events.csv"))

    trades["date"] = pd.to_datetime(trades["date"], errors="coerce")
    lifecycle["date"] = pd.to_datetime(lifecycle["date"], errors="coerce")
    trades = trades.dropna(subset=["date"]).copy()
    lifecycle = lifecycle.dropna(subset=["date"]).copy()

    required = {
        "date", "selected", "regime", "market", "arm",
        "horizon_days", "cost_bps", "transaction_cost"
    }
    missing = required - set(trades.columns)
    if missing:
        raise ValueError(f"v15_trades.csv missing: {sorted(missing)}")

    return root, trades, lifecycle


def lifecycle_state(lifecycle, market, horizon, date):
    x = lifecycle[
        (lifecycle["market"] == market)
        & (lifecycle["horizon_days"] == horizon)
        & (lifecycle["date"] == date)
        & (lifecycle["protocol"].astype(str).str.lower() == "balanced")
    ].copy()

    if x.empty:
        return ""

    states = x["lifecycle_state"].map(norm).dropna()
    if states.empty:
        return ""
    return states.value_counts().index[0]


def gate_allowed(regime, state):
    return norm(regime) != "BULL_NORMAL_VOL" and norm(state) in {"WEAK", "RECOVERING"}


def load_prices(root):
    dirs = [root / "v10expand" / "data", root / "data"]
    data_dir = next((d for d in dirs if d.exists()), None)
    if data_dir is None:
        raise FileNotFoundError("No v10expand\\data or data directory.")

    aliases = {}
    for p in data_dir.glob("*.csv"):
        try:
            d = pd.read_csv(p)
        except Exception:
            continue
        cols = {str(c).lower(): c for c in d.columns}
        dc = cols.get("date")
        cc = cols.get("close") or cols.get("adj close")
        if not dc or not cc:
            continue
        z = pd.DataFrame({
            "date": pd.to_datetime(d[dc], errors="coerce"),
            "close": pd.to_numeric(d[cc], errors="coerce"),
        }).dropna()
        if z.empty:
            continue
        z = z.sort_values("date").drop_duplicates("date")
        aliases[ticker_key(p.stem)] = z
    return aliases, data_dir


def daily_portfolio_returns(selected, start, end, prices):
    frames = []
    for s in selected:
        k = ticker_key(s)
        if k not in prices:
            continue
        z = prices[k]
        z = z[(z["date"] >= start) & (z["date"] <= end)].set_index("date")
        r = z["close"].pct_change()
        if not r.empty:
            frames.append(r.rename(k))

    if not frames:
        return pd.Series(dtype=float)

    df = pd.concat(frames, axis=1, sort=False)
    return df.mean(axis=1, skipna=True).dropna()


def equal_weight_turnover(prev_selected, new_selected):
    prev = {ticker_key(x) for x in prev_selected}
    new = {ticker_key(x) for x in new_selected}
    if not prev and not new:
        return 0.0
    if not prev:
        return 1.0
    if not new:
        return 1.0

    # One-way turnover for equal-weight portfolios:
    # 0.5 * sum(abs(w_new - w_old)).
    keys = prev | new
    old_w = 1.0 / len(prev)
    new_w = 1.0 / len(new)
    turnover = 0.0
    for k in keys:
        turnover += abs((new_w if k in new else 0.0) -
                        (old_w if k in prev else 0.0))
    return 0.5 * turnover


def make_schedule(trades, lifecycle):
    base = trades[trades["arm"] == "baseline"].copy()
    bal = trades[trades["arm"] == "lifecycle_balanced"].copy()

    rows = []
    for (market, horizon), g in base.groupby(["market", "horizon_days"]):
        g = g.sort_values("date").reset_index(drop=True)
        bmap = {
            r["date"]: r for _, r in g.iterrows()
        }
        bdates = list(g["date"])

        for i, date in enumerate(bdates[:-1]):
            b = bmap[date]
            end = bdates[i + 1]
            state = lifecycle_state(lifecycle, market, int(horizon), date)

            br = bal[
                (bal["market"] == market)
                & (bal["horizon_days"] == horizon)
                & (bal["date"] == date)
            ]

            base_selected = parse_selected(b["selected"])
            balanced_selected = (
                parse_selected(br.iloc[0]["selected"])
                if not br.empty else base_selected
            )

            allowed = gate_allowed(str(b["regime"]), state)
            gate_selected = balanced_selected if allowed else base_selected

            rows.append({
                "date": date,
                "end_date": end,
                "market": market,
                "horizon_days": int(horizon),
                "regime": str(b["regime"]),
                "lifecycle_state": state,
                "gate_allowed": bool(allowed),
                "baseline_selected": base_selected,
                "balanced_selected": balanced_selected,
                "gate_selected": gate_selected,
                "cost_bps": float(pd.to_numeric(
                    b.get("cost_bps", 0), errors="coerce"
                ) or 0),
            })

    return pd.DataFrame(rows)


def portfolio_series(schedule, prices):
    perf_rows = []
    trade_rows = []

    for (market, horizon), g in schedule.groupby(["market", "horizon_days"]):
        g = g.sort_values("date").reset_index(drop=True)

        prev = {"baseline": [], "conditional_gate": []}

        for _, r in g.iterrows():
            for arm in ARMS:
                selected = (
                    r["baseline_selected"]
                    if arm == "baseline"
                    else r["gate_selected"]
                )

                daily = daily_portfolio_returns(
                    selected, r["date"], r["end_date"], prices
                )

                turnover = equal_weight_turnover(prev[arm], selected)
                cost = turnover * float(r["cost_bps"]) / 10000.0
                prev[arm] = selected

                if not daily.empty:
                    for dt, ret in daily.items():
                        perf_rows.append({
                            "date": dt,
                            "market": market,
                            "horizon_days": horizon,
                            "arm": arm,
                            "gross_return": float(ret),
                            "transaction_cost": float(cost)
                            if dt == daily.index[0] else 0.0,
                        })

                trade_rows.append({
                    "date": r["date"],
                    "market": market,
                    "horizon_days": horizon,
                    "arm": arm,
                    "regime": r["regime"],
                    "lifecycle_state": r["lifecycle_state"],
                    "intervention_allowed": (
                        False if arm == "baseline" else r["gate_allowed"]
                    ),
                    "selection_changed": (
                        False if arm == "baseline"
                        else set(map(ticker_key, r["gate_selected"]))
                        != set(map(ticker_key, r["baseline_selected"]))
                    ),
                    "turnover": turnover,
                    "transaction_cost": cost,
                })

    return pd.DataFrame(perf_rows), pd.DataFrame(trade_rows)


def metrics(perf):
    rows = []
    if perf.empty:
        return pd.DataFrame()

    for (market, horizon, arm), g in perf.groupby(
        ["market", "horizon_days", "arm"]
    ):
        g = g.sort_values("date")
        net = g["gross_return"] - g["transaction_cost"]
        wealth = (1 + net).cumprod()
        total = float(wealth.iloc[-1] - 1)

        years = max(
            (g["date"].iloc[-1] - g["date"].iloc[0]).days / 365.25,
            1 / 365.25,
        )
        cagr = float((1 + total) ** (1 / years) - 1)

        vol = float(net.std(ddof=1) * np.sqrt(252)) if len(net) > 1 else np.nan
        sharpe = float(
            net.mean() / net.std(ddof=1) * np.sqrt(252)
        ) if len(net) > 1 and net.std(ddof=1) > 0 else np.nan

        dd = wealth / wealth.cummax() - 1
        max_dd = float(dd.min())

        rows.append({
            "market": market,
            "horizon_days": horizon,
            "arm": arm,
            "observations": len(g),
            "total_return": total,
            "cagr": cagr,
            "annualized_volatility": vol,
            "sharpe": sharpe,
            "max_drawdown": max_dd,
            "transaction_cost_total": float(g["transaction_cost"].sum()),
        })

    return pd.DataFrame(rows)


def walk_forward(perf, windows=4):
    rows = []
    for (market, horizon, arm), g in perf.groupby(
        ["market", "horizon_days", "arm"]
    ):
        g = g.sort_values("date").reset_index(drop=True)
        n = len(g)
        if n < windows:
            continue

        # np.array_split returns numpy arrays when given a DataFrame
        # in some pandas/numpy combinations. Convert each chunk back to
        # a DataFrame before using DataFrame attributes.
        chunks = np.array_split(g.index.to_numpy(), windows)
        for i, idx in enumerate(chunks, start=1):
            if len(idx) == 0:
                continue
            c = g.loc[idx].copy()
            net = c["gross_return"] - c["transaction_cost"]
            wealth = (1 + net).cumprod()
            total = float(wealth.iloc[-1] - 1)
            years = max(
                (c["date"].iloc[-1] - c["date"].iloc[0]).days / 365.25,
                1 / 365.25,
            )
            cagr = float((1 + total) ** (1 / years) - 1)
            vol = float(net.std(ddof=1) * np.sqrt(252)) if len(net) > 1 else np.nan
            sharpe = float(
                net.mean() / net.std(ddof=1) * np.sqrt(252)
            ) if len(net) > 1 and net.std(ddof=1) > 0 else np.nan
            dd = wealth / wealth.cummax() - 1

            rows.append({
                "market": market,
                "horizon_days": horizon,
                "arm": arm,
                "window": i,
                "observations": len(c),
                "cagr": cagr,
                "sharpe": sharpe,
                "max_drawdown": float(dd.min()),
            })
    return pd.DataFrame(rows)


def main():
    root, trades, lifecycle = load()
    out = root / "outputs" / "v18_conditional_gate"
    out.mkdir(parents=True, exist_ok=True)

    print("=== V1.8 CONDITIONAL GATE PORTFOLIO VALIDATION ===")
    print(f"ROOT: {root}")

    schedule = make_schedule(trades, lifecycle)
    if schedule.empty:
        raise ValueError("No V1.8 schedule rows created.")

    prices, data_dir = load_prices(root)
    perf, trade = portfolio_series(schedule, prices)

    if perf.empty:
        raise ValueError("No portfolio return observations were produced.")

    m = metrics(perf)
    wf = walk_forward(perf)

    # Compare gate directly with baseline.
    piv = m.pivot_table(
        index=["market", "horizon_days"],
        columns="arm",
        values=["cagr", "sharpe", "max_drawdown", "total_return"],
    )
    piv.columns = [
        "_".join([str(a), str(b)]) for a, b in piv.columns
    ]
    piv = piv.reset_index()

    for metric in ["cagr", "sharpe", "max_drawdown", "total_return"]:
        b = f"{metric}_baseline"
        g = f"{metric}_conditional_gate"
        if b in piv.columns and g in piv.columns:
            piv[f"delta_{metric}"] = piv[g] - piv[b]

    decision = trade[trade["arm"] == "conditional_gate"].copy()
    changed = decision[decision["selection_changed"]]
    applied = decision[decision["intervention_allowed"]]

    gate_summary = pd.DataFrame([{
        "applied_decisions": len(applied),
        "selection_changes": int(decision["selection_changed"].sum()),
        "selection_change_rate": float(decision["selection_changed"].mean()),
        "mean_turnover": float(decision["turnover"].mean()),
        "total_transaction_cost": float(decision["transaction_cost"].sum()),
        "regime_gate_pass_rate": float(decision["intervention_allowed"].mean()),
        "decision_sample_for_gate": len(changed),
    }])

    m.to_csv(out / "v18_arm_comparison.csv", index=False)
    wf.to_csv(out / "v18_walkforward.csv", index=False)
    piv.to_csv(out / "v18_vs_baseline.csv", index=False)
    trade.to_csv(out / "v18_trades.csv", index=False)
    schedule_export = schedule.copy()
    for c in ["baseline_selected", "balanced_selected", "gate_selected"]:
        schedule_export[c] = schedule_export[c].map(
            lambda x: json.dumps(x, ensure_ascii=False)
        )
    schedule_export.to_csv(out / "v18_intervention_events.csv", index=False)
    gate_summary.to_csv(out / "v18_gate_summary.csv", index=False)

    spec = {
        "version": "V1.8",
        "arms": ARMS,
        "gate": "regime != BULL_NORMAL_VOL AND lifecycle_state in {WEAK, RECOVERING}",
        "candidate_portfolio": "V1.5 lifecycle_balanced selection",
        "baseline": "V1.5 baseline selection",
        "cost_model": "equal-weight one-way turnover * recorded V1.5 cost_bps",
        "walk_forward_windows": 4,
        "data_directory": str(data_dir),
        "mutates_v15": False,
    }
    (out / "v18_frozen_spec.json").write_text(
        json.dumps(spec, indent=2), encoding="utf-8"
    )

    print(f"Schedule rows: {len(schedule)}")
    print(f"Portfolio return observations: {len(perf)}")
    print(f"Gate-applied decisions: {len(applied)}")
    print(f"Selection-changing gate decisions: {len(changed)}")
    print(f"OUTPUTS: {out}")
    print("V1.8 portfolio validation completed.")


if __name__ == "__main__":
    main()
