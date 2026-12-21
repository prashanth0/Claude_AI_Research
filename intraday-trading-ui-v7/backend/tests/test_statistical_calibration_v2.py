from app.statistical_calibration_v2 import generate, wilson, cell, SCENARIOS
import pytest

def test_reproducible(): assert generate('serial',.1,5)==generate('serial',.1,5)
def test_gap(): assert list(map(len,generate('gaps',0.,5)))==[230,244]
def test_reject():
    with pytest.raises(ValueError): generate('real',0.,5)
def test_wilson():
    lo,hi=wilson(80,100); assert lo<.8<hi
@pytest.mark.parametrize('s',SCENARIOS)
def test_cell(s):
    r=cell(s,0.,2,39); assert 0<=r['rate']<=1 and r['positive']+r['negative']+r['abstained']<=2
