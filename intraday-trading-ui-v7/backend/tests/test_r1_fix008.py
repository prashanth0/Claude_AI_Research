import asyncio
from unittest.mock import AsyncMock
import pytest
from fastapi import HTTPException, Request
from app import research_agent as agent, research_providers as providers

@pytest.mark.parametrize('local', [True, False])
def test_account_probe_requires_separate_authorization(monkeypatch, local):
    monkeypatch.setenv('INTRADAY_OFFLINE_MODE', '0')
    probe = AsyncMock(return_value='unexpected account access')
    monkeypatch.setattr(providers, 'codex_auth_status', probe)
    monkeypatch.setattr(agent, '_local_ui', lambda request: local)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(agent.codex_status(Request({'type': 'http'})))
    assert exc.value.status_code == 403
    probe.assert_not_called()

def test_offline_status_never_calls_probe(monkeypatch):
    monkeypatch.setenv('INTRADAY_OFFLINE_MODE', '1')
    probe = AsyncMock(return_value='unexpected account access')
    monkeypatch.setattr(providers, 'codex_auth_status', probe)
    assert 'Offline' in asyncio.run(agent.codex_status(Request({'type': 'http'})))['status']
    probe.assert_not_called()
