import json
import shutil
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from app import evidence_admission as gate
from app import financial_evidence as financial
from app import offline_research as briefs
from app import research_records as records
from app import research_tool_audit as audit
from app import research_tools as tools
from app.main import app


def configure_local_store(monkeypatch, tmp_path):
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    source = Path(gate.__file__).resolve().parent / "evidence"
    for name in (
        "demo.json",
        *(f"fictional{year}.{extension}" for year in (2023, 2024, 2025) for extension in ("json", "txt")),
    ):
        shutil.copyfile(source / name, fixtures / name)
    monkeypatch.setattr(gate, "DEMO_ROOT", fixtures)
    monkeypatch.setattr(briefs, "TASK_STORE_PATH", tmp_path / "tasks")
    monkeypatch.setattr(audit, "STORE", tmp_path / "audit")
    return fixtures


def test_contracts_and_readiness_are_offline_and_read_only(monkeypatch):
    monkeypatch.setattr(records, "current", lambda synthetic, cutoff=None: [])
    monkeypatch.setattr(audit, "read_log", lambda: [])
    response = TestClient(app).get("/api/research-tools/readiness")

    assert response.status_code == 200
    data = response.json()
    assert data["execution_mode"] == "OFFLINE_LOCAL_ONLY"
    assert data["mcp_server"]["transport"] == "stdio"
    assert data["mcp_server"]["network_endpoint_exposed"] is False
    assert [tool["name"] for tool in data["tools"]] == list(tools.REGISTRY)
    assert data["actual_evidence"] == {"status": "UNAVAILABLE", "eligible_source_count": 0}
    assert data["synthetic_demonstration"]["status"] == "UNAVAILABLE"
    assert data["recent_executions"] == []


def test_actual_evidence_abstains_and_synthetic_needs_launch_grant(monkeypatch, tmp_path):
    configure_local_store(monkeypatch, tmp_path)

    actual = tools.invoke("list_admitted_evidence", {})
    denied = tools.invoke("list_admitted_evidence", {"synthetic": True})
    demo = tools.invoke("list_admitted_evidence", {"synthetic": True}, frozenset({"demo"}))

    assert actual["status"] == "UNAVAILABLE"
    assert actual["sources"] == []
    assert denied["code"] == "FORBIDDEN"
    assert demo["status"] == "OK"
    assert demo["synthetic"] is True
    assert all(row["classification"] == "SYNTHETIC_ONLY" for row in demo["sources"])


def test_invalid_tool_arguments_and_unsafe_identifiers_are_rejected(monkeypatch, tmp_path):
    configure_local_store(monkeypatch, tmp_path)

    invalid_instrument = tools.invoke("list_admitted_evidence", {"instrument": "UNKNOWN"})
    unsafe_id = tools.invoke(
        "get_evidence_details",
        {"synthetic": True, "evidence_id": "../private"},
        frozenset({"demo"}),
    )
    unsupported = tools.invoke("run_shell_command", {"command": "whoami"})

    assert invalid_instrument["code"] == "INVALID_ARGUMENT"
    assert unsafe_id["code"] == "INVALID_ARGUMENT"
    assert unsupported["code"] == "UNSUPPORTED_TOOL"


def test_actual_tool_access_requires_explicit_mcp_permission():
    decision = gate.registry().evaluate()[0].decision.model_copy(update={
        "synthetic": False,
        "status": "ADMITTED",
        "provenance": "VERIFIED",
        "integrity": "MATCH",
        "permission": "SCOPED",
        "permission_scope": ("offline_research", "local_retention", "citation"),
    })

    assert records.eligible(decision, False) is False
    permitted = decision.model_copy(update={
        "permission_scope": ("offline_research", "local_retention", "citation", "mcp_local"),
    })
    assert records.eligible(permitted, False) is True


def test_expired_source_permission_is_not_returned(monkeypatch, tmp_path):
    fixtures = configure_local_store(monkeypatch, tmp_path)
    original_registry = financial.financial_registry()
    entry = original_registry.entries[0]
    review = original_registry.reviews[entry.evidence_id]
    expired_permission = review.permission.model_copy(update={"expires": date(2000, 1, 1)})
    expired_review = review.model_copy(update={"permission": expired_permission})
    expired_registry = financial.FinancialAdmission(fixtures, (entry,), {entry.evidence_id: expired_review})
    monkeypatch.setattr(financial, "financial_registry", lambda: expired_registry)

    result = tools.invoke("get_financial_statements", {"synthetic": True}, frozenset({"demo"}))

    assert result["status"] == "UNAVAILABLE"
    assert result["observations"] == []


def test_saved_synthetic_brief_citations_and_history_revalidate(monkeypatch, tmp_path):
    fixtures = configure_local_store(monkeypatch, tmp_path)
    demo = frozenset({"demo", "save", "history"})
    brief = tools.invoke(
        "generate_research_brief",
        {
            "synthetic": True,
            "save": True,
            "research_objective": "Compare fictional financial statements",
        },
        demo,
    )

    assert brief["status"] == "OK"
    assert brief["synthetic"] is True
    assert brief["mode"] == "DETERMINISTIC_OFFLINE"
    citations = [row["citation_id"] for row in brief["observations"] + brief["calculations"]]
    verified = tools.invoke(
        "verify_research_citations",
        {"synthetic": True, "task_id": brief["task_id"], "citation_ids": citations},
        demo,
    )
    history = tools.invoke("search_research_history", {"synthetic": True}, demo)
    assert verified["status"] == "OK"
    assert all(row["status"] == "VERIFIED" for row in verified["checks"])
    assert [row["task_id"] for row in history["tasks"]] == [brief["task_id"]]

    source = fixtures / "fictional2025.txt"
    original = source.read_bytes()
    try:
        source.write_text("changed synthetic source", encoding="utf-8")
        stale = tools.invoke(
            "verify_research_citations",
            {
                "synthetic": True,
                "task_id": brief["task_id"],
                "citation_ids": [citations[-1]],
            },
            demo,
        )
        history_after_change = tools.invoke("search_research_history", {"synthetic": True}, demo)
    finally:
        source.write_bytes(original)

    assert stale["checks"][0]["status"] != "VERIFIED"
    assert history_after_change["tasks"] == []
    rows = audit.read_log()
    assert len(rows) == 5
    assert all(set(row) == {"seq", "previous", "digest", "at", "tool", "code", "ms", "synthetic"} for row in rows)


def test_ephemeral_synthetic_brief_verifies_without_persistent_write(monkeypatch, tmp_path):
    configure_local_store(monkeypatch, tmp_path)
    brief = tools.invoke(
        "generate_research_brief",
        {"synthetic": True, "save": False, "research_objective": "Compare fictional statements"},
        frozenset({"demo"}),
    )
    citations = [row["citation_id"] for row in brief["observations"] + brief["calculations"]]
    assert brief["ephemeral"] is True and brief["task_id"]
    assert not (tmp_path / "tasks").exists()
    verified = tools.invoke(
        "verify_research_citations",
        {"synthetic": True, "task_id": brief["task_id"], "citation_ids": citations},
        frozenset({"demo"}),
    )
    assert verified["status"] == "OK"
    assert len(verified["checks"]) == 63
    assert all(row["status"] == "VERIFIED" for row in verified["checks"])
    assert not (tmp_path / "tasks").exists()
    repeated = tools.invoke(
        "verify_research_citations",
        {"synthetic": True, "task_id": brief["task_id"], "citation_ids": citations[:1]},
        frozenset({"demo"}),
    )
    assert repeated["code"] == "FORBIDDEN"


def test_ephemeral_context_rejects_fabricated_cross_context_and_stale_citations(monkeypatch, tmp_path):
    fixtures = configure_local_store(monkeypatch, tmp_path)
    first = tools.invoke(
        "generate_research_brief",
        {"synthetic": True, "research_objective": "First ephemeral brief"},
        frozenset({"demo"}),
    )
    tools.invoke(
        "generate_research_brief",
        {"synthetic": True, "research_objective": "Second ephemeral brief"},
        frozenset({"demo"}),
    )
    cross = tools.invoke(
        "verify_research_citations",
        {
            "synthetic": True,
            "task_id": first["task_id"],
            "citation_ids": ["DEMO-FY-2025/revenue"],
        },
        frozenset({"demo"}),
    )
    assert cross["code"] == "FORBIDDEN"

    forged = tools.invoke(
        "generate_research_brief",
        {"synthetic": True, "research_objective": "Forged citation check"},
        frozenset({"demo"}),
    )
    invalid = tools.invoke(
        "verify_research_citations",
        {
            "synthetic": True,
            "task_id": forged["task_id"],
            "citation_ids": ["DEMO-FY-2025/revenue", "DEMO-FY-2025/not_a_field"],
        },
        frozenset({"demo"}),
    )
    assert [row["status"] for row in invalid["checks"]] == ["VERIFIED", "INVALID"]

    stale = tools.invoke(
        "generate_research_brief",
        {"synthetic": True, "research_objective": "Stale source check"},
        frozenset({"demo"}),
    )
    source = fixtures / "fictional2025.txt"
    original = source.read_bytes()
    try:
        source.write_text("modified fixture", encoding="utf-8")
        rejected = tools.invoke(
            "verify_research_citations",
            {
                "synthetic": True,
                "task_id": stale["task_id"],
                "citation_ids": ["DEMO-FY-2025/revenue"],
            },
            frozenset({"demo"}),
        )
    finally:
        source.write_bytes(original)
    assert rejected["checks"][0]["status"] == "INVALID"


def test_request_size_limit_and_audit_integrity_failure(monkeypatch, tmp_path):
    configure_local_store(monkeypatch, tmp_path)

    result = tools.invoke("generate_research_brief", {"research_objective": "x" * 20_000})

    assert result["code"] == "LIMIT_EXCEEDED"
    audit_path = audit.STORE / "events.json"
    rows = json.loads(audit_path.read_text(encoding="utf-8"))
    rows[0]["ms"] += 1
    audit_path.write_text(json.dumps(rows, separators=(",", ":")), encoding="utf-8")
    try:
        audit.read_log()
    except ValueError as exc:
        assert "integrity" in str(exc).lower()
    else:
        raise AssertionError("Tampered audit chain should not be accepted")
