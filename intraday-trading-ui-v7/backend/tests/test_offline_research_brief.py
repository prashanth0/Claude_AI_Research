import csv
import hashlib
import json
import socket
import sys
import urllib.request
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import main, offline_research


CATALOG_FIELDS = [
    "evidence_id",
    "source_collection",
    "left_relative_path",
    "right_relative_path",
    "instrument",
    "evidence_eligibility_status",
    "left_sha256",
    "right_sha256",
    "left_date_min",
    "left_date_max",
    "right_date_min",
    "right_date_max",
    "limitation",
    "usage_status",
]


def _catalog_row(
    evidence_id,
    collection,
    instrument,
    status,
    *,
    left_path="RELIANCE.csv",
    right_path="",
    left_hash="",
    right_hash="",
    usage_status=None,
):
    return {
        "evidence_id": evidence_id,
        "source_collection": collection,
        "left_relative_path": left_path,
        "right_relative_path": right_path,
        "instrument": instrument,
        "evidence_eligibility_status": status,
        "left_sha256": left_hash,
        "right_sha256": right_hash,
        "left_date_min": "2020-01-01",
        "left_date_max": "2020-12-31",
        "right_date_min": "2020-01-01" if right_path else "",
        "right_date_max": "2020-12-31" if right_path else "",
        "limitation": "Test-only evidence catalog metadata.",
        "usage_status": usage_status or status,
    }


def _write_catalog(path, rows):
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=CATALOG_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return path


@pytest.fixture
def offline_client(tmp_path, monkeypatch):
    monkeypatch.setattr(offline_research, "TASK_STORE_PATH", tmp_path / "tasks")
    return TestClient(main.app)


def _payload(**overrides):
    payload = {
        "instrument": "RELIANCE-EQ",
        "market": "NSE",
        "research_objective": "Summarize locally documented evidence.",
        "requested_domains": [
            "technical_analysis",
            "fundamental_analysis",
            "previous_research_findings",
        ],
    }
    return {**payload, **overrides}


def test_valid_request_is_offline_persisted_and_cites_catalog_metadata(
    offline_client, tmp_path, monkeypatch
):
    catalog = _write_catalog(
        tmp_path / "catalog.csv",
        [
            _catalog_row(
                "AILAB-RELIANCE",
                "AI_LAB_V10EXPAND_DATA_PAIR",
                "RELIANCE",
                "CONFLICTING",
                right_path="RELIANCE.csv",
                left_hash="a" * 64,
                right_hash="b" * 64,
            ),
            _catalog_row(
                "V35-RELIANCE-2026-10-06",
                "V35_RAW_OOS",
                "RELIANCE-EQ",
                "UNVERIFIED",
                left_path="RELIANCE-EQ/2026-10-06.csv",
                left_hash="c" * 64,
            ),
        ],
    )
    monkeypatch.setattr(offline_research, "EVIDENCE_CATALOG_PATH", catalog)
    before_hash = hashlib.sha256(catalog.read_bytes()).hexdigest()

    response = offline_client.post("/api/research-brief", json=_payload())

    assert response.status_code == 200
    result = response.json()
    assert result["execution_mode"] == "OFFLINE_LOCAL_ONLY"
    assert result["status"] == "COMPLETED"
    assert result["evidence_availability"] == {"CONFLICTING": 2, "UNVERIFIED": 1}
    assert result["research_findings"] == []
    assert result["draft_hypotheses"] == []
    assert len(result["contradictory_evidence"]) == 2
    assert all(source["reference_role"] == "ELIGIBILITY_CATALOG" for source in result["data_provenance"])
    assert all(source["evidence_fingerprint"] for source in result["data_provenance"])
    domains = {item["domain"]: item for item in result["brief"]["domains"]}
    assert len(domains["technical_analysis"]["evidence_reference_ids"]) == 3
    assert domains["fundamental_analysis"]["evidence_reference_ids"] == []
    assert domains["previous_research_findings"]["evidence_reference_ids"] == []

    saved = offline_client.get(f"/api/research-brief/tasks/{result['task_id']}")
    assert saved.status_code == 200
    assert saved.json() == result
    assert hashlib.sha256(catalog.read_bytes()).hexdigest() == before_hash


def test_unknown_instrument_and_unknown_domain_are_rejected(offline_client):
    unknown_instrument = offline_client.post(
        "/api/research-brief", json=_payload(instrument="UNKNOWN-EQ")
    )
    unknown_domain = offline_client.post(
        "/api/research-brief",
        json=_payload(requested_domains=["invented_domain"]),
    )

    assert unknown_instrument.status_code == 422
    assert unknown_domain.status_code == 422


def test_missing_evidence_and_unsupported_domains_are_explicit(
    offline_client, tmp_path, monkeypatch
):
    catalog = _write_catalog(tmp_path / "empty-catalog.csv", [])
    monkeypatch.setattr(offline_research, "EVIDENCE_CATALOG_PATH", catalog)

    response = offline_client.post("/api/research-brief", json=_payload())

    assert response.status_code == 200
    result = response.json()
    domains = {item["domain"]: item for item in result["brief"]["domains"]}
    assert result["data_provenance"] == []
    assert domains["technical_analysis"]["status"] == "INSUFFICIENT_EVIDENCE"
    assert domains["fundamental_analysis"]["status"] == "UNAVAILABLE"
    assert domains["previous_research_findings"]["status"] == "UNAVAILABLE"
    assert result["research_findings"] == []
    assert any("No matching local evidence" in item for item in result["missing_information"])


def test_unverified_evidence_cannot_become_a_finding(
    offline_client, tmp_path, monkeypatch
):
    catalog = _write_catalog(
        tmp_path / "unverified.csv",
        [
            _catalog_row(
                "V35-RELIANCE",
                "V35_RAW_OOS",
                "RELIANCE-EQ",
                "UNVERIFIED",
                left_path="RELIANCE-EQ/2026-10-06.csv",
                left_hash="d" * 64,
            )
        ],
    )
    monkeypatch.setattr(offline_research, "EVIDENCE_CATALOG_PATH", catalog)

    result = offline_client.post("/api/research-brief", json=_payload()).json()

    assert result["data_provenance"][0]["verification_status"] == "UNVERIFIED"
    assert result["research_findings"] == []
    assert result["brief"]["domains"][0]["status"] == "INSUFFICIENT_EVIDENCE"


def test_verified_label_is_downgraded_without_usage_approval_or_fingerprint(
    offline_client, tmp_path, monkeypatch
):
    catalog = _write_catalog(
        tmp_path / "inconsistent-eligibility.csv",
        [
            _catalog_row(
                "UNAPPROVED-RELIANCE",
                "V35_RAW_OOS",
                "RELIANCE-EQ",
                "VERIFIED_AND_PERMITTED",
                usage_status="USAGE_NOT_APPROVED",
            ),
            _catalog_row(
                "NO-HASH-RELIANCE",
                "V35_RAW_OOS",
                "RELIANCE-EQ",
                "VERIFIED_AND_PERMITTED",
                left_hash="",
                usage_status="VERIFIED_AND_PERMITTED",
            ),
        ],
    )
    monkeypatch.setattr(offline_research, "EVIDENCE_CATALOG_PATH", catalog)

    result = offline_client.post("/api/research-brief", json=_payload()).json()

    statuses = {item["source_identifier"]: item["verification_status"] for item in result["data_provenance"]}
    assert statuses == {
        "NO-HASH-RELIANCE:raw": "UNVERIFIED",
        "UNAPPROVED-RELIANCE:raw": "USAGE_NOT_APPROVED",
    }
    no_hash = next(
        item
        for item in result["data_provenance"]
        if item["source_identifier"] == "NO-HASH-RELIANCE:raw"
    )
    assert any("fingerprint is missing" in item for item in no_hash["known_limitations"])
    assert result["research_findings"] == []


def test_synthetic_evidence_is_labelled_and_never_reported_as_historical(
    offline_client, tmp_path, monkeypatch
):
    catalog = _write_catalog(
        tmp_path / "synthetic.csv",
        [
            _catalog_row(
                "FIXTURE-RELIANCE",
                "V35_RAW_OOS",
                "RELIANCE-EQ",
                "SYNTHETIC",
                left_path="synthetic-fixtures/RELIANCE.csv",
                left_hash="e" * 64,
                usage_status="SYNTHETIC",
            )
        ],
    )
    monkeypatch.setattr(offline_research, "EVIDENCE_CATALOG_PATH", catalog)

    result = offline_client.post("/api/research-brief", json=_payload()).json()

    assert result["data_provenance"][0]["verification_status"] == "SYNTHETIC"
    assert result["brief"]["domains"][0]["status"] == "SYNTHETIC_ONLY"
    assert result["research_findings"] == []
    assert any("synthetic" in item.lower() for item in result["limitations"])


def test_brief_is_deterministic_and_finding_schema_requires_citations(
    tmp_path, monkeypatch
):
    catalog = _write_catalog(
        tmp_path / "stable.csv",
        [
            _catalog_row(
                "AILAB-RELIANCE",
                "AI_LAB_V10EXPAND_DATA_PAIR",
                "RELIANCE",
                "CONFLICTING",
                right_path="RELIANCE.csv",
                left_hash="f" * 64,
                right_hash="0" * 64,
            )
        ],
    )
    monkeypatch.setattr(offline_research, "EVIDENCE_CATALOG_PATH", catalog)
    request = offline_research.ResearchRequest(**_payload())

    first = offline_research.build_research_brief(request).model_dump(mode="json")
    second = offline_research.build_research_brief(request).model_dump(mode="json")

    assert first == second
    with pytest.raises(ValidationError):
        offline_research.ResearchFinding(
            classification="OBSERVED_FACT",
            statement="An uncited factual statement.",
            citation_ids=[],
        )


def test_catalog_and_task_store_errors_are_reported(offline_client, tmp_path, monkeypatch):
    monkeypatch.setattr(
        offline_research, "EVIDENCE_CATALOG_PATH", tmp_path / "missing.csv"
    )
    missing_catalog = offline_client.post("/api/research-brief", json=_payload())
    assert missing_catalog.status_code == 503
    assert "catalog is unavailable" in missing_catalog.json()["detail"]

    catalog = _write_catalog(tmp_path / "valid.csv", [])
    monkeypatch.setattr(offline_research, "EVIDENCE_CATALOG_PATH", catalog)
    task_root_file = tmp_path / "not-a-directory"
    task_root_file.write_text("block task storage", encoding="utf-8")
    monkeypatch.setattr(offline_research, "TASK_STORE_PATH", task_root_file)
    store_error = offline_client.post("/api/research-brief", json=_payload())
    assert store_error.status_code == 503
    assert "could not be persisted" in store_error.json()["detail"]


def test_offline_request_calls_no_network_evaluation_or_registry_mutation(
    offline_client, tmp_path, monkeypatch
):
    catalog = _write_catalog(tmp_path / "catalog.csv", [])
    monkeypatch.setattr(offline_research, "EVIDENCE_CATALOG_PATH", catalog)

    def prohibited(*_args, **_kwargs):
        pytest.fail("A prohibited network, evaluation, or registry operation was called.")

    monkeypatch.setattr(socket, "create_connection", prohibited)
    monkeypatch.setattr(urllib.request, "urlopen", prohibited)
    for name in (
        "worker",
        "run_existing_v35_evaluator",
        "freeze_parallel_candidate",
        "save_parallel_baseline",
        "append_baseline_resolution_decision",
    ):
        monkeypatch.setattr(main, name, prohibited)

    response = offline_client.post("/api/research-brief", json=_payload())

    assert response.status_code == 200
    assert response.json()["execution_mode"] == "OFFLINE_LOCAL_ONLY"


def test_offline_ai_status_does_not_read_credential_environment(monkeypatch):
    original_getenv = main.os.getenv

    def credential_guard(name, default=None):
        if name in {"GEMINI_API_KEY", "OPENAI_API_KEY", "AI_MODEL", "AI_FALLBACK_MODELS"}:
            pytest.fail(f"Offline mode inspected credential-related variable {name}.")
        return original_getenv(name, default)

    monkeypatch.setenv("INTRADAY_OFFLINE_MODE", "1")
    monkeypatch.setattr(main.os, "getenv", credential_guard)

    status = main.ai_status()

    assert status["configured"] is False
    assert status["execution_mode"] == "OFFLINE_LOCAL_ONLY"
    assert status["has_gemini_key"] is False
    assert status["has_openai_key"] is False
