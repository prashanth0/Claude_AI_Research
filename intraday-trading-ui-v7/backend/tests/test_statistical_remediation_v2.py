import pytest
from random import Random
from app.statistical_remediation_v2 import *
from app.empirical_validation_v2 import _fit

def test_candidate():
    with pytest.raises(ValueError): Candidate(99)
def test_blocks():
    runs=[[(i,0,0) for i in range(47)],[(i,0,0) for i in range(100,143)]]
    out=resample(runs,Random(5),20)
    assert sum(map(len,out))==90
    assert all(len(r)<=20 and all(b[0]-a[0]==1 for a,b in zip(r,r[1:])) for r in out)
def test_short(): assert infer([[(1,2,3)]*19],Candidate(),99,1) is None
def test_reproducible(): assert cell('gaps',.2,474,10,2,99)==cell('gaps',.2,474,10,2,99)
def test_sizes(): assert sum(map(len,fixture('gaps',.2,9,948)))==948
def test_placebo():
    r=fixture('serial',.2,9,474); s=placebo_shift(r,2)
    assert sorted(x for x,y,b in r[0])==sorted(x for x,y,b in s[0])
    assert [(y,b) for x,y,b in r[0]]==[(y,b) for x,y,b in s[0]]
