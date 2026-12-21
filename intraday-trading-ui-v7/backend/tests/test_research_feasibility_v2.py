from dataclasses import replace
import pytest
from app.research_feasibility_v2 import *

def test_contract():
    assert panel_contract().verify() and panel_contract().spec.hypothesis_id!=PARENT

def test_reproducible():
    assert generate()==generate()

def test_counts():
    r=inspect_panel(generate()); assert sum(r['counts'].values())==r['rows'] and r['independent_observations'] is None

@pytest.mark.parametrize('change',[{'available':999},{'outcome_end':999},{'member_end':999},{'sector':99},{'x':float('nan')},{'instrument':'RELIANCE'}])
def test_invalid(change):
    rows=generate(); assert rows
    with pytest.raises(ValueError): inspect_panel((replace(rows[0],**change),)+rows[1:])

def test_missing():
    with pytest.raises(ValueError): inspect_panel(generate()[1:])

def test_duplicate():
    rows=generate()
    with pytest.raises(ValueError): inspect_panel(rows+rows[:1])

def test_gate():
    r=feasibility(); assert not r['genuine_execution_authorized'] and not r['hypothesis_rejected'] and not r['power_verified']

def test_existing_ledger(tmp_path):
    ledger=ExperimentLedger(tmp_path); result=record_panel_deferral(ledger)
    assert result['result_status']=='INCONCLUSIVE' and len(ledger.history())==1
    with pytest.raises(ValueError): record_panel_deferral(ledger)
