from app.statistical_closure_v2 import compare,cell,feasibility,METHODS
from app.statistical_remediation_v2 import fixture

def test_short(): assert all(v is None for v in compare([[(1,2,3)]*19],99,1).values())
def test_gate():
    r=feasibility(); assert not r['genuine_execution_authorized'] and not r['hypothesis_rejected'] and not r['power_verified']
def test_widen():
    r=compare(fixture('gaps',.2,123,474),99,42); a,b,_=r['remediation']; l,h,_=r['widened_candidate']; assert l<=a<=b<=h

def test_reproducible(): assert cell('iid',0.,474,2,99)==cell('iid',0.,474,2,99)
def test_counts():
    r=cell('serial',0.,948,2,99); assert set(r['methods'])==set(METHODS)
    for v in r['methods'].values(): assert v['positive']+v['negative']+v['abstained']<=2
    for v in r['paired_discordance'].values(): assert sum(v)<=2
