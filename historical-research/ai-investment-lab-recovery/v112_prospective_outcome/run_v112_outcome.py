
from pathlib import Path
import ast, re, json
import pandas as pd
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "v112_prospective_holdout"
OUT.mkdir(parents=True, exist_ok=True)

CUTOFF = pd.Timestamp("2026-07-24")
START = pd.Timestamp("2026-07-25")
HORIZONS = [20, 40, 60]

def norm(x):
    return re.sub(r"[^A-Z0-9]+", "_", str(x).strip().upper()).strip("_")

def key(x):
    return re.sub(r"[^A-Z0-9]+", "", str(x).upper())

def parse_selected(x):
    if pd.isna(x):
        return []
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

def gate_allowed(regime, lifecycle_state):
    return (
        norm(regime) != "BULL_NORMAL_VOL"
        and norm(lifecycle_state) in {"WEAK", "RECOVERING"}
    )

def load_prices():
    data_dir = ROOT / "v10expand" / "data"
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
            "close": pd.to_numeric(d[cc], errors="coerce")
        }).dropna().sort_values("date").drop_duplicates("date")
        if not z.empty:
            aliases[key(p.stem)] = z
    return aliases

def portfolio_forward(selected, start_date, horizon_days, prices):
    series = []
    for s in selected:
        k = key(s)
        if k not in prices:
            continue
        z = prices[k].set_index("date")["close"].sort_index()
        idx = z.index[z.index > start_date]
        idx = idx[:horizon_days]
        if len(idx) < horizon_days:
            return np.nan
        x = pd.concat([z.loc[[start_date]] if start_date in z.index else z.iloc[0:0], z.loc[idx]])
        if start_date not in x.index:
            # If exact rebalance date is absent for a security, use first available
            # post-date close as the starting observation.
            x = z.loc[z.index >= start_date].iloc[:horizon_days+1]
        r = x.pct_change().dropna()
        if len(r) < horizon_days:
            return np.nan
        series.append(r.iloc[:horizon_days].rename(k))
    if not series:
        return np.nan
    df = pd.concat(series, axis=1, sort=False)
    daily = df.mean(axis=1, skipna=True).dropna()
    if len(daily) < horizon_days:
        return np.nan
    return float((1 + daily.iloc[:horizon_days]).prod() - 1)

def main():
    trades = pd.read_csv(ROOT / "outputs" / "v15_trades.csv")
    lc = pd.read_csv(ROOT / "outputs" / "v15_lifecycle_events.csv")
    trades["date"] = pd.to_datetime(trades["date"], errors="coerce")
    lc["date"] = pd.to_datetime(lc["date"], errors="coerce")

    base = trades[
        (trades["arm"] == "baseline")
        & (trades["date"] >= START)
    ].copy()

    balanced = trades[trades["arm"] == "lifecycle_balanced"].copy()

    # Only decisions already present in the project after the frozen cutoff.
    rows = []
    for _, b in base.iterrows():
        market = b["market"]
        horizon = int(b["horizon_days"])
        date = b["date"]

        # Current V1.5 post-cutoff records are the prospective decision source.
        # Lifecycle state is the balanced protocol state available at the decision date.
        x = lc[
            (lc["market"] == market)
            & (lc["horizon_days"] == horizon)
            & (lc["date"] == date)
            & (lc["protocol"].astype(str).str.lower() == "balanced")
        ]

        if x.empty:
            state = ""
        else:
            states = x["lifecycle_state"].map(norm)
            state = states.value_counts().index[0] if len(states) else ""

        br = balanced[
            (balanced["market"] == market)
            & (balanced["horizon_days"] == horizon)
            & (balanced["date"] == date)
        ]

        base_sel = parse_selected(b["selected"])
        bal_sel = parse_selected(br.iloc[0]["selected"]) if not br.empty else base_sel

        allowed = gate_allowed(str(b["regime"]), state)
        gate_sel = bal_sel if allowed else base_sel
        changed = set(map(key, gate_sel)) != set(map(key, base_sel))

        rows.append({
            "date": date,
            "market": market,
            "horizon_days": horizon,
            "regime": str(b["regime"]),
            "lifecycle_state": state,
            "gate_allowed": bool(allowed),
            "baseline_selected": json.dumps(base_sel),
            "gate_selected": json.dumps(gate_sel),
            "selection_changed": bool(changed),
        })

    decisions = pd.DataFrame(rows).sort_values(["date","market","horizon_days"])
    prices = load_prices()

    outcome_rows = []
    for _, r in decisions.iterrows():
        base_sel = json.loads(r["baseline_selected"])
        gate_sel = json.loads(r["gate_selected"])
        h = int(r["horizon_days"])
        br = portfolio_forward(base_sel, r["date"], h, prices)
        gr = portfolio_forward(gate_sel, r["date"], h, prices)
        delta = gr - br if pd.notna(gr) and pd.notna(br) else np.nan
        outcome_rows.append({
            **r.to_dict(),
            "baseline_forward_return": br,
            "gate_forward_return": gr,
            "forward_delta": delta,
            "positive_delta": bool(pd.notna(delta) and delta > 0),
            "forward_observation_available": bool(pd.notna(delta)),
        })

    outcomes = pd.DataFrame(outcome_rows)
    outcomes.to_csv(OUT / "v112_prospective_outcomes.csv", index=False)

    # Primary intervention population.
    changed = outcomes[outcomes["selection_changed"] & outcomes["forward_observation_available"]].copy()

    def summarize(g, population):
        return {
            "population": population,
            "decisions": len(g),
            "positive_decisions": int(g["positive_delta"].sum()) if len(g) else 0,
            "positive_rate": float(g["positive_delta"].mean()) if len(g) else np.nan,
            "mean_forward_delta": float(g["forward_delta"].mean()) if len(g) else np.nan,
            "median_forward_delta": float(g["forward_delta"].median()) if len(g) else np.nan,
            "min_forward_delta": float(g["forward_delta"].min()) if len(g) else np.nan,
            "max_forward_delta": float(g["forward_delta"].max()) if len(g) else np.nan,
        }

    headline = pd.DataFrame([
        summarize(outcomes[outcomes["forward_observation_available"]], "all_available_decisions"),
        summarize(outcomes[outcomes["gate_allowed"] & outcomes["forward_observation_available"]], "gate_allowed_available"),
        summarize(changed, "selection_changing_available"),
    ])
    headline.to_csv(OUT / "v112_prospective_headline.csv", index=False)

    by_mh = (
        outcomes[outcomes["forward_observation_available"]]
        .groupby(["market","horizon_days"], dropna=False)
        .agg(
            decisions=("forward_delta","size"),
            gate_allowed=("gate_allowed","sum"),
            selection_changes=("selection_changed","sum"),
            positive_decisions=("positive_delta","sum"),
            positive_rate=("positive_delta","mean"),
            mean_forward_delta=("forward_delta","mean"),
            median_forward_delta=("forward_delta","median")
        ).reset_index()
    )
    by_mh.to_csv(OUT / "v112_prospective_by_market_horizon.csv", index=False)

    changed.to_csv(OUT / "v112_selection_changing_detail.csv", index=False)

    # Coverage explicitly reported: this dataset currently contains only
    # post-cutoff decisions already represented in v15_trades.
    coverage = pd.DataFrame([{
        "historical_cutoff": CUTOFF.date().isoformat(),
        "prospective_start": START.date().isoformat(),
        "latest_decision_date": decisions["date"].max().date().isoformat() if len(decisions) else None,
        "prospective_decisions_loaded": len(decisions),
        "forward_observations_available": int(outcomes["forward_observation_available"].sum()),
        "selection_changing_decisions": int(outcomes["selection_changed"].sum()),
        "selection_changing_with_forward_observation": len(changed),
        "horizons_with_post_cutoff_decisions": ",".join(map(str, sorted(decisions["horizon_days"].unique()))) if len(decisions) else "",
        "status": "EARLY_PROSPECTIVE_READOUT"
    }])
    coverage.to_csv(OUT / "v112_coverage.csv", index=False)

    spec = {
        "version": "V1.12",
        "historical_cutoff": "2026-07-24",
        "prospective_start": "2026-07-25",
        "gate_frozen": True,
        "gate": "regime != BULL_NORMAL_VOL AND lifecycle_state in {WEAK, RECOVERING}",
        "primary_population": "selection-changing prospective decisions",
        "source_decisions": "existing V1.5 post-cutoff trade records",
        "new_market_data_download": False,
        "retuning": False,
        "interpretation": "Early prospective readout only; do not treat tiny sample as validation."
    }
    (OUT/"v112_frozen_spec.json").write_text(json.dumps(spec, indent=2), encoding="utf-8")

    print("=== V1.12 PROSPECTIVE OUTCOME AUDIT ===")
    print(f"ROOT: {ROOT}")
    print(f"Prospective decisions loaded: {len(decisions)}")
    print(f"Forward observations available: {int(outcomes['forward_observation_available'].sum())}")
    print(f"Selection-changing decisions: {int(outcomes['selection_changed'].sum())}")
    print(f"Selection-changing decisions with forward outcomes: {len(changed)}")
    if len(changed):
        print(f"Selection-changing positive decisions: {int(changed['positive_delta'].sum())}")
        print(f"Selection-changing positive rate: {changed['positive_delta'].mean():.4f}")
        print(f"Selection-changing mean forward delta: {changed['forward_delta'].mean():.6f}")
    print(f"OUTPUTS: {OUT}")
    print("V1.12 prospective outcome audit completed.")

if __name__ == "__main__":
    main()
