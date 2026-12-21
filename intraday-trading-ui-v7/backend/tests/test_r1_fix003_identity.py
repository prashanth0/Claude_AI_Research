from dataclasses import replace
import pytest
from app.universe_identity import Identity, Snapshot, CompleteUniverse, RULE_V2
from app.universe_eligibility import Event
from app.empirical_validation import evaluate_synthetic
from app.validation_contract import FrozenSpec
from app.research_feasibility_v2 import panel_contract
from test_r1_fix003_universe import evidence,d,event

def fixture():
    return CompleteUniverse(evidence(),(Identity('A','NSE','ABC','SIM-A',d(1),None,d(1),'source','i'),),(Snapshot('NSE',d(3),d(3),('A',),'source','s'),))
def row(): return dict(security_id='A',exchange='NSE',symbol='ABC',isin='SIM-A',observed_at=d(3))
def test_valid(): fixture().verify_rows([row()])
@pytest.mark.parametrize('change',[{'symbol':'wrong'},{'isin':'wrong'},{'security_id':'B'},{'observed_at':d(4)}])
def test_bad_row(change):
    with pytest.raises(ValueError): fixture().verify_rows([dict(row(),**change)])
def test_duplicate():
    with pytest.raises(ValueError): fixture().verify_rows([row(),row()])
def test_missing_identity():
    with pytest.raises(ValueError): replace(fixture(),identities=()).verify_rows([row()])
def test_ambiguous():
    f=fixture()
    with pytest.raises(ValueError): replace(f,identities=f.identities+(replace(f.identities[0],revision_id='i2'),)).verify_rows([row()])
def test_future_revision():
    f=fixture(); later=replace(f.identities[0],symbol='NEW',known_at=d(4),revision_id='i2',supersedes='i'); replace(f,identities=f.identities+(later,)).verify_rows([row()])
def test_bad_lineage():
    f=fixture(); later=replace(f.identities[0],known_at=d(2),revision_id='i2',supersedes='missing')
    with pytest.raises(ValueError): replace(f,identities=f.identities+(later,)).verify_rows([row()])
def test_omitted_member():
    f=fixture(); e=replace(f.evidence,events=f.evidence.events+(replace(event('bl','LIST',1),security_id='B'),replace(event('ba','ADD',2),security_id='B')))
    with pytest.raises(ValueError,match='disagree'): replace(f,evidence=e).verify_rows([row()])
def test_strict_evaluator():
    f=FrozenSpec.freeze(replace(panel_contract().spec,universe=('fictional-index',),membership_rule=RULE_V2))
    with pytest.raises(ValueError,match='Complete'): evaluate_synthetic(f,[],cutoff=d(5),evidence_fingerprint='x')
    r=dict(row(),id='a',available_at=d(3),outcome_end=d(4),outcome_available_at=d(4),predictor=1,outcome=2)
    assert evaluate_synthetic(f,[r],cutoff=d(5),evidence_fingerprint='x',universe_evidence=fixture())['status']=='INCONCLUSIVE'
def test_empty_rows():
    with pytest.raises(ValueError): fixture().verify_rows([])
def test_missing_group():
    f=fixture(); s=replace(f.snapshots[0],decision_at=d(4),known_at=d(4),revision_id='s2')
    with pytest.raises(ValueError,match='Missing decision group'): replace(f,snapshots=f.snapshots+(s,)).verify_rows([row()])
def test_symbol_reuse():
    f=fixture(); old=replace(f.identities[0],security_id='OLD',isin='SIM-OLD',effective_until=d(3),revision_id='old')
    replace(f,identities=f.identities+(old,)).verify_rows([row()])
def test_snapshot_revision_future():
    f=fixture(); s=replace(f.snapshots[0],known_at=d(4),members=('B',),revision_id='s2',supersedes='s')
    replace(f,snapshots=f.snapshots+(s,)).verify_rows([row()])
