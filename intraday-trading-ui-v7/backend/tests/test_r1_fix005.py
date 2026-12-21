import pytest
from app import main
from fastapi import HTTPException

DAY='2026-01-05'
def signal(**kw):
    return dict(ticker='DEMO-EQ',timestamp=DAY+' 09:15:00',gross_return=.02,net_return=.019,context_source='EXPLICIT_COLUMNS') | kw

def run(monkeypatch, signals=None, records=None, day=DAY):
    record=dict(baseline_id='V3.5',date=DAY,engine=main.EVALUATION_ENGINE_ID,status='EVALUATED',signals=signals or [signal()])
    monkeypatch.setattr(main,'load_parameterized_evaluations',lambda *a: records if records is not None else [record])
    return main.evaluation_loss_attribution(day)

@pytest.mark.parametrize('value',[None,True,'0.01',float('nan'),float('inf')])
def test_invalid_return(monkeypatch,value):
    with pytest.raises(HTTPException) as e: run(monkeypatch,[signal(net_return=value)])
    assert e.value.status_code==422

def test_duplicate_signal(monkeypatch):
    with pytest.raises(HTTPException): run(monkeypatch,[signal(),signal()])

def test_duplicate_artifact(monkeypatch):
    r=dict(baseline_id='V3.5',date=DAY,engine=main.EVALUATION_ENGINE_ID,status='EVALUATED',signals=[signal()])
    with pytest.raises(HTTPException) as e: run(monkeypatch,records=[r,r])
    assert e.value.status_code==409

@pytest.mark.parametrize('timestamp',['garbage 09:15','99:99','2026-01-06 09:15:00'])
def test_bad_time(monkeypatch,timestamp):
    with pytest.raises(HTTPException): run(monkeypatch,[signal(timestamp=timestamp)])

def test_zero_and_semantics(monkeypatch):
    r=run(monkeypatch,[signal(gross_return=0.,net_return=0.)]); assert r['summary']['net_flat']==1
    assert r['portfolio_return'] is None and r['causal_attribution_established'] is False

def test_group_reconciliation(monkeypatch):
    r=run(monkeypatch,[signal(),signal(ticker='OTHER-EQ',gross_return=-.01,net_return=-.011)])
    for key in ('by_ticker_worst_net_contributors','by_15_minute_entry_bucket_worst_net_contributors','by_context_source_worst_net_contributors'):
        assert sum(x['sum_net_signal_returns'] for x in r[key])==pytest.approx(r['summary']['sum_net_signal_returns'])
    assert r['summary']['net_wins']==1 and r['summary']['net_losses']==1
    assert r['evidence_authentication_established'] is False

def test_negative_deduction(monkeypatch):
    with pytest.raises(HTTPException): run(monkeypatch,[signal(net_return=.03)])

def test_latest(monkeypatch):
    r=dict(baseline_id='V3.5',date=DAY,engine=main.EVALUATION_ENGINE_ID,status='EVALUATED',signals=[signal()])
    old=dict(r,date='2026-01-04')
    assert run(monkeypatch,records=[r,old],day=None)['day']==DAY

def test_http(monkeypatch):
    from fastapi.testclient import TestClient
    r=dict(baseline_id='V3.5',date=DAY,engine=main.EVALUATION_ENGINE_ID,status='EVALUATED',signals=[signal()])
    monkeypatch.setattr(main,'load_parameterized_evaluations',lambda *a:[r])
    response=TestClient(main.app).get('/api/evaluation/loss-attribution',params={'day':DAY})
    assert response.status_code==200 and response.json()['attribution_type']=='DESCRIPTIVE_SIGNAL_SAMPLE'
