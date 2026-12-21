"""05F independent fixture, graph, workflow and handoff checks."""
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
import pytest
from app import cross_graph as g, cross_sources as src


def dossier(case='Cash',cut='full'):
    return src.Dossier(case,5,cut).build()


def sha(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


@pytest.mark.parametrize('case',src.CASES)
def test_graph(case):
    d=dossier(case)
    data=d.g.seal()
    assert g.verify(data)
    assert sha({k:v for k,v in data.items() if k!='fingerprint'})==data['fingerprint']
    ids={row['id'] for row in data['nodes']}
    assert len(ids)==len(data['nodes'])
    for row in data['nodes']+data['edges']:
        assert row['citations'] and set(row['citations'])<=data['sources'].keys()
        assert row['admission']=='SYNTHETIC_ONLY' and row['limitations'] and g.stamp(row['available'])<=d.at
    assert all(row['left'] in ids and row['right'] in ids for row in data['edges'])


def test_point_in_time(monkeypatch):
    original=src.filings
    early=dossier('Restatement','early')
    assert early.values['FY2024']['profit']=='120'
    monkeypatch.setattr(src,'filings',lambda scene,case:original(scene,case)[:-1])
    assert early.g.seal()==dossier('Restatement','early').g.seal()
    monkeypatch.setattr(src,'filings',original)
    full=dossier('Restatement')
    assert full.values['FY2024']['profit']=='80' and full.values['profitGrowth']=='-20.0000'
    assert sorted(x['version'] for x in full.g.nodes.values() if x['key']=='FY2024')==[1,2]
    assert 'FY2024' not in dossier('Restatement','prior').values
    assert 'inflation/2025-02-28v2' not in dossier('Revision','early').g.sources
    assert dossier('Revision').values['inflation/2025-02-28']==4.5


def test_event_versions_and_membership():
    assert dossier('Shock','initial').values['event/FIC-Correction']['amount']=='90'
    assert dossier('Shock').values['event/FIC-Correction']['amount']=='60'
    assert dossier('Withdrawal','initial').values['currentEvent']==['FIC-Retraction/v1']
    assert not dossier('Withdrawal').values['currentEvent']
    assert 'return' in dossier('Split','initial').values and 'return' not in dossier('Split').values
    assert 'eventHistory' not in dossier('Future').values
    assert 'ownership' not in dossier('Policy','early').values
    assert ['Fall' in v for v in dossier('Membership').values['sector']['members']]==[True,True,False,False,False]
    assert dossier('Invalid').readiness['events']=='Rejected'


@pytest.mark.parametrize('field,value',[('issuer','Fall'),('exchange','OTHER'),('currency','USD'),
    ('market','Unverified'),('calendar','unknown'),('zone','UTC'),('reporting_basis','adjusted')])
def test_identity(field,value):
    with pytest.raises(ValueError):
        src.compatible(replace(src.ASSETS['Rise'],**{field:value}),'Rise')


def test_bad_edges():
    d=dossier()
    h=d.g
    for left,kind,right in [(d.company,'causes',d.instrument),(d.instrument,'refers_to','none'),
            (d.nodes['return'],'shares_common_source',d.nodes['cagr']),
            (d.nodes['closes'],'precedes',d.nodes['FY2024']),
            (d.company,'exposed_to',d.nodes['closes'])]:
        with pytest.raises(ValueError):
            h.link(left,kind,right)
    old=h.seal()
    h.link(d.instrument,'refers_to',d.company)
    assert old==h.seal()
    for key,field in [('nodes','id'),('edges','right'),('nodes','admission'),('edges','provenance')]:
        x=deepcopy(old)
        x[key][0][field]='tampered'
        x['fingerprint']=sha({k:v for k,v in x.items() if k!='fingerprint'})
        assert not g.verify(x)


def test_mode_and_time():
    d=dossier()
    for mode,t in [('ADMITTED',d.at),('SYNTHETIC_ONLY',d.at+src.timedelta(seconds=1))]:
        with pytest.raises(ValueError):
            d.g.source('invalid/ref',dict(admission=mode,available=t.isoformat(),fingerprint='0'*64,source='file'),'day')

from app import cross_investigation as investigation


def stage(case,goal='Discover',cut='full'):
    return investigation.investigate(case,5,cut,goal)


@pytest.mark.parametrize('case,kind',[('Cash','Different horizons'),('Decline','Exposure uncertainty'),
    ('Reports','Source conflict'),('Resources','Resource constraint'),('Quiet','Timing difference'),
    ('Guidance','Expectation versus outcome'),('Conflict','Withheld evidence'),('Overnight','Session difference'),
    ('Restatement','Superseded disclosure'),('Sector','Relative weakness'),('Ownership','Scope difference')])
def test_comparisons(case,kind):
    d,r,w=stage(case)
    assert kind in [x['kind'] for x in r['contradictions']]
    assert r['status']=='UNRESOLVED'
    assert len([x for x in r['explanations'] if x['status']=='Unresolved'])>=2
    assert all(x['alternatives'] and x['missing'] and x['citations'] for x in r['explanations'])
    assert all(x['canContinue'] and x['acquisition']=='NOT_AUTHORIZED' for x in r['gaps'])
    assert g.verify(d.g.seal())


def test_dependencies():
    d,r,_=stage('Repeated')
    dep=r['dependencies']
    assert dep['duplicateRows']==1
    assert dep['independentMatchingOriginals']==['DeskOriginal','Issuer']
    assert len(dep['repeated'])==3
    groups=dep['groups']
    for name,items in [('annual/2024',{'salesGrowth','cagr'}),('bars/Rise',{'return','volume'}),
                       ('flows/FPI',{'flows','rolling'}),('sector/roster',{'universe','sector'})]:
        assert items<=set(groups[name])
    assert 'FIC-SyndicatedRepeated/v1' in groups['FIC-Syndicated']


def test_no_explanation():
    for case in ('Unknown','Invalid','Split'):
        _,r,_=stage(case)
        assert r['status']=='INSUFFICIENT_EVIDENCE' and r['rejected']
        assert any(x['blocking'] for x in r['gaps'])


def test_branch_budget_and_cancellation():
    _,result,work=stage('Cash','Move')
    assert 'financial' in result['plan']['revision']['additional']
    assert result['plan']['revision']['sourceChecks']['cfoGrowth']==['filing/2023v1','filing/2024v1']
    assert work.trace[-1]['operation']=='Return to parent' and work.trace[-1]['parent']==work.trace[0]['id']
    with pytest.raises(ValueError,match='Duplicate'):
        work.record('Inspect evidence','technical')
    for n in [0,25]:
        with pytest.raises(ValueError):
            investigation.Steps(n)
    with pytest.raises(ValueError,match='exhausted'):
        investigation.investigate('Cash',5,'full','Move',steps=investigation.Steps(3))
    with pytest.raises(ValueError,match='cancelled'):
        investigation.investigate('Cash',5,'full','Move',steps=investigation.Steps(cancelled=lambda:True))

from app import cross_hypotheses as h, cross_lab as lab, research_tools as tools
from test_research_routing import manager, run, request, a, r, verify, finish
from test_research_agent import isolated_mcp_test_run
import asyncio
SEL='CROSS_Cash_5_full_Discover'


def test_identity_and_revision():
    p=h.Proposal('XDEMO/Rise',('profitGrowth','return'),5)
    assert h.compare(p,p)=='Exact'
    assert h.compare(p,replace(p,predictors=('return','profitGrowth')))=='Equivalent'
    assert h.compare(p,replace(p,direction='negative'))=='Contradictory'
    assert h.compare(p,replace(p,sessions=3))=='Parameter variant'
    assert h.compare(p,replace(p,predictors=('return',)))=='Parent and child'
    assert h.compare(p,replace(p,condition='down market'))=='Conditional extension'
    assert h.compare(p,replace(p,predictors=('return','volume')))=='Shared inputs'
    assert h.compare(p,replace(p,predictors=('ownership',)))=='Related outcome'
    assert h.compare(p,replace(p,instrument='XDEMO/Fall'))=='Distinct'
    registry={}
    for n in (1,1,2):
        h.register(registry,p,n,{'note':str(n)})
    with pytest.raises(ValueError):
        h.register(registry,p,1,{'note':'changed'})
    assert [x['note'] for x in registry[p.identity()]]==['1','2']


@pytest.mark.parametrize('objective',lab.OBJECTIVES)
def test_validation_contract(objective):
    report=lab.lookup(SEL.replace('Discover',objective))
    assert report['status']=='UNRESOLVED'
    questions=report['hypotheses']
    assert {'null','negative','positive'}=={x['expected'] for x in questions}
    assert len({x['id'] for x in questions})==len(questions)
    assert any(len(x['domains'])>=2 for x in questions)
    assert set(report['priorDrafts'])=={'technical','event','financial','external'}
    for x in questions:
        assert x['status']=='Unvalidated' and x['requires']
        assert set(x['citations'])<=report['graph']['sources'].keys()
        spec=x['validation']
        assert spec['universe']=='XDEMO/Divergence' and spec['sessions']==5
        assert spec['status']=='PROPOSAL_ONLY' and spec['holdout'].startswith('Final 20%')
        for field in 'eligibility membership calculation outcome frequency availability training validation benchmark null controls costs multiplicity missing survivorship lookAhead falsification'.split():
            assert spec[field]
    assert len(report['history']['trace'])<=24
    assert g.verify(json.loads(json.dumps(report['graph'])))


def test_abstention():
    assert not lab.lookup('CROSS_Unknown_5_full_Discover')['hypotheses']


def test_pages_and_scope(tmp_path,monkeypatch):
    monkeypatch.setattr(tools.audit,'STORE',tmp_path/'audit')
    def call(**args):
        return tools.invoke('get_evidence_details',dict(synthetic=True,evidence_id=SEL,**args),{'demo'})
    first=call(cross_view='graph')['cross']
    data=first['graph']
    for page in range(1,first['pages']):
        part=call(cross_view='graph',cross_page=page)['cross']
        for key in ('nodes','edges'):
            data[key].extend(part['graph'][key])
    assert sha({k:v for k,v in data.items() if k!='fingerprint'})==first['fingerprint']
    assert call(cross_view='evidence',cross_page=1)['code']=='INVALID_ARGUMENT'
    assert call(cross_step_limit=2)['code']=='LIMIT_EXCEEDED'
    assert call(event_view='timeline')['code']=='INVALID_ARGUMENT'
    assert tools.invoke('get_evidence_details',dict(evidence_id=SEL,synthetic=False),{'demo'})['code']=='FORBIDDEN'
    validation=call(cross_view='validation')['cross']
    assert validation['genuine_evaluation']=='DISABLED'
    assert validation['synthetic_verification']['classification']=='SYNTHETIC_ONLY'
    assert validation['validation'] and validation['experiment_history']==[]
    assert all(x['readiness']=='EVIDENCE_UNAVAILABLE' for x in validation['validation'])


def test_checkpoint(manager):
    task=run(manager,request('codex','round_trip',cross=SEL))
    verify(task,['codex','copilot','codex'])
    report=task.checkpoint.analysis['cross_lab']
    assert all(t['cross_digest']==sha(report) for t in task.checkpoint.transitions[1:])
    assert asyncio.run(manager.reopen(task.task_id)).checkpoint.analysis['cross_lab']==report


@pytest.mark.parametrize('mutate',['graph','explanation','gap','hypothesis','history'])
def test_checkpoint_tamper(manager,mutate):
    task=run(manager,request('copilot','round_trip',cross=SEL))
    saved=asyncio.run(a.AgentManager(manager.store).reopen(task.task_id))
    assert saved.status=='COMPLETED'
    report=task.checkpoint.analysis['cross_lab']
    if mutate=='graph':
        report['graph']['nodes'][0]['limitations']=['edited']
    elif mutate=='explanation':
        report['explanations'][0]['status']='Resolved'
    elif mutate=='gap':
        report['gaps'][0]['canContinue']=False
    elif mutate=='hypothesis':
        report['hypotheses'][0]['status']='Validated'
    else:
        report['history']['trace'].pop()
    manager.store.save(task)
    assert asyncio.run(a.AgentManager(manager.store).reopen(task.task_id)).status=='STALE'


def test_pause_recovery_preserves_investigation(manager):
    paused=run(manager,request('codex','pause',cross=SEL,auto_resume=True))
    cp=paused.checkpoint
    assert paused.status=='PAUSED'
    before=sha(cp.analysis['cross_lab'])
    done=asyncio.run(finish_recovery(manager,paused))
    verify(done,['codex','copilot'])
    after=done.checkpoint.analysis['cross_lab']
    assert sha(after)==before==sha(lab.lookup(SEL))
    assert all(t.get('cross_digest') in (None,before) for t in done.checkpoint.transitions)
    assert done.checkpoint.transitions[-1]['cross_digest']==before
    assert done.checkpoint.operations[:len(cp.operations)]==cp.operations
    assert after['explanations'] and after['gaps'] and after['hypotheses'] and after['history']['trace']


async def finish_recovery(manager,paused):
    from app import research_routing as routing
    signal=a.Recovery(provider='copilot',revision=paused.checkpoint.revision)
    return await finish(manager,routing.recover(manager,paused.task_id,signal))


def test_routed_cancellation_keeps_no_investigation(manager):
    async def check():
        task=manager.start(request('auto','round_trip',cross=SEL))
        cancelled=await manager.cancel(task.task_id)
        assert cancelled.status=='CANCELLED' and cancelled.checkpoint.cancelled
        assert cancelled.attempted_tools<=cancelled.checkpoint.remaining['tools']
        assert not cancelled.external_model_calls and not cancelled.actual_cost_usd
    asyncio.run(check())


@pytest.mark.parametrize('case',src.CASES)
@pytest.mark.parametrize('cut',['prior','initial','early'])
def test_no_future_evidence_at_any_cutoff(case,cut):
    d=src.Dossier(case,5,cut).build()
    data=d.g.seal()
    assert g.verify(data)
    horizon=src.CUTS[cut]
    for row in data['nodes']+data['edges']+list(data['sources'].values()):
        assert g.stamp(row['available'])<=horizon
    assert data['fingerprint']!=src.Dossier(case,5,'full').build().g.seal()['fingerprint'] or cut=='full'


def test_investigation_is_deterministic_and_explanations_stay_open():
    first=lab.lookup(SEL)
    second=lab.lookup(SEL)
    assert sha(first)==sha(second)
    assert len([x for x in first['explanations'] if x['status']=='Unresolved'])>=2
    assert not any('probability' in json.dumps(x).lower() or 'confidence score' in json.dumps(x).lower()
                   for x in first['explanations'])
    text=json.dumps(first).lower()
    for word in ('buy','sell','bullish','bearish','recommend'):
        assert f'"{word}"' not in text


def test_protocol(isolated_mcp_test_run):
    from app.mcp_stdio_client import StdioMCPClient
    async def exercise():
        name='get_evidence_details'
        async with StdioMCPClient(allow_demo=False,test_run_id=isolated_mcp_test_run) as c:
            assert (await c.call(name,dict(synthetic=True,evidence_id='CROSS_CATALOG')))['code']=='FORBIDDEN'
        async with StdioMCPClient(allow_demo=True,test_run_id=isolated_mcp_test_run) as c:
            assert len(c.tools)==7 and 'CROSS_CATALOG' in c.get_tool(name)['description']
            args=dict(synthetic=True,evidence_id=SEL)
            for bad in [dict(synthetic=False),dict(as_of='2025-03-15T09:00:00+05:30'),dict(instrument='TCS-EQ')]:
                assert (await c.call(name,dict(args,**bad)))['code']=='FORBIDDEN'
            for bad in [dict(evidence_id='CROSS_Invented_5_full_Discover'),dict(cross_view='verify',event_view='verify'),
                        dict(cross_view='evidence',cross_page=1),dict(external_view='sector'),dict(cross_task_id='aaaaaaaa-aaaa-5aaa-8aaa-aaaaaaaaaaaa')]:
                assert (await c.call(name,dict(args,**bad)))['code']=='INVALID_ARGUMENT',bad
            assert (await c.call(name,dict(args,cross_step_limit=2)))['code']=='LIMIT_EXCEEDED'
            first=(await c.call(name,dict(args,cross_view='findings')))['cross']
            checks=(await c.call(name,dict(args,cross_view='verify',report_sha256=first['fingerprint'],
                citation_ids=['bars/Divergence','forged/ref'])))['cross']['checks']
            assert [x['status'] for x in checks]==['VERIFIED','INVALID']
            stale=(await c.call(name,dict(args,cross_view='verify',report_sha256='0'*64,
                citation_ids=['bars/Divergence'])))['cross']['checks']
            assert stale[0]['status']=='INVALID'
    asyncio.run(exercise())

