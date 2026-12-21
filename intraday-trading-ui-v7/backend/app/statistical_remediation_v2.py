"""Synthetic audit only. Candidate methods are not approved research contracts."""
import argparse, json, math
from random import Random
from dataclasses import dataclass
from .empirical_validation_v2 import _fit, _quantile
from .statistical_calibration_v2 import generate, SCENARIOS, wilson

@dataclass(frozen=True)
class Candidate:
    lag: int = 10
    block: int = 20
    def __post_init__(self):
        if self.lag not in (5,10,15) or self.block != 20: raise ValueError('Unregistered candidate')

def resample(runs, rng, block):
    # Randomize which end receives the partial block; keep artificial seams separate.
    out=[]
    for run in runs:
        if len(run)<block: raise ValueError('Short run')
        q,r=divmod(len(run),block)
        sizes=[block]*q
        if r: sizes.insert(rng.randrange(q+1),r)
        for size in sizes:
            start=rng.randrange(len(run)-size+1)
            out.append(run[start:start+size])
    return out

def infer(runs, candidate, draws, seed):
    if not runs or any(len(r)<20 for r in runs) or sum(len(r)//20 for r in runs)<10:
        return None
    try:
        _,b,_,se=_fit(runs,candidate.lag)
        rng=Random(seed); ts=[]
        for _ in range(draws):
            _,bs,_,ss=_fit(resample(runs,rng,20),candidate.lag)
            ts.append((bs-b)/ss)
        lo=b-_quantile(ts,.975)*se; hi=b-_quantile(ts,.025)*se
        t=b/se; p=min(1,2*min((1+sum(v>=t for v in ts))/(draws+1),(1+sum(v<=t for v in ts))/(draws+1)))
        return lo,hi,1 if lo>0 and p<=.05 else -1 if hi<0 and p<=.05 else 0
    except (ValueError,OverflowError,ZeroDivisionError): return None

def fixture(scenario,beta,seed,n):
    # Generate independent 474-session segments; sample-size sensitivity is conditional
    # on this explicit independent-segment assumption, not an actual longer market history.
    runs=[]
    for i in range(n//474): runs.extend(generate(scenario,beta,seed+1000003*i))
    return runs

def cell(scenario,beta,n,lag,reps,draws):
    pos=neg=cover=abstain=0
    for i in range(reps):
        r=infer(fixture(scenario,beta,9000000+10000*SCENARIOS.index(scenario)+i,n),Candidate(lag),draws,8100000+i)
        if r is None: abstain+=1; continue
        lo,hi,d=r; pos+=d==1; neg+=d==-1; cover+=lo<=beta<=hi
    k=pos+neg if beta==0 else pos
    return dict(scenario=scenario,beta=beta,n=n,lag=lag,reps=reps,draws=draws,positive=pos,negative=neg,abstained=abstain,coverage=cover/reps,coverage_ci=wilson(cover,reps),rate=k/reps,rate_ci=wilson(k,reps))

def placebo_shift(runs, seed):
    # Diagnostic only: circularly shift predictor within each run. Not a valid
    # conditional randomization test when predictor and market control are related.
    rng=Random(seed); out=[]
    for run in runs:
        if len(run)<41: raise ValueError('Short run')
        k=rng.randrange(20,len(run)-19)
        out.append([(run[(i+k)%len(run)][0],y,b) for i,(_,y,b) in enumerate(run)])
    return out

def main():
    p=argparse.ArgumentParser(); p.add_argument('--mode',choices=['smoke','screen'],default='smoke'); a=p.parse_args()
    reps,draws=(2,99) if a.mode=='smoke' else (100,399)
    print(json.dumps(dict(classification='SYNTHETIC_ONLY',power_verified=False,genuine_execution=False,mode=a.mode)),flush=True)
    for s in ('iid','serial','gaps','regime'):
        for lag in (5,10,15):
            for beta in (0.,.2):
                print(json.dumps(cell(s,beta,474,lag,reps,draws)),flush=True)
    for s in ('serial','gaps','regime'):
        for n in (948,1422):
            print(json.dumps(cell(s,.2,n,10,reps,draws)),flush=True)
if __name__=='__main__': main()
