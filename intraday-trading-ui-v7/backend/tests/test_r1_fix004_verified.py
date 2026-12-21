from dataclasses import replace
import pytest
from app.portfolio_verified import *
from test_r1_fix004_replay import setup
from test_r1_fix004_portfolio import A, at, d, fill
from test_r1_fix003_universe import d as day
from app.universe_eligibility import Event
from app.portfolio_replay import Frame, Quote
from datetime import datetime

def args():
    a=list(setup()); a[5]['x'][0].update(security_id=A,score=1.)
    a.append({'x':signal_digest(a[4][0].decision,a[5]['x'],a[6]['x'])}); return a

def test_verified():
    r=verified_research(*args()); assert r['metrics']['sharpe'] is None; assert r['metrics']['annualized_volatility'] is None; assert not r['trading_authorized']

def test_config():
    e=VerifiedPortfolio(100000,evidence_class='SYNTHETIC_ONLY')
    with pytest.raises(AttributeError): e.rate=.5
    with pytest.raises(AttributeError): e.initial_cash=1

def test_overflow_atomic():
    e=VerifiedPortfolio(100000,evidence_class='SYNTHETIC_ONLY')
    with pytest.raises(ValueError): fill(e,p={A:1e-320},decision=d(w=((A,1.),)))
    assert not e.entries
    fill(e,p={A:100},decision=d(w=((A,1.),)))
    old=e.entries
    with pytest.raises(ValueError): fill(e,2,{A:1e308})
    assert e.entries==old

@pytest.mark.parametrize('kind',['digest','score','allocation','session','delist','identity'])
def test_reject(kind):
    a=args(); f=a[4][0]; u=a[1]
    if kind=='digest': a[7]['x']='wrong'
    if kind=='score': a[5]['x'][0]['score']=2
    if kind=='allocation': a[4]=(replace(f,decision=replace(f.decision,weights=((A,.5),))),)
    if kind=='session': a[1]=replace(u,evidence=replace(u.evidence,sessions=tuple(x for x in u.evidence.sessions if x[1]!=day(4))))
    if kind=='delist': a[1]=replace(u,evidence=replace(u.evidence,events=u.evidence.events+(Event('del',A,'NSE','DELIST',day(4),day(4),'fixture'),)))
    if kind=='identity': a[1]=replace(u,identities=(replace(u.identities[0],effective_until=day(4)),))
    with pytest.raises(ValueError): verified_research(*a)

def test_index_removal():
    a=args(); u=a[1]; a[1]=replace(u,evidence=replace(u.evidence,events=u.evidence.events+(Event('rem',A,'NSE','REMOVE',day(4),day(4),'fixture'),)))
    assert verified_research(*a)['entries']

def test_future_extension():
    a=args(); first=verified_research(*a)['entries']; t=datetime.fromisoformat(day(5)); a[4]+=(Frame(t,(Quote(A,t,t,200,'fixture'),)),)
    assert verified_research(*a)['entries'][:1]==first
