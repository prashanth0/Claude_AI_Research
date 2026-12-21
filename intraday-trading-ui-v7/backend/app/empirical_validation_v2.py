"""Synthetic-only V2 numerical rehearsal; no data ingestion or runtime registration."""
from dataclasses import dataclass, asdict
from random import Random
from math import sqrt, isfinite
from statistics import fmean
from .validation_contract import canonical_digest
from .empirical_validation import holm

@dataclass(frozen=True)
class RehearsalSpec:
    parent_id: str = '51158c72cd72a04d0162e3f43a9d5835f983a917a87ce5ff0f9f66306a1b22a1'
    authorization: str = 'SYNTHETIC_ONLY'
    block: int = 20
    draws: int = 9999
    seed: int = 605
    hac_lag: int = 10
    min_blocks: int = 10
    def __post_init__(self):
        if asdict(self) != dict(parent_id='51158c72cd72a04d0162e3f43a9d5835f983a917a87ce5ff0f9f66306a1b22a1', authorization='SYNTHETIC_ONLY',block=20,draws=9999,seed=605,hac_lag=10,min_blocks=10):
            raise ValueError('Fixed synthetic rehearsal only')
    def fingerprint(self):
        return canonical_digest(asdict(self))

def _fit(runs, lag):
    # Frisch-Waugh-Lovell slope; Bartlett HAC on residualized predictor scores.
    rows = [r for run in runs for r in run]
    n=len(rows)
    if n<4 or any(len(r)!=3 or not all(isfinite(v) for v in r) for r in rows):
        raise ValueError('Invalid regression sample')
    x,y,b=zip(*rows); mx,my,mb=map(fmean,(x,y,b))
    xc=[v-mx for v in x]; yc=[v-my for v in y]; bc=[v-mb for v in b]
    bb=sum(v*v for v in bc); xx=sum(v*v for v in xc)
    if bb<=0 or xx<=0: raise ValueError('Degenerate design')
    xb=sum(a*c for a,c in zip(xc,bc))/bb
    yb=sum(a*c for a,c in zip(yc,bc))/bb
    z=[a-xb*c for a,c in zip(xc,bc)]; w=[a-yb*c for a,c in zip(yc,bc)]
    zz=sum(v*v for v in z)
    if zz<=1e-12*xx: raise ValueError('Collinear design')
    beta=sum(a*c for a,c in zip(z,w))/zz
    gamma=yb-beta*xb; alpha=my-beta*mx-gamma*mb
    scores=[a*(c-beta*a) for a,c in zip(z,w)]
    meat=sum(v*v for v in scores); offset=0
    for run in runs:
        s=scores[offset:offset+len(run)]; offset+=len(run)
        for k in range(1,min(lag,len(s)-1)+1):
            meat+=2*(1-k/(lag+1))*sum(a*c for a,c in zip(s[k:],s[:-k]))
    if meat<=0 or not isfinite(meat): raise ValueError('Degenerate variance')
    se=sqrt(meat*n/(n-3))/zz
    if not isfinite(se) or se<=1e-14: raise ValueError('Unstable standard error')
    return alpha,beta,gamma,se

def _resample(runs,rng,block):
    # Preserve each run length; never draw a source block across a gap.
    out=[]
    for run in runs:
        remaining=len(run)
        while remaining:
            start=rng.randrange(len(run)-block+1)
            chunk=run[start:start+min(block,remaining)]
            out.append(chunk); remaining-=len(chunk)
    return out

def _quantile(values,p):
    s=sorted(values); i=(len(s)-1)*p; j=int(i)
    return s[j]+(i-j)*(s[min(j+1,len(s)-1)]-s[j])

def _infer(runs,spec,draws):
    if not runs or any(len(r)<spec.block for r in runs) or sum(len(r)//spec.block for r in runs)<spec.min_blocks:
        return {'status':'INCONCLUSIVE','reason':'Insufficient contiguous block coverage'}
    try:
        a,b,g,se=_fit(runs,spec.hac_lag); rng=Random(spec.seed); ts=[]
        for _ in range(draws):
            _,bs,_,ss=_fit(_resample(runs,rng,spec.block),spec.hac_lag)
            ts.append((bs-b)/ss)
        lo=b-_quantile(ts,.975)*se; hi=b-_quantile(ts,.025)*se
        # Equal-tail bootstrap-t p-value, finite Monte Carlo correction.
        t=b/se; p=min(1,2*min((1+sum(v>=t for v in ts))/(draws+1),(1+sum(v<=t for v in ts))/(draws+1)))
        adjusted=holm([p])[0]['adjusted_p_value']
        status='SUPPORTS_DIRECTION' if lo>0 and adjusted<=.05 else 'FALSIFIES_DIRECTION' if hi<0 and adjusted<=.05 else 'INCONCLUSIVE'
        return dict(status=status,alpha=a,beta=b,gamma=g,se=se,interval=[lo,hi],p_value=p,holm=adjusted,draws=draws)
    except (ValueError,OverflowError,ZeroDivisionError):
        return {'status':'INCONCLUSIVE','reason':'Degenerate regression or bootstrap draw'}

def _fixture(relation):
    if relation not in ('positive','negative','null','confounded'): raise ValueError('Unknown synthetic fixture')
    rng=Random(605); runs=[]
    for length in (160,160):
        run=[]; x=b=e=0.
        for _ in range(length):
            b=.55*b+rng.gauss(0,1); x=.4*x+.7*b+rng.gauss(0,1); e=.6*e+rng.gauss(0,.5)
            slope={'positive':.8,'negative':-.8,'null':0.,'confounded':0.}[relation]
            run.append((x,slope*x+1.2*b+e,b))
        runs.append(run)
    return runs

def rehearse(relation='positive'):
    spec=RehearsalSpec(); result=_infer(_fixture(relation),spec,spec.draws)
    return dict(result,classification='SYNTHETIC_ONLY',specification_fingerprint=spec.fingerprint(),fixture=relation,genuine_execution=False,power_verified=False)
