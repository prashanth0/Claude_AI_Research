from dataclasses import replace

import pytest

from app import validation_lab
from app.experiment_ledger import ExperimentLedger
from app.research_agent import AgentTaskStore


def result():
    return validation_lab.evaluate_fixture("positive")


def test_append_only_ledger_preserves_inconclusive_and_failure(tmp_path):
    ledger = ExperimentLedger(tmp_path / "ledger")
    frozen = validation_lab.contract()
    positive = ledger.record(
        frozen,
        result(),
        evaluation_period={"start": "2020-01-01", "end": "2021-12-31"},
        assumptions=["Synthetic fixed seed", "Daily non-overlapping outcomes"],
        limitations=["No real market evidence"],
        reproducibility={"fixture": "positive", "seed": 601},
    )
    assert positive["classification"] == "SYNTHETIC_ONLY"
    assert positive["experiment_id"] == positive["experiment_id"].lower()
    assert ledger.history(frozen.spec.hypothesis_id) == [positive]

    inconclusive = replace(frozen.spec, research_horizon=3)
    other = validation_lab.FrozenSpec.freeze(inconclusive)
    inconclusive_result = validation_lab.evaluate_fixture("small")
    inconclusive_result["specification_fingerprint"] = other.fingerprint
    second = ledger.record(
        other,
        inconclusive_result,
        evaluation_period={"start": "2020-01-01", "end": "2020-02-29"},
        assumptions=["Fixed seed"],
        limitations=["Insufficient observations"],
        reproducibility={"fixture": "small", "seed": 601},
    )
    assert second["result_status"] == "INCONCLUSIVE"
    assert len(ledger.read()) == 2
    with pytest.raises(ValueError, match="Duplicate"):
        ledger.record(
            frozen,
            result(),
            evaluation_period={"start": "2020-01-01", "end": "2021-12-31"},
            assumptions=["Synthetic fixed seed", "Daily non-overlapping outcomes"],
            limitations=["No real market evidence"],
            reproducibility={"fixture": "positive", "seed": 601},
        )


def test_ledger_rejects_tampered_result_and_integrity_changes(tmp_path):
    ledger = ExperimentLedger(tmp_path / "ledger")
    frozen = validation_lab.contract()
    wrong = dict(result(), classification="ADMITTED")
    with pytest.raises(ValueError, match="does not match"):
        ledger.record(
            frozen,
            wrong,
            evaluation_period={"start": "2020", "end": "2021"},
            assumptions=["Synthetic"],
            limitations=[],
            reproducibility={},
        )
    ledger.record(
        frozen,
        result(),
        evaluation_period={"start": "2020", "end": "2021"},
        assumptions=["Synthetic"],
        limitations=["Synthetic only"],
        reproducibility={"fixture": "positive"},
    )
    import json

    payload = json.loads(ledger.path.read_text())
    payload[0]["experiment"]["result_status"] = "NOT_SUPPORTED"
    ledger.path.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="integrity"):
        ledger.read()


def test_cross_report_exposes_readiness_without_enabling_evaluation():
    from app import cross_lab

    report = cross_lab.lookup("CROSS_Cash_5_full_Discover")
    assert report["validation_status"] == "EVIDENCE_UNAVAILABLE"
    assert report["genuine_evaluation"] == "DISABLED"
    assert report["experiment_history"] == []
    assert report["validation_framework"]["status"] == "VERIFIED_SYNTHETIC_ONLY"
    assert len(report["validation_framework"]["fixtures"]) == 14
    assert all(item["status"] in {"PROPOSAL_ONLY"} for item in
               [hypothesis["validation"] for hypothesis in report["hypotheses"]])


def test_agent_checkpoint_retries_transient_windows_replacement(tmp_path, monkeypatch):
    from app import research_agent

    base = AgentTaskStore(tmp_path / "tasks")
    task = research_agent.AgentTask(
        task_id="11111111-1111-4111-8111-111111111111",
        status="PENDING",
        objective="Verify checkpoint persistence.",
        instrument="RELIANCE-EQ",
        market="NSE",
        exchange="NSE",
        requested_domains=["fundamental_analysis"],
        evidence_mode="SYNTHETIC_DEMO",
        execution_mode="DETERMINISTIC_LOCAL",
        model_provider="deterministic_fixture",
        model_name="offline-fixture",
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )
    original = type(base.path if hasattr(base, "path") else tmp_path).replace
    calls = 0

    def replace(path, target):
        nonlocal calls
        calls += 1
        if calls < 3:
            error = OSError("sharing")
            error.winerror = 32
            raise error
        return original(path, target)

    monkeypatch.setattr(type(tmp_path), "replace", replace)
    base.save(task)
    assert calls == 3
    assert base.get(task.task_id).task_id == task.task_id
