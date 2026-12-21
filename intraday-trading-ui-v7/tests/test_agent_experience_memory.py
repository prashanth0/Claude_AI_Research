"""Level-2 experience memory tests; writes only to pytest temporary directories."""
import importlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
main = importlib.import_module("backend.app.main")


def configure_memory(tmp_path, monkeypatch):
    ledger = tmp_path / "ledger"
    ledger.mkdir()
    monkeypatch.setattr(main, "V5_LEDGER", ledger)
    monkeypatch.setattr(main, "EXPERIENCE_MEMORY_PATH", ledger / "agent_experience_memory.jsonl")


def test_persists_and_retrieves_relevant_lesson(tmp_path, monkeypatch):
    configure_memory(tmp_path, monkeypatch)
    row = main._record_experience(context="Angular production build on Linux", lesson="Use matching platform esbuild binary and rerun clean build.", outcome="VERIFIED_SUCCESS", source="test", tags=["angular", "build"])
    assert row["id"].startswith("EXP-")
    retrieved = main._retrieve_experience("Angular production build failure", limit=3)
    assert retrieved and retrieved[0]["id"] == row["id"]
    assert len(main._read_experience_records()) == 1


def test_corrupt_lines_are_ignored(tmp_path, monkeypatch):
    configure_memory(tmp_path, monkeypatch)
    main.EXPERIENCE_MEMORY_PATH.write_text("not-json\n" + json.dumps({"id":"EXP-1","lesson":"valid","context":"context"}) + "\n", encoding="utf-8")
    assert len(main._read_experience_records()) == 1


def test_rejects_api_key_like_text(tmp_path, monkeypatch):
    configure_memory(tmp_path, monkeypatch)
    try:
        main._record_experience(context="Gemini", lesson="AIza123456789012345678901234567890")
    except ValueError as exc:
        assert "secret" in str(exc).lower()
    else:
        raise AssertionError("secret-like content must not be persisted")
    assert not main.EXPERIENCE_MEMORY_PATH.exists()


def test_chat_prompt_includes_relevant_experience(tmp_path, monkeypatch):
    configure_memory(tmp_path, monkeypatch)
    main._record_experience(context="Python syntax verification", lesson="Run py_compile before full tests.", outcome="VERIFIED_SUCCESS", source="test", tags=["python", "syntax"])
    # Avoid external research calls by passing targeted context.
    prompt = main._build_chat_prompt("Python syntax verification", [], targeted_context={"fixture":"safe"})
    assert "RELEVANT PAST EXPERIENCE" in prompt
    assert "Run py_compile before full tests" in prompt


def test_memory_limit_is_bounded(tmp_path, monkeypatch):
    configure_memory(tmp_path, monkeypatch)
    for i in range(12):
        main._record_experience(context=f"task {i}", lesson=f"lesson {i}", source="test")
    assert len(main._retrieve_experience("task lesson", limit=3)) <= 3
