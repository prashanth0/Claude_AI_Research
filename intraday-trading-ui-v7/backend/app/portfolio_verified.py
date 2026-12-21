"""Strict synthetic entry point; legacy replay remains unchanged and restricted."""
from dataclasses import replace
from math import isfinite, fsum, isclose, nextafter
from .portfolio_accounting import SyntheticPortfolio, number, stamp
from .portfolio_replay import replay, net_economics
from .validation_contract import canonical_digest
from .universe_eligibility import instant
from .universe_identity import current

class VerifiedPortfolio(SyntheticPortfolio):
    def __setattr__(self, name, value):
        if name in ('initial_cash','rate') and hasattr(self,name):
            raise AttributeError('Frozen configuration')
        super().__setattr__(name,value)

    def step(self,*args,**kwargs):
        # Stage on an independent instance; publish only after all checks.
        trial= SyntheticPortfolio(self.initial_cash,cost_bps=self.rate*10000,evidence_class='SYNTHETIC_ONLY')
        trial._entries=list(self.entries); trial._used=set(self._used)
        try:
            e=trial.step(*args,**kwargs)
            values=[e.cash,e.equity,e.net_return,e.gross_traded,e.turnover,e.cost,*[v for _,v in e.holdings],*[v for t in e.trades for v in t[1:]]]
            if not all(isfinite(v) for v in values): raise ValueError('Nonfinite accounting')
            if not all(isfinite(v) for v in (fsum(x.cost for x in trial.entries),fsum(x.gross_traded for x in trial.entries),e.equity/self.initial_cash)):
                raise ValueError('Nonfinite cumulative accounting')
        except (OverflowError,ZeroDivisionError) as exc:
            raise ValueError('Numerical accounting failure') from exc
        self._entries=trial._entries; self._used=trial._used
        return e


def signal_weights(records):
    scores={}
    for r in records:
        k=r['security_id']
        if k in scores: raise ValueError('Duplicate signal security')
        scores[k]=number(r['score'])
    maximum=max(scores.values(),default=0.)
    if not maximum: return ()
    scaled=[(k,v/maximum) for k,v in sorted(scores.items()) if v>0]
    total=fsum(v for k,v in scaled)
    weights=[(k,v/total) for k,v in scaled]
    if any(v==0 for k,v in weights): raise ValueError('Unrepresentable score weight')
    # Round down the largest weight until both summation conventions agree.
    i=max(range(len(weights)),key=lambda j:weights[j][1])
    while max(sum(v for k,v in weights),fsum(v for k,v in weights))>1:
        k,v=weights[i]; weights[i]=(k,nextafter(v,0.))
    return tuple(weights)


def signal_digest(decision, records, training):
    return canonical_digest({'rule':'POSITIVE_SCORE_NORMALIZATION_V1','decision':decision.decision_id,'at':decision.decided_at.isoformat(),'predictors':records,'training':training})


def listed(universe, exchange, security, at):
    # Reuse FIX003 event validation with membership events removed. Listing
    # status is independent of index membership; cancellations retain lineage.
    from .universe_eligibility import SessionObservation, Event
    ev=universe.evidence
    ids={e.event_id for e in ev.events if e.kind in ('LIST','DELIST')}
    events=tuple(e for e in ev.events if e.event_id in ids or (e.kind=='CANCEL' and e.cancels in ids))
    # Insert synthetic membership only for the currently active listing.
    visible=[e for e in events if instant(e.known_at)<=at and instant(e.effective_at)<=at]
    cancelled={e.cancels for e in visible if e.kind=='CANCEL'}
    history=sorted((e for e in visible if e.security_id==security and e.exchange==exchange and e.kind!='CANCEL' and e.event_id not in cancelled),key=lambda e:instant(e.effective_at))
    if not history or history[-1].kind!='LIST': return False
    start=history[-1].effective_at
    events+= (Event('verified-listing-probe:'+security,security,exchange,'ADD',start,start,'synthetic probe'),)
    probe=replace(ev,events=events,minimum_history=1,sessions=((exchange,at.isoformat()),),observations=(SessionObservation(security,exchange,at.isoformat(),at.isoformat()),))
    return probe.eligible(security,exchange,at.isoformat())


def verified_research(config, universe, schedule, rows, frames, predictors, training, digests):
    """Explicit offline research entry point, not a provider or broker route."""
    frames=tuple(frames)
    # Legacy replay performs frozen schedule, predictor and maturity checks.
    expected=replay(config,universe,schedule,rows,frames,predictors,training)
    engine=VerifiedPortfolio(config.initial_cash,cost_bps=config.cost_bps,evidence_class='SYNTHETIC_ONLY')
    calendar={(e,instant(t)) for e,t in universe.evidence.sessions}
    used=set()
    for frame in frames:
        at=stamp(frame.at); d=frame.decision
        if (config.exchange,at) not in calendar: raise ValueError('Missing execution session')
        marks={q.security_id:q.price for q in frame.quotes}
        if d:
            p=predictors[d.decision_id]; h=training[d.decision_id]
            if digests.get(d.decision_id)!=signal_digest(d,p,h): raise ValueError('Signal fingerprint mismatch')
            if d.weights!=signal_weights(p): raise ValueError('Allocation does not match signal')
            used.add(d.decision_id)
        targets=dict(d.weights) if d else {}
        held=dict(engine.entries[-1].holdings) if engine.entries else {}
        for k in held.keys() | targets.keys():
            if not listed(universe,config.exchange,k,at): raise ValueError('Security not listed at execution/valuation')
            identities=[i for i in current(universe.identities,at,lambda r:(r.security_id,r.exchange)) if i.security_id==k and i.exchange==config.exchange and instant(i.effective_from)<=at and (not i.effective_until or at<instant(i.effective_until))]
            if len(identities)!=1: raise ValueError('Missing execution identity')
        engine.step(at,marks,decision=d,eligible_ids=targets)
    if used!=set(digests): raise ValueError('Unused signal fingerprint')
    entries=engine.entries
    if entries!=expected: raise ValueError('Replay reconciliation mismatch')
    metrics=net_economics(config,entries)
    # No assumption that irregular observations are daily. No annualized
    # risk metrics until a separately specified sampling contract exists.
    metrics.update(annualized_volatility=None,sharpe=None,annualization='NOT_ESTABLISHED',limitation='Synthetic only; annualized risk metrics withheld; no genuine inference.')
    return {'entries':entries,'metrics':metrics,'classification':'SYNTHETIC_ONLY','trading_authorized':False}
