import json
from pathlib import Path
from fastapi.testclient import TestClient
import app.main as main


def test_knowledge_index_excludes_env_and_dependencies(tmp_path, monkeypatch):
    root = tmp_path / "project"
    (root / "src").mkdir(parents=True)
    (root / "node_modules" / "pkg").mkdir(parents=True)
    (root / "src" / "rules.md").write_text("V3.5 frozen baseline and validation report", encoding="utf-8")
    (root / ".env").write_text("OPENAI_API_KEY=should-not-be-indexed", encoding="utf-8")
    (root / "node_modules" / "pkg" / "leak.md").write_text("dependency content", encoding="utf-8")
    monkeypatch.setattr(main, "_knowledge_roots", lambda: [("test_project", root)])
    monkeypatch.setattr(main, "_KNOWLEDGE_INDEX_PATH", tmp_path / "ledger" / "index.json")
    result = main._build_project_knowledge_index()
    assert result["files_indexed"] == 1
    payload = json.loads((tmp_path / "ledger" / "index.json").read_text(encoding="utf-8"))
    assert payload["entries"][0]["relative_path"] == "src/rules.md"
    assert "should-not-be-indexed" not in json.dumps(payload)


def test_knowledge_search_requires_index(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "_KNOWLEDGE_INDEX_PATH", tmp_path / "missing.json")
    client = TestClient(main.app)
    response = client.get("/api/project/knowledge/search", params={"q": "V3.5"})
    assert response.status_code == 409


def test_orchestration_plan_is_plan_only():
    client = TestClient(main.app)
    response = client.post("/api/ai/orchestration/plan", json={"message": "evaluate baselines"})
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["executed"] is False
    assert body["approval_required"] is True
    assert body["plan"]


def test_web_research_requires_openai_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    client = TestClient(main.app)
    response = client.post("/api/ai/web-research", json={"question": "LangGraph documentation"})
    assert response.status_code == 503


def test_new_routes_are_registered():
    paths = {route.path for route in main.app.routes}
    assert "/api/project/knowledge/status" in paths
    assert "/api/project/knowledge/index" in paths
    assert "/api/project/knowledge/search" in paths
    assert "/api/ai/orchestration/plan" in paths
    assert "/api/ai/web-research" in paths
    assert "/api/ai/baselines/duplicate-audit" in paths
