"""Fixed fictional scenario for the existing offline research preview router."""
from datetime import datetime, timezone, timedelta
from dataclasses import asdict
from .universe_eligibility import Event, SessionObservation, UniverseEvidence
from .universe_identity import Identity, Snapshot, CompleteUniverse, DecisionSchedule
from .portfolio_accounting import Decision
from .portfolio_replay import ReplayConfig, Frame, Quote
from .portfolio_final import run_frozen_synthetic_portfolio, replay_fingerprint, plan_digest


def preview():
    a='FICTIONAL-PREVIEW'; ex='NSE'; t=datetime(2020,1,1,tzinfo=timezone.utc); s=[t+timedelta(days=i) for i in range(3)]; d=[x.isoformat() for x in s]
    ev=UniverseEvidence('portfolio-preview',(Event('list',a,ex,'LIST',d[0],d[0],'fixture'),Event('add',a,ex,'ADD',d[0],d[0],'fixture')),(SessionObservation(a,ex,d[0],d[0]),),tuple((ex,x) for x in d),1)
    u=CompleteUniverse(ev,(Identity(a,ex,'FIC','FIC-ISIN',d[0],None,d[0],'fixture','i'),),(Snapshot(ex,d[0],d[0],(a,),'fixture','s'),))
    schedule=DecisionSchedule(ev.universe_id,((ex,d[0]),)); c=ReplayConfig(100000,100,ex,schedule.fingerprint()); decision=Decision('preview',t,t,t,((a,1.),)); p=[dict(security_id=a,score=1.,observed_at=d[0],available_at=d[0],classification='SYNTHETIC_ONLY',source='fixture')]; h=[]
    args=(c,u,schedule,[dict(security_id=a,exchange=ex,observed_at=d[0],symbol='FIC',isin='FIC-ISIN')],(Frame(s[1],(Quote(a,s[1],s[1],100,'fixture'),),decision),Frame(s[2],(Quote(a,s[2],s[2],110,'fixture'),))),{'preview':p},{'preview':h},{'preview':plan_digest(c,decision,p,h)})
    result=run_frozen_synthetic_portfolio(*args,expected_fingerprint=replay_fingerprint(*args))
    return {**result,'entries':[asdict(e) for e in result['entries']],'genuine_evaluation':'DISABLED','limitation':'Fixed fictional software diagnostic; not a strategy or profitability finding.'}
