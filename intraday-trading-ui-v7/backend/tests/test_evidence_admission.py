"""Milestone 0.2. Only generated evidence and local metadata, never a provider."""
from datetime import date,datetime,timezone,timedelta
from pathlib import Path
from dataclasses import dataclass
import hashlib,json,os,socket,sys
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import evidence_admission as a, offline_research as b, main

BASE='/api/research-brief'
PAYLOAD=dict(instrument='RELIANCE-EQ',market='NSE',research_objective='Review local evidence only',
             requested_domains=['technical_analysis','news_corporate_events'],include_synthetic=True)

@pytest.fixture
def local(tmp_path,monkeypatch):
    monkeypatch.setattr(b,'TASK_STORE_PATH',tmp_path/'tasks')
    return TestClient(main.app)

@pytest.fixture
def factory(tmp_path):
    fixture=a.registry()
    reg=fixture.entries[0]
    meta=fixture.reviews[reg.evidence_id]
    def create(name='TEST-A',changes=None,payload=None,permit=None):
        obj=json.loads((fixture.root/reg.artifact).read_bytes())
        obj['evidence_id']=name
        if payload:
            payload(obj)
        artifact=tmp_path/(name+'.json')
        artifact.write_text(json.dumps(obj),encoding='utf8')
        e=reg.model_copy(update=dict(evidence_id=name,sha256=a.digest(artifact.read_bytes()),artifact=artifact.name))
        if changes:
            e=e.model_copy(update=changes)
        review=meta.model_copy(update={'registration_hash':a.registration_hash(e)})
        if permit is not None:
            review=review.model_copy(update={'permission':permit})
        return e,review
    def adapter(*pairs):
        return a.Admission(tmp_path,tuple(i for i,_ in pairs),{i.evidence_id:r for i,r in pairs})
    return create,adapter

def test_registered_fixture_is_separate(local):
    response=local.post(BASE,json=PAYLOAD)
    assert response.status_code==200
    task=response.json()
    assert not task['research_findings'] and not task['brief']['observed_facts']
    assert len(task['brief']['synthetic_examples'])==2
    assert all(x['citation_id']=='DEMO-VOLUME-01' and x['record'].startswith('demo.json#')
               for x in task['brief']['synthetic_examples'])
    assert task['brief']['domains'][0]['finding_count']==0
    assert task['brief']['domains'][0]['status']=='SYNTHETIC_ONLY'
    assert task['brief']['admission_decisions'][0]['permission']=='SCOPED'
    assert local.get(BASE+'/tasks/'+task['task_id']).json()==task

def test_not_requested_and_wrong_instrument(local):
    for updates in ({'include_synthetic':False},{'instrument':'TCS-EQ'},
                    {'requested_domains':['fundamental_analysis']}):
        task=local.post(BASE,json=PAYLOAD|updates).json()
        assert not task['brief']['synthetic_examples']
        assert not task['research_findings'] and task['missing_information']

def test_stored_result_rechecks_origin_and_changed_content(local,factory,monkeypatch):
    make,engine=factory
    e,r=make()
    adapter=engine((e,r))
    monkeypatch.setattr(a,'registry',lambda:adapter)
    t=local.post(BASE,json=PAYLOAD).json()
    assert len(t['brief']['synthetic_examples'])==2
    p=adapter.root/e.artifact
    replacement=p.with_suffix('.new')
    replacement.write_text('{}')
    os.replace(replacement,p)
    assert local.get(BASE+'/tasks/'+t['task_id']).status_code==409
    changed=local.post(BASE,json=PAYLOAD).json()['brief']
    assert changed['admission_decisions'][0]['status']=='INTEGRITY_FAILED'
    assert not changed['synthetic_examples'] and not changed['observed_facts']

def test_conflicting_content_and_repeated_file(factory):
    make,engine=factory
    pair=make()
    other=make('SECOND',payload=lambda o:o['observations'][1].update(value=73))
    assert [i.decision.status for i in engine(pair,other).evaluate()]==['CONFLICTING']*2
    assert all(not v.values and v.decision.quality=='DUPLICATE' for v in engine(pair,pair).evaluate())

def test_duplicate_observation(factory):
    make,engine=factory
    pair=make(payload=lambda o:o['observations'].append(o['observations'][0]))
    result=engine(pair).evaluate()[0]
    assert result.decision.status=='QUARANTINED' and result.decision.quality=='DUPLICATE'
    assert not result.values

def test_missing_rights_or_receipt_prevents_open(factory,monkeypatch):
    make,engine=factory
    e,r=make()
    monkeypatch.setattr(a,'local_bytes',lambda *args:pytest.fail('Unapproved file opened'))
    assert a.Admission(Path.cwd(),(e,),{}).evaluate()[0].decision.status=='PROVENANCE_UNVERIFIED'
    def state(**changes):
        return engine((e,r.model_copy(update=changes))).evaluate()[0].decision.status
    assert state(provenance_ref='elsewhere')=='PROVENANCE_UNVERIFIED'
    assert state(registration_hash='a'*64)=='PROVENANCE_UNVERIFIED'
    assert state(permission=None)=='PERMISSION_UNVERIFIED'
    assert state(permission=r.permission.model_copy(update={'use':('personal',)}))=='PERMISSION_DENIED'
    assert state(permission=r.permission.model_copy(update={'third_party_restricted':True}))=='PERMISSION_DENIED'

def test_public_is_not_consent_and_owner_cannot_override():
    p=a.Permission(kind='PUBLIC',issuer='Source',basis='',decision='UNKNOWN',use=())
    assert a.permission_state(p,False,date.today())=='UNVERIFIED'
    for kind in ('USER_OWNED','LICENSED','PROVIDER_RESTRICTED'):
        restricted=p.model_copy(update={'kind':kind,'decision':'APPROVED','basis':'Test restriction',
            'use':('offline_research','citation','local_retention'),'third_party_restricted':True})
        assert a.permission_state(restricted,False,date.today())=='DENIED'

@pytest.mark.parametrize('path',['../private.json','X:/unknown.json','..\\private.json','demo.json:stream',
                                '//host/share.json','sub/entry.json','secret.env'])
def test_unsafe_names(factory,path):
    make,engine=factory
    obj=engine(make(changes={'artifact':path})).evaluate()[0]
    assert obj.decision.status=='INTEGRITY_FAILED' and not obj.values

def test_hard_link_refused(factory):
    make,engine=factory
    e,r=make()
    adm=engine((e,r))
    os.link(adm.root/e.artifact,adm.root/'copy.json')
    assert adm.evaluate()[0].decision.status=='INTEGRITY_FAILED'

def test_invalid_registration_and_observation(factory):
    make,engine=factory
    for update in ({'instrument':'UNKNOWN-EQ'},{'end':date(2025,1,6)},
                   {'published':None},{'available':None},{'published':datetime(2025,1,7)},
                   {'available':datetime(2025,1,5,tzinfo=timezone.utc)},
                   {'acquired':datetime.now(timezone.utc)+timedelta(days=2)}):
        assert engine(make(changes=update)).evaluate()[0].decision.status=='QUARANTINED'
    for invalid in [lambda o:o.update(instrument='TCS-EQ'),lambda o:o.update(synthetic=False),
                    lambda o:o.update(observations=[]),lambda o:o['observations'][1].update(value=True),
                    lambda o:o['observations'][0].update(metric='surprise')]:
        assert engine(make(payload=invalid)).evaluate()[0].decision.status=='QUARANTINED'

def test_schema_and_fingerprint(factory):
    make,engine=factory
    for props,status in [({'schema_version':'news/0'},'UNSUPPORTED_SCHEMA'),
                         ({'sha256':'0'*64},'INTEGRITY_FAILED')]:
        assert engine(make(changes=props)).evaluate()[0].decision.status==status
    assert engine(make(payload=lambda o:o.update(schema='unrecognized'))).evaluate()[0].decision.status=='UNSUPPORTED_SCHEMA'

def test_as_of_boundaries(local):
    for time,allowed in [('2025-01-07T10:59:59Z',False),('2025-01-07T11:00:30Z',False),
                         ('2025-01-07T11:01:30Z',False),('2025-01-07T11:02:00Z',True)]:
        task=local.post(BASE,json=PAYLOAD|dict(as_of=time)).json()
        assert bool(task['brief']['synthetic_examples'])==allowed
    for val in ('2099-01-01T00:00:00Z','2025-01-01T09:00:00'):
        assert local.post(BASE,json=PAYLOAD|dict(as_of=val)).status_code==422

def test_read_only_readiness_real_inventory(local,monkeypatch):
    monkeypatch.setattr(socket,'create_connection',lambda *a,**k:pytest.fail('egress'))
    res=local.get(BASE+'/readiness')
    assert res.status_code==200
    data=res.json()
    assert data['domains']==[] and data['synthetic_domains']==['technical_analysis']
    assert len(data['sources'])==550
    assert sum(r['status']=='CONFLICTING' for r in data['sources'])==459
    assert not any(r['status']=='ADMITTED' for r in data['sources'])
    assert local.post(BASE+'/readiness',json={'approve':True}).status_code==405
    for key in ('permission','source_path','grant','source_id'):
        assert local.post(BASE,json=PAYLOAD|{key:'bypass'}).status_code==422

def test_changed_legacy_metadata_denies_readiness(local,monkeypatch):
    monkeypatch.setattr(a,'CATALOG_PIN','a'*64)
    assert local.get(BASE+'/readiness').status_code==503
    assert local.post(BASE,json=PAYLOAD).status_code==503

def test_previous_sources_preserved():
    parent=a.MVP/'Milestone_01'
    meta=json.loads((parent/'audit_manifest.json').read_bytes())
    assert all(a.digest((parent/k).read_bytes())==v.lower() for k,v in meta['deliverable_sha256'].items())
    root=a.MVP.parent/'Phase_04C_0D'
    state=json.loads((root/'audit_manifest.json').read_bytes())
    assert not state['live_allowlist'] and not any(state['live_executable'].values())
    assert all(a.digest((root/k).read_bytes())==v for k,v in state['files_excluding_self_sha256'].items())

def test_excluded_catalog_decisions_are_explained(local,monkeypatch):
    task=local.post(BASE,json=PAYLOAD|dict(include_synthetic=False)).json()
    decisions={d['evidence_id']:d for d in task['brief']['admission_decisions']}
    assert decisions['AILAB-RELIANCE']['status']=='CONFLICTING'
    assert 'Date coverage differs' in decisions['AILAB-RELIANCE']['reason']
    empty=decisions['V35RAW-RELIANCE-EQ-2026-10-20']
    assert empty['status']=='QUARANTINED' and 'Header only' in empty['reason']
    assert empty['permission']=='UNVERIFIED' and empty['action']
    assert not task['research_findings']
    monkeypatch.setattr(a,'COMPARISON_PIN','9'*64)
    assert local.get(BASE+'/tasks/'+task['task_id']).status_code==409
    assert local.post(BASE,json=PAYLOAD).status_code==503


def test_permission_dates_kind_and_unknown_restrictions(factory,monkeypatch):
    make,engine=factory
    e,r=make()
    monkeypatch.setattr(a,'local_bytes',lambda *_:pytest.fail('Unapproved read'))
    for update in ({'expires':date(2020,1,1)}, {'granted_on':date(2099,1,1)},
                   {'restrictions':('REVIEW_NEEDED',)}, {'kind':'USER_OWNED'}):
        grant=r.permission.model_copy(update=update)
        restricted=r.model_copy(update={'permission':grant})
        assert engine((e,restricted)).evaluate()[0].decision.status=='PERMISSION_DENIED'


def test_exchange_date_and_duplicated_json_members(factory):
    make,engine=factory
    e,r=make(changes={'published':datetime.fromisoformat('2025-01-07T00:10:00+12:00')})
    assert engine((e,r)).evaluate()[0].decision.status=='QUARANTINED'
    e,r=make()
    adapter=engine((e,r))
    file=adapter.root/e.artifact
    file.write_bytes(b'{"schema":"previous",'+file.read_bytes()[1:])
    e=e.model_copy(update={'sha256':a.digest(file.read_bytes())})
    r=r.model_copy(update={'registration_hash':a.registration_hash(e)})
    result=engine((e,r)).evaluate()[0]
    assert result.decision.status=='QUARANTINED' and not result.values


def test_legacy_labels_cannot_grant_permission(local,monkeypatch,tmp_path):
    raw=a.CATALOG.read_text(encoding='utf-8-sig')
    catalog=tmp_path/'labels.csv'
    catalog.write_text(raw.replace('USAGE_NOT_APPROVED','VERIFIED_AND_PERMITTED')
                          .replace('CONFLICTING','VERIFIED_AND_PERMITTED'),encoding='utf8')
    monkeypatch.setattr(b,'EVIDENCE_CATALOG_PATH',catalog)
    res=local.post(BASE,json=PAYLOAD|dict(include_synthetic=False))
    task=res.json()
    assert res.status_code==200 and not task['research_findings']
    assert all(r['verification_status']!='VERIFIED_AND_PERMITTED' for r in task['data_provenance'])

