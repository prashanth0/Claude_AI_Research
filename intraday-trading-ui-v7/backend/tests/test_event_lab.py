"""Independent reference checks against the fictional calendar and source worksheet."""
import asyncio
from dataclasses import replace
from datetime import timedelta
import math
import pytest
from app import event_lab as lab, event_evidence as ev
from app.mcp_stdio_client import StdioMCPClient
from test_research_routing import manager, run, request, a, isolated_mcp_test_run, verify


def report(scene,cut='full',width=5):
    return lab.lookup(f'EVT_{scene}_{width}_{cut}')


@pytest.mark.parametrize('scene',ev.SCENES)
def test_scope(scene):
    r=report(scene)
    assert r['classification']=='SYNTHETIC_ONLY'
    assert r['issuer']==ev.CASES[scene][0]
    if scene in ('Invalid','Future'):
        assert r['status']==('Rejected' if scene=='Invalid' else 'Unavailable')
        assert not r['catalog'] and not r['findings']
        return
    assert r['timeline'] and r['findings']
    assert all(x['available']<=r['cutoff'] for x in r['catalog'].values())
    for x in r['findings']:
        assert x['limitations'] and x['alternatives'] and x['support']
        assert set(x['citations'])==set(r['catalog'])
        assert x['missing']==r['missing'] and x['contradictions']==r['conflicts']
    for x in r['hypotheses']:
        assert x['status']=='Unvalidated' and set(x['citations'])<=r['catalog'].keys()
        assert x['scope']=='XDEMO/'+r['issuer'] and x['validation'] and x['falsification']


@pytest.mark.parametrize('field,bad',[('issuer','Unknown'),('instrument','XDEMO/Fall'),('synthetic',False),
    ('story',''),('document',''),('subtype','Invented'),('links',(('supplier','Unproven','other'),)),
    ('published',ev.at('02-04','12:00')),('occurred',ev.at('02-05','12:00'))])
def test_identity(field,bad):
    r=next(ev.fixtures('Expansion'))
    with pytest.raises(ValueError):
        ev.admit([replace(r,**{field:bad})],'Rise',lab.fund.CUT)


def test_duplicate_and_corroboration():
    r=report('Syndicated')
    assert r['duplicates']==1 and len(r['timeline'])==5 and len(r['hypotheses'])==1
    assert len({x['event_id'] for x in r['timeline']})==1
    assert r['independent']==['DeskOriginal','Issuer']
    rows=list(ev.fixtures('Syndicated'))
    assert lab.project(rows[:-1],'Rise',lab.fund.CUT,5)['independent']==['Issuer']
    assert report('Syndicated','initial')['hypotheses'][0]['id']==r['hypotheses'][0]['id']
    assert report('Syndicated',width=2)['hypotheses'][0]['id']!=r['hypotheses'][0]['id']


def test_conflicts():
    r=report('Conflict')
    assert set(r['conflicts'])>={'Conflicting event dates','Conflicting reported amounts',
        'Conflicting management statements','News inconsistent with official disclosure'}
    assert r['independent']==['Issuer']
    assert 'Unsupported causal explanation' in report('Rumour')['conflicts']
    assert not report('Rumour')['technical'] and not report('Ambiguous')['technical']
    assert report('Supplier')['timeline'][0]['relevance']=='Indirect'
    overlap=report('Overlap')
    assert len({x['event_id'] for x in overlap['timeline']})==3
    assert 'Multiple overlapping events' in overlap['conflicts']


def test_prefix_and_revision_boundary():
    first,second=ev.fixtures('Correction')
    t=ev.at('02-04','10:30')
    assert second.available==t and second.corrected==ev.at('02-04','09:30')
    before=t-timedelta(microseconds=1)
    old=lab.project([first],'Divergence',before,5)
    assert lab.project([second,first],'Divergence',before,5)==old
    assert old['financial']['value']=='75.0000%'
    now=lab.project([second,first],'Divergence',t,5)
    assert now['financial']['value']=='50.0000%'
    assert now['timeline'][0]['fingerprint']==old['timeline'][0]['fingerprint']
    assert now['timeline'][0]['quality']=='Superseded' and not now['technical']
    assert report('Update','initial')['timeline'][0]['status']=='Conditional'
    assert report('Update')['timeline'][-1]['status']=='Completed'
    withdrawn=report('Retraction')
    assert len(withdrawn['timeline'])==2 and not withdrawn['observations'] and not withdrawn['hypotheses']


def test_revision_corruption():
    a,b=ev.fixtures('Correction')
    for bad in [[b],[a,replace(a,amount='91')],[a,replace(b,version=3)],[a,replace(b,corrected=None)]]:
        with pytest.raises(ValueError):
            ev.admit(bad,'Divergence',lab.fund.CUT)


@pytest.mark.parametrize('scene,session,first',[('Holiday','Calendar closure','01-16T09:01'),
    ('Delayed','After close','02-10T09:01'),('Outage','After close','03-14T09:01'),
    ('Debt','Before open','02-03T09:01'),('Growth','During session','01-22T09:01'),
    ('Correction','During session','02-04T10:31')])
def test_sessions(scene,session,first):
    r=report(scene)
    assert r['timeline'][-1]['session']==session
    assert r['technical']['minute']['first']=='2025-'+first+':00+05:30'


def test_incomplete():
    assert not report('Capex','opening')['technical']
    r=next(ev.fixtures('Capex'))
    frames,gap=lab.reaction(r,ev.at('02-03','09:34'),5,{})
    assert gap and not frames['minute']['complete'] and 'afterPct' not in frames['minute']
    assert report('Capex')['technical']['hour']['first']=='2025-02-03T11:00:00+05:30'
    assert report('Capex')['technical']['day']['first']=='2025-02-04T11:00:00+05:30'


def test_independent_minute_worksheet():
    # 19 sessions x 120 minutes plus 30 through the boundary. Arithmetic drift +0.004.
    m=report('Capex')['technical']['minute']
    def close(x,y):
        assert float(x)==pytest.approx(y,abs=5.1e-9,rel=0)
    close(m['beforePct'],100*.02/109.22)
    close(m['afterPct'],100*.02/109.24)
    close(m['volumeRatio'],3668/3673)
    assert m['tension']
    for name,delta in [('Sector',.002),('Benchmark',-.001)]:
        p=100
        for i in range(2315):
            if i==2310:
                prior=p
            p=round(p+delta+.003*math.sin(i),6)
        close(m['excessPP'][name],100*(109.26/109.24-p/prior))
    for name,start in [('beforeVolPct',109.22),('afterVolPct',109.24)]:
        moves=[.4/(start+.004*i) for i in range(5)]
        mean=sum(moves)/5
        close(m[name],math.sqrt(sum((x-mean)**2 for x in moves)/5))
    flat=report('Regulation')['technical']['minute']
    assert float(flat['afterPct'])==0 and flat['volatility']=='Unchanged'
    gap=report('Outage')['technical']['minute']
    close(gap['gapPct'],300/123.04)
    close(gap['afterPct'],302/123.04)


@pytest.mark.parametrize('scene,value',[('Growth','20.0000 %'),('Decline','-120.0000 %'),
    ('Expansion','155.5556%'),('Capex','50.0000%'),('Debt','40.0000%'),('Purchase','177.7778%'),
    ('Dividend','33.3333%'),('Dilution','25.0000%'),('Guidance','10.0000 INR million')])
def test_financial_worksheet(scene,value):
    data=report(scene)
    assert data['financial']['value']==value
    assert all(k in data['catalog'] for k in data['financial']['citations'])


def test_guidance():
    r=next(ev.fixtures('Guidance'))
    t=ev.at('01-22','09:00')
    assert not lab.financial(r,t-timedelta(seconds=1),{})[0]
    assert lab.financial(r,t,{})[0]['value']=='10.0000 INR million'
    for field,bad in [('basis','Standalone'),('metric','sales'),('unit','USD million'),
                      ('period','2023-12-31'),('forecasts',()),('authenticity','Unknown')]:
        assert not lab.financial(replace(r,**{field:bad}),t,{})[0]


def test_action_compatibility(monkeypatch):
    r=report('Split')
    assert not r['technical'] and 'Adjustment unresolved' in r['missing'][0]
    assert report('Split','initial')['technical']['minute']['complete']
    assert 'capital/register' in report('Dilution')['catalog']
    monkeypatch.setattr(lab.tech,'CAPITAL',replace(lab.tech.CAPITAL,shares=2000000))
    assert not report('Dilution')['financial']


def test_task_replay(manager):
    task=run(manager,request('codex','round_trip',event='EVT_Correction_5_full'))
    verify(task,['codex','copilot','codex'])
    saved=asyncio.run(a.AgentManager(manager.store).reopen(task.task_id))
    assert saved.checkpoint.analysis['event_lab']==report('Correction')
    snapshot=task.checkpoint.analysis['event_lab']
    snapshot['findings'][0]['citations']=['fake/v1']
    assert not lab.verify(snapshot)
    manager.store.save(task)
    assert asyncio.run(manager.reopen(task.task_id)).status=='STALE'


def test_stdio(isolated_mcp_test_run):
    async def exercise():
        name='get_evidence_details'
        async with StdioMCPClient(allow_demo=False,test_run_id=isolated_mcp_test_run) as c:
            assert (await c.call(name,dict(synthetic=True,evidence_id='EVT_CATALOG')))['code']=='FORBIDDEN'
        async with StdioMCPClient(allow_demo=True,test_run_id=isolated_mcp_test_run) as c:
            assert len(c.tools)==7 and 'EVT_CATALOG' in c.get_tool(name)['description']
            assert (await c.call(name,dict(evidence_id='EVT_CATALOG')))['code']=='FORBIDDEN'
            cases=(await c.call(name,dict(synthetic=True,evidence_id='EVT_CATALOG')))['event']['cases']
            key=next(x['selection'] for x in cases if x['scenario']=='Capex')
            args=dict(synthetic=True,evidence_id=key)
            assert (await c.call(name,dict(args,as_of='2025-02-01T11:00:00+05:30')))['code']=='FORBIDDEN'
            for part in ['timeline','technical','financial','findings']:
                result=(await c.call(name,dict(args,event_view=part)))['event']
                if part=='technical':
                    assert result[part]['minute']['afterPct']=='0.01830831'
                if part=='financial':
                    assert result[part]['value']=='50.0000%'
            ids=result['findings'][0]['citations']
            checks=(await c.call(name,dict(args,event_view='verify',report_sha256=result['fingerprint'],
                                          citation_ids=ids+['forged/v1'])))['event']['checks']
            assert {x['id'] for x in checks if x['status']=='VERIFIED'}==set(ids)
            assert checks[-1]['status']=='INVALID'
    asyncio.run(exercise())


@pytest.mark.parametrize('category,kind',[(group,kind) for group,kinds in ev.CATEGORIES.items() for kind in kinds])
def test_structured_classification(category,kind):
    r=next(ev.fixtures({'Announcement':'Expansion','News':'Analyst','Corporate action':'Split'}[category]))
    candidate=replace(r,category=category,subtype=kind,story='test-'+kind)
    history,current,duplicates=ev.admit([candidate],r.issuer,lab.fund.CUT)
    assert history==current==[candidate] and duplicates==0
    assert current[0].evidence()['subtype']==kind


def test_source_scope():
    items=list(ev.fixtures('Syndicated'))
    main,copy=items[0],items[2]
    for bad in [[copy],[replace(main,role='Syndicated')],[replace(main,amount='NaN')],
                [replace(main,status='Maybe')],[replace(main,relevance='Indirect')]]:
        with pytest.raises(ValueError):
            ev.admit(bad,'Rise',lab.fund.CUT)
    official=replace(main,source='Exchange')
    assert lab.project([official],'Rise',lab.fund.CUT,5)['quality']=='Official statement'


def test_calendar_between_sessions():
    t=ev.at('02-08','13:00')
    r=replace(next(ev.fixtures('Expansion')),available=t)
    data=lab.project([r],'Rise',lab.fund.CUT,2)
    assert data['timeline'][0]['session']=='Between sessions'
    assert data['technical']['minute']['first']=='2025-02-10T09:01:00+05:30'


def test_event_scope_model():
    from app import provider_router
    import uuid
    for scene in ev.CASES:
        for size in ev.WINDOWS:
            for cutoff in ev.CUTS:
                key=f'EVT_{scene}_{size}_{cutoff}'
                assert provider_router.Options(request_id=str(uuid.uuid4()),event=key).event==key
    with pytest.raises(ValueError):
        provider_router.Options(request_id=str(uuid.uuid4()),event='EVT_Real_5_full')
