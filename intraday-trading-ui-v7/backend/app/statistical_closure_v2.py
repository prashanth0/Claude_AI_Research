"""Synthetic paired comparison and conservative feasibility gate; no market input."""
import argparse, json
from random import Random
from .empirical_validation_v2 import _fit, _resample, _quantile
from .statistical_remediation_v2 import resample, fixture
from .statistical_calibration_v2 import SCENARIOS, wilson

METHODS=('baseline','remediation','widened_candidate')

def compare(runs, draws, seed):
    if any(len(r)<20 for r in runs) or sum(len(r)//20 for r in runs)<10:
        return {m:None for m in METHODS}
    try: _,b,_,se=_fit(runs,10)
    except ValueError: return {m:None for m in METHODS}
    out={}
    for name,sampler in [('baseline',_resample),('remediation',resample)]:
        rng=Random(seed); ts=[]
        try:
            for _ in range(draws):
                _,bs,_,ss=_fit(sampler(runs,rng,20),10)
                ts.append((bs-b)/ss)
            lo=b-_quantile(ts,.975)*se; hi=b-_quantile(ts,.025)*se
            t=b/se; p=min(1,2*min((1+sum(v>=t for v in ts))/(draws+1),(1+sum(v<=t for v in ts))/(draws+1)))
            out[name]=(lo,hi,1 if lo>0 and p<=.05 else -1 if hi<0 and p<=.05 else 0)
            if name=='remediation':
                # Experimental conservative interval: expand each tail by 20%.
                # Not a certified 95% interval; requires independent confirmation.
                l=min(lo,b-1.2*abs(b-lo)); h=max(hi,b+1.2*abs(hi-b))
                out['widened_candidate']=(l,h,1 if l>0 and p<=.05 else -1 if h<0 and p<=.05 else 0)
        except (ValueError,OverflowError,ZeroDivisionError):
            out[name]=None
            if name=='remediation': out['widened_candidate']=None
    return out

def cell(s,beta,n,reps,draws,confirmation=False):
    counts={m:[0,0,0,0] for m in METHODS}; paired={m:[0,0] for m in METHODS[1:]}
    for i in range(reps):
        seed=(51000000 if confirmation else 31000000)+10000*SCENARIOS.index(s)+i
        results=compare(fixture(s,beta,seed,n),draws,seed+7000000)
        flags={}
        for m,r in results.items():
            c=counts[m]
            if r is None: c[3]+=1; flags[m]=False; continue
            lo,hi,d=r; c[0]+=d==1; c[1]+=d==-1; c[2]+=lo<=beta<=hi
            flags[m]=d!=0 if beta==0 else d==1
        for m in paired:
            paired[m][0]+=flags[m] and not flags['baseline']; paired[m][1]+=flags['baseline'] and not flags[m]
    out={}
    for m,(p,q,c,a) in counts.items():
        k=p+q if beta==0 else p
        out[m]=dict(positive=p,negative=q,abstained=a,rate=k/reps,rate_ci=wilson(k,reps),coverage=c/reps,coverage_ci=wilson(c,reps))
    return dict(scenario=s,beta=beta,n=n,reps=reps,draws=draws,methods=out,paired_discordance=paired)

def feasibility():
    return dict(research_status='INCONCLUSIVE',reason='INSUFFICIENT_STATISTICAL_POWER_EVIDENCE',hypothesis_rejected=False,additional_evidence_required=True,genuine_execution_authorized=False,power_verified=False,meaningful_effect_approved=False)

def main():
    p=argparse.ArgumentParser(); p.add_argument('--mode',choices=['smoke','screen','confirm'],default='smoke'); a=p.parse_args()
    reps,draws={'smoke':(2,99),'screen':(100,399),'confirm':(500,9999)}[a.mode]
    print(json.dumps(dict(classification='SYNTHETIC_ONLY',mode=a.mode,**feasibility())),flush=True)
    for s in SCENARIOS:
        for n in ((474,948,1422) if s in ('serial','gaps','regime') else (474,)):
            for b in (0.,.2):
                print(json.dumps(cell(s,b,n,reps,draws,a.mode=='confirm')),flush=True)
if __name__=='__main__': main()
