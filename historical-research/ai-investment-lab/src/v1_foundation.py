from pathlib import Path
import json
import pandas as pd
import numpy as np
from .features import normalize_yahoo, load_raw

BENCHMARKS = {"NIFTY50": "India", "SP500": "US"}

# Known market mapping from the V0.9.1 baseline. V1.0 also supports an optional
# data/universe.csv manifest so new securities can be classified without editing code.
DEFAULT_MARKET_MAP = {
    "ASIANPAINT":"India","AXISBANK":"India","BAJFINANCE":"India","BHARTIARTL":"India",
    "HDFCBANK":"India","ICICIBANK":"India","INFY":"India","ITC":"India","KOTAKBANK":"India",
    "LT":"India","NIFTY50":"India","RELIANCE":"India","SBIN":"India","SUNPHARMA":"India","TCS":"India",
    "AAPL":"US","AMZN":"US","AVGO":"US","BRK-B":"US","GOOGL":"US","JPM":"US","LLY":"US",
    "META":"US","MSFT":"US","NVDA":"US","SP500":"US","TSLA":"US","V":"US"
}

REQUIRED_COLUMNS = {"close"}


def load_universe_manifest(root: Path):
    p = root / "data" / "universe.csv"
    mapping = dict(DEFAULT_MARKET_MAP)
    if p.exists():
        try:
            m = pd.read_csv(p)
            for _, r in m.iterrows():
                ticker = str(r.get("ticker", "")).strip()
                market = str(r.get("market", "")).strip()
                if ticker and market:
                    mapping[ticker] = market
        except Exception as exc:
            print(f"Warning: could not read {p}: {exc}")
    return mapping


def inspect_csv(path: Path):
    try:
        d = load_raw(path)
        d = d[~d.index.duplicated(keep="last")].sort_index()
        missing = sorted(REQUIRED_COLUMNS - set(d.columns))
        if missing:
            return {"ticker": path.stem, "status": "invalid", "error": f"missing columns: {','.join(missing)}"}
        d = d.dropna(subset=["close"])
        idx = d.index
        gaps = idx.to_series().diff().dt.days.dropna()
        return {
            "ticker": path.stem,
            "status": "ok",
            "rows": int(len(d)),
            "first_date": idx.min().date().isoformat() if len(d) else "",
            "last_date": idx.max().date().isoformat() if len(d) else "",
            "duplicate_dates": int(pd.read_csv(path).iloc[:,0].duplicated().sum()),
            "max_calendar_gap_days": int(gaps.max()) if len(gaps) else 0,
            "median_calendar_gap_days": float(gaps.median()) if len(gaps) else np.nan,
            "has_volume": "volume" in d.columns,
            "has_ohlc": all(c in d.columns for c in ("open", "high", "low", "close")),
        }
    except Exception as exc:
        return {"ticker": path.stem, "status": "invalid", "error": str(exc)}


def build_foundation(root: Path):
    root = Path(root)
    data = root / "data"
    outputs = root / "outputs"
    outputs.mkdir(exist_ok=True)
    mapping = load_universe_manifest(root)

    rows = []
    for p in sorted(data.glob("*.csv")):
        if p.name.lower() == "universe.csv":
            continue
        r = inspect_csv(p)
        ticker = r["ticker"]
        r["market"] = mapping.get(ticker, "UNMAPPED")
        r["is_benchmark"] = ticker in BENCHMARKS
        rows.append(r)
    quality = pd.DataFrame(rows, columns=["ticker","status","rows","first_date","last_date","duplicate_dates","max_calendar_gap_days","median_calendar_gap_days","has_volume","has_ohlc","error"])
    quality["market"] = quality["ticker"].map(mapping).fillna("UNMAPPED")
    quality["is_benchmark"] = quality["ticker"].isin(BENCHMARKS)
    quality.to_csv(outputs / "v10_data_inventory.csv", index=False)

    universe_rows = []
    for _, r in quality.iterrows():
        if r.get("status") != "ok" or r.get("is_benchmark"):
            continue
        market = r.get("market", mapping.get(r["ticker"], "UNMAPPED"))
        universe_rows.append({
            "ticker": r["ticker"],
            "market": market,
            "eligible_for_research": market in ("India", "US"),
            "rows": r.get("rows"),
            "first_date": r.get("first_date"),
            "last_date": r.get("last_date"),
            "has_ohlc": r.get("has_ohlc"),
            "has_volume": r.get("has_volume"),
        })
    universe = pd.DataFrame(universe_rows, columns=["ticker","market","eligible_for_research","rows","first_date","last_date","has_ohlc","has_volume"])
    universe.to_csv(outputs / "v10_universe_manifest.csv", index=False)

    # A lightweight readiness score: this is a data-readiness diagnostic, not
    # an investment score and must never be interpreted as one.
    readiness = []
    for market in ("India", "US"):
        u = universe[universe.market == market]
        eligible = u[u.eligible_for_research == True]
        readiness.append({
            "market": market,
            "eligible_securities": int(len(eligible)),
            "benchmark_present": bool((quality.ticker == ("NIFTY50" if market == "India" else "SP500")).any()),
            "with_ohlc": int(eligible.has_ohlc.fillna(False).sum()) if not eligible.empty else 0,
            "with_volume": int(eligible.has_volume.fillna(False).sum()) if not eligible.empty else 0,
            "earliest_common_candidate": str(eligible.first_date.min()) if not eligible.empty else "",
            "latest_candidate": str(eligible.last_date.max()) if not eligible.empty else "",
        })
    pd.DataFrame(readiness).to_csv(outputs / "v10_market_readiness.csv", index=False)

    experiment_matrix = []
    for market in ("India", "US"):
        for horizon in (20, 40, 60):
            for top_n in (3, 5, 10):
                for cost_bps in (10, 25, 50, 100):
                    experiment_matrix.append({
                        "market": market,
                        "horizon_days": horizon,
                        "top_n": top_n,
                        "cost_bps": cost_bps,
                        "status": "PLANNED",
                        "strategy_baseline": "V091_EVIDENCE_REGIME",
                        "note": "Run only after universe expansion and baseline freeze."
                    })
    pd.DataFrame(experiment_matrix).to_csv(outputs / "v10_robustness_matrix.csv", index=False)

    config = {
        "version": "1.0",
        "baseline": "V0.9.1",
        "baseline_frozen": True,
        "markets": ["India", "US"],
        "initial_target_universe_per_market": 100,
        "target_universe_per_market_phase_2": 250,
        "horizons_days": [20, 40, 60],
        "top_n": [3, 5, 10],
        "cost_bps": [10, 25, 50, 100],
        "execution_mode": "research_only",
        "broker_execution_enabled": False,
        "point_in_time_required": True,
        "next_gate": "expand_universe_then_run_robustness_matrix",
    }
    (outputs / "v10_config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")

    print("V1.0 foundation complete.")
    print(f"Scanned {len(rows)} CSV files.")
    for market in ("India", "US"):
        n = int(((universe.market == market) & (universe.eligible_for_research == True)).sum()) if not universe.empty else 0
        print(f"  {market}: {n} research securities currently available")
    print("Created:")
    for f in ("v10_data_inventory.csv", "v10_universe_manifest.csv", "v10_market_readiness.csv", "v10_robustness_matrix.csv", "v10_config.json"):
        print(f"  outputs/{f}")
