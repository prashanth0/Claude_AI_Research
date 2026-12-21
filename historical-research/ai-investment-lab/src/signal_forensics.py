
from pathlib import Path
import pandas as pd
import numpy as np

HYPOTHESES = [
    "H01_momentum20", "H02_momentum60", "H03_trend200",
    "H04_volume_momentum", "H05_lowvol_momentum",
    "H06_breakout_volume", "H07_trend_momentum",
    "H08_momentum_trend_volume",
]

def canon(x):
    return ''.join(ch for ch in str(x).upper() if ch.isalnum())

def load_approved(root):
    p = Path(root) / "outputs" / "v10_approved_universe.csv"
    if not p.exists():
        raise FileNotFoundError(f"Missing approved universe: {p}")
    d = pd.read_csv(p)
    cols = {str(c).lower(): c for c in d.columns}
    return d.rename(columns={cols["market"]: "market", cols["ticker"]: "ticker"})

def load_frames(root):
    from .research_v103 import load_data
    return load_data(Path(root))

def price_returns(df):
    c = df["close"].astype(float)
    return c.pct_change()

def hypothesis_scores(df):
    c = df["close"].astype(float)
    v = df["volume"].astype(float) if "volume" in df else pd.Series(index=df.index, dtype=float)
    r20 = c.pct_change(20)
    r60 = c.pct_change(60)
    ma200 = c.rolling(200).mean()
    trend200 = c / ma200 - 1
    vol20 = r20.rolling(20).std()
    v20 = v.rolling(20).mean()
    vol_mom = r20 * (v / v20.replace(0, np.nan))
    breakout = c / c.rolling(60).max().shift(1) - 1
    trend_mom = 0.5 * r60 + 0.5 * trend200
    combo = 0.4*r20 + 0.3*r60 + 0.3*trend200
    return pd.DataFrame({
        "H01_momentum20": r20,
        "H02_momentum60": r60,
        "H03_trend200": trend200,
        "H04_volume_momentum": vol_mom,
        "H05_lowvol_momentum": r20 / vol20.replace(0, np.nan),
        "H06_breakout_volume": breakout * (v / v20.replace(0, np.nan)),
        "H07_trend_momentum": trend_mom,
        "H08_momentum_trend_volume": combo * (v / v20.replace(0, np.nan)),
    })

def daily_ic(frames, tickers, horizon, end_date=None):
    rows = []
    for t in tickers:
        k = canon(t)
        if k not in frames:
            continue
        d = frames[k].copy()
        if end_date is not None:
            d = d.loc[d.index <= pd.Timestamp(end_date)]
        if len(d) < horizon + 250:
            continue
        s = hypothesis_scores(d)
        fwd = d["close"].shift(-horizon) / d["close"] - 1
        for dt in s.index:
            if pd.isna(fwd.loc[dt]):
                continue
            vals = s.loc[dt]
            rows.append([dt, *vals.values, fwd.loc[dt]])
    if not rows:
        return pd.DataFrame()
    cols = ["date"] + HYPOTHESES + ["forward_return"]
    x = pd.DataFrame(rows, columns=cols)
    # Cross-sectional IC needs date-level rank correlation. The stacked data above
    # contains one observation per stock/date.
    out = []
    for dt, g in x.groupby("date"):
        if len(g) < 10:
            continue
        rec = {"date": dt, "n": len(g)}
        for h in HYPOTHESES:
            rec[h] = g[h].corr(g["forward_return"], method="spearman")
        out.append(rec)
    return pd.DataFrame(out).set_index("date").sort_index()

def regime_labels(benchmark):
    r = benchmark["close"].pct_change()
    ma200 = benchmark["close"].rolling(200).mean()
    gap = benchmark["close"] / ma200 - 1
    mom60 = benchmark["close"].pct_change(60)
    vol20 = r.rolling(20).std()
    med = vol20.expanding(min_periods=252).median()
    regime = []
    for dt in benchmark.index:
        if pd.isna(gap.loc[dt]) or pd.isna(mom60.loc[dt]):
            regime.append("UNKNOWN")
        elif gap.loc[dt] > 0 and mom60.loc[dt] > 0:
            regime.append("BULL")
        elif gap.loc[dt] < 0 and mom60.loc[dt] < 0:
            regime.append("BEAR")
        else:
            regime.append("NEUTRAL")
    volreg = np.where(vol20 > med, "HIGH_VOL", "NORMAL_VOL")
    return pd.DataFrame({
        "regime": regime,
        "vol_regime": volreg
    }, index=benchmark.index)

def run_forensics(root="."):
    root = Path(root)
    out = root / "outputs"
    out.mkdir(exist_ok=True)

    uni = load_approved(root)
    frames = load_frames(root)

    all_ic = []
    regime_all = []
    for market, bench_name in [("India", "NIFTY50"), ("US", "SP500")]:
        tickers = [str(x) for x in uni.loc[uni.market.astype(str).str.casefold() == market.casefold(), "ticker"]]
        tickers = [t for t in tickers if canon(t) in frames]
        bench = frames.get(bench_name)
        if bench is None:
            raise RuntimeError(f"Missing benchmark {bench_name}")

        for h in (20, 40, 60):
            ic = daily_ic(frames, tickers, h)
            if ic.empty:
                continue
            ic["market"] = market
            ic["horizon_days"] = h
            ic["year"] = ic.index.year
            all_ic.append(ic.reset_index())

            reg = regime_labels(bench).reindex(ic.index).ffill()
            tmp = ic.copy()
            tmp["regime"] = reg["regime"]
            tmp["vol_regime"] = reg["vol_regime"]
            tmp = tmp.reset_index()
            for year in (2023, 2024, 2025, 2026):
                y = tmp[tmp["date"].dt.year == year]
                for regime_col in ("regime", "vol_regime"):
                    for regime_value, g in y.groupby(regime_col):
                        rec = {
                            "market": market, "horizon_days": h,
                            "year": year, "regime_type": regime_col,
                            "regime": regime_value, "observations": len(g)
                        }
                        for hyp in HYPOTHESES:
                            rec[hyp] = g[hyp].mean()
                        regime_all.append(rec)

    ic_df = pd.concat(all_ic, ignore_index=True) if all_ic else pd.DataFrame()
    ic_df.to_csv(out / "v11_daily_ic.csv", index=False)
    pd.DataFrame(regime_all).to_csv(out / "v11_regime_ic.csv", index=False)

    # Aggregate hypothesis stability by year and market.
    stability = []
    if not ic_df.empty:
        for (market, horizon, year), g in ic_df.groupby(["market", "horizon_days", "year"]):
            for hyp in HYPOTHESES:
                vals = g[hyp].dropna()
                stability.append({
                    "market": market, "horizon_days": horizon, "year": year,
                    "hypothesis": hyp, "mean_ic": vals.mean(),
                    "median_ic": vals.median(), "positive_ic_share": (vals > 0).mean(),
                    "observations": len(vals)
                })
    pd.DataFrame(stability).to_csv(out / "v11_hypothesis_stability.csv", index=False)

    # Use V1.0.3 results for a direct performance-period comparison.
    core = pd.read_csv(out / "v103_core_matrix.csv") if (out / "v103_core_matrix.csv").exists() else pd.DataFrame()
    wf = pd.read_csv(out / "v103_walkforward.csv") if (out / "v103_walkforward.csv").exists() else pd.DataFrame()

    if not core.empty:
        # 10 bps focus is descriptive, not a parameter selection.
        c10 = core[core["cost_bps"] == 10].copy()
        c10.to_csv(out / "v11_core_10bps_snapshot.csv", index=False)

    if not wf.empty:
        wf["period_group"] = np.where(wf["validation_year"].isin([2023, 2024]), "2023_2024", "2025_2026")
        summary = wf.groupby(["market", "period_group", "horizon_days"]).agg(
            mean_cagr=("cagr", "mean"),
            median_cagr=("cagr", "median"),
            mean_sharpe=("sharpe", "mean"),
            median_sharpe=("sharpe", "median"),
            mean_max_drawdown=("max_drawdown", "mean")
        ).reset_index()
        summary.to_csv(out / "v11_period_comparison.csv", index=False)

    pd.DataFrame([{
        "status": "complete",
        "approved_total": len(uni),
        "approved_india": int((uni.market.astype(str).str.casefold()=="india").sum()),
        "approved_us": int((uni.market.astype(str).str.casefold()=="us").sum()),
        "hypotheses": len(HYPOTHESES),
        "horizons": "20,40,60",
        "note": "Diagnostic only; no strategy parameters changed."
    }]).to_csv(out / "v11_forensics_summary.csv", index=False)

    print("V1.1 Signal Forensics complete.")
    print("Created:")
    for p in [
        "v11_forensics_summary.csv", "v11_daily_ic.csv", "v11_hypothesis_stability.csv",
        "v11_regime_ic.csv", "v11_period_comparison.csv", "v11_core_10bps_snapshot.csv"
    ]:
        if (out/p).exists():
            print(" -", p)

if __name__ == "__main__":
    run_forensics(".")
