import pytest
from random import Random
from app import empirical_validation_v2 as v

def test_fixed_contract():
    assert v.RehearsalSpec().fingerprint()==v.RehearsalSpec().fingerprint()
    with pytest.raises(ValueError): v.RehearsalSpec(authorization='GENUINE')
    with pytest.raises(ValueError): v.RehearsalSpec(draws=10)

def test_fit():
    rng=Random(9); rows=[]
    for i in range(300):
        x,b=rng.gauss(0,1),rng.gauss(0,1); rows.append((x,2+3*x-2*b+rng.gauss(0,.1),b))
    a,s,g,se=v._fit([rows],10)
    assert abs(a-2)<.03 and abs(s-3)<.03 and abs(g+2)<.03 and se>0

def test_degenerate():
    with pytest.raises(ValueError): v._fit([[(i,i,i) for i in range(30)]],10)

def test_gap_blocks():
    runs=[[(0,i,0) for i in range(45)],[(1,i,0) for i in range(43)]]
    out=v._resample(runs,Random(5),20)
    assert sum(map(len,out))==88
    assert all(len({r[0] for r in chunk})==1 for chunk in out)
    assert all(all(b[1]==a[1]+1 for a,b in zip(chunk,chunk[1:])) for chunk in out)

def test_abstain():
    assert v._infer([[(1,2,3)]*19],v.RehearsalSpec(),99)['status']=='INCONCLUSIVE'

@pytest.mark.parametrize('relation,expected',[('positive','SUPPORTS_DIRECTION'),('negative','FALSIFIES_DIRECTION'),('null','INCONCLUSIVE'),('confounded','INCONCLUSIVE')])
def test_synthetic_direction(relation,expected):
    result=v._infer(v._fixture(relation),v.RehearsalSpec(),399)
    assert result['status']==expected

def test_reproducible():
    args=(v._fixture('positive'),v.RehearsalSpec(),99)
    assert v._infer(*args)==v._infer(*args)

def test_full_draws():
    r=v.rehearse(); assert r['draws']==9999 and r['status']=='SUPPORTS_DIRECTION' and not r['genuine_execution']
