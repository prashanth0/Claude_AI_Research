"""Offline synthetic screening, not a genuine power certification."""
import argparse
import json
from math import sqrt
from random import Random
from .empirical_validation_v2 import RehearsalSpec, _infer

SCENARIOS = ('iid','serial','overlap','volatility','gaps','confounded','regime')
EFFECTS = (0., .05, .10, .20)

def generate(scenario, beta, seed):
    if scenario not in SCENARIOS or beta not in EFFECTS:
        raise ValueError('Unregistered synthetic scenario')
    rng=Random(seed); runs=[]
    for length in ((230,244) if scenario=='gaps' else (474,)):
        x=b=e=0.; run=[]; innovations=[0.]*5
        for i in range(length):
            b=.5*b+rng.gauss(0,1)
            x=(.7*x if scenario!='iid' else 0)+rng.gauss(0,1)+(.9*b if scenario=='confounded' else .3*b)
            shock=rng.gauss(0,1)*(2 if scenario=='volatility' and i>=length//2 else 1)
            e=(.8*e if scenario in ('serial','gaps','regime') else 0)+shock
            innovations=innovations[1:]+[shock]
            noise=sum(innovations)/sqrt(5) if scenario=='overlap' else e
            gamma=2 if scenario=='regime' and i>=length//2 else 1
            run.append((x,beta*x+gamma*b+noise,b))
        runs.append(run)
    return runs

def wilson(k,n):
    p=k/n; z=1.959963984540054; d=1+z*z/n
    c=(p+z*z/(2*n))/d; h=z*sqrt(p*(1-p)/n+z*z/(4*n*n))/d
    return [max(0,c-h),min(1,c+h)]

def cell(scenario,beta,reps,draws):
    counts=dict(positive=0,negative=0,covered=0,abstained=0)
    for i in range(reps):
        r=_infer(generate(scenario,beta,100000+10000*SCENARIOS.index(scenario)+i),RehearsalSpec(),draws)
        if 'interval' not in r: counts['abstained']+=1; continue
        counts['positive']+=r['status']=='SUPPORTS_DIRECTION'
        counts['negative']+=r['status']=='FALSIFIES_DIRECTION'
        counts['covered']+=r['interval'][0]<=beta<=r['interval'][1]
    k=counts['positive']+counts['negative'] if beta==0 else counts['positive']
    return dict(scenario=scenario,beta=beta,reps=reps,draws=draws,**counts,rate=k/reps,rate_ci=wilson(k,reps),coverage=counts['covered']/reps)

def main():
    p=argparse.ArgumentParser(); p.add_argument('--mode',choices=['smoke','screen','full'],default='smoke'); a=p.parse_args()
    reps,draws={'smoke':(3,99),'screen':(100,399),'full':(500,9999)}[a.mode]
    print(json.dumps(dict(classification='SYNTHETIC_ONLY',mode=a.mode,reps=reps,draws=draws,power_verified=False,genuine_execution=False)),flush=True)
    for s in SCENARIOS:
        for b in EFFECTS:
            print(json.dumps(cell(s,b,reps,draws)),flush=True)
if __name__=='__main__': main()
