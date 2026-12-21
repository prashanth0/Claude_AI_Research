from dataclasses import replace
from datetime import datetime
import random
import pytest
from app.portfolio_replay import *
from test_r1_fix003_identity import fixture,row
from test_r1_fix003_universe import d
from app.universe_identity import DecisionSchedule
from test_r1_fix004_portfolio import engine,fill,at,d as decision,A,B

def setup():
    u=fixture(); e=u.evidence
    u=replace(u,evidence=replace(e,events=tuple(replace(x,security_id=A) for x in e.events),observations=tuple(replace(x,security_id=A) for x in e.observations)),identities=tuple(replace(x,security_id=A) for x in u.identities),snapshots=tuple(replace(x,members=(A,)) for x in u.snapshots))
    s=DecisionSchedule('fictional-index',(('NSE',d(3)),)); c=ReplayConfig(100000,100,'NSE',s.fingerprint()); t=datetime.fromisoformat(d(3)); f=datetime.fromisoformat(d(4)); dec=Decision('x',t,t,t,((A,1.),)); q=Quote(A,f,f,100,'fixture'); p={'x':[dict(observed_at=d(3),available_at=d(3),classification='SYNTHETIC_ONLY',source='fixture')]}; h={'x':[dict(observed_at=d(1),available_at=d(1),outcome_end=d(2),outcome_available_at=d(2),classification='SYNTHETIC_ONLY',source='fixture')]}; return c,u,s,[dict(row(),security_id=A)],(Frame(f,(q,),dec),),p,h

def test_replay_net():
    args=setup(); r=replay(*args); m=net_economics(args[0],r); assert m['net_total_return']==pytest.approx(r[-1].equity/100000-1); assert m['ledger_cost_currency']==pytest.approx(100000-r[-1].equity); assert m['gross_total_return'] is None

def test_extension():
    a=list(setup()); first=replay(*a); t=datetime.fromisoformat(d(5)); a[4]+= (Frame(t,(Quote(A,t,t,200,'fixture'),)),); assert replay(*a)[:1]==first

@pytest.mark.parametrize('kind',['quote','predictor','training','schedule','rows','missing','identity'])
def test_reject(kind):
    a=list(setup()); f=a[4][0]
    if kind=='quote': a[4]=(replace(f,quotes=(replace(f.quotes[0],available_at=datetime.fromisoformat(d(5))),)),)
    if kind=='predictor': a[5]['x'][0]['available_at']=d(5)
    if kind=='training': a[6]['x'][0]['outcome_available_at']=d(5)
    if kind=='schedule': a[0]=replace(a[0],schedule_digest='wrong')
    if kind=='rows': a[3]=[]
    if kind=='missing': a[4]=()
    if kind=='identity': a[3][0]['isin']='wrong'
    with pytest.raises(ValueError): replay(*a)

@pytest.mark.parametrize('seed',range(20))
def test_random_accounting(seed):
    rng=random.Random(seed); e=engine(37); cash=100000; q={}; prior=cash
    for n in range(1,31):
        p={A:rng.uniform(10,200),B:rng.uniform(10,200)}; w=rng.random(); r=fill(e,n,p,decision(n-1,((A,w),(B,1-w)),str(n)) if n%3 else None)
        for k,dq,notional in r.trades:
            assert dq*p[k]==pytest.approx(notional,rel=1e-10,abs=1e-8); q[k]=q.get(k,0)+dq; cash-=notional
        cash-=r.cost
        assert cash==pytest.approx(r.cash,rel=1e-10,abs=1e-7); assert all(q.get(k,0)==pytest.approx(dict(r.holdings).get(k,0),rel=1e-10,abs=1e-8) for k in p)
        equity=cash+sum(q.get(k,0)*p[k] for k in p); assert equity==pytest.approx(r.equity); assert r.net_return==pytest.approx(equity/prior-1); prior=equity
