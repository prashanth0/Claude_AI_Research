import csv
import json
import socket
import subprocess
from fastapi.testclient import TestClient
import pytest
from app import main, offline_research as brief

@pytest.fixture
def workflow(tmp_path, monkeypatch):
    catalog = tmp_path / 'catalog.csv'
    with catalog.open('w', newline='', encoding='utf-8') as f:
        csv.DictWriter(f, fieldnames=sorted(brief.CATALOG_FIELDS)).writeheader()
    monkeypatch.setattr(brief, 'EVIDENCE_CATALOG_PATH', catalog)
    # Explicit fixture seam: no genuine filing metadata is supplied.
    monkeypatch.setattr(brief.financial, 'filing_coverage', lambda decisions: [])
    monkeypatch.setattr(brief, 'TASK_STORE_PATH', tmp_path / 'tasks')
    def forbidden(*args, **kwargs):
        pytest.fail('Unexpected network or subprocess')
    # Start the portal before installing network guards: Windows asyncio
    # creates its internal socketpair during portal startup.
    with TestClient(main.app) as client:
        with monkeypatch.context() as guard:
            guard.setattr(socket.socket, 'connect', forbidden)
            guard.setattr(socket.socket, 'connect_ex', forbidden)
            guard.setattr(socket, 'getaddrinfo', forbidden)
            guard.setattr(subprocess, 'Popen', forbidden)
            yield client, tmp_path / 'tasks'

REQUEST = dict(instrument='RELIANCE-EQ', research_objective='Compare fictional financial periods', requested_domains=['fundamental_analysis'], include_synthetic=True)
URL = '/api/research-brief'

def test_synthetic_research_round_trip(workflow):
    client, store = workflow
    assert any(x['symbol']=='RELIANCE-EQ' for x in client.get(URL+'/options').json()['instruments'])
    r = client.post(URL, json=REQUEST)
    assert r.status_code == 200, r.text
    task = r.json()
    report = task['brief']['synthetic_financials']
    assert report['classification']=='SYNTHETIC_ONLY'
    assert len(report['observations'])==39 and len(report['calculations'])==24
    assert not task['research_findings'] and not task['brief']['financials']
    assert client.get(URL+'/tasks/'+task['task_id']).json()==task
    r = client.post(URL, json={**REQUEST,'include_synthetic':False})
    assert r.status_code==200 and not r.json()['brief']['synthetic_financials']

@pytest.mark.parametrize('field,value', [('evidence_availability',{'ADMITTED':999}),('missing_information',[]),('limitations',[])])
def test_saved_summary_integrity(workflow,field,value):
    client,store=workflow
    task=client.post(URL,json=REQUEST).json()
    path=store/(task['task_id']+'.json')
    payload=json.loads(path.read_text())
    if payload[field]==value:
        value=['fabricated'] if isinstance(value,list) else value
    payload[field]=value
    path.write_text(json.dumps(payload))
    assert client.get(URL+'/tasks/'+task['task_id']).status_code in (409,503)


def test_legacy_summary_reconstructed(workflow):
    client, store = workflow
    task = client.post(URL, json=REQUEST).json()
    old = brief.build_research_brief(brief.ResearchRequest(**REQUEST), legacy_v2=True)
    task.update(brief=old.model_dump(mode='json'), data_provenance=[r.model_dump(mode='json') for r in old.evidence_inventory], research_findings=[], evidence_availability={'ADMITTED':999}, limitations=['fabricated'])
    path = store / (task['task_id'] + '.json')
    path.write_text(json.dumps(task))
    response = client.get(URL+'/tasks/'+task['task_id'])
    assert response.status_code == 200, response.text
    assert response.json()['evidence_availability'] != {'ADMITTED':999}
    assert response.json()['limitations'] == old.limitations
    task['research_findings'] = ['fabricated']
    path.write_text(json.dumps(task))
    assert client.get(URL+'/tasks/'+task['task_id']).status_code in (409,503)


def test_history_scope_and_revalidation(workflow):
    client, store = workflow
    task = client.post(URL, json=REQUEST).json()
    url = URL + '/history'
    assert client.get(url).json()['tasks'] == []
    response = client.get(url, params={'synthetic': True, 'objective': 'fictional'})
    assert response.status_code == 200, response.text
    assert [r['task_id'] for r in response.json()['tasks']] == [task['task_id']]
    assert client.get(url, params={'limit': 21}).status_code == 422
    path = store / (task['task_id'] + '.json')
    payload = json.loads(path.read_text())
    payload['evidence_availability'] = {'ADMITTED': 999}
    path.write_text(json.dumps(payload))
    assert client.get(url, params={'synthetic': True}).json()['tasks'] == []
