from __future__ import annotations
from pathlib import Path
import numpy as np
import pandas as pd

from .research_v103 import Engine, HYPOTHESES, BENCHMARKS, cap_weights, metrics, load_data
from .lifecycle import latest_states, latest_health_states, state_multiplier, build_lifecycle
from config_v15 import ARMS, RECOVERY_PROTOCOLS, TOP_N, COST_BPS, START, END


class V15Engine(Engine):
    def __init__(self, frames, tickers, benchmark, health, lifecycle, protocol=None, start=START, end=END, prepared_engine=None):
        # The expensive Engine initialization prepares signals + point-in-time IC
        # for ALL horizons. It must happen once per market, not once per arm.
        if prepared_engine is None:
            super().__init__(frames, tickers, benchmark, start=start, end=end)
        else:
            self.__dict__ = prepared_engine.__dict__.copy()
        self.market = BENCHMARKS[benchmark]
        self.health = health
        self.lifecycle = lifecycle
        self.set_protocol(protocol)

    def set_protocol(self, protocol):
        self.protocol = protocol
        self.protocol_name = next((k for k,v in RECOVERY_PROTOCOLS.items() if v == protocol), None)

    def weights_for_arm(self, asof, horizon, arm, prev=None):
        reg, base, _ = self.weights(asof, horizon, prev)
        base = pd.Series(base, index=HYPOTHESES, dtype=float)
        if arm == "baseline":
            return reg, {h: float(base[h]) for h in HYPOTHESES}, {}, {}

        if arm == "health_aware":
            states = latest_health_states(self.health, self.market, horizon, asof)
            mult = {h: {"HEALTHY":1.0,"WATCH":0.7,"WEAK":0.35,"INSUFFICIENT_EVIDENCE":0.75}.get(states[h],0.75) for h in HYPOTHESES}
        else:
            states = latest_states(self.lifecycle, self.market, horizon, asof, protocol=(self.protocol_name if hasattr(self, "protocol_name") else None))
            mult = {h: state_multiplier(states[h], self._latest_step(horizon, h, asof), self.protocol) for h in HYPOTHESES}

        w = base * pd.Series(mult)
        w = cap_weights(w)
        return reg, {h: float(w[h]) for h in HYPOTHESES}, states, mult

    def _latest_step(self, horizon, hypothesis, asof):
        d = self.lifecycle[(self.lifecycle.market == self.market) & (self.lifecycle.horizon_days == horizon) & (self.lifecycle.hypothesis == hypothesis) & (self.lifecycle.date < pd.Timestamp(asof))]
        if self.protocol_name is not None and 'protocol' in d.columns:
            d = d[d.protocol == self.protocol_name]
        if d.empty:
            return 0
        return int(d.sort_values("date").iloc[-1]["recovery_step"])

    def backtest_arm(self, horizon, arm, topn=TOP_N, cost_bps=COST_BPS, rebalance=None):
        if rebalance is None:
            rebalance = horizon
        dates = sorted(set().union(*[set(self.frames[t].index) for t in self.tickers]))
        dates = pd.DatetimeIndex([d for d in dates if self.start <= d <= self.end])
        rb = list(dates[::rebalance])
        if len(rb) < 2:
            return pd.DataFrame(), []

        capital = 100000.0
        prev_pos = {}
        prev_hw = None
        daily, trades = [], []
        cost = cost_bps / 10000.0

        for i in range(len(rb) - 1):
            rbd, endd = rb[i], rb[i+1]
            reg, hw, states, mult = self.weights_for_arm(rbd, horizon, arm, prev_hw)
            prev_hw = hw
            scores = self.scores(rbd, hw)
            cand = sorted(scores.items(), key=lambda z: z[1], reverse=True)
            selected = [t for t, s in cand if np.isfinite(s) and s > 0][:topn]
            ew = 1.0 / len(selected) if selected else 0.0
            new = {t: ew for t in selected}
            turnover = sum(abs(new.get(t, 0) - prev_pos.get(t, 0)) for t in set(new) | set(prev_pos))
            tx = turnover * cost
            interval = dates[(dates > rbd) & (dates <= endd)]
            value = capital * (1 - tx)
            first = True

            for dt in interval:
                ret, used = 0.0, 0
                for t, wt in new.items():
                    d = self.frames[t]
                    if dt not in d.index:
                        continue
                    p = d.index.get_loc(dt)
                    p = p.start if isinstance(p, slice) else p
                    if p == 0:
                        continue
                    ret += wt * (float(d.iloc[p].close) / float(d.iloc[p-1].close) - 1.0)
                    used += 1
                if used:
                    value *= 1 + ret
                daily.append({
                    "date": dt, "equity": value, "daily_return": ret if used else 0.0,
                    "selected_count": len(selected), "turnover": turnover if first else 0.0,
                    "transaction_cost": tx if first else 0.0, "market": self.market,
                    "arm": arm, "horizon_days": horizon, "top_n": topn,
                    "cost_bps": cost_bps, "rebalance_days": rebalance, "regime": reg,
                })
                first = False

            capital = value
            trades.append({
                "date": rbd, "turnover": turnover, "transaction_cost": tx,
                "selected": "|".join(selected), "regime": reg, "market": self.market,
                "arm": arm, "horizon_days": horizon, "top_n": topn,
                "cost_bps": cost_bps, "rebalance_days": rebalance,
                "weights": "|".join(f"{h}:{hw[h]:.6f}" for h in HYPOTHESES),
                "states": "|".join(f"{h}:{states.get(h, 'BASELINE')}" for h in HYPOTHESES),
                "multipliers": "|".join(f"{h}:{mult.get(h, 1.0):.4f}" for h in HYPOTHESES),
            })
            prev_pos = new

        e = pd.DataFrame(daily)
        if e.empty:
            return e, trades
        e = e.drop_duplicates("date").set_index("date").sort_index()
        return e, trades


def run_v15(root: str | Path):
    root = Path(root).resolve()
    out = root / "outputs"
    out.mkdir(exist_ok=True)
    approved = out / "v10_approved_universe.csv"
    health_path = out / "v12_hypothesis_health_timeline.csv"
    ic_path = out / "v11_daily_ic.csv"
    for p in [approved, health_path, ic_path]:
        if not p.exists():
            raise FileNotFoundError(f"Missing required input: {p}")

    universe = pd.read_csv(approved)
    required = {"market", "ticker"}
    if not required.issubset(universe.columns):
        raise ValueError(f"Approved universe missing {sorted(required-set(universe.columns))}")
    health = pd.read_csv(health_path)
    ic = pd.read_csv(ic_path)
    lifecycle_parts = []
    for name, protocol in RECOVERY_PROTOCOLS.items():
        x = build_lifecycle(health, ic, protocol)
        x["protocol"] = name
        x["weight_multiplier"] = [state_multiplier(s, st, protocol) for s, st in zip(x.lifecycle_state, x.recovery_step)]
        lifecycle_parts.append(x)
    lifecycle = pd.concat(lifecycle_parts, ignore_index=True)
    # Balanced is the canonical event stream; protocol-specific lifecycle state is recomputed inside each engine.
    lifecycle.to_csv(out / "v15_lifecycle_events.csv", index=False)

    frames = load_data(root)
    summary, wf, trades, recovery = [], [], [], []

    for benchmark, market in BENCHMARKS.items():
        tickers = []
        for t in universe.loc[universe.market == market, "ticker"].astype(str):
            k = ''.join(ch for ch in t.upper() if ch.isalnum())
            if k in frames:
                tickers.append(k)
        if not tickers:
            raise RuntimeError(f"No loaded approved securities for {market}")

        # Build the expensive research engine ONCE for this market. It prepares
        # all three horizons in one pass. Each portfolio arm then reuses that
        # immutable research state and changes only lifecycle multipliers.
        print(f"[1/6] Preparing research engine once for {market} ({len(tickers)} securities)...", flush=True)
        base_engine = Engine(frames, tickers, benchmark, start=START, end=END)
        engine = V15Engine(frames, tickers, benchmark, health, lifecycle, protocol=None, prepared_engine=base_engine)
        print(f"[2/6] Research engine ready for {market}.", flush=True)

        for horizon in [20, 40, 60]:
            for arm in ARMS:
                protocol = None
                if arm.startswith("lifecycle_"):
                    protocol = RECOVERY_PROTOCOLS[arm.replace("lifecycle_", "")]
                engine.set_protocol(protocol)
                print(f"[3/6] Running {market} {horizon}d {arm}...", flush=True)
                edf, tr = engine.backtest_arm(horizon, arm, topn=TOP_N, cost_bps=COST_BPS, rebalance=horizon)
                if edf.empty:
                    raise RuntimeError(f"Portfolio arm produced no equity curve: {market} {horizon} {arm}")
                m = metrics(edf)
                m.update({"market": market, "arm": arm, "horizon_days": horizon, "top_n": TOP_N,
                          "cost_bps": COST_BPS, "rebalance_days": horizon, "observations": len(edf)})
                summary.append(m)
                trades.extend(tr)
                print(f"      COMPLETE {market} {horizon}d {arm}: CAGR={m.get('cagr', float('nan')):.2%}, Sharpe={m.get('sharpe', float('nan')):.2f}, DD={m.get('max_drawdown', float('nan')):.2%}", flush=True)
                edf.reset_index().to_csv(out / f"v15_equity_{market}_{horizon}d_{arm}.csv", index=False)

                for year, g in edf.groupby(edf.index.year):
                    ym = metrics(g)
                    ym.update({"market": market, "arm": arm, "horizon_days": horizon, "top_n": TOP_N,
                               "cost_bps": COST_BPS, "rebalance_days": horizon, "year": int(year),
                               "observations": len(g)})
                    wf.append(ym)

    print("[5/6] Writing portfolio outputs...", flush=True)
    summary_df = pd.DataFrame(summary)
    wf_df = pd.DataFrame(wf)
    trades_df = pd.DataFrame(trades)
    summary_df.to_csv(out / "v15_arm_comparison.csv", index=False)
    wf_df.to_csv(out / "v15_walkforward.csv", index=False)
    trades_df.to_csv(out / "v15_trades.csv", index=False)

    # Lifecycle state diagnostic, separated from portfolio performance.
    recovery = (lifecycle.groupby(["protocol", "market", "horizon_days", "lifecycle_state"], dropna=False)
                .agg(observations=("date", "size"), mean_ic=("ic", "mean"),
                     positive_ic_share=("ic", lambda s: float((s.dropna() > 0).mean()) if s.notna().any() else np.nan),
                     mean_weight_multiplier=("weight_multiplier", "mean"))
                .reset_index())
    recovery.to_csv(out / "v15_recovery_performance.csv", index=False)

    # Hard success gate: exactly 30 portfolio configurations and all five arms.
    expected = 2 * 3 * 5
    if len(summary_df) != expected or set(summary_df.arm) != set(ARMS):
        raise RuntimeError(f"V1.5 portfolio gate failed: expected {expected} rows and arms {ARMS}; got {len(summary_df)} rows and {sorted(summary_df.arm.unique())}")
    if not {"cagr", "sharpe", "max_drawdown", "total_return"}.issubset(summary_df.columns):
        raise RuntimeError("V1.5 portfolio gate failed: performance metrics missing.")
    if len(wf_df) < expected:
        raise RuntimeError("V1.5 portfolio gate failed: walk-forward output is incomplete.")

    print("[6/6] HARD SUCCESS GATE PASSED: 30 portfolio configurations generated.", flush=True)
    print("V1.5 portfolio-complete lifecycle experiment passed.")
    for p in ["v15_arm_comparison.csv", "v15_walkforward.csv", "v15_recovery_performance.csv", "v15_lifecycle_events.csv", "v15_trades.csv"]:
        print(" -", p)
