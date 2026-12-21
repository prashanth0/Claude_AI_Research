from pathlib import Path
import pandas as pd
import numpy as np
import json
import sys

ROOT = Path(__file__).resolve().parent.parent
OUTPUTS = ROOT / "outputs"
DATA = ROOT / "v10expand" / "data"
if not DATA.exists():
    DATA = ROOT / "data"

TRADES = OUTPUTS / "v15_trades.csv"
LIFECYCLE = OUTPUTS / "v15_lifecycle_events.csv"

def canon(x):
    return "".join(ch for ch in str(x).upper() if ch.isalnum())

def load_price_map():
    files = list(DATA.glob("*.csv"))
    mp = {}
    for p in files:
        k = canon(p.stem)
        if k:
            mp[k] = p
    return mp

def load_prices(path):
    d = pd.read_csv(path)
    cols = {str(c).strip().lower(): c for c in d.columns}
    date_col = cols.get("date") or cols.get("datetime")
    close_col = cols.get("close") or cols.get("adj close")
    if not date_col or not close_col:
        return None
    d = d[[date_col, close_col]].copy()
    d.columns = ["date", "close"]
    d["date"] = pd.to_datetime(d["date"], errors="coerce")
    d["close"] = pd.to_numeric(d["close"], errors="coerce")
    d = d.dropna().drop_duplicates("date").sort_values("date")
    if d.empty:
        return None
    return d.set_index("date")["close"]

def parse_selected(s):
    if pd.isna(s) or not str(s).strip():
        return []
    return [x for x in str(s).split("|") if x]

def interval_return(selected, start, end, price_map, cache, cost_fraction=0.0):
    # Mirrors V1.5's measurement: daily equal-weight portfolio return
    # over dates strictly after rebalance and through the next rebalance.
    if not selected:
        return np.nan, 0, 0
    dates = None
    daily = []
    used_days = 0
    for ticker in selected:
        key = canon(ticker)
        if key not in price_map:
            continue
        if key not in cache:
            cache[key] = load_prices(price_map[key])
        s = cache[key]
        if s is None:
            continue
        x = s[(s.index > start) & (s.index <= end)]
        if len(x) < 2:
            continue
        # daily simple returns, matching the V1.5 implementation
        r = x.pct_change().dropna()
        if dates is None:
            dates = r.index
        daily.append(r.rename(key))
    if not daily:
        return np.nan, 0, 0
    df = pd.concat(daily, axis=1)
    port = df.mean(axis=1, skipna=True)
    port = port.dropna()
    if port.empty:
        return np.nan, 0, 0
    gross = float((1.0 + port).prod() - 1.0)
    net = (1.0 - float(cost_fraction)) * (1.0 + gross) - 1.0
    return net, gross, int(len(port))

def main():
    if not TRADES.exists():
        raise FileNotFoundError(f"Missing {TRADES}")
    if not DATA.exists():
        raise FileNotFoundError(f"Missing market data directory: {DATA}")

    tr = pd.read_csv(TRADES)
    required = {"date", "selected", "horizon_days"}
    missing = required - set(tr.columns)
    if missing:
        raise ValueError(f"v15_trades.csv missing required columns: {sorted(missing)}")

    # Discover the arm/protocol column used by this V1.5 build.
    arm_col = next((c for c in ["arm", "protocol"] if c in tr.columns), None)
    if arm_col is None:
        raise ValueError("Could not find arm/protocol column in v15_trades.csv")
    if "market" not in tr.columns:
        raise ValueError("v15_trades.csv must contain market for conditional audit")

    tr["date"] = pd.to_datetime(tr["date"], errors="coerce")
    tr = tr.dropna(subset=["date"]).copy()
    tr["arm"] = tr[arm_col].astype(str)
    tr["selected_list"] = tr["selected"].apply(parse_selected)
    tr["selection_key"] = tr["selected_list"].apply(lambda x: "|".join(sorted(x)))

    # Baseline lookup by exact decision identity.
    base = tr[tr["arm"].str.lower() == "baseline"].copy()
    if base.empty:
        raise ValueError("No baseline rows found in v15_trades.csv")

    key_cols = ["market", "horizon_days", "date"]
    base = base[key_cols + ["selected_list", "selection_key", "turnover", "transaction_cost"]].copy()
    base = base.rename(columns={
        "selected_list":"baseline_selected",
        "selection_key":"baseline_selection_key",
        "turnover":"baseline_turnover",
        "transaction_cost":"baseline_transaction_cost"
    })

    x = tr[tr["arm"].str.lower() != "baseline"].merge(base, on=key_cols, how="left")
    if x.empty:
        raise ValueError("No intervention rows found after baseline matching")

    x["selection_changed"] = x["selection_key"] != x["baseline_selection_key"]
    x["added"] = x.apply(lambda r: sorted(set(r["selected_list"]) - set(r["baseline_selected"])), axis=1)
    x["removed"] = x.apply(lambda r: sorted(set(r["baseline_selected"]) - set(r["selected_list"])), axis=1)

    # Determine next rebalance date from the baseline schedule for each market/horizon.
    base_dates = base[key_cols].drop_duplicates().sort_values(["market","horizon_days","date"])
    base_dates["next_date"] = base_dates.groupby(["market","horizon_days"])["date"].shift(-1)
    x = x.merge(base_dates, on=key_cols, how="left")

    price_map = load_price_map()
    cache = {}
    rows = []
    for _, r in x.iterrows():
        end = r["next_date"]
        if pd.isna(end):
            continue
        bnet, bgross, bdays = interval_return(
            r["baseline_selected"], r["date"], end, price_map, cache,
            float(r.get("baseline_transaction_cost", 0.0) or 0.0)
        )
        inet, igross, idays = interval_return(
            r["selected_list"], r["date"], end, price_map, cache,
            float(r.get("transaction_cost", 0.0) or 0.0)
        )
        rows.append({
            "market": r["market"],
            "horizon_days": int(r["horizon_days"]),
            "date": r["date"].date().isoformat(),
            "next_rebalance_date": end.date().isoformat(),
            "arm": r["arm"],
            "selection_changed": bool(r["selection_changed"]),
            "baseline_selected": "|".join(r["baseline_selected"]),
            "intervention_selected": "|".join(r["selected_list"]),
            "added": "|".join(r["added"]),
            "removed": "|".join(r["removed"]),
            "baseline_turnover": r.get("baseline_turnover", np.nan),
            "intervention_turnover": r.get("turnover", np.nan),
            "baseline_transaction_cost": r.get("baseline_transaction_cost", np.nan),
            "intervention_transaction_cost": r.get("transaction_cost", np.nan),
            "baseline_forward_return_net": bnet,
            "intervention_forward_return_net": inet,
            "baseline_forward_return_gross": bgross,
            "intervention_forward_return_gross": igross,
            "decision_return_delta_net": inet - bnet if pd.notna(inet) and pd.notna(bnet) else np.nan,
            "decision_return_delta_gross": igross - bgross if pd.notna(igross) and pd.notna(bgross) else np.nan,
            "baseline_days_observed": bdays,
            "intervention_days_observed": idays,
            "regime": r.get("regime", np.nan)
        })

    detail = pd.DataFrame(rows)
    if detail.empty:
        raise ValueError("No forward-return observations could be computed. Check data and dates.")

    # Conditional summary: changed vs unchanged.
    cond = (
        detail.groupby(["market","horizon_days","arm","selection_changed"], dropna=False)
        .agg(
            decisions=("decision_return_delta_net","count"),
            mean_delta_net=("decision_return_delta_net","mean"),
            median_delta_net=("decision_return_delta_net","median"),
            positive_delta_net=("decision_return_delta_net", lambda s: int((s > 0).sum())),
            mean_baseline_return=("baseline_forward_return_net","mean"),
            mean_intervention_return=("intervention_forward_return_net","mean"),
            mean_added_count=("added", lambda s: np.mean([0 if not x else len(x.split("|")) for x in s])),
            mean_removed_count=("removed", lambda s: np.mean([0 if not x else len(x.split("|")) for x in s])),
        )
        .reset_index()
    )
    cond["positive_delta_rate"] = cond["positive_delta_net"] / cond["decisions"]

    overall = (
        detail.groupby(["arm","selection_changed"], dropna=False)
        .agg(
            decisions=("decision_return_delta_net","count"),
            mean_delta_net=("decision_return_delta_net","mean"),
            median_delta_net=("decision_return_delta_net","median"),
            positive_delta_rate=("decision_return_delta_net", lambda s: float((s > 0).mean())),
            mean_baseline_return=("baseline_forward_return_net","mean"),
            mean_intervention_return=("intervention_forward_return_net","mean")
        )
        .reset_index()
    )

    arm_summary = (
        detail.groupby("arm")
        .agg(
            decisions=("decision_return_delta_net","count"),
            changed_decisions=("selection_changed","sum"),
            selection_change_rate=("selection_changed","mean"),
            mean_delta_net=("decision_return_delta_net","mean"),
            median_delta_net=("decision_return_delta_net","median"),
            positive_delta_rate=("decision_return_delta_net", lambda s: float((s > 0).mean())),
            mean_baseline_return=("baseline_forward_return_net","mean"),
            mean_intervention_return=("intervention_forward_return_net","mean")
        )
        .reset_index()
    )

    # State/multiplier join is optional; don't fail if lifecycle log has no exact match.
    if LIFECYCLE.exists():
        try:
            lc = pd.read_csv(LIFECYCLE, usecols=lambda c: c in {
                "market","horizon_days","date","protocol","health_state",
                "lifecycle_state","recovery_step","weight_multiplier","ic"
            })
            lc["date"] = pd.to_datetime(lc["date"], errors="coerce")
            lc["arm"] = lc["protocol"].astype(str) if "protocol" in lc.columns else ""
            join_cols = [c for c in ["market","horizon_days","date","arm"] if c in lc.columns and c in detail.columns]
            if join_cols:
                detail["_date"] = pd.to_datetime(detail["date"])
                detail = detail.merge(
                    lc.drop_duplicates(join_cols),
                    left_on=join_cols if "_date" not in join_cols else join_cols,
                    right_on=join_cols,
                    how="left",
                    suffixes=("","_lc")
                )
        except Exception as e:
            print(f"[WARN] Lifecycle state join skipped: {e}")

    out = OUTPUTS / "v16_conditional_decision_outcome"
    out.mkdir(parents=True, exist_ok=True)
    detail.to_csv(out/"v16_decision_outcome_detail.csv", index=False)
    cond.to_csv(out/"v16_decision_outcome_by_condition.csv", index=False)
    overall.to_csv(out/"v16_decision_outcome_overall.csv", index=False)
    arm_summary.to_csv(out/"v16_decision_outcome_arm_summary.csv", index=False)

    gate = pd.DataFrame([{
        "trades_input_valid": True,
        "baseline_present": True,
        "intervention_present": True,
        "forward_return_observations": len(detail),
        "selection_change_rate": float(detail["selection_changed"].mean()),
        "positive_decision_delta_rate": float((detail["decision_return_delta_net"] > 0).mean()),
        "audit_status": "PASS_WITH_RETURN_COVERAGE_CHECK"
    }])
    gate.to_csv(out/"v16_decision_outcome_gate.csv", index=False)

    print("=== V1.6 CONDITIONAL DECISION-OUTCOME AUDIT ===")
    print(f"ROOT: {ROOT}")
    print(f"DATA: {DATA}")
    print(f"TRADES: {TRADES}")
    print(f"Forward-return observations: {len(detail):,}")
    print(f"Selection-change rate: {detail['selection_changed'].mean():.2%}")
    print(f"Positive intervention-vs-baseline decision delta: {(detail['decision_return_delta_net'] > 0).mean():.2%}")
    print(f"OUTPUTS: {out}")

if __name__ == "__main__":
    main()
