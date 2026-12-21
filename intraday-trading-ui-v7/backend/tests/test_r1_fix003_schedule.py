from dataclasses import replace
import pytest
from app.universe_identity import DecisionSchedule, verify_scheduled_rows, RULE_V3
from app.research_feasibility_v2 import decision_panel, inspect_decision_panel, panel_contract, generate
from app.validation_contract import FrozenSpec
from app.empirical_validation import evaluate_synthetic
from test_r1_fix003_identity import fixture,row
from test_r1_fix003_universe import d

def test_missing_snapshot_and_group():
    s=DecisionSchedule('fictional-index',(('NSE',d(3)),('NSE',d(4))))
    with pytest.raises(ValueError,match='snapshot'): verify_scheduled_rows(fixture(),s,s.fingerprint(),[row()])
def test_schedule_mutation():
    s=DecisionSchedule('fictional-index',(('NSE',d(3)),('NSE',d(4))))
    with pytest.raises(ValueError,match='schedule mismatch'): verify_scheduled_rows(fixture(),replace(s,decisions=s.decisions[:1]),s.fingerprint(),[row()])
def test_valid_schedule():
    s=DecisionSchedule('fictional-index',(('NSE',d(3)),)); verify_scheduled_rows(fixture(),s,s.fingerprint(),[row()])
def test_missing_group():
    s=DecisionSchedule('fictional-index',(('NSE',d(3)),));
    with pytest.raises(ValueError,match='scheduled decision'): verify_scheduled_rows(fixture(),s,s.fingerprint(),[])
def test_evaluator():
    s=DecisionSchedule('fictional-index',(('NSE',d(3)),)); f=FrozenSpec.freeze(replace(panel_contract().spec,universe=('fictional-index',),membership_rule=RULE_V3+':'+s.fingerprint()))
    r=dict(row(),id='a',available_at=d(3),outcome_end=d(4),outcome_available_at=d(4),predictor=1,outcome=2)
    assert evaluate_synthetic(f,[r],cutoff=d(5),evidence_fingerprint='x',universe_evidence=fixture(),decision_schedule=s)['status']=='INCONCLUSIVE'
def test_exit_and_tail():
    rows=decision_panel(); a=inspect_decision_panel(rows); assert a['decisions']==2850 and a['unresolved']==55
    assert any(r.instrument=='FICTIONAL-11' and r.session==219 and r.outcome is not None for r in rows)
def test_missing_outcome_retained():
    rows=decision_panel(); a=inspect_decision_panel((replace(rows[0],outcome=None),)+rows[1:]); assert a['unresolved']==56
    with pytest.raises(ValueError,match='Missing'): inspect_decision_panel(rows[1:])
def test_prefix():
    assert {(r.instrument,r.session) for r in decision_panel(240) if r.session<200}=={(r.instrument,r.session) for r in decision_panel(200)}
