import pytest
from app import provider_router as p

@pytest.mark.parametrize('field,value', [('remaining',101),('remaining',float('nan')),('authenticated','false'),('observed_at',float('inf'))])
def test_mutated_receipt_cannot_cross_boundary(field,value):
    receipt=p.UsageReceipt(provider='codex',authenticated=True,eligible=True,observed_at=0,included=True,remaining=50,unit='window_percent')
    setattr(receipt,field,value)
    with pytest.raises(ValueError):
        receipt.apply('codex',p.Signal())

def test_valid_receipt_preserves_billing_gate():
    receipt=p.UsageReceipt(provider='codex',authenticated=True,eligible=True,observed_at=0,included=True,remaining=50,unit='window_percent',paid_fallback_disabled=True,enforced_mid_session=True)
    assert receipt.apply('codex',p.Signal()).hard_zero_overage is False
