from dataclasses import replace
from datetime import timedelta
import pytest
from app.portfolio_verified import VerifiedPortfolio, signal_weights
from app.portfolio_accounting import Decision
from app.portfolio_final import run_synthetic_portfolio, plan_digest
from test_r1_fix004_final import fixture
from test_r1_fix004_portfolio import A, at

def test_extreme_atomic():
    e=VerifiedPortfolio(1e-15,evidence_class='SYNTHETIC_ONLY')
    d=Decision('x',at(0),at(0),at(0),((A,1.),))
    with pytest.raises(ValueError): e.step(at(1),{A:1e308},decision=d,eligible_ids=[A])
    assert not e.entries and not e._used
    assert e.step(at(1),{A:1.},decision=d,eligible_ids=[A]).equity==pytest.approx(1e-15,abs=0)

def test_normalized_engine():
    scores=[0.7483918618035579,0.815917037297503,0.2981263090514118,0.38846012675903796,0.6048061207132585]
    w=signal_weights([dict(security_id=f'FICTIONAL-{j}',score=v) for j,v in enumerate(scores)])
    e=VerifiedPortfolio(100,evidence_class='SYNTHETIC_ONLY')
    assert e.step(at(1),dict.fromkeys(dict(w),10.),decision=Decision('x',at(0),at(0),at(0),w),eligible_ids=dict(w)).equity==pytest.approx(100)

@pytest.mark.parametrize('field',['observed_at','available_at'])
def test_chronology(field):
    a=fixture(); f=a[4][0]; d=f.decision; earlier=d.decided_at-timedelta(hours=1)
    d=replace(d,observed_at=earlier,available_at=earlier if field=='available_at' else d.available_at)
    if field=='available_at': a[5]['x'][0]['observed_at']=earlier.isoformat()
    a[4]=(replace(f,decision=d),); a[7]['x']=plan_digest(a[0],d,a[5]['x'],a[6]['x'])
    with pytest.raises(ValueError): run_synthetic_portfolio(*a)

from app.portfolio_final import replay_fingerprint, run_frozen_synthetic_portfolio
@pytest.mark.parametrize('part',range(8))
def test_replay_binding(part):
    a=fixture(); digest=replay_fingerprint(*a)
    assert run_frozen_synthetic_portfolio(*a,expected_fingerprint=digest)==run_synthetic_portfolio(*a)
    if part==0: a[0]=replace(a[0],cost_bps=200)
    if part==1: a[1]=replace(a[1],identities=())
    if part==2: a[2]=replace(a[2],universe_id='changed')
    if part==3: a[3]=[]
    if part==4:
        f=a[4][0]; a[4]=(replace(f,quotes=(replace(f.quotes[0],price=101),)),)
    if part==5: a[5]['x'][0]['score']=2
    if part==6: a[6]['x']=[]
    if part==7: a[7]['x']='changed'
    assert replay_fingerprint(*a)!=digest
    with pytest.raises(ValueError): run_frozen_synthetic_portfolio(*a,expected_fingerprint=digest)

def test_large_scores():
    w=signal_weights([dict(security_id='FICTIONAL-A',score=1e308),dict(security_id='FICTIONAL-B',score=1e308)])
    assert w==(('FICTIONAL-A',.5),('FICTIONAL-B',.5))

@pytest.mark.parametrize('kind',['base','verified'])
def test_nonfinite_return_atomic(kind):
    from app.portfolio_accounting import SyntheticPortfolio
    cls=SyntheticPortfolio if kind=='base' else VerifiedPortfolio
    e=cls(1e-300,evidence_class='SYNTHETIC_ONLY')
    e.step(at(1),{A:1e-300},decision=Decision('x',at(0),at(0),at(0),((A,1.),)),eligible_ids=[A])
    before=e.entries
    with pytest.raises(ValueError): e.step(at(2),{A:1e308})
    assert e.entries==before
    assert e.step(at(2),{A:1e-300}).equity==pytest.approx(1e-300,abs=0)

@pytest.mark.parametrize('kind',['base','verified'])
def test_exact_overallocation(kind):
    from app.portfolio_accounting import SyntheticPortfolio
    cls=SyntheticPortfolio if kind=='base' else VerifiedPortfolio
    e=cls(100,evidence_class='SYNTHETIC_ONLY')
    w=((A,1.),('FICTIONAL-B',2**-53),('FICTIONAL-C',2**-53))
    with pytest.raises(ValueError): e.step(at(1),dict.fromkeys(dict(w),1.),decision=Decision('x',at(0),at(0),at(0),w),eligible_ids=dict(w))
    assert not e.entries
