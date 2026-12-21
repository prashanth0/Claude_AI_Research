"""Focused 0.3B cases. No annual report, genuine amount or real rights grant is simulated as admitted."""
import json
import sys
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

V7=Path(__file__).resolve().parents[2]
AUD=V7.parent/'Research_Audit'/'Personal_Research_MVP'
B=AUD/'Milestone_03B'
sys.path.insert(0,str(V7/'backend'))
sys.path.insert(0,str(B))
import acquisition as ac
from app import evidence_admission as gate,financial_evidence as fin,offline_research as brief,main

BASE='/api/research-brief'
REQUEST=dict(instrument='RELIANCE-EQ',market='NSE',research_objective=ac.OBJECTIVE,
             requested_domains=['fundamental_analysis'],include_synthetic=False)


@pytest.fixture
def local(tmp_path,monkeypatch):
    monkeypatch.setattr(brief,'TASK_STORE_PATH',tmp_path/'tasks')
    return TestClient(main.app)


def test_acquisition_outcomes_and_persistent_stop():
    rows=ac.ledger()
    assert len(rows)==3 and [r['remaining_requests'] for r in rows]==[5,4,3]
    assert sum(r['response_body_bytes'] for r in rows)==689761
    assert all(r['kind']==ac.METADATA and r['remaining_downloads']==3 for r in rows)
    with pytest.raises(PermissionError,match='Campaign stopped'):
        ac.check_slot(ac.ledger(),ac.DOCUMENT,ac.LISTED[0],period=ac.YEARS[0])


def test_budget_limits_are_independent():
    rows=ac.ledger()
    with pytest.raises(PermissionError, match='Category cap'):
        ac.check_slot(rows,ac.METADATA,ac.INDEX[0],stopped=False)
    # Local counter states only. No HTTP implementation exists in the verifier.
    attempts=[dict(kind=ac.DOCUMENT,state="RESERVED") for _ in range(3)]
    with pytest.raises(PermissionError,match='Category cap'):
        ac.check_slot(attempts,ac.DOCUMENT,ac.LISTED[1],stopped=False)
    with pytest.raises(PermissionError,match='Request cap'):
        ac.check_slot(rows+attempts,ac.DOCUMENT,ac.LISTED[1],stopped=False)


def test_rights_host_replay_and_no_fallback():
    rows=ac.ledger()
    for permission,message in [(False,'Usage unresolved'),(True,'authorized report host')]:
        with pytest.raises(PermissionError,match=message):
            ac.check_slot(rows,ac.DOCUMENT,ac.LISTED[0],period=ac.YEARS[0],
                          permissions=permission,stopped=False)
    with pytest.raises(PermissionError,match='No retry'):
        ac.check_slot(rows[:1],ac.METADATA,ac.INDEX[0],stopped=False)
    with pytest.raises(PermissionError,match='reviewed pages'):
        ac.check_slot([],ac.METADATA,'https://outside.invalid/',stopped=False)


@pytest.mark.parametrize('change',[dict(redirect='/next'),dict(http_status=403),dict(state='RESERVED'),dict(state='FAILED')])
def test_failed_or_incomplete_attempt_terminates(change):
    with pytest.raises(PermissionError,match='Incomplete'):
        ac.check_slot([ac.ledger()[0]|change],ac.METADATA,ac.INDEX[1],stopped=False)


def test_missing_and_expired_permission_and_retention(monkeypatch):
    demo=fin.financial_registry()
    original=demo.entries[0]
    review=demo.reviews[original.evidence_id]
    monkeypatch.setattr(gate,'local_bytes',lambda *_:pytest.fail('Source opened before rights check'))
    monkeypatch.setattr(gate,'document_bytes',lambda *_:pytest.fail('Document opened before rights check'))
    for permission,deadline,expected in (
        (None,None,'PERMISSION_UNVERIFIED'),
        (review.permission.model_copy(update={'expires':date(2024,1,1)}),None,'PERMISSION_DENIED'),
        (review.permission,original.acquired+timedelta(hours=1),'PERMISSION_DENIED'),
        (review.permission,original.acquired+timedelta(days=367),'PERMISSION_DENIED')):
        entry=original.model_copy(update={'retention_until':deadline})
        reviewed=review.model_copy(update={'registration_hash':gate.registration_hash(entry),'permission':permission})
        outcome=fin.import_statements(demo.root,(entry,),{entry.evidence_id:reviewed})[0]
        assert outcome.decision.status==expected and outcome.decision.availability=='NOT_OPENED'
        assert not outcome.values


def test_retention_boundaries_and_shorter_terms():
    demo=fin.financial_registry()
    entry=demo.entries[0]
    permission=demo.reviews[entry.evidence_id].permission
    received=datetime(2024,2,29,6,tzinfo=timezone.utc)
    end=datetime(2025,2,28,6,tzinfo=timezone.utc)
    record=entry.model_copy(update=dict(acquired=received,retention_until=end))
    assert not fin.retention_issue(record,permission,end-timedelta(seconds=1))
    assert 'expired' in fin.retention_issue(record,permission,end)
    assert 'twelve' in fin.retention_issue(record.model_copy(update={'retention_until':end+timedelta(seconds=1)}),permission,received)
    early=permission.model_copy(update={'expires':date(2024,6,30)})
    assert 'exceeds' in fin.retention_issue(record,early,received)
    assert 'deadline' in fin.retention_issue(record.model_copy(update={'retention_until':end.replace(tzinfo=None)}),permission,received)
    # Negative policy input without any actual permission or source access.
    real_boundary=record.model_copy(update={'synthetic':False})
    assert 'rights' in fin.retention_issue(real_boundary,permission,received)
    assert 'deadline' in fin.retention_issue(real_boundary.model_copy(update={'retention_until':None}),permission,received)


def test_scoped_result_is_unavailable_and_reopens(local):
    response=local.post(BASE,json=REQUEST)
    assert response.status_code==200
    task=response.json()
    result=task['brief']
    assert result['financial_status']=='UNAVAILABLE'
    assert [r['period'] for r in result['filing_coverage']]==list(ac.YEARS)
    assert all(r['status']=='NOT_ACQUIRED' for r in result['filing_coverage'])
    assert not result['financials'] and not result['synthetic_financials']
    assert not task['research_findings'] and not result['synthetic_examples']
    assert not any(r['status']=='ADMITTED' for r in result['admission_decisions'])
    assert task['missing_information'] and task['limitations']
    assert local.get(BASE+'/tasks/'+task['task_id']).json()==task
    for key in ('grant','download','permissions','approved','source_url'):
        assert local.post(BASE,json=REQUEST|{key:True}).status_code==422


def test_listing_metadata_and_exclusions(local):
    data=local.get(BASE+'/readiness?include_financial=true').json()
    assert not data['domains'] and len(data['filing_coverage'])==3
    assert all(d['status']!='ADMITTED' for d in data['sources'])
    assert len(data['sources'])==553
    assert not {d['candidate'] for d in data['filing_coverage']}.intersection(d['evidence_id'] for d in data['sources'])
    assert sum(d['status']=='CONFLICTING' for d in data['sources'])==459
    assert all(d['status']!='ADMITTED' for d in data['sources'] if d['evidence_id'].startswith('V35RAW-'))


def test_listing_integrity_fails_closed_on_reopen(local,monkeypatch):
    saved=local.post(BASE,json=REQUEST).json()
    original=gate.pinned_rows
    def changed(path,pin):
        return original(path, '0'*64 if path.name=='official_document_register.csv' else pin)
    monkeypatch.setattr(gate,'pinned_rows',changed)
    assert local.get(BASE+'/tasks/'+saved['task_id']).status_code==409
    assert local.post(BASE,json=REQUEST).status_code==503
    assert local.get(BASE+'/readiness?include_financial=true').status_code==503


def test_expiry_invalidates_already_saved_example(local,monkeypatch):
    demo=fin.financial_registry()
    monkeypatch.setattr(fin,'financial_registry',lambda:demo)
    task=local.post(BASE,json=REQUEST|{'include_synthetic':True}).json()
    assert task['brief']['synthetic_financials'] and not task['research_findings']
    for key,review in list(demo.reviews.items()):
        demo.reviews[key]=review.model_copy(update={'permission':review.permission.model_copy(update={'expires':date(2025,1,1)})})
    assert local.get(BASE+'/tasks/'+task['task_id']).status_code==409
    denied=local.post(BASE,json=REQUEST|{'include_synthetic':True}).json()
    assert denied['brief']['synthetic_financials'] is None and not denied['research_findings']


def test_totals_are_distinct_and_grouped_amounts_lossless():
    original=fin.Reported(metric='pat',reported='1,23,456.70',currency='INR',unit='CRORE',
        page=1,section='Example',table_name='Example',definition='pat.v1',profit_attribution='TOTAL_CONSOLIDATED')
    assert str(original.normalize())=='123456.70' and original.reported=='1,23,456.70'
    with pytest.raises(ValueError,match='owners'):
        original.model_copy(update={'profit_attribution':'OWNERS'}).normalize()
    with pytest.raises(ValueError):
        original.model_copy(update={'reported':'1,234,56'}).normalize()


def test_prior_milestone_artifacts_and_code_snapshots():
    prev=AUD/'Milestone_03A'
    assert gate.digest((prev/'audit_manifest.json').read_bytes())=='1ed25fb5f271aa83653f111d050012567078af57d7c70e8344e2f1d06a4e82e8'
    manifest=json.loads((prev/'audit_manifest.json').read_bytes())
    for path,pin in manifest['files_excluding_self_sha256'].items():
        assert gate.digest((prev/path).read_bytes())==pin
    for key in ('implementation_sha256','continuity_at_completion_sha256'):
        for path,pin in manifest[key].items():
            assert gate.digest((B/'baseline'/(path+'.snapshot')).read_bytes())==pin
