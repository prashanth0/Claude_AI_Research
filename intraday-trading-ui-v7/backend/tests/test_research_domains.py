import asyncio
from dataclasses import replace
from datetime import timedelta
import pytest
from app import research_domains as d, research_tools as tools
from app.mcp_stdio_client import StdioMCPClient
from test_research_routing import manager, run, request, a, isolated_mcp_test_run


def test_dependency_order():
    assert d.select(['Relationships', 'Technical and volume']) == [
        'Technical and volume','Announcements and actions','Sector and industry','Relationships']
    with pytest.raises(ValueError):
        d.select(['shell'])


@pytest.mark.parametrize('key,issue', [
    ('revision','Future information'), ('wrong','Identity mismatch'),
    ('fx','Currency or unit mismatch'), ('units','Currency or unit mismatch'),
    ('early','Publication order'), ('future','Future information'),
    ('obsolete','Stale'), ('claim','Unsupported claim')])
def test_rejections(key, issue):
    report = d.coordinate('Compare')
    assert report['rejected'][key] == issue and key not in report['catalog']


def test_genuine_never_falls_back():
    row = replace(next(d.fixture()), synthetic=False)
    assert d.admit([row], d.DEMO, d.CUTOFF) == ({}, {}, {'p1':'Wrong evidence mode'})


def test_market_conventions():
    other = d.Instrument('DEMO-ONLY','XTEST','Other','USD','America/New_York','Other','December')
    assert not d.admit(d.fixture(), other, d.CUTOFF)[0]
    with pytest.raises(ValueError):
        d.admit(d.fixture(), d.DEMO, d.CUTOFF.replace(tzinfo=None))


def test_revision_and_lookahead():
    old = d.coordinate('Compare', targets=['Technical and volume'])
    later = d.coordinate('Compare', targets=['Technical and volume'], cutoff=d.CUTOFF+timedelta(days=2))
    for report, key, amount in [(old,'p2','4.00%'),(later,'revision','6.00%')]:
        delta = report['domains'][0]['calculations'][0]
        assert delta['citations']==['p1',key] and amount in delta['text']
    assert 'p2' in later['domains'][0]['history']
    assert old == d.coordinate('Compare', targets=['Technical and volume'])


def test_partial_no_invention():
    report = d.coordinate('Compare')
    assert report['status']=='Partial'
    rows = {r['name']:r for r in report['domains']}
    for name in ('News and events','Global markets','Fundamentals'):
        row = rows[name]
        assert row['missing'] and not row['findings'] and not row['hypotheses']
    macro = rows['Macroeconomics']
    assert macro['conflicts'] and not macro['findings'] and not macro['calculations']
    h = rows['Relationships']['hypotheses'][0]
    assert h['status']=='Unvalidated' and h['validation']
    assert set(h['citations']) == {'p2','release','sector2'}


def test_duplicate_source():
    row = next(d.fixture())
    with pytest.raises(ValueError):
        d.admit([row,row], d.DEMO, d.CUTOFF)


def test_unverified_financials():
    brief = {'synthetic':True,'issuer':'Fictional Demo Group','observations':[],
             'calculations':[{'citation_id':'false','dependencies':['missing']}]}
    with pytest.raises(ValueError):
        d.coordinate('Compare', brief=brief)


def test_checkpoint_revalidation(manager):
    task = run(manager,request())
    report = task.checkpoint.analysis
    assert report['coverage']=='5/10 ready'
    finance = report['domains'][1]
    assert len(finance['observations'])==39 and len(finance['calculations'])==24
    assert set(task.verified_citation_ids) <= report['catalog'].keys()
    task.checkpoint.analysis['catalog']['p2']['value']='999'
    manager.store.save(task)
    stale = asyncio.run(a.AgentManager(manager.store).reopen(task.task_id))
    assert stale.status=='STALE' and stale.checkpoint.analysis is None


def test_details_stdio(isolated_mcp_test_run):
    async def check():
        args = {'synthetic':True,'evidence_id':'DEMO-DOMAINS-V1'}
        for granted in (False,True):
            async with StdioMCPClient(allow_demo=granted,test_run_id=isolated_mcp_test_run) as c:
                assert len(c.tools)==7
                result = await c.call('get_evidence_details',args)
                if granted:
                    assert result['fixture_sha256']==d.PIN and len(result['domain_readiness'])==9
                    assert 'p2' in result['domain_readiness'][0]['citations']
                    assert 'revision' not in result['domain_readiness'][0]['citations']
                    classic = await c.call('get_evidence_details',dict(args,evidence_id='DEMO-FY-2025'))
                    assert 'domain_readiness' not in classic and classic['status']=='OK'
                else:
                    assert result['code']=='FORBIDDEN'
    asyncio.run(check())
