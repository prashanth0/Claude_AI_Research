"""Offline fictional-only accounting kernel; no evidence admission or order transport."""
from dataclasses import dataclass
from datetime import datetime
from math import isfinite, isclose, fsum
from statistics import stdev, fmean


def number(x, *, positive=False):
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not isfinite(x) or x < 0 or (positive and x == 0):
        raise ValueError('Invalid numeric input')
    return float(x)


def stamp(x):
    if not isinstance(x, datetime) or x.utcoffset() is None:
        raise ValueError('Timezone-aware timestamp required')
    return x


def prices(mapping):
    if any(not isinstance(k, str) or not k.startswith('FICTIONAL-') for k in mapping):
        raise ValueError('Fictional identifiers required')
    return {k: number(v, positive=True) for k,v in mapping.items()}


@dataclass(frozen=True)
class Decision:
    decision_id: str
    observed_at: datetime
    available_at: datetime
    decided_at: datetime
    weights: tuple[tuple[str, float], ...]


@dataclass(frozen=True)
class Entry:
    at: datetime
    decision_id: str | None
    cash: float
    holdings: tuple
    trades: tuple
    equity: float
    net_return: float
    gross_traded: float
    turnover: float
    cost: float


class SyntheticPortfolio:
    """One valuation per increasing timestamp; optional atomic rebalance at that price.

    Decisions must be frozen before the fill timestamp. Caller supplies fictional
    price snapshots and eligible IDs; this is not a PIT evidence verifier.
    Fractional quantities, one currency, no flows, no corporate actions.
    """
    def __init__(self, initial_cash, *, cost_bps=0, evidence_class):
        if evidence_class != 'SYNTHETIC_ONLY':
            raise ValueError('Synthetic only')
        self.initial_cash = number(initial_cash, positive=True)
        self.rate = number(cost_bps)/10000
        if self.rate >= 1:
            raise ValueError('Cost must be below 100%')
        self._entries = []
        self._used = set()

    @property
    def entries(self):
        return tuple(self._entries)

    def step(self, at, marks, *, decision=None, eligible_ids=()):
        at = stamp(at)
        p = prices(marks)
        prev = self._entries[-1] if self._entries else None
        if prev and at <= prev.at:
            raise ValueError('Non-increasing valuation time')
        q = dict(prev.holdings) if prev else {}
        cash = prev.cash if prev else self.initial_cash
        prior = prev.equity if prev else self.initial_cash
        if not q.keys() <= p.keys():
            raise ValueError('Missing held price')
        old = {k:q[k]*p[k] for k in sorted(q)}
        pre = cash + sum(old.values())
        if not isfinite(pre) or pre <= 0:
            raise ValueError('Invalid equity')
        trades = ()
        gross = cost = 0.0
        did = None
        if decision is not None:
            did = decision.decision_id
            if not isinstance(did,str) or not did or did in self._used:
                raise ValueError('Duplicate or empty decision ID')
            if not stamp(decision.observed_at) <= stamp(decision.available_at) <= stamp(decision.decided_at) < at:
                raise ValueError('Invalid decision chronology')
            w = dict(decision.weights)
            if len(w) != len(decision.weights):
                raise ValueError('Duplicate target')
            w = {k:number(v) for k,v in sorted(w.items())}
            if max(sum(w.values()),fsum(w.values())) > 1 or not w.keys() <= set(eligible_ids) or not w.keys() <= p.keys():
                raise ValueError('Invalid or ineligible allocation')
            keys = sorted(old.keys() | w.keys())
            # Solve post-cost equity E = pre - rate * sum(abs(w*E-old)).
            lo, hi = 0.0, pre
            for _ in range(80):
                mid = lo+(hi-lo)/2
                traded = sum(abs(w.get(k,0)*mid-old.get(k,0)) for k in keys)
                if mid + self.rate*traded > pre:
                    hi = mid
                else:
                    lo = mid
            target = {k:w.get(k,0)*lo for k in keys}
            trades = tuple((k,(target[k]-old.get(k,0))/p[k],target[k]-old.get(k,0)) for k in keys if target[k] != old.get(k,0))
            gross = sum(abs(t[2]) for t in trades)
            cost = self.rate*gross
            cash = pre - sum(target.values()) - cost
            if cash < -1e-12*pre:
                raise ValueError('Insufficient cash')
            cash = max(0.0,cash)
            q = {k:v/p[k] for k,v in target.items() if v>0}
            # Reject unrepresentable quantities and inconsistent trade cash flows.
            def reconcile(a, b, scale=None):
                if not isfinite(a) or not isfinite(b) or not isclose(a,b,rel_tol=1e-10,abs_tol=0 if scale is None else 1e-12*scale):
                    raise ValueError('Accounting reconciliation failure')
            for k,v in target.items():
                reconcile(q.get(k,0)*p[k],v)
            changes={k:(dq,v) for k,dq,v in trades}
            for k in keys:
                dq,v=changes.get(k,(0.,0.))
                reconcile(dq*p[k],v)
                reconcile(old.get(k,0)+dq*p[k],q.get(k,0)*p[k],max(old.get(k,0),target[k]))
            reconcile(cash,pre-fsum(old.values())-fsum(t[2] for t in trades)-cost,pre)
            reconcile(cash+fsum(q[k]*p[k] for k in q),pre-cost)
        equity = cash + sum(q[k]*p[k] for k in sorted(q))
        if not isfinite(equity) or equity <= 0 or not all(isfinite(v) and v>0 for v in q.values()):
            raise ValueError('Invalid resulting state')
        entry = Entry(at,did,cash,tuple(sorted(q.items())),trades,equity,equity/prior-1,gross,gross/pre,cost)
        if not all(isfinite(v) for v in (entry.net_return,entry.turnover,entry.cost,entry.gross_traded,entry.equity/self.initial_cash)):
            raise ValueError('Nonfinite accounting')
        self._entries.append(entry)
        if did is not None:
            self._used.add(did)
        return entry

    def metrics(self):
        peak = self.initial_cash
        dd = 0.0
        for e in self._entries:
            peak = max(peak,e.equity)
            dd = min(dd,e.equity/peak-1)
        r = [e.net_return for e in self._entries]
        return dict(net_total_return=(self._entries[-1].equity/self.initial_cash-1) if r else 0.0,
                    maximum_drawdown=dd, cost_total=sum(e.cost for e in self._entries),
                    gross_traded_total=sum(e.gross_traded for e in self._entries),
                    observation_return_mean=fmean(r) if r else None,
                    observation_return_std=stdev(r) if len(r)>1 else None,
                    evidence_class='SYNTHETIC_ONLY')
