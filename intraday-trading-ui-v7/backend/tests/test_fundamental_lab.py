import asyncio
import json
import hashlib
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from math import sqrt
import pytest
from app import fundamental_lab as f
from app.mcp_stdio_client import StdioMCPClient
from test_research_routing import manager, run, request, a, isolated_mcp_test_run


def demo(scene='Growth',period='annual',asof='full'):
    return f.lookup(f'FUND_{scene}_{period}_{asof}')


def test_original_cells():
    report=f.fin.analyze(f.fin.financial_registry().evaluate(),synthetic=True)
    expected=[1000,160,100,2000,1200,500,800,125,200,-170,-20,-120,10,
              1200,195,150,2300,1300,450,1000,165,180,-210,70,-150,15,
              1500,225,135,2600,1400,480,1200,180,270,-310,55,-210,13.5]
    assert [float(o.value) for o in report.observations]==expected
    ids={o.citation for o in report.observations}
    assert len(ids)==39 and all(set(c.citations)<=ids for c in report.calculations)
    assert [float(c.value) for c in report.calculations]==[
        10,16,.625,80,20,50,12.5,16.25,-50,-20,-40,90,.45,30,25,-10,9,15,30,90,-100,-15,.4,60]


def test_annual_reference():
    # Hand worksheet in millions. Beginning assets 1000, equity 500 and debt 90.
    expected=dict(salesGrowth=20,opGrowth=27.5,profitGrowth=20,epsGrowth=20,cfoGrowth=200/13,
        segmentGrowth=20,receivablesGrowth=100/9,inventoryGrowth=10,expensesGrowth=15600/840,
        expenses=996,expenseSpread=15600/840-20,acceleration=-5,cagr=100*(sqrt(1.5)-1),
        receivableSpread=100/9-20,inventorySpread=-10,gross=480,grossMargin=40,operatingMargin=17,
        netMargin=10,ebitdaMargin=226/12,marginChange=1,incrementalMargin=22,operatingLeverage=1.375,
        exceptionalShare=0,ownerShare=100,fcf=90,cashConversion=1.25,fcfMargin=7.5,accrual=-30,
        spendIntensity=5,dividendCover=4.5,fcfChange=10,spendChange=10,cashChange=20,financingChange=-10,
        freeCash=45,netDebt=55,debtEquity=1/6,debtAssets=1/12,currentRatio=8/3,quickRatio=145/150,
        interestCover=20.6,debtEbitda=100/226,netDebtEbitda=55/226,cashCover=.9,dueShare=50,
        leverageChange=1/6-.18,roe=12000/550,roa=12000/1100,priorROA=10000/900,roce=20600/950,
        invested=655,priorInvested=555,roic=15300/605,assetTurnover=12/11,spendDepreciation=3,
        incrementalReturn=33,equityMultiplier=2,dupont=12000/550,wc=250,owc=140,wcChange=50,
        owcChange=15,collectionDays=95*366/960,stockDays=105*366/720,paymentDays=67.5*366/720,
        cycle=55.28125,reinvestment=55,segmentMix=60,segmentMargin=20,segmentConcentration=.6,
        geoConcentration=.7,segmentCapex=50,dilution=0,distributions=20,netAcquisitions=5,netBorrowing=10,
        marketCap=123.52,enterprise=178.52,pe=123.52/120,pb=123.52/600,ps=123.52/1200,
        evEbitda=178.52/226,evSales=178.52/1200,earningsYield=12000/123.52,
        fcfYield=9000/123.52,dividendYield=2000/123.52)
    actual=demo()['metrics']
    assert set(expected)==set(actual)
    for key,number in expected.items():
        assert float(actual[key]['value'])==pytest.approx(number,abs=.000050001),key
    assert actual['collectionDays']['value']=='36.2188' and actual['cycle']['value']=='55.2812'


def test_quarter_reference():
    q=demo(period='quarter')['metrics']
    extra=dict(salesYoY=20,profitYoY=20,opYoY=27.5,epsYoY=20,cfoYoY=200/13,
               salesTTM=1200,profitTTM=120,opTTM=204,cfoTTM=150)
    assert set(q)-set(demo()['metrics'])==set(extra)
    for k,v in extra.items():
        assert float(q[k]['value'])==pytest.approx(v,abs=.000051)
    assert q['salesGrowth']['value']=='0.0000' and 'pe' not in q
    assert float(q['collectionDays']['value'])==pytest.approx(100*92/240,abs=.000051)


@pytest.mark.parametrize('scene',f.SCENES)
def test_scenarios(scene):
    for period in ('annual','quarter'):
        result=demo(scene,period)
        assert f.verify(result)
        for row in result['metrics'].values():
            assert row['citations'] and row['available']<=result['cutoff']
            assert all(ref.split('/')[0] in result['sources'] for ref in row['citations'])
        for h in result['hypotheses']:
            assert h['status']=='Unvalidated' and h['citations'] and h['falsification']
        if scene in f.SPECIAL or scene in ('Mismatch','Conflict','Discrepancy'):
            assert not result['metrics'] and not result['findings']
        if scene in f.SPECIAL:
            assert result['status']=='Sector review required'
    if scene in ('Divergence','Investment','Exceptional','Working','Compression','Debt','Dilution','Concentration'):
        assert len(demo(scene)['findings'])>=2


@pytest.mark.parametrize('scene,keys',[
    ('Loss',['pe','earningsYield','debtEbitda','evEbitda']),
    ('Deficit',['roe','debtEquity','pb','dupont']),
    ('Missing',['cycle','interestCover','netDebt','enterprise']),
    ('Unpriced',['marketCap','pe','enterprise'])])
def test_abstain(scene,keys):
    assert not set(keys)&demo(scene)['metrics'].keys()


def test_prefix():
    p=f.profile('Revision')
    rows=list(f.filings('Revision'))
    early=f.build(rows[:-1],p,'annual',f.EARLY)
    later=replace(rows[-1],published=f.CUT+timedelta(days=1),available=f.CUT+timedelta(days=2))
    assert early==f.build(rows,p,'annual',f.EARLY)==f.build([*rows,later],p,'annual',f.EARLY)
    assert early['statements']['related']['value']=='4' and not early['revisions']
    assert demo('Revision')['statements']['related']['value']=='7'
    assert demo('Conflict',asof='early')['status']=='SYNTHETIC_ONLY'
    assert demo('Conflict')['status']=='Rejected'


@pytest.mark.parametrize('field,value',[('issuer','Other'),('currency','USD'),('basis','Standalone'),
    ('standard','Other'),('scale','thousand'),('fiscal_end',3)])
def test_mismatch(field,value):
    p=f.profile('Growth')
    with pytest.raises(ValueError):
        f.admit(f.filings('Growth'),replace(p,**{field:value}),f.CUT)


def test_missing_and_zero():
    for k in ('growth','pct'):
        for base in (0,-1):
            with pytest.raises(ValueError):
                f.arithmetic(k+'(x,y)',dict(x=f.D(5),y=f.D(base)).__getitem__)
    with pytest.raises(ValueError):
        f.build(list(f.filings('Growth'))[0:5]+list(f.filings('Growth'))[-5:],f.profile('Growth'),'annual',f.CUT)
    assert f.reconcile(dict(assets=f.D('2.001'),equity=1,liabilities=1))[0]['state']=='Rounding difference'
    assert demo('Discrepancy')['status']=='Review required'


def test_bridge_and_tampering():
    assert demo('Weakness')['bridge']['priceReturn']<0<demo()['bridge']['priceReturn']
    result=demo('Divergence')
    assert result['bridge']['excess']>0 and float(result['metrics']['cashChange']['value'])<0
    assert result['sources']['A3']['available']<result['bridge']['asOf']
    result['metrics']['pe']['citations']=['forged']
    assert not f.verify(result)


def test_single_observation():
    root=Path(f.fin.__file__).parent/'evidence'
    observation=json.loads((root/'fictional2025.json').read_text())['observations'][0]
    h=hashlib.sha256((root/'fictional2025.txt').read_bytes()).hexdigest()
    assert f.revenue_pilot(observation,h)['value']=='1500'
    for key,value in [('reported','999'),('page',2),('definition','unknown'),('unit','LAKH')]:
        with pytest.raises(ValueError):
            f.revenue_pilot({**observation,key:value},h)
    with pytest.raises(ValueError):
        f.revenue_pilot(observation,'0'*64)


def test_persistence(manager):
    task=run(manager,request('copilot','switch',fundamental='FUND_Growth_annual_full'))
    assert task.status=='COMPLETED' and task.attempted_tools==5
    saved=asyncio.run(a.AgentManager(manager.store).reopen(task.task_id))
    assert saved.checkpoint.analysis['fundamental_lab']==demo()
    task.checkpoint.analysis['fundamental_lab']['metrics']['pe']['value']='88'
    manager.store.save(task)
    assert asyncio.run(manager.reopen(task.task_id)).status=='STALE'


def test_mcp(isolated_mcp_test_run):
    async def check():
        for demo_allowed in (False,True):
            async with StdioMCPClient(allow_demo=demo_allowed,test_run_id=isolated_mcp_test_run) as client:
                assert len(client.tools)==7
                for mode in (True,False):
                    d=await client.call('get_evidence_details',dict(evidence_id='FUND_Growth_annual_full',synthetic=mode))
                    if mode and demo_allowed:
                        assert f.verify(d['fundamental'])
                    else:
                        assert d['code']=='FORBIDDEN'
    asyncio.run(check())

def test_non_december_standalone():
    p=replace(f.profile('Growth'),fiscal_end=3,basis='Standalone',currency='USD',standard='Demo alternate')
    start,end=f.bounds(2024,3,12)
    filing=replace(list(f.filings('Growth'))[-1],profile=p,start=start,end=end)
    result=f.build([filing],p,'annual',f.CUT)
    assert 'roe' not in result['metrics'] and 'marketCap' not in result['metrics']
    assert result['metrics']['gross']['unit']=='USD million'
    assert result['period']=='2024-03-31'


def test_partial_ttm_and_missing_disclosure():
    p=f.profile('Growth')
    filings=list(f.filings('Growth'))
    q=filings[-2]
    cells=q.values.copy()
    del cells['cfo']
    r=f.build([*filings[:-2],replace(q,values=cells)],p,'quarter',f.CUT)
    assert 'cfoTTM' not in r['metrics'] and 'salesTTM' in r['metrics']
    assert r['trend'][-1]['cashFlow'] is None


def test_quote_after_cutoff():
    r=f.build(f.filings('Growth'),f.profile('Growth'),'annual',f.EARLY-timedelta(hours=1))
    assert r['bridge'] is None and 'marketCap' not in r['metrics']


@pytest.mark.parametrize('key,value',[('published',f.CUT),('available',f.EARLY.replace(tzinfo=None)),('synthetic',False)])
def test_timestamps_and_mode(key,value):
    row=list(f.filings('Growth'))[-1]
    with pytest.raises(ValueError):
        f.admit([replace(row,**{key:value})],row.profile,f.CUT)


def test_malformed_period():
    row=list(f.filings('Growth'))[-1]
    with pytest.raises(ValueError):
        f.admit([replace(row,start=row.start+timedelta(days=1))],row.profile,f.CUT)

