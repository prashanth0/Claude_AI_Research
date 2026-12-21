"""Fictional OHLCV laboratory. No market or provider adapters."""
from dataclasses import dataclass, replace, asdict
from datetime import datetime, timedelta, timezone, date
from statistics import fmean, pstdev, correlation
from functools import lru_cache
from math import log, sqrt, isfinite, sin
from copy import deepcopy
from .research_domains import Instrument
from .research_agent import _digest as fingerprint
from . import evidence_admission as gate

VERSION = '05B.1'
FRAMES = ('minute','hour','day','week')
SCENES = ('Rise','Fall','Range','Reverse','Divergence','Expansion','Contraction','Gap',
          'Breakout','Failed','Flat','Dry')
PEERS = ('Benchmark','Sector','Peer')
ZONE = timezone(timedelta(hours=5, minutes=30))
START = datetime(2025, 1, 6, 9, 0, tzinfo=ZONE)
END = START + timedelta(weeks=10)
MIN = timedelta(minutes=1)
VENUE = Instrument('Rise','XDEMO','Fictional','INR','Asia/Kolkata','Lab-120-v1','raw shares')


@dataclass(frozen=True)
class Bar:
    asset: Instrument
    start: datetime
    end: datetime
    available: datetime
    o: float
    h: float
    l: float
    c: float
    v: int
    frame: str = 'minute'
    treatment: str = 'raw/no actions'
    source: str = 'fictional-generator-05B'
    synthetic: bool = True

    @property
    def session(self):
        return self.start.date()


def calendar():
    for i in range(70):
        day = START + timedelta(days=i)
        if day.weekday() < 5 and i != 9:  # explicit laboratory closure
            yield day


DAYS = tuple(calendar())


@lru_cache(maxsize=16)
def generate(symbol):
    if symbol not in SCENES + PEERS:
        raise ValueError('Unknown fictional instrument')
    asset = replace(VENUE, issuer=symbol)
    bars = []
    size = len(DAYS)*120
    last = 100
    for j, day in enumerate(DAYS):
        for k in range(120):
            i = j*120+k
            t = day+k*MIN
            change = .004
            width = .02
            volume = 100 + k
            if symbol == 'Fall':
                change = -.004
            elif symbol in ('Range','Breakout','Failed'):
                change = .01 if i%20 < 10 else -.01
                if i%10==9:
                    width += .003  # unique confirmed extremes on the range fixture
                if symbol == 'Breakout' and i == size-1:
                    change = .4
                if symbol == 'Failed' and i >= size-2:
                    change = .4 if i == size-2 else -.48
            elif symbol == 'Reverse':
                change = .005 if i < size-120 else -.02
            elif symbol in ('Expansion','Contraction'):
                width = (.002 + .1*(i/size if symbol=='Expansion' else 1-i/size))
                change = width * sin(i)
            elif symbol in PEERS:
                change = {'Benchmark':-.001,'Sector':.002,'Peer':.005}[symbol]+.003*sin(i)
            elif symbol == 'Flat':
                change = width = 0
            elif symbol == 'Dry':
                volume = 0
            if symbol == 'Divergence':
                volume = size+100-i
            if symbol == 'Rise' and i == size-1:
                volume *= 5
            op = last + (3 if symbol=='Gap' and j==len(DAYS)-1 and k==0 else 0)
            last = round(op+change,6)
            bars.append(Bar(asset,t,t+MIN,t+MIN,op,max(op,last)+width,min(op,last)-width,last,volume))
    return tuple(bars)


def admit(rows, asset, cutoff):
    """Validate an ordered prefix against explicit session slots, never interpolate."""
    if cutoff.utcoffset() is None or asset != replace(VENUE,issuer=asset.issuer) or asset.issuer not in SCENES+PEERS:
        raise ValueError('Unsupported market or calendar')
    eligible = []
    for b in rows:
        if b.start >= cutoff:
            continue
        if (b.asset != asset or b.synthetic is not True or b.frame!='minute'
            or b.treatment!='raw/no actions' or b.source!='fictional-generator-05B'
            or b.start.tzinfo != ZONE or b.end != b.start+MIN or b.available < b.end):
            raise ValueError('Identity, interval, adjustment or publication conflict')
        if b.available > cutoff:
            continue
        if (any(type(p) not in (int,float) or not isfinite(p) or p<=0 for p in (b.o,b.h,b.l,b.c))
            or type(b.v)!=int or b.v<0 or not b.l<=min(b.o,b.c)<=max(b.o,b.c)<=b.h):
            raise ValueError('Invalid OHLCV')
        eligible.append(b)
    count = 0
    for day in DAYS:
        for k in range(120):
            t = day+k*MIN
            if t+MIN > cutoff:
                break
            if count>=len(eligible) or eligible[count].start != t:
                raise ValueError('Missing, duplicate, incomplete or unordered bar')
            count += 1
    if count!=len(eligible):
        raise ValueError('Outside session')
    return eligible


def aggregate(rows, frame):
    """Only admitted prefixes. Weekly close uses the last scheduled session."""
    if frame not in FRAMES:
        raise ValueError('Unknown interval')
    if frame=='minute':
        return rows
    result, group = [], []
    for b in rows:
        group.append(b)
        closing = b.end.minute==0 if frame=='hour' else b.end.hour==11
        if frame=='week':
            closing = closing and b.session.weekday()==4
        if closing:
            result.append(replace(b, start=group[0].start, o=group[0].o, h=max(r.h for r in group),
                l=min(r.l for r in group), v=sum(r.v for r in group), frame=frame,
                available=max(r.available for r in group)))
            group=[]
    return result


@dataclass(frozen=True)
class Config:
    n: int = 5
    fast: int = 3
    slow: int = 6
    signal: int = 3
    trend: float = .65
    high: float = .003
    low: float = .0001
    unusual: float = 1.5

    def __post_init__(self):
        if not (2<=self.n<=100 and 2<=self.fast<self.slow<=100 and 2<=self.signal<=100
                and 0<self.trend<1 and 0<self.low<self.high and self.unusual>1):
            raise ValueError('Invalid descriptive parameters')


def ema(values,n):
    if len(values)<n:
        return []
    out=[fmean(values[:n])]
    for x in values[n:]:
        out.append(out[-1]+2*(x-out[-1])/(n+1))
    return out


def diff(xs):
    return [b-a for a,b in zip(xs,xs[1:])]


def returns(xs):
    return [b/a-1 for a,b in zip(xs,xs[1:])]


def relative(rows, peer, n):
    if len(rows)!=len(peer) or not rows or rows[0].asset.issuer==peer[0].asset.issuer:
        raise ValueError('Peer scope')
    for a,b in zip(rows,peer):
        if (a.start,a.end,a.frame,a.treatment,a.synthetic,replace(a.asset,issuer=b.asset.issuer)) != (
                b.start,b.end,b.frame,b.treatment,b.synthetic,b.asset) or b.available>a.available:
            raise ValueError('Unaligned peer')
    if len(rows)<=n:
        return None,None,None
    x,y = ([r.c for r in seq[-n-1:]] for seq in (rows,peer))
    p,q=returns(x),returns(y)
    return (x[-1]/x[0]-y[-1]/y[0], correlation(p,q) if pstdev(p) and pstdev(q) else None,
            (x[-1]/y[-1])/(x[0]/y[0])-1)


def swings(rows):
    events=[]
    for a,b,c in zip(rows,rows[1:],rows[2:]):
        for kind,price,yes in [('high',b.h,b.h>max(a.h,c.h)),('low',b.l,b.l<min(a.l,c.l))]:
            if yes:
                events.append(dict(kind=kind, price=price, pivot=b.end.isoformat(),
                    confirmed=max(a.available,b.available,c.available).isoformat()))
    return events


@dataclass(frozen=True)
class ShareCount:
    asset: Instrument
    shares: int
    effective: datetime
    available: datetime
    source: str


# A single, explicitly invented denominator. No other series may borrow it.
CAPITAL = ShareCount(VENUE, 1000000, START, START, 'fictional-register-05B')


def calculate(rows, peers, cfg=Config(), capital=None):
    if not rows:
        raise ValueError('No completed bars')
    n=cfg.n
    b=rows[-1]
    x=[r.c for r in rows]
    v=[r.v for r in rows]
    r=returns(x)
    delta=diff(x)
    metrics={}
    def put(key, minimum, formula, unit, compute, inputs='OHLCV'):
        value=compute() if len(rows)>=minimum else None
        metrics[key]=dict(value=value,minimum=minimum,formula=formula,unit=unit,inputs=inputs,
                          issue='Warm-up' if len(rows)<minimum else 'Undefined or unsupported' if value is None else '')
    def ratio(a,b):
        return a/b if b else None
    def osc(ds):
        return ratio(100*sum(max(0,d) for d in ds),sum(map(abs,ds)))
    tr=[max(q.h-q.l,abs(q.h-p.c),abs(q.l-p.c)) for p,q in zip(rows,rows[1:])]
    ranges=[q.h-q.l for q in rows]
    m=fmean(x[-n:])
    sd=pstdev(x[-n:])
    e=ema(x,n)
    fast,slow=ema(x,cfg.fast),ema(x,cfg.slow)
    mac=[a-b for a,b in zip(fast[cfg.slow-cfg.fast:],slow)]
    money=b.asset.currency
    put('Return',2,'C / previous close − 1','ratio',lambda:r[-1])
    put('Log return',2,'ln(C / previous close)','log',lambda:log(x[-1]/x[-2]))
    put('Bar move',1,'C / O − 1','ratio',lambda:b.c/b.o-1)
    put('Range',1,'H − L',money,lambda:b.h-b.l)
    put('Abnormal move',n+2,'(return − prior n mean) / prior n standard deviation','z',
        lambda:ratio(r[-1]-fmean(r[-n-1:-1]),pstdev(r[-n-1:-1])))
    put('SMA',n,'mean of last n closes',money,lambda:m)
    put('Price deviation',n,'population standard deviation of n closes',money,lambda:sd)
    put('EMA',n,'seed SMA then weight 2/(n+1)',money,lambda:e[-1])
    put('Average spread',n,'EMA − SMA',money,lambda:e[-1]-m)
    put('RSI',n+1,'100 × sum positive changes / sum absolute changes, n bars (Cutler)','points',lambda:osc(delta[-n:]))
    put('MACD',cfg.slow,'fast EMA − slow EMA',money,lambda:mac[-1])
    put('MACD signal',cfg.slow+cfg.signal-1,'signal EMA of MACD',money,lambda:ema(mac,cfg.signal)[-1])
    put('ROC',n+1,'C / C[n bars ago] − 1','ratio',lambda:x[-1]/x[-n-1]-1)
    put('Momentum change',n+2,'ROC − prior ROC','ratio',lambda:x[-1]/x[-n-1]-x[-2]/x[-n-2])
    put('Efficiency',n+1,'absolute n-bar net change / sum absolute changes','ratio',
        lambda:ratio(abs(x[-1]-x[-n-1]),sum(map(abs,delta[-n:]))))
    put('Volume',1,'reported shares','shares',lambda:b.v)
    put('Mean volume',n,'mean volume over n bars','shares',lambda:fmean(v[-n:]))
    put('Volume deviation',n,'population deviation of volume over n bars','shares',lambda:pstdev(v[-n:]))
    put('Relative volume',n+1,'volume / prior n mean','multiple',lambda:ratio(b.v,fmean(v[-n-1:-1])))
    put('OBV',1,'sum signed volume by close direction, seed 0','shares',
        lambda:sum(vol*((d>0)-(d<0)) for d,vol in zip(delta,v[1:])))
    put('Estimated value',1,'typical price × volume, bar estimate',money,lambda:(b.h+b.l+b.c)*b.v/3)
    put('Illiquidity proxy',2,'absolute return / estimated traded value','1/'+money,
        lambda:ratio(abs(r[-1]),metrics['Estimated value']['value']))
    if capital is not None:
        if capital != CAPITAL or capital.asset != b.asset or capital.effective>b.start or capital.available>b.available:
            raise ValueError('Unverified shares outstanding')
        put('Share turnover',1,'volume / documented outstanding shares','ratio',
            lambda:b.v/capital.shares,'volume + fictional-register-05B')
    put('True range',2,'max(H−L, |H−prior close|, |L−prior close|)',money,lambda:tr[-1])
    put('ATR',n+1,'simple mean of n true ranges',money,lambda:fmean(tr[-n:]))
    put('Realized volatility',n+1,'sqrt(sum squared log returns over n bars)','log',
        lambda:sqrt(sum(log(1+z)**2 for z in r[-n:])))
    put('Rolling volatility',n+1,'population standard deviation of n returns','ratio',lambda:pstdev(r[-n:]))
    put('Upper band',n,'SMA + 2 population deviations',money,lambda:m+2*sd)
    put('Lower band',n,'SMA − 2 population deviations',money,lambda:m-2*sd)
    put('Volatility change',n+2,'ATR / prior ATR','multiple',lambda:ratio(sum(tr[-n:]),sum(tr[-n-1:-1])))
    put('Range change',n+1,'range / prior n mean range','multiple',lambda:ratio(ranges[-1],fmean(ranges[-n-1:-1])))
    put('Resistance',n+1,'highest prior n highs, candidate',money,lambda:max(q.h for q in rows[-n-1:-1]))
    put('Support',n+1,'lowest prior n lows, candidate',money,lambda:min(q.l for q in rows[-n-1:-1]))
    if b.frame!='week':
        session=[q for q in rows if q.session==b.session]
        count=len(session)
        prior=rows[:-count]
        put('Opening gap',count+1,'session open / previous session close − 1','ratio',lambda:session[0].o/prior[-1].c-1)
        put('Session move',count,'latest close / session open − 1','ratio',lambda:b.c/session[0].o-1)
        put('Intersession',count+1,'latest close / previous session close − 1','ratio',lambda:b.c/prior[-1].c-1)
        if b.frame!='day':
            slots=[q.v for q in prior if q.start.time()==b.start.time()]
            stride=120 if b.frame=='minute' else 2
            put('Slot profile',stride*n+1,'mean volume of prior n matching session slots','shares',lambda:fmean(slots[-n:]))
            put('Slot relative volume',stride*n+1,'volume / matching slot mean','multiple',lambda:ratio(b.v,fmean(slots[-n:])))
            put('Session VWAP approximation',count,'sum(HLC3 × volume) / total shares, bar proxy',money,
                lambda:ratio(sum((q.h+q.l+q.c)*q.v for q in session),3*sum(q.v for q in session)))
            put('Opening range',count,'first completed bar H − L',money,lambda:session[0].h-session[0].l)
            put('Session high',count,'highest session high',money,lambda:max(q.h for q in session))
            put('Session low',count,'lowest session low',money,lambda:min(q.l for q in session))
            put('Session volatility',max(3,count),'population deviation of within-session returns','ratio',
                lambda:pstdev(returns([q.c for q in session])) if count>=3 else None)
            put('Session range relative to ATR',max(count,n+1),'session range / rolling ATR','multiple',
                lambda:ratio(max(q.h for q in session)-min(q.l for q in session),fmean(tr[-n:])))
    for name,peer in peers.items():
        excess,corr,strength=relative(rows,peer,n)
        for label,value,formula in [('excess',excess,'asset ROC − peer ROC'),
            ('correlation',corr,'Pearson correlation of n aligned returns'),
            ('strength',strength,'change in close ratio over n bars / initial ratio')]:
            put(name+' '+label,n+1,formula,'ratio',lambda:value,'close + '+name+' close')
    return metrics


def interpret(rows,metrics,cfg,other):
    def val(key):
        return metrics[key]['value']
    b=rows[-1]
    findings=[]
    limitations=['Fictional short sample. No causal or predictive inference.',
                 'No trade prints, order book, spread, costs or holder identity.']
    if 'Share turnover' not in metrics:
        limitations.append('No admitted shares outstanding. Turnover unavailable.')
    def note(text,keys,against=(),alternative='Sampling noise or a session effect'):
        if any(val(key) is None for key in keys):
            return
        findings.append(dict(observation=text,kind='Descriptive interpretation',calculations=keys,
            support={k:val(k) for k in keys},contradictions=list(against),timeframe=b.frame,
            available=b.available.isoformat(),limitations=limitations,alternative=alternative,
            validation='Check independent completed sessions and comparable windows.'))
    eff,vol=val('Efficiency'),val('Rolling volatility')
    regime=('Insufficient evidence' if vol is None else 'Trending' if eff is not None and eff>=cfg.trend
            else 'Ranging' if eff is None or eff<.3 else 'Transitional')
    volatility=('Insufficient evidence' if vol is None else 'High' if vol>=cfg.high else 'Low' if vol<=cfg.low else 'Intermediate')
    rv=val('Relative volume')
    if len(rows)>1:
        direction='rose' if b.c>rows[-2].c else 'fell' if b.c<rows[-2].c else 'was unchanged'
        note('Price '+direction+' over the last completed bar.',['Return','Volume'])
        if rv is not None and rv>=cfg.unusual:
            note('Price '+direction+' with unusually high volume.',['Return','Relative volume'])
        if b.c>rows[-2].c and b.v<rows[-2].v:
            note('Price rose while volume declined.',['Return','Volume'],['Prior volume '+str(rows[-2].v)+' shares'])
        if other is not None and other*val('Return')<0:
            note('Timeframes disagree.',['Return'],[f'Next completed interval return {other:.6g}'])
    if val('ROC') is not None:
        if val('ROC')>0 and (val('Momentum change') or 0)<-1e-6:
            note('Positive trend with weakening momentum.',['ROC','Momentum change'],['Falling momentum'])
        if 'Benchmark excess' in metrics and val('Benchmark excess')>0 and val('ROC')<val('Benchmark excess'):
            note('Outperformance against a declining benchmark.',['ROC','Benchmark excess'])
        if b.v==0 and val('ROC')!=0:
            note('Price moved without current volume evidence.',['ROC','Volume'],['Liquidity unavailable'])
    if val('Volatility change') is not None:
        label='expansion' if val('Volatility change')>1.000001 else 'contraction' if val('Volatility change')<.999999 else 'stable'
        note('Volatility · '+label,['Volatility change'])
    if val('Range change') is not None:
        change=val('Range change')
        note('Range '+('expansion' if change>1.000001 else 'compression' if change<.999999 else 'stable'),['Range change'])
        if b.c>val('Resistance') or b.c<val('Support'):
            note('Candidate '+('breakout' if b.c>val('Resistance') else 'breakdown')+' awaiting confirmation.',
                 ['Return','Resistance','Support'],['No subsequent completed bar'])
    if len(rows)>=cfg.n+2:
        prior=rows[-cfg.n-2:-2]
        hi,lo=max(q.h for q in prior),min(q.l for q in prior)
        for side,level,sign in [('breakout',hi,1),('breakdown',lo,-1)]:
            if sign*(rows[-2].c-level)>0 and b.l<=level<=b.h:
                note(('Failed ' if sign*(b.c-level)<0 else 'Candidate ')+side+f' retest at {level:.6g}.',
                     ['Return','Range'])
        if (val('Volatility change') or 0)>1 and rows[-2].h-rows[-2].l<fmean(q.h-q.l for q in prior):
            note('Volatility expanded after compression.',['Volatility change','Range'])
    if val('Abnormal move') is not None and abs(val('Abnormal move'))>=2:
        note('Move outside two prior standard deviations.',['Abnormal move'])
    pivots=swings(rows)
    for kind in ('high','low'):
        points=[q for q in pivots if q['kind']==kind]
        if len(points)>=2:
            a,z=points[-2:]
            if a['price']!=z['price']:
                note(('Higher ' if z['price']>a['price'] else 'Lower ')+kind+' at confirmed pivot '+z['pivot'],['Range'])
    return regime,volatility,findings,pivots[-8:],limitations


@lru_cache(maxsize=20)
def series(symbol, cutoff):
    return tuple(admit(generate(symbol),replace(VENUE,issuer=symbol),cutoff))


def digest(rows):
    return fingerprint([[r.asset.issuer,r.start.isoformat(),r.end.isoformat(),r.available.isoformat(),
                         r.o,r.h,r.l,r.c,r.v,r.frame,r.treatment,r.source] for r in rows])


@lru_cache(maxsize=64)
def _report(symbol,frame,horizon,cfg):
    cutoff=DAYS[-1 if horizon=='full' else 24]+timedelta(hours=2)
    base=series(symbol,cutoff)
    rows=aggregate(base,frame)
    peers={name:aggregate(series(name,cutoff),frame) for name in PEERS}
    inputs={key:dict(count=len(seq),sha256=digest(seq),first=seq[0].start.isoformat(),
                    last=seq[-1].end.isoformat()) for key,seq in {symbol:rows,**peers}.items()}
    metadata=dict(version=VERSION, instrument=asdict(rows[0].asset),frame=frame,horizon=horizon,
        cutoff=cutoff.isoformat(),inputs=inputs,parameters=asdict(cfg),source=rows[0].source,
        treatment=rows[0].treatment,status='SYNTHETIC_ONLY')
    capital=CAPITAL if rows[0].asset==VENUE else None
    if capital:
        metadata['capital']=dict(shares=capital.shares,source=capital.source,
            effective=capital.effective.isoformat(),available=capital.available.isoformat())
    metrics=calculate(rows,peers,cfg,capital)
    other=None
    if frame!='week':
        higher=aggregate(base,FRAMES[FRAMES.index(frame)+1])
        if len(higher)>1:
            other=higher[-1].c/higher[-2].c-1
            metadata['higher']=dict(frame=higher[-1].frame,sha256=digest(higher),
                                    end=higher[-1].end.isoformat(),value=other)
    ref=fingerprint(metadata)
    regime,volatility,findings,pivots,limits=interpret(rows,metrics,cfg,other)
    known=max(q.available for q in rows).isoformat()
    for entry in list(metrics.values())+findings:
        entry.update(citation=ref,available=known)
    for pivot in pivots:
        pivot['citation']=ref
    hypotheses=[]
    if metrics['Relative volume']['value'] is not None and metrics['Return']['value'] is not None:
        question='Does absolute price movement differ across relative volume groups?'
        hypotheses.append(dict(id=fingerprint([symbol,frame,question,asdict(cfg)]),statement=question,
            scope=symbol,timeframe=frame,required=['volume','close','matched sessions'],
            relationship='Relative volume versus absolute return',expected='Larger absolute moves in high-volume windows',
            alternatives=['Session opening effects'],confounders=['Corporate actions','Market volatility'],
            falsification='No difference on independent matched windows',
            validation='Prespecify groups and compare held-out distributions with uncertainty bounds.',
            citations=[ref],status='Unvalidated'))
    chart=[dict(time=q.end.isoformat(),close=q.c,volume=q.v,open=q.o,high=q.h,low=q.l) for q in rows[-40:]]
    return dict(metadata=metadata,citation=ref,metrics=metrics,findings=findings,pivots=pivots,
        regime=regime,volatility=volatility,limitations=limits,hypotheses=hypotheses,chart=chart)


def report(symbol='Rise',frame='minute',horizon='full',cfg=Config()):
    if symbol not in SCENES or frame not in FRAMES or horizon not in ('early','full'):
        raise ValueError('Unknown synthetic scope')
    permission=gate.Permission(kind='SYNTHETIC',basis='V7 technical laboratory',issuer='V7',
        use=('synthetic_demo',),restrictions=('NO_MARKET_CLAIM',),decision='APPROVED',granted_on=date(2026,12,15))
    if gate.permission_state(permission,True,datetime.now(timezone.utc).date())!='SCOPED':
        raise ValueError('Missing demo permission')
    return deepcopy(_report(symbol,frame,horizon,cfg))


def lookup(identifier):
    prefix,symbol,frame,horizon=identifier.split('_')
    if prefix!='TECH':
        raise ValueError('Unknown scope')
    return report(symbol,frame,horizon)


def verify(snapshot):
    """Check the full canonical replay including all calculated values and citations."""
    try:
        meta=snapshot['metadata']
        expected=report(meta['instrument']['issuer'],meta['frame'],meta['horizon'],Config(**meta['parameters']))
        return fingerprint(snapshot)==fingerprint(expected)
    except (ValueError,TypeError,KeyError):
        return False

