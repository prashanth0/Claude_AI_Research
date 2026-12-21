"""Offline synthetic panel foundation; no genuine input or execution authorization."""
from dataclasses import dataclass, asdict
from random import Random
from math import isfinite
from .validation_contract import ValidationSpec, FrozenSpec, canonical_digest
from .experiment_ledger import ExperimentLedger

PARENT='51158c72cd72a04d0162e3f43a9d5835f983a917a87ce5ff0f9f66306a1b22a1'
UNIVERSE=tuple(f'FICTIONAL-{i:02}' for i in range(12))

def panel_contract():
    identity=canonical_digest({'schema':'synthetic-panel-v1','universe':UNIVERSE,'predictor':'synthetic factor','outcome':'synthetic next five sessions'})
    return FrozenSpec.freeze(ValidationSpec(hypothesis_id=identity,hypothesis_version=1,universe=UNIVERSE,membership_rule='Known membership at predictor time; retain exits',predictor=('synthetic factor',),predictor_definition='Synthetic factor available at session t',outcome_definition='Synthetic forward five-session sum',frequency='synthetic session',research_horizon=5,evidence_availability_rule='available <= t; outcome end = t+5',benchmark='synthetic market factor',null_hypothesis='conditional slope equals zero',training_fraction=.6,validation_fraction=.2,holdout_fraction=.2,walk_forward_windows=3,missing_data_policy='Reject missing expected member rows; no imputation',confounder_controls=('market','sector'),transaction_cost_bps=0,slippage_bps=0,multiple_testing_control='Holm; no inference implemented',falsification_criteria='Not executable until panel inference calibrated',purge_periods=5,embargo_periods=1))

@dataclass(frozen=True)
class Row:
    instrument:str
    sector:int
    session:int
    available:int
    outcome_end:int
    member_start:int
    member_end:int
    x:float
    y:float
    market:float
    sector_factor:float

def membership(i,n):
    return (10 if i==10 else 0, n-20 if i==11 else n)

def generate(n=240,seed=606):
    if type(n) is not int or not 100<=n<=2000: raise ValueError('invalid synthetic length')
    rng=Random(seed); market=[]; sectors=[[],[],[]]; m=0.; s=[0.]*3
    for t in range(n):
        m=.6*m+rng.gauss(0,1); market.append(m)
        for j in range(3):
            s[j]=.5*s[j]+rng.gauss(0,1); sectors[j].append(s[j])
    rows=[]
    for i,stock in enumerate(UNIVERSE):
        start,end=membership(i,n); j=i%3; x=0.
        for t in range(start,end-5):
            x=.5*x+.3*market[t]+rng.gauss(0,1)
            y=.2*x+sum(market[t+1:t+6])+sum(sectors[j][t+1:t+6])+rng.gauss(0,1)
            rows.append(Row(stock,j,t,t,t+5,start,end,x,y,market[t],sectors[j][t]))
    return tuple(rows)

def inspect_panel(rows,n=240):
    expected={(stock,t) for i,stock in enumerate(UNIVERSE) for t in range(membership(i,n)[0],membership(i,n)[1]-5)}
    seen=set(); counts=dict(train=0,validation=0,holdout=0,excluded=0); sessions=set(); cuts=(0,3*n//5,3*n//5+n//5,n)
    for r in rows:
        if type(r) is not Row or r.instrument not in UNIVERSE: raise ValueError('unknown row')
        i=UNIVERSE.index(r.instrument); key=(r.instrument,r.session)
        if key in seen or key not in expected: raise ValueError('duplicate or unexpected membership')
        if (r.member_start,r.member_end)!=membership(i,n) or r.sector!=i%3: raise ValueError('membership mismatch')
        if r.available!=r.session or r.outcome_end!=r.session+5: raise ValueError('availability or horizon mismatch')
        if not all(isfinite(v) for v in (r.x,r.y,r.market,r.sector_factor)): raise ValueError('nonfinite evidence')
        seen.add(key); sessions.add(r.session)
        for j,name in enumerate(('train','validation','holdout')):
            lo,hi=cuts[j:j+2]
            if lo<=r.session<hi:
                # Conservative five-session boundary buffer plus distinct embargo.
                eligible=r.session-5>=lo+(1 if j else 0) and r.outcome_end<hi
                counts[name if eligible else 'excluded']+=1
                break
    if seen!=expected: raise ValueError('missing expected rows')
    verify_panel_membership(rows,n)
    return dict(classification='SYNTHETIC_ONLY',rows=len(seen),distinct_sessions=len(sessions),counts=counts,independent_observations=None,dependence=['temporal','market','sector'],inference_implemented=False,power_verified=False)

def verify_panel_membership(rows,n):
    # Independent synthetic event schedule; legacy outcome-window omissions remain explicit.
    from datetime import datetime, timedelta, timezone
    from .universe_eligibility import Event, UniverseEvidence, SessionObservation
    from .universe_identity import Identity, Snapshot, CompleteUniverse
    def stamp(t): return (datetime(2000,1,1,tzinfo=timezone.utc)+timedelta(days=t)).isoformat()
    events=[]; identities=[]; observations=[]
    for i,stock in enumerate(UNIVERSE):
        start,end=membership(i,n)
        for kind,t in [('LIST',start),('ADD',start),('REMOVE',end)]:
            events.append(Event(stock+kind,stock,'SIM',kind,stamp(t),stamp(t),'synthetic schedule'))
        identities.append(Identity(stock,'SIM',stock,'SIM-'+stock,stamp(start),None,stamp(start),'synthetic identity',stock))
        observations.extend(SessionObservation(stock,'SIM',stamp(t),stamp(t)) for t in range(start,end))
    evidence=UniverseEvidence('synthetic-panel',tuple(events),tuple(observations),tuple(('SIM',stamp(t)) for t in range(n)),1)
    snapshots=tuple(Snapshot('SIM',stamp(t),stamp(t),tuple(stock for i,stock in enumerate(UNIVERSE) if membership(i,n)[0]<=t<membership(i,n)[1]),'synthetic snapshot',str(t)) for t in range(n))
    complete=CompleteUniverse(evidence,tuple(identities),snapshots)
    by_session={}
    for r in rows: by_session.setdefault(r.session,[]).append(r)
    for t,group in by_session.items():
        _,members=complete.members('SIM',stamp(t))
        # This legacy panel only generates outcomes ending before membership exit.
        # Do not interpret this outcome subset as the decision universe.
        expected={stock for stock in members if t+5<membership(UNIVERSE.index(stock),n)[1]}
        if {r.instrument for r in group}!=expected: raise ValueError('Panel membership mismatch')


def feasibility():
    return dict(status='INCONCLUSIVE',classification='SYNTHETIC_ONLY',reason='INSUFFICIENT_STATISTICAL_POWER_EVIDENCE',hypothesis_rejected=False,genuine_execution_authorized=False,power_verified=False,methodology_certified=False,meaningful_effect_approved=False,original_parent=PARENT,original_contract_modified=False,blockers=['panel inference not implemented','calibration unresolved','genuine evidence admission pending','holdout independence unverified'])

def record_panel_deferral(ledger:ExperimentLedger):
    frozen=panel_contract(); rows=generate(); audit=inspect_panel(rows)
    result=dict(feasibility(),specification_fingerprint=frozen.fingerprint,evidence_fingerprint=canonical_digest([asdict(r) for r in rows]),panel=audit)
    return ledger.record(frozen,result,evaluation_period={'start':'synthetic-session-0','end':'synthetic-session-239'},assumptions=['fictional universe; no genuine evaluation'],limitations=result['blockers'],reproducibility={'seed':606,'sessions':240,'schema':'synthetic-panel-v1'})

if __name__=='__main__':
    import json
    print(json.dumps(dict(feasibility=feasibility(),contract=panel_contract().contract(),panel=inspect_panel(generate())),indent=2))


@dataclass(frozen=True)
class DecisionRow:
    instrument: str
    session: int
    outcome_end: int
    outcome: float | None


def decision_panel(n=240):
    """Synthetic decisions independent of outcome availability; fixed exit at 220."""
    if type(n) is not int or not 100 <= n <= 2000: raise ValueError('invalid synthetic length')
    return tuple(DecisionRow(stock,t,t+5,float((t%7)-3) if t+5<n else None)
                 for i,stock in enumerate(UNIVERSE) for t in range(10 if i==10 else 0,min(n,220) if i==11 else n))


def inspect_decision_panel(rows,n=240):
    expected={(stock,t) for i,stock in enumerate(UNIVERSE) for t in range(10 if i==10 else 0,min(n,220) if i==11 else n)}
    seen=set(); mature=0; unresolved=0
    for r in rows:
        if type(r) is not DecisionRow or (r.instrument,r.session) not in expected or (r.instrument,r.session) in seen: raise ValueError('Invalid decision row')
        seen.add((r.instrument,r.session))
        if r.outcome_end!=r.session+5: raise ValueError('Invalid outcome horizon')
        if r.outcome is None: unresolved+=1
        elif r.outcome_end>=n or not isfinite(r.outcome): raise ValueError('Invalid mature outcome')
        else: mature+=1
    if seen!=expected: raise ValueError('Missing decision rows')
    return dict(classification='SYNTHETIC_ONLY',decisions=len(seen),mature=mature,unresolved=unresolved,inference_implemented=False,genuine_execution_authorized=False)
