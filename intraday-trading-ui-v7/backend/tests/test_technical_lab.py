import asyncio
from dataclasses import replace
from math import log, sqrt
import pytest
from app import technical_lab as t
from app.mcp_stdio_client import StdioMCPClient
from test_research_routing import manager, run, request, a, isolated_mcp_test_run


def deviation(seq):
    avg=sum(seq)/len(seq)
    return sqrt(sum((x-avg)**2 for x in seq)/len(seq))


def examples():
    return [t.Bar(t.VENUE,day,day+t.MIN,day+t.MIN,c-1,c+1,c-2,c,i+1)
            for i,c in enumerate(range(10,22))
            for day in [t.DAYS[i//2]+(i%2)*t.MIN]]


def test_all_52_from_independent_linear_example():
    rows=examples()
    peers={k:[replace(b,asset=replace(b.asset,issuer=k),o=100-i,h=101-i,l=99-i,c=100-i)
              for i,b in enumerate(rows)] for k in t.PEERS}
    got=t.calculate(rows,peers)
    # Two bars/session. Slot statistics are tested below on complete session grids.
    r=[1/i for i in range(16,21)]
    p=[1/i for i in range(15,20)]
    trade=(21-1/3)*12
    expected={'Return':.05,'Log return':log(1.05),'Bar move':.05,'Range':3,
        'Abnormal move':(.05-sum(p)/5)/deviation(p),'SMA':19,'Price deviation':sqrt(2),
        'EMA':19,'Average spread':0,'RSI':100,'MACD':1.5,'MACD signal':1.5,'ROC':5/16,
        'Momentum change':5/16-5/15,'Efficiency':1,'Volume':12,'Mean volume':10,
        'Volume deviation':sqrt(2),'Relative volume':12/9,'OBV':77,'Estimated value':trade,
        'Illiquidity proxy':.05/trade,'True range':3,'ATR':3,'Realized volatility':sqrt(sum(log((i+1)/i)**2 for i in range(16,21))),
        'Rolling volatility':deviation(r),'Upper band':19+2*sqrt(2),'Lower band':19-2*sqrt(2),
        'Volatility change':1,'Range change':1,'Resistance':21,'Support':14,
        'Opening gap':0,'Session move':2/19,'Intersession':2/19,'Session VWAP approximation':(59*11+62*12)/69,
        'Opening range':3,'Session high':22,'Session low':18,'Session range relative to ATR':4/3}
    q=[-1/i for i in range(94,89,-1)]
    corr=(sum((u-sum(r)/5)*(v-sum(q)/5) for u,v in zip(r,q))/5)/(deviation(r)*deviation(q))
    for name in peers:
        expected.update({name+' excess':5/16+5/94,name+' correlation':corr,name+' strength':21*94/(16*89)-1})
    for k,ref in expected.items():
        assert got[k]['value']==pytest.approx(ref,rel=1e-9,abs=1e-10),k
    assert got['Session volatility']['value'] is None
    grid=t.generate('Rise')[-720:]
    real=t.calculate(grid,{})
    assert real['Slot profile']['value']==219
    assert real['Slot relative volume']['value']==5
    assert real['Session volatility']['value']==pytest.approx(deviation([.004/(grid[-120].c+.004*i) for i in range(119)]))
    assert set(got)==set(expected)|{'Slot profile','Slot relative volume','Session volatility'} and len(got)==52


@pytest.mark.parametrize('bad',[
    {'v':-1},{'o':0},{'l':200},{'c':None},{'h':float('nan')},{'frame':'hour'},
    {'asset':replace(t.VENUE,currency='USD')},{'asset':replace(t.VENUE,issuer='Fake')},
    {'asset':replace(t.VENUE,calendar='UNKNOWN')},{'treatment':'adjusted'},
    {'synthetic':False},{'source':'outside'},{'available':t.START},{'start':t.START-t.MIN}])
def test_invalid(bad):
    with pytest.raises(ValueError):
        t.admit([replace(t.generate('Rise')[0],**bad)],t.VENUE,t.START+t.MIN)


@pytest.mark.parametrize('indexes',[[0,0],[1,0],[0],[0,1,1]])
def test_bad_order(indexes):
    with pytest.raises(ValueError):
        t.admit([t.generate('Rise')[i] for i in indexes],t.VENUE,t.START+2*t.MIN)


def test_prefix_and_aggregation():
    all_rows=t.generate('Rise')
    short=all_rows[:599]
    at=short[-1].end
    before=t.admit(short,t.VENUE,at)
    after=t.admit(all_rows,t.VENUE,at)
    for frame,count in zip(t.FRAMES,[599,9,4,0]):
        first=t.aggregate(before,frame)
        assert first==t.aggregate(after,frame) and len(first)==count
        if count:
            assert t.calculate(first,{})==t.calculate(t.aggregate(after,frame),{})
    week=t.aggregate(all_rows[:600],'week')[0]
    assert (week.o,week.h,week.l,week.c,week.v)==pytest.approx((100,102.42,99.98,102.4,95700))
    assert week.available==all_rows[599].available
    assert len(t.aggregate(all_rows,'day'))==49 and len(t.aggregate(all_rows,'week'))==10
    assert t.aggregate(all_rows,'week')[1].v==76560


def test_session_reset_and_late_bar():
    rows=t.generate('Rise')
    m=t.calculate(rows[:121],{})
    assert m['Session VWAP approximation']['value']==pytest.approx((rows[120].h+rows[120].l+rows[120].c)/3)
    with pytest.raises(ValueError):
        t.admit([replace(rows[0],available=t.END)],t.VENUE,rows[0].end)


def test_pivot_confirmation():
    seq=t.generate('Range')
    assert not t.swings(seq[:10])
    b=replace(seq[10],h=seq[9].h-.001)
    events=t.swings([*seq[:10],b])
    assert events[0]['confirmed']==b.end.isoformat() and events[0]['pivot']==seq[9].end.isoformat()


def test_alignment():
    rows=t.generate('Rise')[:10]
    peer=list(t.generate('Peer')[:10])
    for bad in [peer[:-1],peer[::-1],[replace(p,asset=replace(p.asset,currency='USD')) for p in peer]]:
        with pytest.raises(ValueError):
            t.relative(rows,bad,5)


def test_boundary():
    m=t.calculate(examples()[:5],{})
    assert m['SMA']['value']==12 and m['EMA']['value']==12
    assert all(m[k]['value'] is None for k in ['RSI','ROC','MACD','ATR','MACD signal'])
    flat=t.report('Flat')['metrics']
    assert flat['RSI']['value'] is None and flat['Rolling volatility']['value']==0
    dry=t.report('Dry')['metrics']
    for name in ('Relative volume','Session VWAP approximation','Illiquidity proxy'):
        assert dry[name]['value'] is None


@pytest.mark.parametrize('symbol',t.SCENES)
def test_scenes(symbol):
    for frame in t.FRAMES:
        report=t.report(symbol,frame)
        assert all(m['citation']==t.fingerprint(report['metadata']) for m in report['metrics'].values())
        assert report['citation']==t.report(symbol,frame)['citation']
        assert all(h['status']=='Unvalidated' for h in report['hypotheses'])
    m=t.report(symbol)
    if symbol in ('Breakout','Failed','Divergence','Rise'):
        pattern={'Breakout':'Candidate breakout','Failed':'Failed breakout','Divergence':'volume declined','Rise':'unusually high'}[symbol]
        assert any(pattern in f['observation'] for f in m['findings'])
    if symbol=='Gap':
        assert m['metrics']['Opening gap']['value']>0
    if symbol=='Fall':
        assert m['metrics']['Benchmark excess']['value']<0


def test_cp(manager):
    task=run(manager,request('copilot','switch',technical='TECH_Rise_day_full'))
    assert task.status=='COMPLETED' and task.attempted_tools==5
    reopened=asyncio.run(a.AgentManager(manager.store).reopen(task.task_id))
    assert reopened.checkpoint.analysis['technical_lab']==t.report('Rise','day')
    task.checkpoint.analysis['technical_lab']['citation']='invalid'
    manager.store.save(task)
    assert asyncio.run(manager.reopen(task.task_id)).status=='STALE'


def test_mcp(isolated_mcp_test_run):
    async def check():
        for demo in [False,True]:
            async with StdioMCPClient(allow_demo=demo,test_run_id=isolated_mcp_test_run) as client:
                assert len(client.tools)==7
                for synthetic in [False,True]:
                    data=await client.call('get_evidence_details',dict(synthetic=synthetic,evidence_id='TECH_Rise_hour_full'))
                    if demo and synthetic:
                        assert data['technical']==t.report('Rise','hour')
                    else:
                        assert data['code']=='FORBIDDEN'
    asyncio.run(check())

def test_turnover():
    result=t.report()
    assert result['metrics']['Share turnover']['value']==pytest.approx(1095/1000000)
    assert 'Share turnover' not in t.report('Fall')['metrics']
    with pytest.raises(ValueError):
        t.calculate(examples(),{},capital=replace(t.CAPITAL,shares=0))


def test_tampered_numbers_and_denominator():
    report=t.report()
    assert t.verify(report)
    report['metrics']['SMA']['value']+=1
    assert not t.verify(report)
    report=t.report()
    report['metadata']['capital']['shares']=100
    assert not t.verify(report)


def test_confirmed_structure():
    bars=t.generate('Range')
    events=t.swings(bars[:32])
    assert [row['kind'] for row in events]==['high','low','high']
    assert all(row['confirmed']>row['pivot'] for row in events)
    assert t.swings(bars[:30])==events[:2]


def test_higher_interval_contradiction():
    bars=examples()
    obs=t.interpret(bars,t.calculate(bars,{}),t.Config(),-.02)[2]
    assert any(row['observation']=='Timeframes disagree.' and row['contradictions'] for row in obs)


def test_weekly_warmup():
    report=t.report('Rise','week','early')
    assert len(report['chart'])==5
    assert report['metrics']['MACD']['value'] is None
    assert report['regime']=='Insufficient evidence'
    assert 'higher' not in report['metadata']


def test_closed_grid_and_prefix_replay():
    cutoff=t.DAYS[24]+t.timedelta(hours=2)
    rows=t.admit(t.generate('Rise')[:3000],t.VENUE,cutoff)
    for frame in t.FRAMES:
        expected=t.report('Rise',frame,'early')
        assert expected['metadata']['inputs']['Rise']['sha256']==t.digest(t.aggregate(rows,frame))
        assert all(q['time']<=cutoff.isoformat() for q in expected['chart'])
    assert all(b.session!=t.date(2025,1,15) for b in rows)

