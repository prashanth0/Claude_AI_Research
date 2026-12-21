"""Point-in-time series for the closed 05E fictional laboratory. No external input."""
from dataclasses import dataclass, replace, asdict
from datetime import datetime, timedelta, date
from math import isfinite, prod
from statistics import correlation, fmean, pstdev
from . import technical_lab as tech, evidence_admission as gate
from .research_agent import _digest

CASES = {
    'Divergence':'Rise', 'Leadership':'Divergence', 'Reclass':'Rise', 'Disinflation':'Fall',
    'Lag':'Rise', 'Revision':'Rise', 'Outflow':'Fall', 'Quiet':'Flat', 'MarketOnly':'Rise',
    'Overnight':'Rise', 'Shock':'Divergence', 'Stronger':'Fall', 'Inverse':'Rise',
    'Overlap':'Divergence', 'Missing':'Rise', 'Conflict':'Rise', 'Invalid':'Fall',
    'Future':'Rise', 'NoExposure':'Flat', 'Holiday':'Rise', 'MixedContract':'Fall',
    'SessionError':'Rise', 'Zero':'Rise', 'Attribution':'Rise'
}
CUTS={k:datetime(2025,3,d,11,tzinfo=tech.ZONE) for k,d in [('early',7),('full',14)]}
WINDOWS=(3,5)
DAYS=[d+timedelta(hours=2) for d in tech.DAYS if d.month==3 or d.date()>=date(2025,2,21)]
START=DAYS[0]
LIMIT='Fictional small sample. No causal or predictive inference.'


def scope():
    permission=gate.Permission(kind='SYNTHETIC',basis='V7 external research fixtures',issuer='V7',
        use=('synthetic_demo',),decision='APPROVED',restrictions=('NO_MARKET_CLAIM',),granted_on=date(2026,12,16))
    if gate.permission_state(permission,True,date.today())!='SCOPED':
        raise ValueError('Missing permission')


def catalog():
    scope()
    return dict(classification='SYNTHETIC_ONLY',windows=list(WINDOWS),cuts={k:t.isoformat() for k,t in CUTS.items()},
        domains=['sector','macro','institutional','global','commodity','currency'],
        cases=[dict(scene=k,issuer=i,selection=f'EXT_{k}_5_full') for k,i in CASES.items()])


@dataclass(frozen=True)
class Point:
    series: str
    entity: str
    period: datetime
    published: datetime
    available: datetime
    value: object
    unit: str
    method: str
    currency: str='none'
    frequency: str='daily'
    country: str='IN'
    scale: str='one'
    seasonal: str='unadjusted'
    revision: int=1
    source: str='Fictional 05E bulletin'
    synthetic: bool=True

    def record(self):
        row=asdict(self)
        # Match the JSON number representation used by the stdio SDK.
        if isinstance(self.value,float) and self.value.is_integer():
            row['value']=int(self.value)
        for name in ('period','published','available'):
            row[name]=row[name].isoformat()
        return row


def select(points,cutoff):
    """Only visible vintages. Fail closed on dimensions or conflicting versions."""
    if cutoff.utcoffset() is None:
        raise ValueError('Timezone required')
    visible=[]
    for p in points:
        if p.available.utcoffset() is None:
            raise ValueError('Timezone required')
        if p.available>cutoff:
            continue
        if (p.synthetic is not True or not p.source or not p.entity or not p.method or not p.unit
                or p.period.utcoffset() is None or p.published.utcoffset() is None
                or not p.period<=p.published<=p.available or p.revision<1
                or (isinstance(p.value,(float,int)) and not isfinite(p.value))):
            raise ValueError('Invalid identity, mode, timestamp or measurement')
        visible.append(p)
    if not visible:
        raise ValueError('No available observations')
    attrs=('series','entity','method','currency','country','unit','scale','seasonal','frequency')
    if len({tuple(getattr(p,k) for k in attrs) for p in visible})!=1:
        raise ValueError('Incompatible series dimensions or methodology')
    latest={}
    history=[]
    for p in sorted(visible,key=lambda x:(x.period,x.revision)):
        prev=latest.get(p.period)
        if prev==p:
            continue
        if (prev and (p.revision!=prev.revision+1 or p.available<=prev.available or p.published<prev.published)
                or not prev and p.revision!=1):
            raise ValueError('Conflicting observations or revision history')
        latest[p.period]=p
        history.append(p)
    return list(latest.values()),history


class Evidence:
    def __init__(self,scene,cut,n):
        scope()
        if scene not in CASES or cut not in CUTS or n not in WINDOWS:
            raise ValueError('Invalid external scope')
        self.scene,self.issuer,self.at,self.n=scene,CASES[scene],CUTS[cut],n
        self.days=[t for t in DAYS if t<=self.at][-n-1:]
        self.catalog={}
        self.conflicts=[]
        self.gaps=[]

    def cite(self,key,rows,available,source,**meta):
        if available>self.at or key in self.catalog:
            raise ValueError('Duplicate or future citation')
        record=dict(source=source,available=available.isoformat(),rows=rows,**meta)
        self.catalog[key]=dict(record,fingerprint=_digest(record),admission='SYNTHETIC_ONLY',
            quality='Scoped fictional evidence',limitations=[LIMIT])
        return key

    def read(self,points):
        current,history=select(points,self.at)
        key=current[0].series
        self.cite(key,[p.record() for p in history],max(p.available for p in history),current[0].source,
                  effective=[p.period.isoformat() for p in current])
        if len(history)>len(current):
            self.conflicts.append(key+' revised. Earlier vintage retained.')
        return current

    def bars(self,symbol):
        rows=tech.aggregate(tech.series(symbol,self.at),'day')[-self.n-1:]
        if [b.end for b in rows]!=self.days:
            raise ValueError('Unaligned daily history')
        key='price/'+symbol
        if key not in self.catalog:
            self.cite(key,[dict(end=b.end.isoformat(),close=str(b.c),volume=b.v) for b in rows],
                rows[-1].available,rows[0].source,instrument='XDEMO/'+symbol,currency='INR',
                method='Unadjusted completed daily close',bundle=tech.digest(rows))
        return rows


def num(x):
    if x is None:
        return None
    if not isfinite(x):
        raise ValueError('Nonfinite result')
    return format(x,'.8f')


def changes(levels):
    if len(levels)<2 or any(x<=0 or not isfinite(x) for x in levels):
        raise ValueError('Missing or nonpositive price')
    return tech.returns(levels)


def compound(moves):
    return 100*(prod(1+x for x in moves)-1)


def corr(a,b):
    if len(a)!=len(b):
        raise ValueError('Unaligned samples')
    if len(a)<3 or not pstdev(a) or not pstdev(b):
        return None
    return correlation(a,b)


def membership(scene):
    # Share quantities in millions. Each disclosure is effective from its own timestamp.
    roster={'Rise':['Industrial','Machinery',1],'Divergence':['Industrial','Machinery',10],
            'Fall':['Industrial','Transport',10],'Flat':['Industrial','Transport',2],
            'Peer':['Services','Media',3],'Reverse':['Services','Media',4]}
    if scene in ('Divergence','Revision','MarketOnly','Outflow','Reclass'):
        roster['Divergence'][0]='Services'
    if scene in ('Leadership','Shock','Overlap'):
        roster['Fall'][0]='Services'
    def point(t,m):
        return Point('sector/roster','XDEMO',t,t,t,m,'classification','effective roster',frequency='event')
    if scene=='Quiet':
        yield point(START,{**roster,'Flat':['Industrial','Transport',1]})
        yield point(DAYS[8],roster)
    else:
        yield point(START,roster)
    if scene=='Reclass':
        yield point(DAYS[-4],{**roster,'Fall':['Services','Freight',10]})
    if scene=='Conflict':
        yield point(START,{**roster,'Rise':['Services','Media',1]})


def sector(e):
    roster=e.read(membership(e.scene))
    symbols=sorted({s for row in roster for s in row.value})
    bars={s:e.bars(s) for s in symbols+['Benchmark']}
    moves={s:changes([x.c for x in seq]) for s,seq in bars.items()}
    samples=[]
    for i,t in enumerate(e.days[:-1]):
        active=[p for p in roster if p.period<=t and p.available<=t]
        if not active:
            raise ValueError('No contemporaneous members')
        group=active[-1].value
        sector_name,industry,_=group[e.issuer]
        members=[s for s in group if group[s][0]==sector_name]
        other=[s for s in group if s not in members]
        peers=[s for s in members if s!=e.issuer]
        branch=[s for s in members if group[s][1]==industry]
        caps={s:bars[s][i].c*group[s][2] for s in members}
        if not peers or not other or min(caps.values())<=0:
            raise ValueError('Incomplete or invalid sector weights')
        weights={s:v/sum(caps.values()) for s,v in caps.items()}
        def mean(names):
            return fmean(moves[s][i] for s in names)
        samples.append(dict(equal=mean(members),weighted=sum(weights[s]*moves[s][i] for s in members),
            industry=mean(branch),peers=mean(peers),other=mean(other),
            breadth=100*sum(moves[s][i]>0 for s in members)/len(members),
            hhi=sum(x*x for x in weights.values()),members=members))
    def field(k):
        return [x[k] for x in samples]
    e.sector_returns=field("equal")
    e.benchmark_returns=moves["Benchmark"]
    stock=compound(moves[e.issuer])
    ew,cap,branch,peer,other=[compound(field(k)) for k in ('equal','weighted','industry','peers','other')]
    market=compound(moves['Benchmark'])
    spread=ew-other
    previous=field('equal')[0]-field('other')[0]
    last=field('equal')[-1]-field('other')[-1]
    return dict(name=sector_name,industry=industry,members=field('members'),stockPct=num(stock),
        equalPct=num(ew),capPct=num(cap),industryPct=num(branch),peerPct=num(peer),otherPct=num(other),
        marketPct=num(market),marketExcessPP=num(ew-market),stockSectorPP=num(stock-ew),
        stockIndustryPP=num(stock-branch),stockPeerPP=num(stock-peer),momentumPct=num(ew),
        breadthPct=num(field('breadth')[-1]),capitalHHI=num(field('hhi')[-1]),
        volatilityPct=num(pstdev(field('equal'))*100),crossCorrelation=num(corr(field('equal'),field('other'))),
        leadership='Leading' if spread>0 else 'Lagging' if spread<0 else 'Level',
        rotationPP=num(100*(last-previous)),dailyPct=[num(100*x) for x in field('equal')],
        companyDailyPct=[num(100*x) for x in moves[e.issuer]])


# Explicit indicator definitions. No consensus or forecast imputation.
MACRO={
    'GDPgrowth':('percent',[5,6,6.5]), 'CPI':('index',[100,102,106]),'WPI':('index',[100,99,103]),
    'inflation':('percent',[3,4,6]),'policy':('percent',[5,5.25,5.75]),
    'yield2':('percent',[5,5.5,6]),'yield10':('percent',[6,6.5,7.25]),
    'production':('index',[90,95,98]),'PMI':('index',[48,51,53]),'employment':('thousand persons',[100,105,108]),
    'creditGrowth':('percent',[8,9,10]),'moneySupply':('INR million',[500,520,540]),
    'fiscalBalance':('INR million',[-12,-10,-11]),'tradeBalance':('INR million',[-4,1,2]),
    'nominalDemand':('INR million',[100,110,120]),'policyNotice':('statement',['Hold','Increase','Increase']),
    'growthExpectation':('percent',[5.2,5.3,5.4])
}


def releases(scene,name):
    unit,values=MACRO[name]
    if name=='inflation' and scene=='Disinflation':
        values=[6,5,3]
    quarterly=name in ('GDPgrowth','growthExpectation')
    periods=[(2024,6,30),(2024,9,30),(2024,12,31)] if quarterly else [(2024,12,31),(2025,1,31),(2025,2,28)]
    for i,(year,month,day) in enumerate(periods):
        t=datetime(year,month,day,11,tzinfo=tech.ZONE)
        pub=t+timedelta(days=4,hours=21)
        known=pub+timedelta(minutes=30)
        if scene=='Overlap' and name in ('policy','policyNotice') and i==2:
            pub=DAYS[13].replace(hour=8)
            known=pub+timedelta(minutes=30)
        if name=='inflation' and i==2:
            if scene=='Lag':
                known=CUTS['early']+timedelta(days=3)
            if scene=='Invalid':
                known=pub-timedelta(minutes=1)
            if scene=='Future':
                known=CUTS['full']+timedelta(days=1)
        row=Point('macro/'+name,'Fictional IN',t,pub,known,values[i],unit,
            'Survey expectation' if name=='growthExpectation' else 'Published '+name,
            'INR' if unit.startswith('INR') else 'none','quarterly' if quarterly else 'monthly')
        yield row
        if name=='inflation' and i==2:
            if scene=='Conflict':
                yield replace(row,value=9)
            if scene=='Revision':
                yield replace(row,value=4.5,revision=2,published=pub+timedelta(days=5),
                              available=pub+timedelta(days=6))


def macro(e):
    data={}
    for name in MACRO:
        points=list(releases(e.scene,name))
        if name=='growthExpectation' and e.scene=='Missing':
            e.gaps.append('Growth expectations unavailable')
            continue
        rows=e.read(points)
        data[name]=rows
    def values(k):
        return [p.value for p in data[k]]
    a,b,c=values('CPI')
    rate=values('policy')
    inflation=values('inflation')
    if len(rate)<3:
        e.gaps.append('Latest policy decision unavailable')
    if len(inflation)<3:
        e.gaps.append('Latest inflation release unavailable')
    if [r.period for r in data['CPI']]!=[r.period for r in data['nominalDemand']] or min(a,b,c)<=0:
        raise ValueError('Incompatible deflator')
    if data['yield10'][-1].period!=data['yield2'][-1].period:
        raise ValueError('Yield tenor dates differ')
    return dict(levels={k:v[-1].value for k,v in data.items()},
        inflationPeriod=str(data['inflation'][-1].period.date()),inflationChangePP=num(inflation[-1]-inflation[-2]),
        cpiChange=num(c-b),cpiGrowthPct=num(100*(c/b-1)),cpiAccelerationPP=num(100*(c/b-b/a)),
        policyChangeBP=num(100*(rate[-1]-rate[-2])),spreadBP=num(100*(values('yield10')[-1]-values('yield2')[-1])),
        realDemandBaseINRMillion=num(values('nominalDemand')[-1]*a/c),
        realGrowthPct=num(100*(values('nominalDemand')[-1]/values('nominalDemand')[-2]*b/c-1)),
        policyAvailable=data['policyNotice'][-1].available.isoformat())
