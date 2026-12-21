import uuid
import pytest
from app import provider_router as p, research_simulation as sim

@pytest.mark.parametrize('first',p.PROVIDERS)
def test_initial_failover_disabled(first):
    cp=p.Checkpoint(options=p.Options(request_id=str(uuid.uuid4()), preference=first, failover=False),authorized_until=100)
    signals=sim.signals(cp,0)
    signals[first].remaining=0
    assert p.select(cp,signals,0,available=True,authorized=True)==(None,'FAILOVER_DISABLED')

@pytest.mark.parametrize('first',p.PROVIDERS)
def test_security_not_hidden_by_configuration(first):
    cp=p.Checkpoint(options=p.Options(request_id=str(uuid.uuid4())),authorized_until=100)
    signals=sim.signals(cp,0)
    signals[first].configured=False
    signals[first].health='SECURITY_BLOCKED'
    with pytest.raises(p.Stop,match='SECURITY_BLOCKED'):
        p.select(cp,signals,0,available=True,authorized=True)

def test_impossible_percentage_receipt():
    with pytest.raises(ValueError):
        p.UsageReceipt(provider='codex',authenticated=True,eligible=True,observed_at=0,included=True,remaining=101,unit='window_percent')
