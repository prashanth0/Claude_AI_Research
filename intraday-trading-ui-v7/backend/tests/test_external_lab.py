"""Independent 05E reference worksheets and negative controls."""
import pytest
import math
from dataclasses import replace
from datetime import timedelta
from app import external_evidence as ex

def evidence(scene='Divergence',cut='full',n=5):
    return ex.Evidence(scene,cut,n)


def close(value,expected):
    assert float(value)==pytest.approx(expected,abs=5.1e-9,rel=0)


@pytest.mark.parametrize('field,value',[('currency','USD'),('method','chain'),('seasonal','adjusted'),
    ('unit','percent'),('entity','Unknown'),('frequency','daily'),('scale','thousands'),('synthetic',False)])
def test_incompatible(field,value):
    rows=list(ex.releases('Lag','CPI'))
    rows[-1]=replace(rows[-1],**{field:value})
    with pytest.raises(ValueError):
        ex.select(rows,ex.CUTS['full'])


def test_vintage():
    rows=list(ex.releases('Revision','inflation'))
    at=ex.CUTS['early']
    assert ex.select(rows,at)==ex.select(rows[:-1],at)
    assert ex.select(rows,at)[0][-1].value==6
    assert ex.select(rows,rows[-1].available-timedelta(seconds=1))[0][-1].value==6
    assert ex.select(rows,rows[-1].available)[0][-1].value==4.5
    assert ex.macro(evidence('Lag','early'))['inflationPeriod']=='2025-01-31'
    assert ex.macro(evidence('Future'))['inflationPeriod']=='2025-01-31'
    for scene in ('Invalid','Conflict'):
        with pytest.raises(ValueError):
            ex.macro(evidence(scene))


def test_macro_reference():
    r=ex.macro(evidence())
    for k,v in dict(inflationChangePP=2,cpiChange=4,cpiGrowthPct=400/102,
        cpiAccelerationPP=400/102-2,policyChangeBP=50,spreadBP=125,realDemandBaseINRMillion=12000/106,
        realGrowthPct=100*(120*102/(110*106)-1)).items():
        close(r[k],v)
    close(ex.macro(evidence('Disinflation'))['inflationChangePP'],-2)


def total(moves):
    x=100
    for v in moves:
        x+=x*v
    return x-100


def sigma(seq):
    mean=sum(seq)/len(seq)
    return (sum((v-mean)**2 for v in seq)/len(seq))**.5


def test_sector_reference():
    r=ex.sector(evidence())
    a=[.48/(100+.48*i) for i in range(44,49)]
    b=[-.48/(100-.48*i) for i in range(44,49)]
    ew=[(x+y)/3 for x,y in zip(a,b)]
    # Fixed share quantities 1,10,2 and daily close-weighted basket.
    base=lambda i: 100+.48*i+10*(100-.48*i)+200
    for k,v in dict(stockPct=total(a),equalPct=total(ew),capPct=100*(base(49)/base(44)-1),
        industryPct=total(a),peerPct=total([x/2 for x in b]),stockIndustryPP=0,
        stockSectorPP=total(a)-total(ew),stockPeerPP=total(a)-total([x/2 for x in b]),
        momentumPct=total(ew),breadthPct=100/3,volatilityPct=100*sigma(ew),
        capitalHHI=sum(x*x for x in (123.04,769.6,200))/base(48)**2).items():
        close(r[k],v)
    assert float(r['stockPct'])>0>float(r['equalPct'])
    assert ex.sector(evidence('Leadership'))['leadership']=='Leading'


def test_membership():
    rows=list(ex.membership('Reclass'))
    assert ex.select(rows,ex.CUTS['early'])==ex.select(rows[:1],ex.CUTS['early'])
    assert ['Fall' in s for s in ex.sector(evidence('Reclass'))['members']]==[True,True,False,False,False]
    with pytest.raises(ValueError):
        ex.sector(evidence('Conflict'))


from app import external_markets as markets


def rho(x,y):
    a=[v-sum(x)/len(x) for v in x]
    b=[v-sum(y)/len(y) for v in y]
    return sum(i*j for i,j in zip(a,b))/math.sqrt(sum(i*i for i in a)*sum(j*j for j in b))


def test_institutional():
    r=markets.institutional(evidence())
    assert r['FPI']==dict(grossBuy=190,grossSell=150,dailyNet=[4,6,8,10,12],net=40,lastThree=30,sameSignSessions=5)
    assert r['DII']['net']==15 and r['disclosedTradeShares']==200
    for k,v in dict(publicPct=50,mutualFundPct=10,institutionalPct=28,bucketHHI=.3448).items():
        close(r[k],v)
    close(r['changePP']['FPI'],-2)
    assert r['fpiAdjustedShares']==-20000
    quiet=markets.institutional(evidence('Quiet'))
    assert quiet['fpiAdjustedShares']==40000
    assert markets.institutional(evidence('Outflow'))['FPI']['net']==-50
    assert 'ownershipPct' not in markets.institutional(evidence('MarketOnly'))


@pytest.mark.parametrize('scene,fn',[('Zero',markets.institutional),('SessionError',markets.international),
    ('Inverse',markets.currency),('MixedContract',markets.commodities)])
def test_scope_rejections(scene,fn):
    with pytest.raises(ValueError):
        fn(evidence(scene))


def test_fx():
    row=markets.currency(evidence())
    for k,v in dict(start=80,end=85,returnPct=6.25,inversePct=-500/85,reciprocal=1/85,
        volatilityPct=sigma([100/x for x in range(80,85)]),stockUSDPct=100*(123.52*80/(121.12*85)-1)).items():
        close(row[k],v)
    assert markets.currency(evidence('Stronger'))['direction']=='USD depreciated'
    assert markets.convert([(1,10),(2,40)],[(1,4),(2,.25)])==[40,10]
    for bad in [[(2,1)],[(1,0)],[]]:
        with pytest.raises(ValueError):
            markets.convert([(1,100)],bad)


def test_international():
    r=markets.international(evidence())['US']
    assert r['pairs'][1]==['2025-03-07T16:00:00-05:00','2025-03-10T09:00:00+05:30']
    assert r['pairs'][2]==['2025-03-10T16:00:00-04:00','2025-03-11T09:00:00+05:30']
    assert r['lastClose']=='2025-03-13T16:00:00-04:00'
    us=[2/100,2/102,-1/104,-3/103,-2/100]
    stock=[.48/(100+.48*i) for i in range(44,49)]
    for k,v in dict(localPct=-2,commonINRPct=100*(98*84/7900-1),domesticExcessPP=total(stock)-100*(98*84/7900-1),
        pairedCorrelation=rho(us,stock),lagOneCorrelation=rho(us[:-1],stock[1:]),
        overnightGapPct=0,lastForeignPct=-2,nextDomesticPct=48/123.04).items():
        close(r[k],v)
    assert r['divergent'] and 'US' not in markets.international(evidence('Holiday'))
    assert markets.international(evidence('Quiet'))['US']['pairedCorrelation'] is None


def test_commodity():
    e=evidence()
    markets.currency(e)
    data=markets.commodities(e)
    r=data['Crude']
    raw=[91,93,92,94,96,95]
    local=[x*y for x,y in zip(raw,range(80,86))]
    moves=[y/x-1 for x,y in zip(local,local[1:])]
    stock=[.48/(100+.48*i) for i in range(44,49)]
    for k,v in dict(change=4,returnPct=400/91,inrPct=100*(8075/7280-1),
        volatilityPct=100*sigma([2/91,-1/93,2/92,2/94,-1/96]),equityExcessPP=total(stock)-total(moves)).items():
        close(r[k],v)
    for i in range(3):
        close(r['rollingCorrelation'][i],rho(moves[i:i+3],stock[i:i+3]))
    assert data['Gas']['maturity']=='2025-04-30' and data['Wheat']['kind']=='continuous'
    assert 'Gas' not in markets.commodities(evidence('Missing'))


def test_invalid_price_and_alignment():
    for x in [[0,1],[1],[-1,0]]:
        with pytest.raises(ValueError):
            ex.changes(x)
    assert ex.corr([1]*4,[1,2,3,4]) is None
    with pytest.raises(ValueError):
        ex.corr([1,2,3],[2,3])

import asyncio
import json
import uuid
from app import external_lab as lab, provider_router
from app.mcp_stdio_client import StdioMCPClient
from test_research_routing import manager, run, request, a, isolated_mcp_test_run, verify


@pytest.mark.parametrize('scene',ex.CASES)
def test_scenarios(scene):
    for n in ex.WINDOWS:
        for cut in ex.CUTS:
            key=f'EXT_{scene}_{n}_{cut}'
            assert provider_router.Options(request_id=str(uuid.uuid4()),external=key).external==key
            r=lab.lookup(key)
            assert len(json.dumps(r))<180000
            assert r['classification']=='SYNTHETIC_ONLY' and r['issuer']==ex.CASES[scene]
            assert len(r['readiness'])==6 and r['context']['eventAvailable']<=r['cutoff']
            for row in r['catalog'].values():
                assert ex.datetime.fromisoformat(row['available'])<=ex.CUTS[cut]
            for x in r['findings']+r['hypotheses']+r['exposures']:
                assert x['citations'] and set(x['citations'])<=r['catalog'].keys()
            assert len(set(h['id'] for h in r['hypotheses']))==len(r['hypotheses'])
            assert all(h['status']=='Unvalidated' for h in r['hypotheses'])


def test_relationships():
    data=lab.lookup('EXT_Shock_5_full')
    assert len(data['hypotheses'])==7
    assert 'Rising crude and falling product margin' in data['conflicts']
    assert 'Sector gains coexist with annual cash deterioration' in data['conflicts']
    assert data['context']['eventCitation']=='FIC-Correction/v2'
    close(data['context']['cashGrowthPeerDifferencePP']['Rise'],-23.0769)
    assert 'Ownership changed while price was flat' in lab.lookup('EXT_Quiet_5_full')['conflicts']
    assert not any(x['kind']=='commodity' for x in lab.lookup('EXT_NoExposure_5_full')['findings'])
    assert 'Conflicting exclusive export destinations' in lab.lookup('EXT_Conflict_5_full')['conflicts']
    assert 'holders/Rise' not in lab.lookup('EXT_Zero_5_full')['catalog']
    assert 'macro/inflation' not in lab.lookup('EXT_Invalid_5_full')['catalog']


def test_persist_external(manager):
    task=run(manager,request('copilot','round_trip',external='EXT_Shock_5_full'))
    verify(task,['copilot','codex','copilot'])
    saved=asyncio.run(a.AgentManager(manager.store).reopen(task.task_id))
    assert saved.checkpoint.analysis['external_lab']==lab.lookup('EXT_Shock_5_full')
    task.checkpoint.analysis['external_lab']['panels']['currency']['returnPct']='999'
    manager.store.save(task)
    assert asyncio.run(manager.reopen(task.task_id)).status=='STALE'


def test_protocol(isolated_mcp_test_run):
    async def exercise():
        name='get_evidence_details'
        async with StdioMCPClient(allow_demo=False,test_run_id=isolated_mcp_test_run) as c:
            assert (await c.call(name,dict(synthetic=True,evidence_id='EXT_CATALOG')))['code']=='FORBIDDEN'
        async with StdioMCPClient(allow_demo=True,test_run_id=isolated_mcp_test_run) as c:
            assert len(c.tools)==7 and 'EXT_CATALOG' in c.get_tool(name)['description']
            key='EXT_Divergence_5_full'
            args=dict(synthetic=True,evidence_id=key)
            for bad in [dict(synthetic=False),dict(as_of='2025-03-15T09:00:00+05:30'),dict(instrument='TCS-EQ')]:
                assert (await c.call(name,dict(args,**bad)))['code']=='FORBIDDEN'
            for bad in [dict(event_view='findings'),dict(evidence_id='EXT_Invented_5_full'),dict(external_view='verify')]:
                assert (await c.call(name,dict(args,**bad)))['code']=='INVALID_ARGUMENT'
            view=(await c.call(name,dict(args,external_view='sector')))['external']
            close(view['sector']['breadthPct'],100/3)
            checks=(await c.call(name,dict(args,external_view='verify',report_sha256=view['fingerprint'],
                citation_ids=['sector/roster','forged/ref'])))['external']['checks']
            assert [x['status'] for x in checks]==['VERIFIED','INVALID']
    asyncio.run(exercise())


def test_rotation_and_cross_sector_independent():
    # Separate reconstruction of other-sector daily paths from 05B increments.
    panel=ex.sector(evidence())
    def daily(delta):
        last=100
        closes=[]
        for i in range(49*120):
            last=round(last+delta+.003*math.sin(i),6)
            if (i+1)%120==0 and i>=43*120:
                closes.append(last)
        return [b/a-1 for a,b in zip(closes,closes[1:])]
    benchmark=daily(-.001)
    peer=daily(.005)
    rise=[.48/(100+.48*i) for i in range(44,49)]
    reverse=[(.6 if i<48 else -2.4)/(100+.6*i) for i in range(44,49)]
    other=[(a+b+c)/3 for a,b,c in zip(rise,reverse,peer)]
    equal=[(a-.48/(100-.48*i))/3 for i,a in enumerate(rise,44)]
    for name,expected in dict(marketPct=total(benchmark),otherPct=total(other),
        marketExcessPP=total(equal)-total(benchmark),crossCorrelation=rho(equal,other),
        rotationPP=100*(equal[-1]-other[-1]-equal[0]+other[0])).items():
        close(panel[name],expected)
    for got,want in zip(panel['dailyPct'],equal):
        close(got,100*want)
    for got,want in zip(panel['companyDailyPct'],rise):
        close(got,100*want)


@pytest.mark.parametrize('code,sign,base,step',[('Europe',-.5,91,.5),('Asia',1,.55,.01),('World',-.5,70,1)])
def test_other_closes(code,sign,base,step):
    row=markets.international(evidence())[code]
    local=[100+sign*i+i%3 for i in range(9,15)]
    close(row['localPct'],100*(local[-1]/local[0]-1))
    close(row['commonINRPct'],100*(local[-1]*(base+14*step)/(local[0]*(base+9*step))-1))
    assert all(ex.datetime.fromisoformat(t)<ex.datetime.fromisoformat(opening) for t,opening in row['pairs'])


def test_cross_domain_arithmetic():
    r=lab.lookup('EXT_Shock_5_full')
    f={x['kind']:x['calculations'] for x in r['findings']}
    assert f['commodity']['marginChangePP']==-3 and f['currency']['exportChangeUSDThousands']==5
    close(f['commodity']['crudeUSDChangePct'],2900/91)
    close(f['institutional']['closeChangeINR'],2.4)
    assert f['institutional']['volumeChange']==-120*120*5
    assert f['macro']['eligibleSessions']==5
    close(f['macro']['sectorPct'],total([.32/(100+.48*i) for i in range(44,49)]))
    close(f['rates']['debtEquity'],.1667)
    close(f['rates']['interestINRMillion'],10)
    early=lab.lookup('EXT_Shock_5_early')
    assert next(x for x in early['findings'] if x['kind']=='macro')['calculations']['eligibleSessions']==3


def test_external_prefix_and_stable_question(monkeypatch):
    original=ex.releases
    prior=lab.lookup('EXT_Revision_5_early')
    def prefix(scene,name):
        yield from (p for p in original(scene,name) if p.available<=ex.CUTS['early'])
    monkeypatch.setattr(ex,'releases',prefix)
    assert lab.lookup('EXT_Revision_5_early')==prior
    monkeypatch.setattr(ex,'releases',original)
    full=lab.lookup('EXT_Revision_5_full')
    assert prior['panels']['macro']['levels']['inflation']==6
    assert full['panels']['macro']['levels']['inflation']==4.5
    assert {x['id'] for x in prior['hypotheses']}=={x['id'] for x in full['hypotheses']}


def test_no_implicit_backfill():
    with pytest.raises(ValueError):
        markets.series(evidence(),'test/X','X',[1,2,3],'INR','spot')
    with pytest.raises(ValueError):
        markets.ownership(10,{'FPI':8,'DII':7})
    r=lab.lookup('EXT_Conflict_5_full')
    assert 'macro' not in r['panels'] and 'sector' not in r['panels']
    assert not any(k.startswith(('macro/','sector/')) for k in r['catalog'])
    key=r['selection']
    assert lab.view(key,'verify','0'*64,['price/Rise'])['checks'][0]['status']=='INVALID'



def test_simultaneous_publication_and_overnight():
    prior=lab.lookup('EXT_Overlap_5_early')
    assert 'ownershipPct' not in prior['panels']['institutional']
    assert prior['panels']['macro']['levels']['policy']==5.25
    result=lab.lookup('EXT_Overlap_5_full')
    x=next(x for x in result['findings'] if x['kind']=='overlap')
    assert x['text']=='Policy and ownership disclosures simultaneous'
    assert x['calculations']['ownershipAvailable']==x['calculations']['policyAvailable']=='2025-03-12T08:30:00+05:30'
    macro=next(x['calculations'] for x in result['findings'] if x['kind']=='macro')
    assert macro['eligibleSessions']==3
    index=100
    for i in range(5880):
        if i==5520:
            base=index
        index=round(index-.001+.003*math.sin(i),6)
    close(macro['sectorExcessPP'],total([.32/(100+.48*i) for i in (46,47,48)])-100*(index/base-1))
    close(markets.international(evidence('Overnight'))['US']['lastForeignPct'],-10)


def test_explicit_historical_denominators():
    e=evidence('Quiet','early')
    ex.sector(e)
    markets.institutional(e)
    shares=e.catalog['holders/Flat']['rows']
    roster=e.catalog['sector/roster']['rows']
    assert [r['value']['Flat'][2]*1000000 for r in roster]==[r['value']['total'] for r in shares]==[1000000,2000000]


def test_wire_fingerprint():
    import hashlib
    r=lab.lookup('EXT_Shock_5_full')
    digest=r.pop('fingerprint')
    # JSON.parse/stringify emits 96 for 96.0. Verify the full payload survives that normalization.
    normalize=lambda s: int(float(s)) if float(s).is_integer() else float(s)
    wire=json.loads(json.dumps(r),parse_float=normalize)
    canonical=json.dumps(wire,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
    assert hashlib.sha256(canonical).hexdigest()==digest
    for src in wire['catalog'].values():
        core={k:v for k,v in src.items() if k not in ('admission','quality','limitations','fingerprint')}
        assert hashlib.sha256(json.dumps(core,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()==src['fingerprint']
