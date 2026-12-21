from pathlib import Path
import pandas as pd
import numpy as np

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
    return {canon(p.stem): p for p in DATA.glob("*.csv") if canon(p.stem)}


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
    return d.set_index("date")["close"] if not d.empty else None


def parse_selected(s):
    if pd.isna(s) or not str(s).strip():
        return []
    return [x for x in str(s).split("|") if x]


def interval_return(selected, start, end, price_map, cache, cost_fraction=0.0):
    daily = []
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
        daily.append(x.pct_change().rename(key))

    if not daily:
        return np.nan, np.nan, 0

    # Explicit sort behavior removes the Pandas 4 warning.
    df = pd.concat(daily, axis=1, sort=False)
    port = df.mean(axis=1, skipna=True).dropna()
    if port.empty:
        return np.nan, np.nan, 0

    gross = float((1.0 + port).prod() - 1.0)
    net = (1.0 - float(cost_fraction)) * (1.0 + gross) - 1.0
    return net, gross, int(len(port))


def lifecycle_decision_table():
    if not LIFECYCLE.exists():
        return pd.DataFrame()

    lc = pd.read_csv(LIFECYCLE)
    needed = {"market", "horizon_days", "date", "protocol"}
    if not needed.issubset(lc.columns):
        print("[WARN] Lifecycle file lacks required join columns; state join skipped.")
        return pd.DataFrame()

    # Normalize dates BEFORE any merge.
    lc["date"] = pd.to_datetime(lc["date"], errors="coerce").dt.normalize()
    protocol_map = {
        "balanced": "lifecycle_balanced",
        "conservative": "lifecycle_conservative",
        "fast": "lifecycle_fast",
    }
    lc["arm"] = lc["protocol"].astype(str).map(protocol_map)
    lc = lc.dropna(subset=["arm"]).copy()

    # One lifecycle record per portfolio decision.
    group_cols = ["market", "horizon_days", "date", "arm"]
    grouped = lc.groupby(group_cols, as_index=False)

    # Build the result with separate, version-safe assignments instead of
    # pandas named-aggregation syntax, which is not supported consistently
    # across the user's installed pandas versions.
    result = grouped.size().rename(columns={"size": "lifecycle_event_count"})

    def unique_join(series):
        vals = sorted(set(str(x) for x in series.dropna()))
        return "|".join(vals)

    if "health_state" in lc.columns:
        tmp = lc.groupby(group_cols)["health_state"].agg(unique_join).reset_index()
        tmp = tmp.rename(columns={tmp.columns[-1]: "health_state"})
        result = result.merge(tmp, on=group_cols, how="left")

    if "lifecycle_state" in lc.columns:
        tmp = lc.groupby(group_cols)["lifecycle_state"].agg(unique_join).reset_index()
        tmp = tmp.rename(columns={tmp.columns[-1]: "lifecycle_state"})
        result = result.merge(tmp, on=group_cols, how="left")

    if "recovery_step" in lc.columns:
        tmp = lc.groupby(group_cols)["recovery_step"].agg(unique_join).reset_index()
        tmp = tmp.rename(columns={tmp.columns[-1]: "recovery_step"})
        result = result.merge(tmp, on=group_cols, how="left")

    if "ic" in lc.columns:
        tmp = grouped["ic"].mean().reset_index().rename(columns={"ic": "mean_ic"})
        result = result.merge(tmp, on=group_cols, how="left")

    if "weight_multiplier" in lc.columns:
        wm = lc.groupby(group_cols)["weight_multiplier"].agg(["mean", "min", "max"])
        wm = wm.reset_index()
        wm = wm.rename(columns={
            "mean": "mean_weight_multiplier",
            "min": "min_weight_multiplier",
            "max": "max_weight_multiplier",
        })
        result = result.merge(wm, on=group_cols, how="left")

    return result


def main():
    if not TRADES.exists():
        raise FileNotFoundError(f"Missing {TRADES}")
    if not DATA.exists():
        raise FileNotFoundError(f"Missing market data directory: {DATA}")

    tr = pd.read_csv(TRADES)
    required = {"date", "selected", "horizon_days", "market"}
    missing = required - set(tr.columns)
    if missing:
        raise ValueError(f"v15_trades.csv missing required columns: {sorted(missing)}")

    arm_col = next((c for c in ["arm", "protocol"] if c in tr.columns), None)
    if arm_col is None:
        raise ValueError("Could not find arm/protocol column")

    tr["date"] = pd.to_datetime(tr["date"], errors="coerce").dt.normalize()
    tr = tr.dropna(subset=["date"]).copy()
    tr["arm"] = tr[arm_col].astype(str)
    tr["selected_list"] = tr["selected"].apply(parse_selected)
    tr["selection_key"] = tr["selected_list"].apply(lambda x: "|".join(sorted(x)))

    base = tr[tr["arm"].str.lower() == "baseline"].copy()
    if base.empty:
        raise ValueError("No baseline rows found")

    key_cols = ["market", "horizon_days", "date"]
    base = base[key_cols + [
        "selected_list", "selection_key", "turnover", "transaction_cost"
    ]].rename(columns={
        "selected_list": "baseline_selected",
        "selection_key": "baseline_selection_key",
        "turnover": "baseline_turnover",
        "transaction_cost": "baseline_transaction_cost"
    })

    x = tr[tr["arm"].str.lower() != "baseline"].merge(
        base, on=key_cols, how="left"
    )
    x["selection_changed"] = x["selection_key"] != x["baseline_selection_key"]
    x["added"] = x.apply(
        lambda r: sorted(set(r["selected_list"]) - set(r["baseline_selected"])), axis=1
    )
    x["removed"] = x.apply(
        lambda r: sorted(set(r["baseline_selected"]) - set(r["selected_list"])), axis=1
    )

    base_dates = base[key_cols].drop_duplicates().sort_values(
        ["market", "horizon_days", "date"]
    )
    base_dates["next_date"] = base_dates.groupby(
        ["market", "horizon_days"]
    )["date"].shift(-1)
    x = x.merge(base_dates, on=key_cols, how="left")

    price_map = load_price_map()
    cache = {}
    rows = []

    for _, r in x.iterrows():
        end = r["next_date"]
        if pd.isna(end):
            continue

        bnet, bgross, bdays = interval_return(
            r["baseline_selected"], r["date"], end,
            price_map, cache,
            float(r.get("baseline_transaction_cost", 0.0) or 0.0)
        )
        inet, igross, idays = interval_return(
            r["selected_list"], r["date"], end,
            price_map, cache,
            float(r.get("transaction_cost", 0.0) or 0.0)
        )

        rows.append({
            "market": r["market"],
            "horizon_days": int(r["horizon_days"]),
            "date": r["date"],
            "next_rebalance_date": end,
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
            "decision_return_delta_net": (
                inet - bnet if pd.notna(inet) and pd.notna(bnet) else np.nan
            ),
            "decision_return_delta_gross": (
                igross - bgross if pd.notna(igross) and pd.notna(bgross) else np.nan
            ),
            "baseline_days_observed": bdays,
            "intervention_days_observed": idays,
            "regime": r.get("regime", np.nan)
        })

    detail = pd.DataFrame(rows)
    if detail.empty:
        raise ValueError("No forward-return observations computed")

    # Correct lifecycle join: dates are normalized datetime on BOTH sides.
    lc = lifecycle_decision_table()
    if not lc.empty:
        detail["date"] = pd.to_datetime(detail["date"]).dt.normalize()
        detail = detail.merge(
            lc,
            on=["market", "horizon_days", "date", "arm"],
            how="left",
            validate="many_to_one"
        )
        lifecycle_join_coverage = float(detail["lifecycle_state"].notna().mean()) \
            if "lifecycle_state" in detail.columns else 0.0
        applicable = detail["arm"].isin(
            ["lifecycle_balanced", "lifecycle_conservative", "lifecycle_fast"]
        )
        applicable_coverage = (
            float(detail.loc[applicable, "lifecycle_state"].notna().mean())
            if applicable.any() and "lifecycle_state" in detail.columns
            else 0.0
        )
    else:
        lifecycle_join_coverage = 0.0

    detail["selection_changed_label"] = np.where(
        detail["selection_changed"], "CHANGED", "UNCHANGED"
    )

    cond = (
        detail.groupby(
            ["market", "horizon_days", "arm", "selection_changed_label"],
            dropna=False
        )
        .agg(
            decisions=("decision_return_delta_net", "count"),
            mean_delta_net=("decision_return_delta_net", "mean"),
            median_delta_net=("decision_return_delta_net", "median"),
            positive_delta_net=("decision_return_delta_net",
                                lambda s: int((s > 0).sum())),
            mean_baseline_return=("baseline_forward_return_net", "mean"),
            mean_intervention_return=("intervention_forward_return_net", "mean"),
            mean_added_count=("added",
                              lambda s: np.mean([0 if not x else len(x.split("|")) for x in s])),
            mean_removed_count=("removed",
                                lambda s: np.mean([0 if not x else len(x.split("|")) for x in s]))
        )
        .reset_index()
    )
    cond["positive_delta_rate"] = (
        cond["positive_delta_net"] / cond["decisions"]
    )

    overall = (
        detail.groupby(["arm", "selection_changed_label"], dropna=False)
        .agg(
            decisions=("decision_return_delta_net", "count"),
            mean_delta_net=("decision_return_delta_net", "mean"),
            median_delta_net=("decision_return_delta_net", "median"),
            positive_delta_rate=("decision_return_delta_net",
                                  lambda s: float((s > 0).mean())),
            mean_baseline_return=("baseline_forward_return_net", "mean"),
            mean_intervention_return=("intervention_forward_return_net", "mean")
        )
        .reset_index()
    )

    arm_summary = (
        detail.groupby("arm")
        .agg(
            decisions=("decision_return_delta_net", "count"),
            changed_decisions=("selection_changed", "sum"),
            selection_change_rate=("selection_changed", "mean"),
            mean_delta_net=("decision_return_delta_net", "mean"),
            median_delta_net=("decision_return_delta_net", "median"),
            positive_delta_rate=("decision_return_delta_net",
                                  lambda s: float((s > 0).mean())),
            mean_baseline_return=("baseline_forward_return_net", "mean"),
            mean_intervention_return=("intervention_forward_return_net", "mean")
        )
        .reset_index()
    )

    out = OUTPUTS / "v16_conditional_decision_outcome"
    out.mkdir(parents=True, exist_ok=True)

    detail.to_csv(out / "v16_decision_outcome_detail.csv", index=False)
    cond.to_csv(out / "v16_decision_outcome_by_condition.csv", index=False)
    overall.to_csv(out / "v16_decision_outcome_overall.csv", index=False)
    arm_summary.to_csv(out / "v16_decision_outcome_arm_summary.csv", index=False)

    gate = pd.DataFrame([{
        "trades_input_valid": True,
        "baseline_present": True,
        "intervention_present": True,
        "forward_return_observations": len(detail),
        "selection_change_rate": float(detail["selection_changed"].mean()),
        "positive_decision_delta_rate": float(
            (detail["decision_return_delta_net"] > 0).mean()
        ),
        "lifecycle_join_coverage_all_rows": lifecycle_join_coverage,
        "lifecycle_join_coverage_applicable_arms": applicable_coverage,
        "lifecycle_join_valid": applicable_coverage >= 0.95,
        "audit_status": (
            "PASS" if applicable_coverage >= 0.95
            else "PASS_WITH_LIFECYCLE_COVERAGE_WARNING"
        )
    }])
    gate.to_csv(out / "v16_decision_outcome_gate.csv", index=False)

    print("=== V1.6 CONDITIONAL DECISION-OUTCOME AUDIT (FIXED) ===")
    print(f"ROOT: {ROOT}")
    print(f"DATA: {DATA}")
    print(f"TRADES: {TRADES}")
    print(f"Forward-return observations: {len(detail):,}")
    print(f"Selection-change rate: {detail['selection_changed'].mean():.2%}")
    print(
        "Positive intervention-vs-baseline decision delta: "
        f"{(detail['decision_return_delta_net'] > 0).mean():.2%}"
    )
    print(f"Lifecycle join coverage (all rows): {lifecycle_join_coverage:.2%}")
    print(f"Lifecycle join coverage (applicable lifecycle arms): {applicable_coverage:.2%}")
    if applicable_coverage < 0.95:
        print("[WARN] Applicable lifecycle-arm coverage is below the 95% audit threshold.")
    print("Lifecycle protocol mapping: balanced->lifecycle_balanced, "
          "conservative->lifecycle_conservative, fast->lifecycle_fast")
    print(f"OUTPUTS: {out}")


if __name__ == "__main__":
    main()
