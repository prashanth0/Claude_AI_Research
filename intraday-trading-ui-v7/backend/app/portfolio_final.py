"""Bounded offline portfolio orchestration. No provider, broker or admission path."""
from dataclasses import asdict, is_dataclass
from datetime import datetime
from math import isfinite, fsum, isclose
from .portfolio_verified import VerifiedPortfolio, signal_weights
from .portfolio_accounting import stamp, number
from .universe_eligibility import instant
from .universe_identity import current, verify_scheduled_rows
from .validation_contract import canonical_digest, eligible_at_prefix, eligible_outcomes_at_prefix


def listing_state(evidence, exchange, security, at):
    if evidence.classification != 'SYNTHETIC_ONLY': raise ValueError('Synthetic only')
    t=instant(at); ids={}; cancelled=set()
    for e in evidence.events:
        if instant(e.known_at)>t: continue
        if not all((e.event_id,e.security_id,e.exchange,e.source_reference)) or e.event_id in ids or e.kind not in ('LIST','DELIST','ADD','REMOVE','CANCEL') or bool(e.cancels)!=(e.kind=='CANCEL'):
            raise ValueError('Invalid event identity')
        instant(e.effective_at); ids[e.event_id]=e
    for e in ids.values():
        if e.kind!='CANCEL' or instant(e.effective_at)>t: continue
        old=ids.get(e.cancels)
        if old is None or old.kind=='CANCEL' or (old.security_id,old.exchange)!=(e.security_id,e.exchange) or instant(old.known_at)>=instant(e.known_at) or old.event_id in cancelled:
            raise ValueError('Invalid cancellation lineage')
        cancelled.add(old.event_id)
    history=sorted((e for e in ids.values() if e.event_id not in cancelled and e.kind in ('LIST','DELIST') and (e.exchange,e.security_id)==(exchange,security) and instant(e.effective_at)<=t),key=lambda e:instant(e.effective_at))
    state=False; seen=set()
    for e in history:
        when=instant(e.effective_at)
        if when in seen or state==(e.kind=='LIST'): raise ValueError('Conflicting listing history')
        seen.add(when); state=e.kind=='LIST'
    return state


def plan_digest(config, decision, predictors, training):
    return canonical_digest({'version':'SYNTHETIC_PORTFOLIO_FINAL_V1','config':asdict(config),'decision':{'id':decision.decision_id,'observed':stamp(decision.observed_at).isoformat(),'available':stamp(decision.available_at).isoformat(),'decided':stamp(decision.decided_at).isoformat(),'weights':decision.weights},'predictors':predictors,'training':training})


def ledger_metrics(config, entries):
    if not entries: raise ValueError('Empty ledger')
    initial=prior=peak=number(config.initial_cash,positive=True); dd=0.
    try:
        for e in entries:
            ratio=e.equity/prior-1
            if not all(isfinite(v) for v in (ratio,e.net_return,e.equity,e.cost,e.turnover)) or e.equity<=0 or not isclose(ratio,e.net_return,rel_tol=1e-10,abs_tol=1e-12): raise ValueError('Invalid ledger return')
            prior=e.equity; peak=max(peak,prior); dd=min(dd,prior/peak-1)
        result={'net_total_return':prior/initial-1,'maximum_drawdown':dd,'ledger_cost_currency':fsum(e.cost for e in entries),'gross_traded_currency':fsum(e.gross_traded for e in entries)}
        if not all(isfinite(v) for v in result.values()): raise ValueError('Nonfinite cumulative metrics')
    except (OverflowError,ZeroDivisionError) as exc: raise ValueError('Invalid cumulative metrics') from exc
    return {**result,'input_returns':'ALREADY_NET','annualized_volatility':None,'sharpe':None,'annualization':'NOT_ESTABLISHED','gross_total_return':None,'execution_feasible':None}


def run_synthetic_portfolio(config, universe, schedule, rows, frames, predictors, training, digests):
    rows=tuple(rows); verify_scheduled_rows(universe,schedule,config.schedule_digest,rows)
    keys=schedule.keys(); calendar=[(e,instant(t)) for e,t in universe.evidence.sessions]
    if len(set(calendar))!=len(calendar) or any(e!=config.exchange for e,t in keys): raise ValueError('Invalid calendar or exchange')
    engine=VerifiedPortfolio(config.initial_cash,cost_bps=config.cost_bps,evidence_class='SYNTHETIC_ONLY'); consumed=set(); used=set()
    for frame in frames:
        at=stamp(frame.at); d=frame.decision; marks={}; eligible=set()
        if (config.exchange,at) not in calendar: raise ValueError('Missing execution session')
        for q in frame.quotes:
            if stamp(q.observed_at)!=at or stamp(q.available_at)!=at or not q.source or q.security_id in marks: raise ValueError('Invalid quote')
            marks[q.security_id]=number(q.price,positive=True)
        if d:
            key=(config.exchange,stamp(d.decided_at)); did=d.decision_id
            if key not in keys or key in consumed or did in used or (engine.entries and d.decided_at<engine.entries[-1].at): raise ValueError('Invalid scheduled execution')
            eligible={r['security_id'] for r in rows if r['exchange']==key[0] and instant(r['observed_at'])==key[1]}
            p=predictors[did]; h=training[did]
            if not p or any(r.get('classification')!='SYNTHETIC_ONLY' or not r.get('source') for r in (*p,*h)) or len(eligible_at_prefix(p,d.decided_at))!=len(p) or len(eligible_outcomes_at_prefix(h,d.decided_at))!=len(h): raise ValueError('Invalid signal lineage')
            if any(instant(r['observed_at'])>stamp(d.observed_at) or instant(r['available_at'])>stamp(d.available_at) for r in p): raise ValueError('Predictor exceeds decision chronology')
            if any(r['security_id'] not in eligible for r in p) or d.weights!=signal_weights(p) or digests.get(did)!=plan_digest(config,d,p,h): raise ValueError('Frozen allocation mismatch')
            consumed.add(key); used.add(did)
        held=dict(engine.entries[-1].holdings) if engine.entries else {}
        targets=dict(d.weights) if d else {}
        active=[]
        for i in current(universe.identities,at,lambda r:(r.security_id,r.exchange)):
            start=instant(i.effective_from); end=instant(i.effective_until) if i.effective_until else None
            if not all((i.security_id,i.exchange,i.symbol,i.isin)) or (end and end<=start): raise ValueError('Invalid identity')
            if i.exchange==config.exchange and start<=at and (end is None or at<end): active.append(i)
        if any(len({getattr(i,f) for i in active})!=len(active) for f in ('security_id','symbol','isin')): raise ValueError('Ambiguous execution identity')
        for k in held.keys()|targets.keys():
            if not listing_state(universe.evidence,config.exchange,k,at) or k not in {i.security_id for i in active}: raise ValueError('Not listed or identified at execution')
        engine.step(at,marks,decision=d,eligible_ids=eligible)
    if consumed!=keys or used!=set(digests) or used!=set(predictors) or used!=set(training): raise ValueError('Incomplete or unused decision inputs')
    return {'entries':engine.entries,'metrics':ledger_metrics(config,engine.entries),'classification':'SYNTHETIC_ONLY','trading_authorized':False}


def replay_fingerprint(config, universe, schedule, rows, frames, predictors, training, digests):
    """Full input binding, not evidence authentication; preserve plan digest contract."""
    def encode(x):
        if is_dataclass(x): return encode(asdict(x))
        if isinstance(x,datetime): return stamp(x).isoformat()
        if isinstance(x,dict):
            if any(not isinstance(k,str) for k in x): raise ValueError('Invalid fingerprint key')
            return {k:encode(v) for k,v in x.items()}
        if isinstance(x,(tuple,list)): return [encode(v) for v in x]
        if isinstance(x,float) and not isfinite(x): raise ValueError('Nonfinite fingerprint input')
        return x
    return canonical_digest(encode({'version':'SYNTHETIC_REPLAY_V1','config':config,'universe':universe,'schedule':schedule,'rows':tuple(rows),'frames':tuple(frames),'predictors':predictors,'training':training,'digests':digests}))


def run_frozen_synthetic_portfolio(config, universe, schedule, rows, frames, predictors, training, digests, *, expected_fingerprint):
    from copy import deepcopy
    args=deepcopy((config,universe,schedule,tuple(rows),tuple(frames),predictors,training,digests))
    if replay_fingerprint(*args)!=expected_fingerprint: raise ValueError('Replay fingerprint mismatch')
    return run_synthetic_portfolio(*args)
