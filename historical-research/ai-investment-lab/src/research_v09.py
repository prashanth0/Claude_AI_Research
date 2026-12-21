
from pathlib import Path
import numpy as np
import pandas as pd
from .features import normalize_yahoo

CUTOFF = pd.Timestamp("2023-01-01")
END = pd.Timestamp("2026-09-28")
BENCHMARKS = {"NIFTY50", "SP500"}

MARKET_MAP = {
    "ASIANPAINT":"India","AXISBANK":"India","BAJFINANCE":"India","BHARTIARTL":"India",
    "HDFCBANK":"India","ICICIBANK":"India","INFY":"India","ITC":"India","KOTAKBANK":"India",
    "LT":"India","NIFTY50":"India","RELIANCE":"India","SBIN":"India","SUNPHARMA":"India","TCS":"India",
    "AAPL":"US","AMZN":"US","AVGO":"US","BRK-B":"US","GOOGL":"US","JPM":"US","LLY":"US",
    "META":"US","MSFT":"US","NVDA":"US","SP500":"US","TSLA":"US","V":"US"
}

HYPOTHESES = [
    "H01_momentum20","H02_momentum60","H03_trend200","H04_volume_momentum",
    "H05_lowvol_momentum","H06_breakout_volume","H07_trend_momentum",
    "H08_momentum_trend_volume"
]
HORIZONS = (20, 40, 60)
TOP_N = 5
COST_BPS = 10
ROLLING_LOOKBACK = 252
MIN_HISTORY = 126

# V0.9.1 experiment controls. These are fixed ex-ante and are not tuned on the
# validation results:
MAX_HYPOTHESIS_WEIGHT = 0.40
REGIME_MAX_INFLUENCE = 0.65
REGIME_FULL_CONFIDENCE_OBS = 20
WEIGHT_STABILITY = 0.70

def load():
    frames = {}
    for p in sorted(Path("data").glob("*.csv")):
        try:
            d = normalize_yahoo(pd.read_csv(p, index_col=0, parse_dates=True))
            d = d[~d.index.duplicated(keep="last")].dropna(subset=["close"]).sort_index()
            if len(d):
                frames[p.stem] = d
        except Exception as e:
            print("Skipping", p.name, e)
    return frames

def market_of(t):
    return MARKET_MAP.get(t)

def vol_median_before(frames, cutoff, tickers):
    vals = []
    for t in tickers:
        vals.extend(frames[t].loc[frames[t].index < cutoff, "vol_20"].dropna().tolist())
    return float(np.median(vals)) if vals else np.nan

def signal(name, d, vol_median):
    if name == "H01_momentum20": return d["ret_20"]
    if name == "H02_momentum60": return d["ret_60"]
    if name == "H03_trend200": return d["sma_200_gap"]
    if name == "H04_volume_momentum": return d["ret_20"].where(d["volume_ratio20"] > 1)
    if name == "H05_lowvol_momentum": return d["ret_20"].where(d["vol_20"] < vol_median)
    if name == "H06_breakout_volume":
        return d["ret_20"].where((d["high60_gap"] >= -0.02) & (d["volume_ratio20"] > 1))
    if name == "H07_trend_momentum":
        return d["ret_20"].where((d["sma_200_gap"] > 0) & (d["ret_20"] > 0))
    if name == "H08_momentum_trend_volume":
        return d["ret_20"].where((d["ret_20"] > 0) & (d["sma_200_gap"] > 0) & (d["volume_ratio20"] > 1))
    raise ValueError(name)

def robust_z(s):
    s = pd.Series(s, dtype=float)
    med = s.median()
    mad = (s - med).abs().median()
    if not np.isfinite(mad) or mad < 1e-12:
        std = s.std(ddof=0)
        return (s - med) / (std if np.isfinite(std) and std > 1e-12 else 1.0)
    return (s - med) / (1.4826 * mad)

def build_signals(frames, tickers, threshold_cutoff):
    vm = vol_median_before(frames, threshold_cutoff, tickers)
    return {t: {h: signal(h, frames[t], vm) for h in HYPOTHESES} for t in tickers}

def benchmark_regime(frames, benchmark, date, benchmark_vol_median):
    d = frames[benchmark]
    hist = d.loc[:date]
    if hist.empty or len(hist) < 200:
        return "UNKNOWN", np.nan, np.nan, np.nan, np.nan
    row = hist.iloc[-1]
    trend = row["sma_200_gap"]
    mom = row["ret_60"]
    vol = row["vol_20"]
    if not np.isfinite(trend) or not np.isfinite(mom):
        return "UNKNOWN", trend, mom, vol, np.nan
    if trend > 0 and mom > 0:
        regime = "BULL"
    elif trend < 0 and mom < 0:
        regime = "BEAR"
    else:
        regime = "NEUTRAL"
    vol_state = "HIGH_VOL" if np.isfinite(vol) and np.isfinite(benchmark_vol_median) and vol > benchmark_vol_median else "NORMAL_VOL"
    return regime + "_" + vol_state, float(trend), float(mom), float(vol), float(benchmark_vol_median)

def forward_return_at(frames, ticker, date, horizon):
    d = frames[ticker]
    if date not in d.index:
        return np.nan
    pos = d.index.get_loc(date)
    if isinstance(pos, slice):
        pos = pos.start
    target = pos + horizon
    if target >= len(d):
        return np.nan
    a = float(d.iloc[pos]["close"])
    b = float(d.iloc[target]["close"])
    if a <= 0:
        return np.nan
    return b / a - 1.0

# ---------------------------------------------------------------------------
# V0.9.1 performance engine
# ---------------------------------------------------------------------------
# The original V0.9.1 implementation recalculated the same cross-sectional ICs
# many times: once per hypothesis, horizon, rebalance date, and validation run.
# This version calculates the daily point-in-time IC series once per backtest
# universe and then uses rolling means. The investment rules are unchanged.

_IC_CACHE = {}


def _build_ic_cache(frames, signals, tickers, start, end, regime_fn):
    """Build daily IC observations with an explicit point-in-time realization date.

    A cross-sectional IC calculated on signal date ``dt`` uses forward returns
    ending on different trading dates across securities.  The IC observation is
    therefore not eligible for a rebalance until the latest forward-return end
    date used in that observation has already occurred.  V0.9.1 incorrectly
    treated every IC row as immediately available; V0.9.1 records ``realized_by``
    and filters on it before using any observation for weights.
    """
    # Cache the full IC history once per signal universe. The previous build
    # keyed the cache by ``end`` (often the current rebalance date), which
    # forced the entire historical IC calculation to run again at every
    # rebalance. That is the main reason V0.9.1 could take hours on a 4 GB
    # laptop. Point-in-time safety is preserved by filtering observations by
    # their explicit ``realized_by`` date when weights are requested.
    cache_end = pd.Timestamp(END)
    key = (id(signals), pd.Timestamp(start), cache_end)
    if key in _IC_CACHE:
        return _IC_CACHE[key]

    all_dates = sorted(set().union(*[set(frames[t].index) for t in tickers]))
    dates = pd.DatetimeIndex([d for d in all_dates if pd.Timestamp(start) <= d <= cache_end])
    regimes = {dt: regime_fn(dt) for dt in dates}

    daily = {h: pd.DataFrame(index=dates, columns=HYPOTHESES, dtype=float) for h in HORIZONS}
    daily_regime = {h: {} for h in HORIZONS}
    realized_by = {h: pd.DataFrame(pd.NaT, index=dates, columns=HYPOTHESES, dtype="datetime64[ns]") for h in HORIZONS}

    # Forward returns and their exact realization dates are precomputed once.
    fwd = {h: {} for h in HORIZONS}
    fwd_realized = {h: {} for h in HORIZONS}
    for t in tickers:
        d = frames[t]
        idx = d.index
        for h in HORIZONS:
            s = d["close"].shift(-h) / d["close"] - 1.0
            fwd[h][t] = s
            # The h-session forward return from idx[i] becomes known at idx[i+h].
            realization = pd.Series(pd.NaT, index=idx, dtype="datetime64[ns]")
            if h < len(idx):
                realization.iloc[:-h] = idx[h:]
            fwd_realized[h][t] = realization

    # One pass over dates. Each IC observation carries the latest realization
    # date among the securities actually used in its cross-sectional sample.
    for dt in dates:
        reg = regimes[dt]
        for h in HORIZONS:
            row = {}
            used_realization_dates = []
            for hyp in HYPOTHESES:
                xs, ys, rds = [], [], []
                for t in tickers:
                    s = signals[t][hyp].get(dt, np.nan)
                    y = fwd[h][t].get(dt, np.nan)
                    rd = fwd_realized[h][t].get(dt, pd.NaT)
                    if pd.notna(s) and pd.notna(y) and pd.notna(rd):
                        xs.append(float(s))
                        ys.append(float(y))
                        rds.append(pd.Timestamp(rd))
                if len(xs) >= 5 and np.std(xs) > 0 and np.std(ys) > 0:
                    row[hyp] = float(np.corrcoef(xs, ys)[0, 1])
                    used_realization_dates.extend(rds)

            if row:
                daily[h].loc[dt, list(row.keys())] = list(row.values())
                # Record the realization date separately for each hypothesis.
                # This avoids delaying one hypothesis merely because another
                # hypothesis had a different/more sparse signal sample.
                for hyp in row:
                    hyp_dates = []
                    for t in tickers:
                        s = signals[t][hyp].get(dt, np.nan)
                        y = fwd[h][t].get(dt, np.nan)
                        rd = fwd_realized[h][t].get(dt, pd.NaT)
                        if pd.notna(s) and pd.notna(y) and pd.notna(rd):
                            hyp_dates.append(pd.Timestamp(rd))
                    if hyp_dates:
                        realized_by[h].loc[dt, hyp] = max(hyp_dates)

            if reg != "UNKNOWN":
                if reg not in daily_regime[h]:
                    daily_regime[h][reg] = pd.DataFrame(index=dates, columns=HYPOTHESES, dtype=float)
                for hyp, value in row.items():
                    daily_regime[h][reg].loc[dt, hyp] = value

    _IC_CACHE[key] = (dates, regimes, daily, daily_regime, realized_by)
    return _IC_CACHE[key]

def _rolling_mean(series, asof, realized_by=None, lookback=ROLLING_LOOKBACK):
    """Return the mean of observations known strictly before ``asof``.

    When ``realized_by`` is supplied, an observation is eligible only when the
    entire forward-return sample used to compute it was realized before asof.
    """
    x = series.loc[series.index < asof]
    if realized_by is not None:
        eligible = realized_by.loc[x.index] < pd.Timestamp(asof)
        x = x.loc[eligible]
    x = x.dropna().tail(lookback)
    return (float(x.mean()), int(len(x))) if len(x) else (np.nan, 0)

def historical_ic(frames, signals, tickers, asof, hypothesis, horizon, regime_fn):
    dates, regimes, daily, daily_regime, realized_by = _build_ic_cache(
        frames, signals, tickers, min(frames[t].index.min() for t in tickers), END, regime_fn
    )
    return _rolling_mean(daily[horizon][hypothesis], asof, realized_by[horizon][hypothesis])


def regime_ic(frames, signals, tickers, asof, hypothesis, horizon, regime_fn, target_regime):
    dates, regimes, daily, daily_regime, realized_by = _build_ic_cache(
        frames, signals, tickers, min(frames[t].index.min() for t in tickers), END, regime_fn
    )
    table = daily_regime[horizon].get(target_regime)
    if table is None:
        return np.nan, 0
    return _rolling_mean(table[hypothesis], asof, realized_by[horizon][hypothesis])

def _cap_weights(weights, cap=MAX_HYPOTHESIS_WEIGHT):
    """Cap individual weights and redistribute excess proportionally."""
    w = pd.Series(weights, dtype=float).fillna(0.0)
    if w.sum() <= 0:
        return pd.Series(1.0 / len(w), index=w.index)
    w = w / w.sum()
    for _ in range(20):
        over = w > cap + 1e-12
        if not over.any():
            break
        excess = float((w[over] - cap).sum())
        w[over] = cap
        under = ~over
        room = (cap - w[under]).clip(lower=0)
        if not under.any() or room.sum() <= 1e-12:
            break
        w[under] += excess * room / room.sum()
    return w / w.sum()


def compute_weights(frames, signals, tickers, asof, horizon, regime_fn, previous_weights=None):
    current_regime = regime_fn(asof)
    rows = []
    scores = {}
    for h in HYPOTHESES:
        ic, n = historical_ic(frames, signals, tickers, asof, h, horizon, regime_fn)
        ric, rn = (np.nan, 0)
        if current_regime != "UNKNOWN":
            ric, rn = regime_ic(frames, signals, tickers, asof, h, horizon, regime_fn, current_regime)

        # Evidence-aware regime influence:
        # 0 observations -> no regime influence; 20+ observations -> full
        # pre-specified 65% regime influence.
        confidence = min(float(rn) / REGIME_FULL_CONFIDENCE_OBS, 1.0) if rn else 0.0
        regime_influence = REGIME_MAX_INFLUENCE * confidence

        if pd.notna(ric) and rn >= 3:
            rolling_component = ic if pd.notna(ic) else 0.0
            regime_component = ric
            raw = (1.0 - regime_influence) * rolling_component + regime_influence * regime_component
        else:
            raw = ic if pd.notna(ic) else 0.0

        scores[h] = float(raw)
        rows.append({
            "asof": asof, "horizon_days": horizon, "regime": current_regime,
            "hypothesis": h, "rolling_ic": ic, "regime_ic": ric,
            "rolling_obs": n, "regime_obs": rn,
            "regime_confidence": confidence,
            "regime_influence": regime_influence,
            "raw_score": float(raw)
        })

    vals = np.array([np.clip(scores[h], -0.10, 0.10) for h in HYPOTHESES], dtype=float)
    temp = 0.05
    ex = np.exp(vals / temp - np.max(vals / temp))
    uncapped = ex / ex.sum() if ex.sum() else np.ones(len(HYPOTHESES))/len(HYPOTHESES)
    weights = pd.Series(uncapped, index=HYPOTHESES, dtype=float)
    capped = _cap_weights(weights)

    # Stability control: blend the newly inferred allocation with the prior
    # rebalance allocation. This discourages noisy hypothesis switching.
    if previous_weights is not None and len(previous_weights):
        prev = pd.Series(previous_weights, index=HYPOTHESES, dtype=float).fillna(0.0)
        if prev.sum() > 0:
            prev = prev / prev.sum()
            weights = WEIGHT_STABILITY * capped + (1.0 - WEIGHT_STABILITY) * prev
            weights = _cap_weights(weights)
        else:
            weights = capped
    else:
        weights = capped

    for i, h in enumerate(HYPOTHESES):
        rows[i]["uncapped_weight"] = float(uncapped[i])
        rows[i]["capped_weight"] = float(capped.iloc[i])
        rows[i]["weight"] = float(weights.iloc[i])
        rows[i]["previous_weight"] = (
            float(previous_weights.get(h, 0.0))
            if previous_weights is not None else np.nan
        )
        rows[i]["weight_change"] = (
            float(weights.iloc[i] - previous_weights.get(h, 0.0))
            if previous_weights is not None else np.nan
        )
    return current_regime, pd.DataFrame(rows)

def portfolio_signal_scores(frames, signals, tickers, asof, hypothesis_weights):
    vals = {}
    for t in tickers:
        pieces = []
        for h, w in hypothesis_weights.items():
            s = signals[t][h].get(asof, np.nan)
            if pd.notna(s):
                pieces.append((h, float(s), float(w)))
        if not pieces:
            continue
        raw = pd.Series([p[1] for p in pieces], index=[p[0] for p in pieces])
        z = robust_z(raw)
        score = sum(float(z[h]) * w for h, _, w in pieces)
        vals[t] = float(score)
    return vals

def metrics(edf):
    if edf.empty:
        return {}
    r = edf["daily_return"].dropna()
    eq = edf["equity"]
    total = eq.iloc[-1] / eq.iloc[0] - 1
    days = max((edf.index[-1] - edf.index[0]).days, 1)
    cagr = (eq.iloc[-1] / eq.iloc[0]) ** (365.25 / days) - 1
    vol = r.std(ddof=1) * np.sqrt(252) if len(r) > 1 else np.nan
    sharpe = r.mean() / r.std(ddof=1) * np.sqrt(252) if len(r) > 1 and r.std(ddof=1) > 0 else np.nan
    mdd = (eq / eq.cummax() - 1).min()
    return {
        "total_return": float(total), "cagr": float(cagr),
        "annualized_volatility": float(vol), "sharpe": float(sharpe),
        "max_drawdown": float(mdd)
    }

def run_v091_backtest(frames, tickers, benchmark, horizon, start, end, topn=TOP_N, cost_bps=COST_BPS):
    tickers = [t for t in tickers if t in frames]
    if not tickers or benchmark not in frames:
        return pd.DataFrame(), [], pd.DataFrame(), pd.DataFrame()

    # Each backtest period can have a different point-in-time threshold, so
    # start a fresh IC cache for this backtest. Within the backtest, the cache
    # is reused across every rebalance/horizon calculation.
    _IC_CACHE.clear()
    threshold_cutoff = pd.Timestamp(start)
    signals = build_signals(frames, tickers, threshold_cutoff)

    dates = sorted(set().union(*[set(frames[t].index) for t in tickers]))
    dates = pd.DatetimeIndex([d for d in dates if pd.Timestamp(start) <= d <= pd.Timestamp(end)])
    rb = list(dates[::horizon])
    if len(rb) < 2:
        return pd.DataFrame(), [], pd.DataFrame(), pd.DataFrame()

    # Benchmark volatility threshold is trained strictly before validation start.
    bd = frames[benchmark]
    bpre = bd.loc[bd.index < pd.Timestamp(start), "vol_20"].dropna()
    bvol = float(np.median(bpre)) if len(bpre) else np.nan

    # Regime function uses only benchmark information through the requested date.
    def regime_fn(dt):
        return benchmark_regime(frames, benchmark, dt, bvol)[0]

    capital = 100000.0
    prev = {}
    previous_hypothesis_weights = None
    daily, trades, weights_log, regime_log = [], [], [], []
    cost = cost_bps / 10000.0

    for i in range(len(rb)-1):
        rbd = rb[i]
        endd = rb[i+1]
        regime, tr_gap, mom60, vol20, bvol_m = benchmark_regime(frames, benchmark, rbd, bvol)

        # Dynamic weights use only observations strictly before the rebalance date.
        current_regime, wdf = compute_weights(
            frames, signals, tickers, rbd, horizon, regime_fn,
            previous_weights=previous_hypothesis_weights
        )
        for rec in wdf.to_dict("records"):
            weights_log.append(rec)

        scores = portfolio_signal_scores(frames, signals, tickers, rbd, {r["hypothesis"]: r["weight"] for r in wdf.to_dict("records")})
        cand = sorted(scores.items(), key=lambda x: x[1], reverse=True)
        selected = [t for t, score in cand if np.isfinite(score) and score > 0][:topn]
        w = 1 / len(selected) if selected else 0
        new = {t:w for t in selected}

        turnover = sum(abs(new.get(t,0)-prev.get(t,0)) for t in set(new)|set(prev))
        tx = turnover * cost

        interval = dates[(dates > rbd) & (dates <= endd)]
        value = capital * (1 - tx)
        first = True
        for date in interval:
            ret = 0.0
            used = 0
            for t, wt in new.items():
                d = frames[t]
                if date not in d.index:
                    continue
                pos = d.index.get_loc(date)
                if isinstance(pos, slice):
                    pos = pos.start
                if pos == 0:
                    continue
                prev_close = float(d.iloc[pos-1]["close"])
                cur_close = float(d.iloc[pos]["close"])
                ret += wt * (cur_close / prev_close - 1)
                used += 1
            if used:
                value *= 1 + ret
            daily.append({
                "date": date, "equity": value, "daily_return": ret if used else 0.0,
                "selected_count": len(selected), "turnover": turnover if first else 0,
                "transaction_cost": tx if first else 0,
                "hypothesis": "V091_EVIDENCE_REGIME", "horizon_days": horizon,
                "top_n": topn, "cost_bps": cost_bps, "regime": regime,
                "benchmark_trend_gap": tr_gap, "benchmark_ret60": mom60,
                "benchmark_vol20": vol20
            })
            first = False

        capital = value
        trades.append({
            "date": rbd, "selected": "|".join(selected), "turnover": turnover,
            "transaction_cost": tx, "regime": regime,
            "benchmark_trend_gap": tr_gap, "benchmark_ret60": mom60,
            "benchmark_vol20": vol20, "hypothesis": "V091_EVIDENCE_REGIME",
            "horizon_days": horizon, "top_n": topn, "cost_bps": cost_bps
        })
        regime_log.append({
            "date": rbd, "market": market_of(benchmark), "regime": regime,
            "horizon_days": horizon, "selected_count": len(selected),
            "benchmark_trend_gap": tr_gap, "benchmark_ret60": mom60,
            "benchmark_vol20": vol20
        })
        prev = new

    edf = pd.DataFrame(daily)
    if edf.empty:
        return edf, trades, pd.DataFrame(weights_log), pd.DataFrame(regime_log)
    edf = edf.drop_duplicates("date").set_index("date").sort_index()
    return edf, trades, pd.DataFrame(weights_log), pd.DataFrame(regime_log)

def run_fixed_v07(frames, tickers, name, horizon, start, end, topn=TOP_N, cost_bps=COST_BPS):
    # Minimal fixed baseline matching V0.7's rules, retained for direct comparison.
    tickers = [t for t in tickers if t in frames]
    if not tickers:
        return pd.DataFrame(), []
    vm = vol_median_before(frames, pd.Timestamp(start), tickers)
    sig = {t: signal(name, frames[t], vm) for t in tickers}
    dates = sorted(set().union(*[set(frames[t].index) for t in tickers]))
    dates = pd.DatetimeIndex([d for d in dates if pd.Timestamp(start) <= d <= pd.Timestamp(end)])
    rb = list(dates[::horizon])
    capital, prev = 100000.0, {}
    daily, trades = [], []
    cost = cost_bps/10000.0
    for i in range(len(rb)-1):
        rbd, endd = rb[i], rb[i+1]
        cand=[]
        for t in tickers:
            if rbd not in frames[t].index: continue
            x=sig[t].get(rbd,np.nan)
            if pd.notna(x) and x>0: cand.append((t,float(x)))
        cand.sort(key=lambda x:x[1], reverse=True)
        selected=[t for t,_ in cand[:topn]]
        w=1/len(selected) if selected else 0
        new={t:w for t in selected}
        turnover=sum(abs(new.get(t,0)-prev.get(t,0)) for t in set(new)|set(prev))
        tx=turnover*cost
        interval=dates[(dates>rbd)&(dates<=endd)]
        value=capital*(1-tx); first=True
        for date in interval:
            ret=0.0; used=0
            for t,wt in new.items():
                d=frames[t]
                if date not in d.index: continue
                pos=d.index.get_loc(date)
                if isinstance(pos,slice): pos=pos.start
                if pos==0: continue
                ret += wt*(float(d.iloc[pos]["close"])/float(d.iloc[pos-1]["close"])-1)
                used += 1
            if used: value*=1+ret
            daily.append({"date":date,"equity":value,"daily_return":ret if used else 0.0})
            first=False
        capital=value
        trades.append({"date":rbd,"turnover":turnover,"transaction_cost":tx})
        prev=new
    edf=pd.DataFrame(daily)
    if edf.empty: return edf,trades
    return edf.drop_duplicates("date").set_index("date").sort_index(), trades

def run_v091():
    frames = load()
    if not frames:
        raise RuntimeError("No CSV files found.")
    known = [t for t in frames if market_of(t) in ("India","US") and t not in BENCHMARKS]
    outputs = Path("outputs")
    outputs.mkdir(exist_ok=True)

    all_summary, wf_summary, regime_rows, weight_frames, trade_frames = [], [], [], [], []
    for market, benchmark in (("India","NIFTY50"),("US","SP500")):
        universe = [t for t in known if market_of(t)==market]
        for horizon in HORIZONS:
            print(f"Running V0.9.1 full-period: {market} {horizon}d")
            e, tr, wlog, rlog = run_v091_backtest(frames, universe, benchmark, horizon, CUTOFF, END)
            if e.empty:
                continue
            m = metrics(e)
            all_summary.append({
                "market": market, "strategy": "V091_EVIDENCE_REGIME", "horizon_days": horizon,
                "top_n": TOP_N, "cost_bps": COST_BPS,
                "start_date": e.index.min().date(), "end_date": e.index.max().date(),
                "rebalance_count": len(tr), "average_selected_count": e.selected_count.mean(),
                "total_turnover": sum(x["turnover"] for x in tr),
                "total_transaction_cost": sum(x["transaction_cost"] for x in tr), **m
            })
            if not wlog.empty:
                wlog["market"] = market
                weight_frames.append(wlog)
            if not rlog.empty:
                regime_rows.append(rlog)
            if tr:
                tf = pd.DataFrame(tr); tf["market"] = market; trade_frames.append(tf)

            # Year-by-year, with each year treated as a fresh validation period.
            for year in (2023,2024,2025,2026):
                start = pd.Timestamp(f"{year}-01-01")
                end = END if year==2026 else pd.Timestamp(f"{year}-12-31")
                print(f"Running V0.9.1 walk-forward: {market} {year} {horizon}d")
                ey, ty, _, ry = run_v091_backtest(frames, universe, benchmark, horizon, start, end)
                if not ey.empty:
                    wf_summary.append({
                        "market": market, "validation_year": year,
                        "strategy": "V091_EVIDENCE_REGIME", "horizon_days": horizon,
                        "train_cutoff": start.date(), **metrics(ey)
                    })

    pd.DataFrame(all_summary).to_csv(outputs/"v091_portfolio_summary.csv", index=False)
    pd.DataFrame(wf_summary).to_csv(outputs/"v091_walkforward.csv", index=False)

    if regime_rows:
        pd.concat(regime_rows, ignore_index=True).to_csv(outputs/"v091_regime_summary.csv", index=False)
    if weight_frames:
        pd.concat(weight_frames, ignore_index=True).to_csv(outputs/"v091_signal_weights.csv", index=False)
    if trade_frames:
        pd.concat(trade_frames, ignore_index=True).to_csv(outputs/"v091_trades.csv", index=False)

    # Direct comparison against each V0.7 fixed hypothesis using identical dates/cost/top-N.
    compare=[]
    for market, benchmark in (("India","NIFTY50"),("US","SP500")):
        universe=[t for t in known if market_of(t)==market]
        for horizon in HORIZONS:
            print(f"Running V0.9.1 comparison: {market} {horizon}d")
            e8, tr8, _, _ = run_v091_backtest(frames, universe, benchmark, horizon, CUTOFF, END)
            if not e8.empty:
                compare.append({"market":market,"strategy":"V091_EVIDENCE_REGIME","horizon_days":horizon,**metrics(e8)})
            for name in HYPOTHESES:
                e7,tr7=run_fixed_v07(frames,universe,name,horizon,CUTOFF,END,TOP_N,COST_BPS)
                if not e7.empty:
                    compare.append({"market":market,"strategy":name,"horizon_days":horizon,**metrics(e7)})
    pd.DataFrame(compare).to_csv(outputs/"v091_vs_v07.csv", index=False)

    pd.DataFrame([{
        "ticker":t,"market":market_of(t),"rows":len(frames[t]),
        "first_date":frames[t].index.min().date(),"last_date":frames[t].index.max().date()
    } for t in sorted(frames)]).to_csv(outputs/"v091_data_quality.csv", index=False)

    print(f"V0.9.1 complete. Processed {len(frames)} CSV files.")
    print(f"Research universe: {len(known)} securities across India and US.")
    print("Created:")
    for f in ("v091_portfolio_summary.csv","v091_walkforward.csv",
              "v091_regime_summary.csv","v091_signal_weights.csv",
              "v091_trades.csv","v091_vs_v07.csv","v091_data_quality.csv"):
        print("  outputs/"+f)


if __name__ == "__main__":
    run_v091()
