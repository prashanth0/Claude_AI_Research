from dataclasses import replace
import pytest
from app.universe_eligibility import Event, SessionObservation, UniverseEvidence, RULE
from app.empirical_validation import evaluate_synthetic
from app.validation_contract import FrozenSpec
from app.research_feasibility_v2 import panel_contract

def d(n): return f'2020-01-{n:02}T10:00:00+00:00'
def event(id,kind,day,known=None,**kw):
    return Event(id, 'A','NSE',kind,d(day),d(known or day),'fictional-source',**kw)
def evidence():
    return UniverseEvidence('fictional-index',(event('l','LIST',1),event('a','ADD',2)),tuple(SessionObservation('A','NSE',d(i),d(i)) for i in range(1,6)),tuple(('NSE',d(i)) for i in range(1,6)),3)
def test_history():
    e=evidence(); assert not e.eligible('A','NSE',d(2)); assert e.eligible('A','NSE',d(3))
def test_exit():
    e=evidence(); e=replace(e,events=e.events+(event('r','REMOVE',4,3),)); assert e.eligible('A','NSE',d(3)); assert not e.eligible('A','NSE',d(4))
def test_late_revision():
    e=evidence(); e=replace(e,events=e.events+(event('r','REMOVE',3,5),)); assert e.eligible('A','NSE',d(4)); assert not e.eligible('A','NSE',d(5))
def test_cancel():
    e=evidence(); e=replace(e,events=e.events+(event('r','REMOVE',5,3),event('c','CANCEL',4,4,cancels='r'))); assert e.eligible('A','NSE',d(5))
def test_delist():
    e=evidence(); e=replace(e,events=e.events+(event('x','DELIST',4),)); assert e.eligible('A','NSE',d(3)); assert not e.eligible('A','NSE',d(4))
def test_unknown_identity(): assert not evidence().eligible('B','NSE',d(5))
def test_wrong_exchange(): assert not evidence().eligible('A','NYSE',d(5))
def test_missing_listing():
    e=evidence(); e=replace(e,events=e.events[1:]);
    with pytest.raises(ValueError): e.eligible('A','NSE',d(5))
def test_duplicate_event():
    e=evidence(); e=replace(e,events=e.events+e.events[:1]);
    with pytest.raises(ValueError): e.eligible('A','NSE',d(5))
def test_duplicate_observation():
    e=evidence(); e=replace(e,observations=e.observations+e.observations[:1]);
    with pytest.raises(ValueError): e.eligible('A','NSE',d(5))
def test_calendar():
    e=evidence(); e=replace(e,sessions=e.sessions[1:]);
    with pytest.raises(ValueError): e.eligible('A','NSE',d(5))
def test_future_history():
    e=evidence(); assert not e.eligible('A','NSE',d(2)); assert not replace(e,observations=e.observations[:2]).eligible('A','NSE',d(2))
def test_no_genuine():
    with pytest.raises(ValueError): replace(evidence(),classification='GENUINE').eligible('A','NSE',d(5))
def test_timezone():
    with pytest.raises(ValueError): evidence().eligible('A','NSE','2020-01-03')
def test_gate():
    f=FrozenSpec.freeze(replace(panel_contract().spec,universe=('fictional-index',),membership_rule=RULE))
    with pytest.raises(ValueError,match='evidence required'): evaluate_synthetic(f,[],cutoff=d(5),evidence_fingerprint='x')
    with pytest.raises(ValueError,match='Unverified'): evaluate_synthetic(f,[dict(security_id='B',exchange='NSE',observed_at=d(3))],cutoff=d(5),evidence_fingerprint='x',universe_evidence=evidence())
    r=evaluate_synthetic(f,[dict(id='a',security_id='A',exchange='NSE',observed_at=d(3),available_at=d(3),outcome_end=d(4),outcome_available_at=d(4),predictor=1,outcome=2)],cutoff=d(5),evidence_fingerprint='x',universe_evidence=evidence()); assert r['status']=='INCONCLUSIVE'
