"""Provider smoke-test endpoint tests; all provider calls are mocked in CI."""
import importlib.util
import os
import pathlib
import sys
from fastapi.testclient import TestClient
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
TMP = pathlib.Path(__file__).resolve().parent / ".provider-smoke-test-tmp"
os.environ.setdefault("INTRADAY_LAB_ROOT", str(TMP / "lab"))
os.environ.setdefault("INTRADAY_AGENT_ROOT", str(TMP / "agent"))
os.environ.setdefault("INTRADAY_V35_EVALUATOR_ROOT", str(TMP / "evaluator"))
os.environ.setdefault("DELIVERY_SWING_ROOT", str(TMP / "delivery"))
os.environ.setdefault("DELIVERY_SWING_PYTHON", str(TMP / "delivery" / ".venv" / "Scripts" / "python.exe"))
spec = importlib.util.spec_from_file_location("v7_provider_smoke_test_app", ROOT / "backend/app/main.py")
mod = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = mod
spec.loader.exec_module(mod)
client = TestClient(mod.app)


def test_unconfigured_provider_returns_actionable_redacted_result(monkeypatch):
    monkeypatch.setattr(mod, "ai_status", lambda: {"configured": False, "provider": "none", "model": "", "fallback_models": [], "has_gemini_key": False, "has_openai_key": False})
    r = client.post("/api/ai/provider/smoke-test", json={})
    assert r.status_code == 200
    assert r.json()["error_code"] == "PROVIDER_NOT_CONFIGURED"
    assert r.json()["ok"] is False


def test_provider_smoke_calls_selected_provider_and_returns_success(monkeypatch):
    monkeypatch.setattr(mod, "ai_status", lambda: {"configured": True, "provider": "openai", "model": "test-model", "fallback_models": [], "has_gemini_key": False, "has_openai_key": True})
    calls = []
    monkeypatch.setattr(mod, "_provider_attempt", lambda provider, model, prompt: calls.append((provider, model, prompt)) or "V7_PROVIDER_OK")
    r = client.post("/api/ai/provider/smoke-test", json={})
    assert r.status_code == 200 and r.json()["ok"] is True
    assert calls and calls[0][0:2] == ("openai", "test-model")


def test_provider_smoke_redacts_provider_exception(monkeypatch):
    monkeypatch.setattr(mod, "ai_status", lambda: {"configured": True, "provider": "openai", "model": "test-model", "fallback_models": [], "has_gemini_key": False, "has_openai_key": True})
    monkeypatch.setattr(mod, "_provider_attempt", lambda *a: (_ for _ in ()).throw(RuntimeError("secret=sk-test-do-not-leak")))
    r = client.post("/api/ai/provider/smoke-test", json={})
    assert r.status_code == 200 and r.json()["ok"] is False
    assert "sk-test" not in r.text
    assert r.json()["error_code"] == "PROVIDER_REQUEST_FAILED"
