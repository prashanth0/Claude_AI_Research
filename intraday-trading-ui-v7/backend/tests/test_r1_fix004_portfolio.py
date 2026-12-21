from datetime import datetime, timedelta, timezone
import math
import pytest
from app.portfolio_accounting import SyntheticPortfolio, Decision
A,B='FICTIONAL-A','FICTIONAL-B'
T=datetime(2026,1,1,tzinfo=timezone.utc)
def at(n): return T+timedelta(days=n)
def engine(bps=0): return SyntheticPortfolio(100000,cost_bps=bps,evidence_class='SYNTHETIC_ONLY')
def d(n=0,w=((A,.5),(B,.5)),id='d'):
    return Decision(id,at(n),at(n),at(n),w)
def fill(e,n=1,p=None,decision=None):
    return e.step(at(n),p if p is not None else {A:100,B:100},decision=decision,eligible_ids=(A,B))
def test_drift():
    e=engine(); fill(e,decision=d()); r=fill(e,2,{A:120,B:100}); assert r.equity==pytest.approx(110000); assert dict(r.holdings)[A]==pytest.approx(500); assert r.gross_traded==0
    assert fill(e,3,{A:144,B:100}).equity==pytest.approx(122000)
def test_rebalance():
    e=engine(); fill(e,decision=d()); r=fill(e,2,{A:120,B:100},d(1,id='d2')); assert r.gross_traded==pytest.approx(10000); assert r.turnover==pytest.approx(10000/110000)
def test_cost_funded():
    e=engine(100); r=fill(e,decision=d()); assert r.cash==pytest.approx(0,abs=1e-8); assert r.equity==pytest.approx(100000/1.01); assert r.cost==pytest.approx(100000-r.equity); assert r.net_return==pytest.approx(r.equity/100000-1)
    s=fill(e,2,decision=d(1,(), 'exit')); assert not s.holdings; assert s.cash==pytest.approx(r.equity*.99); assert e.metrics()['maximum_drawdown']==pytest.approx(s.equity/100000-1)
def test_reconcile():
    e=engine(20); fill(e,decision=d()); fill(e,2,{A:120,B:90},d(1,id='r')); fill(e,3,{A:80,B:110}); assert math.prod(1+x.net_return for x in e.entries)-1==pytest.approx(e.metrics()['net_total_return']); assert e.metrics()['cost_total']==pytest.approx(sum(x.cost for x in e.entries))
@pytest.mark.parametrize('w',[((A,1.1),),((A,-.1),),((A,float('nan')),),((A,.2),(A,.3)),(('FICTIONAL-C',.5),)])
def test_invalid_weights(w):
    e=engine();
    with pytest.raises(ValueError): fill(e,decision=d(w=w))
    assert not e.entries
@pytest.mark.parametrize('p',[{A:0,B:100},{A:float('inf'),B:100},{A:100},{'REAL':100},{A:True,B:100}])
def test_invalid_prices(p):
    e=engine();
    with pytest.raises(ValueError): fill(e,p=p,decision=d())
    assert not e.entries
@pytest.mark.parametrize('n',[1,2])
def test_no_same_or_future_decision(n):
    e=engine();
    with pytest.raises(ValueError): fill(e,decision=d(n))
def test_missing_held():
    e=engine(); fill(e,decision=d()); old=e.entries
    with pytest.raises(ValueError): fill(e,2,{A:100})
    assert e.entries==old
def test_duplicate():
    e=engine(); fill(e,decision=d()); old=e.entries
    with pytest.raises(ValueError): fill(e,2,decision=d())
    with pytest.raises(ValueError): fill(e,1)
    assert e.entries==old
def test_prefix():
    e=engine(); fill(e,decision=d()); old=e.entries; fill(e,2,{A:999,B:1}); assert e.entries[:1]==old
@pytest.mark.parametrize('bps',[-1,10000,float('nan')])
def test_bad_cost(bps):
    with pytest.raises(ValueError): engine(bps)
def test_genuine_block():
    with pytest.raises(ValueError): SyntheticPortfolio(100,evidence_class='GENUINE')
def test_cash_weight():
    e=engine(20); r=fill(e,decision=d(w=((A,.25),))); assert r.cash==pytest.approx(r.equity*.75)
def test_delayed_availability():
    e=engine(); x=Decision('x',at(0),at(2),at(0),((A,1),))
    with pytest.raises(ValueError): fill(e,decision=x)
