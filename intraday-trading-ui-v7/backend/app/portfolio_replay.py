"""Bounded synthetic replay adapter. No market transport or evidence admission."""
from dataclasses import dataclass
from math import isfinite, isclose
from .portfolio_accounting import SyntheticPortfolio, Decision, stamp, number
from .universe_identity import verify_scheduled_rows
from .universe_eligibility import instant
from .validation_contract import eligible_at_prefix, eligible_outcomes_at_prefix
from .empirical_validation import economic_metrics

@dataclass(frozen=True)
class Quote:
    security_id: str
    observed_at: object
    available_at: object
    price: float
    source: str

@dataclass(frozen=True)
class Frame:
    at: object
    quotes: tuple[Quote, ...]
    decision: Decision | None = None

@dataclass(frozen=True)
class ReplayConfig:
    initial_cash: float
    cost_bps: float
    exchange: str
    schedule_digest: str


def replay(config, universe, schedule, rows, frames, predictors, training):
    """Recompute from scratch. Explicit caller-supplied synthetic signal lineage.

    One exchange; exactly one execution per scheduled decision. Prices must be
    observed and available at the valuation instant. No stale marks or delayed fills.
    Training records are checked for maturity, not used to fit a signal here.
    """
    verify_scheduled_rows(universe, schedule, config.schedule_digest, rows)
    keys = schedule.keys()
    if any(e != config.exchange for e,t in keys):
        raise ValueError('Single exchange required')
    engine = SyntheticPortfolio(config.initial_cash, cost_bps=config.cost_bps, evidence_class='SYNTHETIC_ONLY')
    consumed = set()
    for frame in frames:
        at = stamp(frame.at)
        marks = {}
        for q in frame.quotes:
            if stamp(q.observed_at) != at or stamp(q.available_at) != at or not q.source or q.security_id in marks:
                raise ValueError('Invalid quote chronology or identity')
            marks[q.security_id] = number(q.price, positive=True)
        d = frame.decision
        eligible = set()
        if d is not None:
            key = (config.exchange, stamp(d.decided_at))
            if key not in keys or key in consumed or (engine.entries and d.decided_at < engine.entries[-1].at):
                raise ValueError('Invalid scheduled execution')
            group = [r for r in rows if r['exchange']==key[0] and instant(r['observed_at'])==key[1]]
            eligible = {r['security_id'] for r in group}
            p = predictors[d.decision_id]
            if not p or len(eligible_at_prefix(p,d.decided_at)) != len(p):
                raise ValueError('Unavailable predictor')
            if any(r.get('classification')!='SYNTHETIC_ONLY' or not r.get('source') for r in p):
                raise ValueError('Missing synthetic predictor lineage')
            h = training[d.decision_id]
            if any(r.get('classification')!='SYNTHETIC_ONLY' or not r.get('source') for r in h) or len(eligible_outcomes_at_prefix(h,d.decided_at)) != len(h):
                raise ValueError('Immature training outcome')
            consumed.add(key)
        entry = engine.step(at, marks, decision=d, eligible_ids=eligible)
        values = [entry.cash,entry.equity,entry.net_return,entry.gross_traded,entry.turnover,entry.cost,*(v for _,v in entry.holdings),*(v for trade in entry.trades for v in trade[1:])]
        if not all(isfinite(v) for v in values):
            raise ValueError('Nonfinite ledger')
    if consumed != keys:
        raise ValueError('Unexecuted scheduled decision')
    return engine.entries


def net_economics(config, entries):
    """Use existing V7 diagnostics on already-net returns; never deduct fees again."""
    prior = number(config.initial_cash, positive=True)
    for e in entries:
        if not isclose(e.net_return,e.equity/prior-1,rel_tol=1e-10,abs_tol=1e-12):
            raise ValueError('Return/equity mismatch')
        prior = e.equity
    result = economic_metrics([e.net_return for e in entries], turnover=[e.turnover for e in entries], transaction_cost_bps=0, slippage_bps=0)
    return {**result,'gross_total_return':None,'transaction_cost_total':None,'slippage_and_brokerage_bps':None,'ledger_cost_currency':sum(e.cost for e in entries),'input_returns':'ALREADY_NET','execution_feasible':None,'limitation':'Synthetic ledger diagnostics; annualization assumes daily observations; no genuine inference.'}
