from dataclasses import replace
import pytest
from app.portfolio_final import *
from app.universe_eligibility import Event
from test_r1_fix004_verified import args
from test_r1_fix004_portfolio import A
from test_r1_fix003_universe import d as day
from datetime import datetime

def fixture():
    a=args(); a[7]={'x':plan_digest(a[0],a[4][0].decision,a[5]['x'],a[6]['x'])}; return a

def event(id,kind,effective,known,cancels=''):
    return Event(id,A,'NSE',kind,day(effective),day(known),'fixture',cancels)

def add(a,*events):
    u=a[1]; a[1]=replace(u,evidence=replace(u.evidence,events=u.evidence.events+events))

def test_final():
    a=fixture(); r=run_synthetic_portfolio(*a); assert r['metrics']['net_total_return']==pytest.approx(r['entries'][-1].equity/a[0].initial_cash-1); assert not r['trading_authorized']

@pytest.mark.parametrize('field,value',[('cost_bps',200),('initial_cash',200000)])
def test_config_binding(field,value):
    a=fixture(); a[0]=replace(a[0],**{field:value});
    with pytest.raises(ValueError): run_synthetic_portfolio(*a)

def test_cancel_delist():
    a=fixture(); add(a,event('del','DELIST',4,3),event('cancel','CANCEL',4,4,'del')); assert run_synthetic_portfolio(*a)['entries']

def test_future_cancel():
    a=fixture(); add(a,event('del','DELIST',4,3),event('cancel','CANCEL',4,5,'del'))
    with pytest.raises(ValueError): run_synthetic_portfolio(*a)

@pytest.mark.parametrize('events',[(event('del','DELIST',4,4),),(event('list2','LIST',4,4),),(event('cancel','CANCEL',4,4,'missing'),),(event('del','DELIST',4,3),event('c1','CANCEL',4,4,'del'),event('c2','CANCEL',4,4,'del'))])
def test_listing_fail(events):
    a=fixture(); add(a,*events)
    with pytest.raises(ValueError): run_synthetic_portfolio(*a)

def test_remove():
    a=fixture(); add(a,event('remove','REMOVE',4,4)); assert run_synthetic_portfolio(*a)['entries']

def test_future_event_prefix():
    a=fixture(); old=run_synthetic_portfolio(*a); add(a,event('del','DELIST',5,5)); assert run_synthetic_portfolio(*a)==old

def test_metric_overflow():
    a=fixture(); r=run_synthetic_portfolio(*a); e=r['entries'][0]
    with pytest.raises(ValueError): ledger_metrics(replace(a[0],initial_cash=1e-320),(replace(e,equity=1e308),))

def test_no_legacy_replay(monkeypatch):
    import app.portfolio_verified as v
    monkeypatch.setattr(v,'replay',lambda *a: pytest.fail('Legacy replay called'))
    assert run_synthetic_portfolio(*fixture())['entries']

def test_offline_preview():
    from app.portfolio_fixture import preview
    r=preview(); assert r['classification']=='SYNTHETIC_ONLY'; assert r['genuine_evaluation']=='DISABLED'; assert len(r['entries'])==2

def test_router():
    from app.research_agent import router
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app=FastAPI(); app.include_router(router)
    r=TestClient(app).get('/api/research-agent/fictional-portfolio'); assert r.status_code==200; assert r.json()['trading_authorized'] is False
