import importlib.util
import hashlib
import json
import os
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

MODULE = Path(__file__).parents[1] / "backend" / "app" / "main.py"
spec = importlib.util.spec_from_file_location("v7_baseline_prevention_test", MODULE)
main = importlib.util.module_from_spec(spec)
spec.loader.exec_module(main)


def _rule(threshold=1.2, operator=">=", feature="rvol_20"):
    return {
        "base_v35": True,
        "additional": [{"feature": feature, "op": operator, "value": threshold}],
    }


def _record(baseline_id, rule_spec):
    return {
        "baseline_id": baseline_id,
        "name": baseline_id,
        "rule_spec": rule_spec,
    }


def _candidate(rule_spec, title="Same displayed name", hypothesis="Same hypothesis"):
    return {"title": title, "hypothesis": hypothesis, "rule_spec": rule_spec}


def _isolated_registry(monkeypatch, tmp_path):
    root = tmp_path / "parallel_baselines"
    root.mkdir()
    monkeypatch.setattr(main, "PARALLEL_ROOT", root)
    candidate_root = tmp_path / "candidate_hypotheses"
    candidate_root.mkdir()
    monkeypatch.setattr(main, "CANDIDATE_ROOT", candidate_root)
    return root


def test_rule_identity_normalizes_dict_order_condition_order_and_numeric_format():
    first = {
        "base_v35": True,
        "additional": [
            {"feature": "rvol_20", "op": ">=", "value": 1.2},
            {"feature": "momentum_5m", "op": ">", "value": 0.0},
        ],
        "evaluation": {"forward_minutes": 5, "cost": 0.001},
    }
    equivalent = {
        "evaluation": {"cost": 0.001, "forward_minutes": 5},
        "additional": [
            {"value": "0.000", "op": ">", "feature": "momentum_5m"},
            {"value": "1.200", "feature": "rvol_20", "op": ">="},
        ],
        "base_v35": True,
    }

    assert main._canonical_rule_signature(first) == main._canonical_rule_signature(equivalent)


def test_rule_identity_preserves_repeated_explicit_conditions():
    condition = {"feature": "return_1m", "op": ">=", "value": 0}
    single = {"base_v35": True, "additional": [condition]}
    repeated = {"base_v35": True, "additional": [condition, condition]}

    assert len(main._canonical_rule_spec(repeated)["additional"]) == 2
    assert main._canonical_rule_signature(single) != main._canonical_rule_signature(repeated)


@pytest.mark.parametrize("threshold", [0, -2])
def test_rule_identity_preserves_explicit_nonpositive_return_condition(threshold):
    without_condition = {"base_v35": True, "additional": []}
    with_condition = {
        "base_v35": True,
        "additional": [{"feature": "return_1m", "op": ">=", "value": threshold}],
    }

    assert main._canonical_rule_spec(without_condition) != main._canonical_rule_spec(with_condition)
    assert main._canonical_rule_signature(without_condition) != main._canonical_rule_signature(
        with_condition
    )


def test_nan_return_passes_v35_gate_but_explicit_condition_rejects_it():
    return_1m = float("nan")
    rule = {
        "base_v35": True,
        "additional": [{"feature": "return_1m", "op": ">=", "value": 0}],
    }

    assert not (return_1m is None or return_1m <= 0)
    assert not main._apply_additional(rule, {"return_1m": return_1m})


def test_rule_validation_rejects_unsupported_not_equal_operator():
    rule_spec = {
        "base_v35": True,
        "additional": [{"feature": "rvol_20", "op": "!=", "value": 1.2}],
    }

    assert main._candidate_rule_error(rule_spec) == "unsupported operator in condition 1: !="


def test_rule_validation_handles_overflowing_numeric_threshold(monkeypatch):
    class OverflowingThreshold:
        def __float__(self):
            raise OverflowError("threshold is too large")

    monkeypatch.setattr(main, "_normalize_condition", lambda condition: condition)
    rule_spec = {
        "base_v35": True,
        "additional": [{"feature": "rvol_20", "op": ">=", "value": OverflowingThreshold()}],
    }

    assert main._candidate_rule_error(rule_spec) == "condition 1 value must be numeric"


@pytest.mark.parametrize(
    "changed",
    [
        {"additional": [{"feature": "rvol_20", "op": ">=", "value": 1.3}]},
        {"additional": [{"feature": "rvol_20", "op": ">", "value": 1.2}]},
        {"additional": [{"feature": "momentum_5m", "op": ">=", "value": 1.2}]},
        {"time_window": {"start": "11:30", "end": "15:00"}},
        {"feature_definition": {"rvol_20": "rolling_20"}},
        {"evaluation": {"forward_minutes": 10}},
        {"universe": ["NSE:ABC"]},
    ],
)
def test_rule_identity_preserves_meaningful_threshold_operator_and_settings(changed):
    original = {
        "base_v35": True,
        "additional": [{"feature": "rvol_20", "op": ">=", "value": 1.2}],
        "time_window": {"start": "12:00", "end": "15:00"},
        "feature_definition": {"rvol_20": "volume_ratio"},
        "evaluation": {"forward_minutes": 5},
        "universe": ["NSE:XYZ"],
    }
    changed_spec = {**original, **changed}

    assert main._canonical_rule_signature(original) != main._canonical_rule_signature(changed_spec)


@pytest.mark.parametrize(
    "rule_spec",
    [
        None,
        {},
        {"base_v35": True},
        {"base_v35": True, "additional": {}},
        {"base_v35": True, "additional": [{"feature": "rvol_20", "value": 1.2}]},
        {"base_v35": True, "additional": [{"feature": "unknown", "op": ">=", "value": 1.2}]},
        {"base_v35": True, "additional": [{"feature": "rvol_20", "op": ">=", "value": float("nan")}]},
    ],
)
def test_registration_rejects_missing_malformed_or_incomplete_rule_specs(
    monkeypatch, tmp_path, rule_spec
):
    root = _isolated_registry(monkeypatch, tmp_path)

    with pytest.raises(main.BaselineRegistrationError) as raised:
        main.save_parallel_baseline(_record("BAD-RULE", rule_spec))

    assert raised.value.status_code == 422
    assert raised.value.detail["code"] == "INVALID_RULE_SPEC"
    assert list(root.glob("*.json")) == []


def test_registration_revalidates_rule_inside_registry_lock(monkeypatch, tmp_path):
    root = _isolated_registry(monkeypatch, tmp_path)
    record = _record("LOCKED-REVALIDATION", _rule())
    original_lock = main._baseline_registry_lock

    @contextmanager
    def mutate_rule_while_locked():
        with original_lock():
            record["rule_spec"] = None
            yield

    monkeypatch.setattr(main, "_baseline_registry_lock", mutate_rule_while_locked)

    with pytest.raises(main.BaselineRegistrationError) as raised:
        main.save_parallel_baseline(record)

    assert raised.value.status_code == 422
    assert raised.value.detail["code"] == "INVALID_RULE_SPEC"
    assert not (root / "LOCKED-REVALIDATION.json").exists()


def test_persistence_layer_rejects_normalized_duplicate_without_overwriting(tmp_path, monkeypatch):
    root = _isolated_registry(monkeypatch, tmp_path)
    first = main.save_parallel_baseline(_record("BASE-A", _rule()))
    original_bytes = (root / "BASE-A.json").read_bytes()

    equivalent = {
        "base_v35": True,
        "additional": [{"value": "1.200", "op": ">=", "feature": "rvol_20"}],
    }
    with pytest.raises(main.BaselineRegistrationError) as raised:
        main.save_parallel_baseline(_record("BASE-B", equivalent))

    assert raised.value.status_code == 409
    assert raised.value.detail["code"] == "DUPLICATE_BASELINE"
    assert raised.value.detail["existing_baseline_id"] == first["baseline_id"]
    assert raised.value.detail["canonical_baseline_id"] == first["baseline_id"]
    assert raised.value.detail["existing_baseline_path"] == str(root / "BASE-A.json")
    assert (root / "BASE-A.json").read_bytes() == original_bytes
    assert not (root / "BASE-B.json").exists()


def test_freeze_preview_reports_full_rule_identity_and_source(tmp_path, monkeypatch):
    root = _isolated_registry(monkeypatch, tmp_path)
    candidate = _candidate({
        "base_v35": True,
        "additional": [
            {"feature": "rvol_20", "op": ">=", "value": 1.2},
            {"feature": "momentum_5m", "op": ">", "value": 0},
        ],
        "time_window": {"start": "12:00", "end": "15:00"},
        "market_regime": {"market_strong": True},
        "market_breadth": {"positive_fraction": 0.5},
        "evaluation": {"forward_minutes": 5},
    })
    candidate["candidate_id"] = "CANDIDATE-PREVIEW"

    response = TestClient(main.app).post(
        "/api/parallel/freeze/preview",
        json={"candidate": candidate},
    )

    assert response.status_code == 200
    report = response.json()
    assert report["candidate_id"] == "CANDIDATE-PREVIEW"
    assert report["source"] == "candidate"
    assert report["rule_spec"] == candidate["rule_spec"]
    assert report["canonical_rule_identity"] == main._canonical_rule_signature(
        candidate["rule_spec"]
    )
    assert report["existing_baseline_count_checked"] == 1
    assert report["decision"] == "UNIQUE_RULE_ELIGIBLE"
    assert report["rule_components"]["base_rule_reference"] == "V3.5"
    assert report["rule_components"]["time_window"] == {
        "start": "12:00",
        "end": "15:00",
    }
    assert len(report["rule_components"]["stock_level_conditions"]) == 2
    assert "evaluation settings" in report["plain_english_rule"].lower()
    assert list(root.glob("*.json")) == []


def test_freeze_preview_matches_the_v35_base_representation(tmp_path, monkeypatch):
    root = _isolated_registry(monkeypatch, tmp_path)
    candidate_rule = {"base_v35": True, "additional": []}

    report = main.baseline_pre_creation_report(candidate_rule)

    assert report["decision"] == "DUPLICATE_REJECTED"
    assert report["matching_baseline_ids"] == ["V3.5"]
    assert report["canonical_baseline_id"] == "V3.5"
    assert list(root.glob("*.json")) == []


def test_freeze_preview_reports_all_duplicate_matches_and_blocks_registration(
    tmp_path, monkeypatch
):
    root = _isolated_registry(monkeypatch, tmp_path)
    equivalent = {
        "additional": [{"value": "1.200", "op": ">=", "feature": "rvol_20"}],
        "base_v35": True,
    }
    for baseline_id in ("HISTORICAL-Z", "HISTORICAL-A"):
        (root / f"{baseline_id}.json").write_text(
            json.dumps(_record(baseline_id, equivalent)), encoding="utf-8"
        )

    report = main.baseline_pre_creation_report(_rule())
    with pytest.raises(main.BaselineRegistrationError) as raised:
        main.save_parallel_baseline(_record("NEW-DUPLICATE", _rule()))

    assert report["decision"] == "DUPLICATE_REJECTED"
    assert report["matching_baseline_ids"] == ["HISTORICAL-A", "HISTORICAL-Z"]
    assert report["canonical_baseline_id"] is None
    assert raised.value.status_code == 409
    assert raised.value.detail["code"] == "DUPLICATE_BASELINE"
    assert raised.value.detail["matching_baseline_ids"] == [
        "HISTORICAL-A",
        "HISTORICAL-Z",
    ]
    assert raised.value.detail["canonical_baseline_id"] is None
    assert not (root / "NEW-DUPLICATE.json").exists()


def test_preview_does_not_claim_canonical_record_when_registry_is_incomplete(
    tmp_path, monkeypatch
):
    root = _isolated_registry(monkeypatch, tmp_path)
    main.save_parallel_baseline(_record("KNOWN-MATCH", _rule()))
    (root / "UNKNOWN-RULE.json").write_text(
        json.dumps({"baseline_id": "UNKNOWN-RULE"}), encoding="utf-8"
    )

    report = main.baseline_pre_creation_report(_rule())

    assert report["decision"] == "DUPLICATE_REJECTED"
    assert report["matching_baseline_ids"] == ["KNOWN-MATCH"]
    assert report["canonical_baseline_id"] is None
    assert report["uncomparable_records"][0]["baseline_id"] == "UNKNOWN-RULE"


@pytest.mark.parametrize(
    "existing_content",
    [
        {"baseline_id": "MISSING-RULE"},
        {"baseline_id": "MALFORMED-RULE", "rule_spec": {"base_v35": True}},
    ],
)
def test_uncomparable_existing_rules_prevent_unique_claim_and_registration(
    tmp_path, monkeypatch, existing_content
):
    root = _isolated_registry(monkeypatch, tmp_path)
    baseline_id = existing_content["baseline_id"]
    (root / f"{baseline_id}.json").write_text(
        json.dumps(existing_content), encoding="utf-8"
    )

    report = main.baseline_pre_creation_report(_rule())

    assert report["decision"] == "COMPARISON_INCOMPLETE"
    assert [item["baseline_id"] for item in report["uncomparable_records"]] == [
        baseline_id
    ]
    with pytest.raises(main.BaselineRegistrationError) as raised:
        main.save_parallel_baseline(_record("NEW-UNCERTAIN", _rule()))

    assert raised.value.status_code == 409
    assert raised.value.detail["code"] == "BASELINE_COMPARISON_INCOMPLETE"
    assert not (root / "NEW-UNCERTAIN.json").exists()


def test_invalid_preview_returns_incomplete_report_with_validation_reason(
    tmp_path, monkeypatch
):
    _isolated_registry(monkeypatch, tmp_path)

    response = TestClient(main.app).post(
        "/api/parallel/freeze/preview",
        json={"candidate": {"candidate_id": "INVALID", "rule_spec": None}},
    )

    assert response.status_code == 200
    report = response.json()
    assert report["decision"] == "COMPARISON_INCOMPLETE"
    assert report["comparison_error"] == "rule_spec must be an object"


def test_same_name_or_hypothesis_with_different_rules_remains_distinct(tmp_path, monkeypatch):
    root = _isolated_registry(monkeypatch, tmp_path)
    client = TestClient(main.app)

    first = client.post(
        "/api/parallel/freeze",
        json={"candidate": _candidate(_rule(1.2))},
    )
    second = client.post(
        "/api/parallel/freeze",
        json={"candidate": _candidate(_rule(1.5))},
    )

    assert first.status_code == 200
    assert second.status_code == 200
    assert len(list(root.glob("*.json"))) == 2


def test_freeze_marks_only_the_matching_candidate_id(tmp_path, monkeypatch):
    _isolated_registry(monkeypatch, tmp_path)
    candidate_root = main.CANDIDATE_ROOT
    for candidate_id in ("CANDIDATE-A", "CANDIDATE-B"):
        (candidate_root / f"{candidate_id}.json").write_text(
            json.dumps({
                "candidate_id": candidate_id,
                "title": "Shared title",
                "status": "PROPOSED",
            }),
            encoding="utf-8",
        )
    candidate = _candidate(_rule(1.6), title="Shared title")
    candidate["candidate_id"] = "CANDIDATE-A"

    response = TestClient(main.app).post(
        "/api/parallel/freeze",
        json={"candidate": candidate},
    )

    assert response.status_code == 200
    first = json.loads((candidate_root / "CANDIDATE-A.json").read_text(encoding="utf-8"))
    second = json.loads((candidate_root / "CANDIDATE-B.json").read_text(encoding="utf-8"))
    assert first["status"] == "FROZEN"
    assert second["status"] == "PROPOSED"


def test_duplicate_freeze_api_response_is_structured_and_repeatable(tmp_path, monkeypatch):
    root = _isolated_registry(monkeypatch, tmp_path)
    client = TestClient(main.app)
    payload = {"candidate": _candidate(_rule())}

    first = client.post("/api/parallel/freeze", json=payload)
    repeated = client.post("/api/parallel/freeze", json=payload)

    assert first.status_code == 200
    assert repeated.status_code == 409
    detail = repeated.json()["detail"]
    assert detail["code"] == "DUPLICATE_BASELINE"
    assert detail["existing_baseline_id"] == first.json()["baseline_id"]
    assert detail["canonical_baseline_id"] == first.json()["baseline_id"]
    assert detail["existing_baseline_path"] == str(root / f"{first.json()['baseline_id']}.json")
    assert detail["matching_baseline_ids"] == [first.json()["baseline_id"]]
    assert detail["normalized_rule_identity"]
    assert len(list(root.glob("*.json"))) == 1


@pytest.mark.parametrize("baseline_id", ["../escape", "A/B", "A\\B", ""])
def test_parallel_delete_rejects_invalid_or_traversal_ids(
    tmp_path, monkeypatch, baseline_id
):
    root = _isolated_registry(monkeypatch, tmp_path)

    with pytest.raises(main.HTTPException) as raised:
        main.parallel_delete(baseline_id)

    assert raised.value.status_code == 400
    assert list(root.glob("*.json")) == []


def test_parallel_delete_rejects_frozen_v35(tmp_path, monkeypatch):
    root = _isolated_registry(monkeypatch, tmp_path)

    with pytest.raises(main.HTTPException) as raised:
        main.parallel_delete("V3.5")

    assert raised.value.status_code == 400
    assert list(root.glob("*.json")) == []


def test_parallel_delete_serializes_with_registration_using_shared_lock(
    tmp_path, monkeypatch
):
    root = _isolated_registry(monkeypatch, tmp_path)
    main.save_parallel_baseline(_record("DELETE-ME", _rule()))
    original_lock = main._baseline_registry_lock
    original_atomic_write = main._atomic_json_write
    write_entered = threading.Event()
    release_write = threading.Event()
    delete_waiting = threading.Event()
    delete_acquired = threading.Event()
    delete_finished = threading.Event()
    errors = []

    @contextmanager
    def observed_lock():
        if threading.current_thread().name == "delete-worker":
            delete_waiting.set()
        with original_lock():
            if threading.current_thread().name == "delete-worker":
                delete_acquired.set()
            yield

    def blocking_write(path, payload):
        write_entered.set()
        if not release_write.wait(timeout=5):
            raise TimeoutError("test did not release registration write")
        original_atomic_write(path, payload)

    def register():
        try:
            main.save_parallel_baseline(_record("REGISTER-WHILE-DELETE", _rule(1.5)))
        except Exception as exc:
            errors.append(exc)

    def delete():
        try:
            main.parallel_delete("DELETE-ME")
        except Exception as exc:
            errors.append(exc)
        finally:
            delete_finished.set()

    monkeypatch.setattr(main, "_baseline_registry_lock", observed_lock)
    monkeypatch.setattr(main, "_atomic_json_write", blocking_write)
    writer = threading.Thread(target=register, name="register-worker")
    deleter = threading.Thread(target=delete, name="delete-worker")
    writer.start()
    assert write_entered.wait(timeout=5)
    deleter.start()
    assert delete_waiting.wait(timeout=5)
    assert not delete_acquired.wait(timeout=0.1)
    release_write.set()
    writer.join(timeout=5)
    deleter.join(timeout=5)

    assert not writer.is_alive()
    assert not deleter.is_alive()
    assert errors == []
    assert delete_finished.is_set()
    assert not (root / "DELETE-ME.json").exists()
    assert (root / "REGISTER-WHILE-DELETE.json").exists()


def test_propose_rejects_changes_to_frozen_v35_definition(tmp_path, monkeypatch):
    change_root = tmp_path / "agent_changes"
    change_root.mkdir()
    monkeypatch.setattr(main, "AGENT_CHANGE_ROOT", change_root)
    source_path = tmp_path / "main.py"
    source = 'FROZEN_BASELINE = {"experiment_id": "V3.5"}\n'
    source_path.write_text(source, encoding="utf-8")
    proposed = source.replace('"V3.5"', '"V3.6"', 1)
    monkeypatch.setattr(main, "__file__", str(source_path))
    monkeypatch.setattr(
        main,
        "_agent_change_target",
        lambda relative_path: (source_path, "backend/app/main.py"),
    )

    response = TestClient(main.app).post(
        "/api/ai/changes/propose",
        json={
            "path": "backend/app/main.py",
            "rationale": "test protected rule",
            "proposed_content": proposed,
        },
    )

    assert response.status_code == 400
    assert "frozen V3.5" in response.json()["detail"]
    assert list(change_root.iterdir()) == []


def test_approval_rejects_protected_v35_source_change(tmp_path, monkeypatch):
    source_path = Path(main.__file__).resolve()
    source = source_path.read_text(encoding="utf-8")
    proposed = source.replace('"experiment_id":"V3.5"', '"experiment_id":"V3.6"', 1)
    change_root = tmp_path / "agent_changes"
    change_root.mkdir()
    monkeypatch.setattr(main, "AGENT_CHANGE_ROOT", change_root)
    monkeypatch.setattr(
        main,
        "_agent_change_target",
        lambda relative_path: (source_path, "backend/app/main.py"),
    )
    monkeypatch.setattr(
        main,
        "_agent_change_proposal",
        lambda proposal_id: {
            "proposal_id": proposal_id,
            "path": "backend/app/main.py",
            "status": "PENDING_APPROVAL",
            "original_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
            "proposed_content": proposed,
        },
    )

    response = TestClient(main.app).post(
        "/api/ai/changes/CHG_20261015_AABBCCDD/approve",
        json={
            "approved": True,
            "confirmation": "APPLY CHG_20261015_AABBCCDD",
        },
    )

    assert response.status_code == 409
    assert "frozen V3.5" in response.json()["detail"]
    assert list(change_root.iterdir()) == []
    assert source_path.read_text(encoding="utf-8") == source


def test_rollback_rejects_restore_that_changes_protected_v35_source(
    tmp_path, monkeypatch
):
    source_path = Path(main.__file__).resolve()
    source = source_path.read_text(encoding="utf-8")
    protected_backup = source.replace(
        '"experiment_id":"V3.5"', '"experiment_id":"V3.6"', 1
    )
    change_root = tmp_path / "agent_changes"
    backup = change_root / "backups" / "protected-main.py.bak"
    backup.parent.mkdir(parents=True)
    backup.write_text(protected_backup, encoding="utf-8")
    monkeypatch.setattr(main, "AGENT_CHANGE_ROOT", change_root)
    monkeypatch.setattr(
        main,
        "_agent_change_target",
        lambda relative_path: (source_path, "backend/app/main.py"),
    )
    monkeypatch.setattr(
        main,
        "_agent_change_proposal",
        lambda proposal_id: {
            "proposal_id": proposal_id,
            "path": "backend/app/main.py",
            "status": "VERIFIED",
            "backup_path": "backups/protected-main.py.bak",
            "proposed_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
            "original_sha256": hashlib.sha256(protected_backup.encode("utf-8")).hexdigest(),
        },
    )

    response = TestClient(main.app).post(
        "/api/ai/changes/CHG_20261015_AABBCCDD/rollback",
        json={
            "approved": True,
            "confirmation": "ROLLBACK CHG_20261015_AABBCCDD",
        },
    )

    assert response.status_code == 409
    assert "frozen V3.5" in response.json()["detail"]
    assert source_path.read_text(encoding="utf-8") == source


def test_unrelated_approved_change_remains_permitted(tmp_path, monkeypatch):
    change_root = tmp_path / "agent_changes"
    change_root.mkdir()
    target = tmp_path / "ordinary.py"
    original = "VALUE = 1\n"
    proposed = "VALUE = 2\n"
    target.write_text(original, encoding="utf-8")
    monkeypatch.setattr(main, "AGENT_CHANGE_ROOT", change_root)
    monkeypatch.setattr(
        main,
        "_agent_change_target",
        lambda relative_path: (target, "ordinary.py"),
    )
    client = TestClient(main.app)

    proposal = client.post(
        "/api/ai/changes/propose",
        json={
            "path": "ordinary.py",
            "rationale": "unrelated source edit",
            "proposed_content": proposed,
        },
    )
    assert proposal.status_code == 200
    proposal_id = proposal.json()["proposal_id"]
    applied = client.post(
        f"/api/ai/changes/{proposal_id}/approve",
        json={"approved": True, "confirmation": f"APPLY {proposal_id}"},
    )

    assert applied.status_code == 200
    assert target.read_text(encoding="utf-8") == proposed


def test_candidate_metadata_failure_reports_saved_baseline_without_deleting_it(
    tmp_path, monkeypatch
):
    root = _isolated_registry(monkeypatch, tmp_path)
    candidate_id = "CANDIDATE-METADATA-FAIL"
    candidate_path = main.CANDIDATE_ROOT / f"{candidate_id}.json"
    candidate_path.write_text(
        json.dumps({"candidate_id": candidate_id, "status": "PROPOSED"}),
        encoding="utf-8",
    )
    original_write_text = Path.write_text

    def fail_candidate_metadata(path, *args, **kwargs):
        if path == candidate_path:
            raise OSError("simulated candidate metadata failure")
        return original_write_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", fail_candidate_metadata)
    response = TestClient(main.app).post(
        "/api/parallel/freeze",
        json={
            "candidate": {
                **_candidate(_rule(1.8)),
                "candidate_id": candidate_id,
            }
        },
    )

    assert response.status_code == 500
    detail = response.json()["detail"]
    assert detail["code"] == "BASELINE_FREEZE_PARTIAL_FAILURE"
    assert detail["baseline_saved"] is True
    assert detail["failed_stage"] == "candidate_metadata_update"
    assert (root / f"{detail['baseline_id']}.json").is_file()
    assert candidate_path.is_file()


def test_concurrent_registrations_create_only_one_baseline(tmp_path, monkeypatch):
    root = _isolated_registry(monkeypatch, tmp_path)
    records = [_record("CONCURRENT-A", _rule()), _record("CONCURRENT-B", _rule())]

    def register(record):
        try:
            return main.save_parallel_baseline(record)
        except main.BaselineRegistrationError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(register, records))

    assert sum(isinstance(result, dict) for result in results) == 1
    rejected = [result for result in results if isinstance(result, main.BaselineRegistrationError)]
    assert len(rejected) == 1
    assert rejected[0].detail["code"] == "DUPLICATE_BASELINE"
    assert len(list(root.glob("*.json"))) == 1


def test_cross_process_concurrent_registrations_share_the_registry_lock(
    tmp_path, monkeypatch
):
    root = _isolated_registry(monkeypatch, tmp_path)
    script = """
import importlib.util
import os
import sys
from pathlib import Path

root = Path(sys.argv[1])
module_path = Path(sys.argv[2])
os.environ["INTRADAY_AGENT_ROOT"] = str(root / ("agent-" + str(os.getpid())))
os.environ["INTRADAY_LAB_ROOT"] = str(root / ("lab-" + str(os.getpid())))
os.environ["INTRADAY_V35_EVALUATOR_ROOT"] = str(root / ("evaluator-" + str(os.getpid())))
spec = importlib.util.spec_from_file_location("isolated_baseline_writer", module_path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
module.PARALLEL_ROOT = root
record = {
    "baseline_id": "PROCESS-" + str(os.getpid()),
    "rule_spec": {
        "base_v35": True,
        "additional": [{"feature": "rvol_20", "op": ">=", "value": 1.2}],
    },
}
try:
    module.save_parallel_baseline(record)
except module.BaselineRegistrationError as error:
    if error.detail.get("code") == "DUPLICATE_BASELINE":
        print("DUPLICATE_BASELINE")
        sys.exit(23)
    raise
print("CREATED")
"""
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(MODULE.parents[1])
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", script, str(root), str(MODULE)],
            cwd=str(MODULE.parents[1]),
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(2)
    ]
    results = [process.communicate(timeout=120) + (process.returncode,) for process in processes]

    assert sorted(result[2] for result in results) == [0, 23]
    assert sum("DUPLICATE_BASELINE" in result[0] for result in results) == 1
    assert len(list(root.glob("*.json"))) == 1


def test_failed_atomic_persistence_leaves_no_partial_baseline_or_temp_file(
    tmp_path, monkeypatch
):
    root = _isolated_registry(monkeypatch, tmp_path)

    def fail_replace(source, destination):
        raise OSError("simulated replace failure")

    with monkeypatch.context() as failed_persistence:
        failed_persistence.setattr(main.os, "replace", fail_replace)
        with pytest.raises(main.BaselinePersistenceError) as raised:
            main.save_parallel_baseline(_record("WRITE-FAIL", _rule()))

    assert raised.value.detail["code"] == "BASELINE_PERSISTENCE_UNCERTAIN"
    assert raised.value.detail["baseline_saved"] is None
    assert raised.value.detail["failed_stage"] == "baseline_persistence"
    assert not (root / "WRITE-FAIL.json").exists()
    assert list(root.iterdir()) == [root / ".baseline-registry.lock"]
    recovered = main.save_parallel_baseline(_record("WRITE-RECOVERED", _rule()))
    assert recovered["baseline_id"] == "WRITE-RECOVERED"
    assert (root / "WRITE-RECOVERED.json").exists()


def test_duplicate_audit_is_deterministic_reports_ambiguity_and_is_read_only(
    tmp_path, monkeypatch
):
    root = _isolated_registry(monkeypatch, tmp_path)
    first_rule = _rule()
    second_rule = {
        "additional": [{"value": "1.2", "feature": "rvol_20", "op": ">="}],
        "base_v35": True,
    }
    (root / "BASE-Z.json").write_text(
        json.dumps(_record("BASE-Z", first_rule), indent=2), encoding="utf-8"
    )
    (root / "BASE-A.json").write_text(
        json.dumps(_record("BASE-A", second_rule), indent=2), encoding="utf-8"
    )
    (root / "EMPTY-EXTENSION.json").write_text(
        json.dumps(_record("EMPTY-EXTENSION", {"base_v35": True, "additional": []})),
        encoding="utf-8",
    )
    (root / "MISSING-SPEC.json").write_text(
        json.dumps({"baseline_id": "MISSING-SPEC"}), encoding="utf-8"
    )
    (root / "BROKEN.json").write_text("{", encoding="utf-8")
    before = {path.name: path.read_bytes() for path in root.iterdir()}

    client = TestClient(main.app)
    response = client.get("/api/ai/baselines/duplicate-audit")

    assert response.status_code == 200
    report = response.json()
    assert report["read_only"] is True
    assert report["records_examined"] == 6
    assert report["duplicate_group_count"] == 1
    duplicate = report["duplicate_groups"][0]
    assert duplicate["canonical_baseline_id"] == "BASE-A"
    assert duplicate["canonical_file_path"] == str(root / "BASE-A.json")
    assert duplicate["duplicate_baseline_ids"] == ["BASE-Z"]
    assert duplicate["normalized_rule_identity"]
    assert duplicate["classification"] == "NORMALIZED_RULE_EQUIVALENT_DUPLICATE"
    assert report["uncomparable_count"] == 2
    assert {item["baseline_id"] for item in report["uncomparable_records"]} == {
        "MISSING-SPEC",
        "BROKEN",
    }
    assert report["potentially_equivalent_groups"][0]["status"] == "POTENTIAL_EQUIVALENCE_UNPROVEN"
    assert report["frozen_v35"]["present"] is True
    assert report["frozen_v35"]["original_rule_definition_unchanged"] is True
    assert {path.name: path.read_bytes() for path in root.iterdir()} == before


def test_duplicate_audit_labels_identical_rule_spec_as_exact(tmp_path, monkeypatch):
    root = _isolated_registry(monkeypatch, tmp_path)
    rule_spec = _rule(1.5)
    for baseline_id in ("IDENTICAL-A", "IDENTICAL-B"):
        (root / f"{baseline_id}.json").write_text(
            json.dumps(_record(baseline_id, rule_spec), indent=2), encoding="utf-8"
        )

    group = main.baseline_duplicate_audit()["duplicate_groups"][0]

    assert group["classification"] == "EXACT_RULE_SPEC_DUPLICATE"


def test_v35_cannot_be_replaced_and_its_rule_definition_stays_unchanged(
    tmp_path, monkeypatch
):
    root = _isolated_registry(monkeypatch, tmp_path)
    original_baseline = json.dumps(main.FROZEN_BASELINE, sort_keys=True)
    original_rule = json.dumps(main.FROZEN_V35_RULE_SPEC, sort_keys=True)
    v35_fingerprint = hashlib.sha256(
        json.dumps(
            main.FROZEN_V35_RULE_SPEC,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()

    with pytest.raises(main.BaselineRegistrationError) as raised:
        main.save_parallel_baseline(_record("V3.5", _rule()))
    main.save_parallel_baseline(_record("SAFE-CANDIDATE", _rule()))
    audit = main.baseline_duplicate_audit()

    assert raised.value.detail["code"] == "FROZEN_BASELINE_PROTECTED"
    assert json.dumps(main.FROZEN_BASELINE, sort_keys=True) == original_baseline
    assert json.dumps(main.FROZEN_V35_RULE_SPEC, sort_keys=True) == original_rule
    assert v35_fingerprint == "047769e34167625b0c867b498ca136087a70ce8b93effcf82f238274d6fc9c41"
    assert audit["frozen_v35"]["original_rule_definition_unchanged"] is True
    assert not (root / "V3.5.json").exists()


def test_unrelated_proposal_and_experiment_do_not_affect_baseline_registration(
    tmp_path, monkeypatch
):
    baseline_root = _isolated_registry(monkeypatch, tmp_path)
    proposals = tmp_path / "proposals"
    experiments = tmp_path / "experiments"
    for directory in (proposals, experiments):
        directory.mkdir()
    monkeypatch.setattr(main, "V5_PROPOSALS", proposals)
    monkeypatch.setattr(main, "V5_EXPERIMENTS", experiments)
    proposal = {"proposal_id": "PROP-UNRELATED", "title": "Independent planning item"}
    experiment = {
        "experiment_id": "EXP-UNRELATED",
        "parent_experiment_id": "V3.5",
        "execution_status": "PLANNING_ONLY",
    }
    (proposals / "PROP-UNRELATED.json").write_text(json.dumps(proposal), encoding="utf-8")
    (experiments / "EXP-UNRELATED.json").write_text(json.dumps(experiment), encoding="utf-8")
    monkeypatch.setattr(
        main,
        "registry",
        lambda: {
            "experiments": [experiment],
            "results": [],
            "lineage": [],
            "counts": {"experiments": 1, "runs": 0, "lineage_edges": 0},
        },
    )
    client = TestClient(main.app)

    proposal_response = client.get("/api/proposals")
    experiment_response = client.get("/api/experiments")
    registered = main.save_parallel_baseline(_record("VALID-UNRELATED", _rule(1.7)))

    assert proposal_response.status_code == 200
    assert proposal_response.json()["proposals"][0]["proposal_id"] == "PROP-UNRELATED"
    assert experiment_response.status_code == 200
    assert experiment_response.json()["experiments"][0]["experiment_id"] == "EXP-UNRELATED"
    assert registered["baseline_id"] == "VALID-UNRELATED"
    assert len(list(baseline_root.glob("*.json"))) == 1
    assert (proposals / "PROP-UNRELATED.json").exists()
    assert (experiments / "EXP-UNRELATED.json").exists()


def test_read_api_response_shapes_remain_compatible(monkeypatch, tmp_path):
    _isolated_registry(monkeypatch, tmp_path)
    monkeypatch.setattr(main, "V5_PROPOSALS", tmp_path / "proposals")
    main.V5_PROPOSALS.mkdir()
    monkeypatch.setattr(
        main,
        "registry",
        lambda: {"experiments": [], "results": [], "lineage": [], "counts": {}},
    )
    client = TestClient(main.app)

    experiments = client.get("/api/experiments")
    proposals = client.get("/api/proposals")
    audit = client.get("/api/ai/baselines/duplicate-audit")

    assert experiments.status_code == 200
    assert {"experiments", "results", "lineage", "counts"} <= experiments.json().keys()
    assert proposals.status_code == 200
    assert {"proposals", "workspace"} <= proposals.json().keys()
    assert audit.status_code == 200
    assert {
        "status",
        "read_only",
        "baseline_count",
        "duplicate_group_count",
        "duplicate_groups",
        "baselines",
    } <= audit.json().keys()


def _resolution_decision(
    decision_id="RSL-TEST-1",
    source_id="BASELINE-A",
    representative_id="BASELINE-B",
    status="proposed",
    fingerprint=None,
):
    timestamp = "2026-10-16T12:00:00+00:00"
    return {
        "decision_id": decision_id,
        "source_baseline_id": source_id,
        "representative_baseline_id": representative_id,
        "status": status,
        "canonical_rule_fingerprint": fingerprint,
        "evidence_references": ["test-fixture"],
        "rationale": "Synthetic test decision.",
        "reviewer": "reviewer-1" if status == "approved" else None,
        "reviewed_at": timestamp if status == "approved" else None,
        "created_at": timestamp,
        "updated_at": timestamp,
        "manifest_id": "manifest-test-v1",
        "history": [
            {
                "event": status.upper(),
                "timestamp": timestamp,
                "actor": "test",
                "note": "Synthetic fixture event.",
                "changes": {},
            }
        ],
    }


def _resolution_ledger(*decisions):
    return main._seal_baseline_resolution_ledger({
        "schema_version": main.BASELINE_RESOLUTION_SCHEMA_VERSION,
        "manifest_id": "baseline-resolution-ledger-v1",
        "ledger_version": len(decisions),
        "decisions": list(decisions),
    })


def _write_resolution_baseline(registry_root, baseline_id, name=None):
    record = {
        "baseline_id": baseline_id,
        "name": name or baseline_id,
        "status": "FROZEN_CANDIDATE_OBSERVING",
        "frozen": True,
    }
    path = registry_root / f"{baseline_id}.json"
    path.write_text(json.dumps(record, indent=2), encoding="utf-8")
    return path, record


def _write_resolution_preview_registry(monkeypatch, tmp_path, omit_id=None):
    registry_root = tmp_path / "parallel_baselines"
    registry_root.mkdir()
    for group in main._BASELINE_RESOLUTION_PROPOSAL_GROUPS:
        for baseline_id in (group["representative_id"], *group["source_ids"]):
            if baseline_id == omit_id:
                continue
            record = _record(baseline_id, group["canonical_rule_spec"])
            (registry_root / f"{baseline_id}.json").write_text(
                json.dumps(record, indent=2), encoding="utf-8"
            )
    for baseline_id in main._BASELINE_RESOLUTION_UNRESOLVED_IDS:
        if baseline_id != omit_id:
            record = _record(baseline_id, None)
            (registry_root / f"{baseline_id}.json").write_text(
                json.dumps(record, indent=2), encoding="utf-8"
            )
    for baseline_id, rule_spec in (
        (
            main._BASELINE_RESOLUTION_INVENTORY_ONLY_IDS[0],
            _rule(threshold=1.5, feature="rvol_20"),
        ),
        (
            main._BASELINE_RESOLUTION_INVENTORY_ONLY_IDS[1],
            _rule(threshold=0, feature="momentum_15m"),
        ),
    ):
        if baseline_id != omit_id:
            record = _record(baseline_id, rule_spec)
            (registry_root / f"{baseline_id}.json").write_text(
                json.dumps(record, indent=2), encoding="utf-8"
            )
    ledger_path = tmp_path / "baseline_resolution_ledger.json"
    monkeypatch.setattr(main, "PARALLEL_ROOT", registry_root)
    monkeypatch.setattr(main, "BASELINE_RESOLUTION_LEDGER", ledger_path)
    return registry_root, ledger_path


def test_resolution_preview_lists_nine_proposals_without_persisting_or_activating(
    monkeypatch, tmp_path
):
    registry_root, ledger_path = _write_resolution_preview_registry(
        monkeypatch, tmp_path
    )
    original_records = {
        path.name: path.read_bytes()
        for path in registry_root.glob("*.json")
    }

    response = TestClient(main.app).get("/api/parallel/resolution-preview")

    assert response.status_code == 200
    preview = response.json()
    assert preview["status"] == "READY_FOR_REVIEW"
    assert preview["read_only"] is True
    assert preview["approval_required"] is True
    assert preview["activation_supported"] is False
    assert preview["ledger"]["exists"] is False
    assert preview["relationship_count"] == 9
    assert preview["registry_inventory_status"] == "COMPLETE"
    assert preview["registry_record_count"] == 18
    assert {
        group["group_id"]: group["canonical_rule_fingerprint"]
        for group in preview["groups"]
    } == {
        group["group_id"]: group["fingerprint"]
        for group in main._BASELINE_RESOLUTION_PROPOSAL_GROUPS
    }
    relationships = [
        relationship
        for group in preview["groups"]
        for relationship in group["relationships"]
    ]
    assert len(relationships) == 9
    assert {
        (
            relationship["source_baseline_id"],
            relationship["proposed_representative_id"],
        )
        for relationship in relationships
    } == {
        (source_id, group["representative_id"])
        for group in main._BASELINE_RESOLUTION_PROPOSAL_GROUPS
        for source_id in group["source_ids"]
    }
    assert all(
        relationship["approval_state"] == "NOT_RECORDED"
        and relationship["activation_state"] == "NOT_ACTIVATED"
        for relationship in relationships
    )
    inventory = preview["registry_inventory"]
    assert len(inventory) == 18
    assert len({record["baseline_id"] for record in inventory}) == 18
    assert {
        path.name: path.read_bytes()
        for path in registry_root.glob("*.json")
    } == original_records
    assert not ledger_path.exists()
    assert not (registry_root / ".baseline-registry.lock").exists()


def test_resolution_preview_classifies_complete_unresolved_registry_inventory(
    monkeypatch, tmp_path
):
    registry_root, ledger_path = _write_resolution_preview_registry(
        monkeypatch, tmp_path
    )

    response = TestClient(main.app).get("/api/parallel/resolution-preview")

    assert response.status_code == 200
    preview = response.json()
    unresolved = preview["unresolved_records"]
    assert preview["registry_inventory_status"] == "COMPLETE"
    assert {record["baseline_id"] for record in unresolved} == set(
        main._BASELINE_RESOLUTION_UNRESOLVED_IDS
    )
    fdca1 = next(
        record for record in unresolved
        if record["baseline_id"] == "CB-20261008_102738-FDCA1"
    )
    assert fdca1["classification"] == "UNRESOLVED_UNCOMPARABLE"
    assert fdca1["reason"] == (
        "rule_spec is missing or is not an object; title-based inference is not used."
    )
    inventory_by_id = {
        record["baseline_id"]: record["classification"]
        for record in preview["registry_inventory"]
    }
    assert inventory_by_id["CB-20261008_102738-FDCA1"] == "UNRESOLVED_UNCOMPARABLE"
    assert {
        baseline_id
        for baseline_id, classification in inventory_by_id.items()
        if classification == "UNIQUE_COMPARABLE_NOT_PROPOSED"
    } == set(main._BASELINE_RESOLUTION_INVENTORY_ONLY_IDS)
    assert len(inventory_by_id) == 18
    assert not ledger_path.exists()
    assert not (registry_root / ".baseline-registry.lock").exists()


def test_resolution_preview_reports_registry_mismatch_without_writes(
    monkeypatch, tmp_path
):
    registry_root, ledger_path = _write_resolution_preview_registry(
        monkeypatch, tmp_path, omit_id="CB-20261008_125857-8BDFC"
    )
    original_records = {
        path.name: path.read_bytes()
        for path in registry_root.glob("*.json")
    }

    response = TestClient(main.app).get("/api/parallel/resolution-preview")

    assert response.status_code == 200
    preview = response.json()
    assert preview["status"] == "CONFLICT"
    return_group = next(
        group for group in preview["groups"]
        if group["group_id"] == "return_1m_nonnegative"
    )
    assert return_group["status"] == "CONFLICT"
    assert any(
        relationship["approval_state"] == "CONFLICT"
        for relationship in return_group["relationships"]
    )
    assert {
        path.name: path.read_bytes()
        for path in registry_root.glob("*.json")
    } == original_records
    assert not ledger_path.exists()
    assert not (registry_root / ".baseline-registry.lock").exists()


def test_resolution_preview_surfaces_malformed_ledger_without_writes(
    monkeypatch, tmp_path
):
    registry_root, ledger_path = _write_resolution_preview_registry(
        monkeypatch, tmp_path
    )
    ledger_path.write_text("{invalid", encoding="utf-8")
    original_records = {
        path.name: path.read_bytes()
        for path in registry_root.glob("*.json")
    }

    response = TestClient(main.app).get("/api/parallel/resolution-preview")

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "LEDGER_READ_FAILED"
    assert {
        path.name: path.read_bytes()
        for path in registry_root.glob("*.json")
    } == original_records
    assert ledger_path.read_text(encoding="utf-8") == "{invalid"
    assert not (registry_root / ".baseline-registry.lock").exists()


def test_resolution_preview_reports_existing_approval_without_activating_it(
    monkeypatch, tmp_path
):
    registry_root, ledger_path = _write_resolution_preview_registry(
        monkeypatch, tmp_path
    )
    group = main._BASELINE_RESOLUTION_PROPOSAL_GROUPS[0]
    source_id = group["source_ids"][0]
    decision = _resolution_decision(
        source_id=source_id,
        representative_id=group["representative_id"],
        status="approved",
        fingerprint=group["fingerprint"],
    )
    ledger_path.write_text(
        json.dumps(_resolution_ledger(decision), indent=2), encoding="utf-8"
    )

    response = TestClient(main.app).get("/api/parallel/resolution-preview")

    assert response.status_code == 200
    relation = next(
        relationship
        for preview_group in response.json()["groups"]
        for relationship in preview_group["relationships"]
        if relationship["source_baseline_id"] == source_id
    )
    assert relation["approval_state"] == "APPROVED"
    assert relation["activation_state"] == "NOT_ACTIVATED"
    assert not (registry_root / ".baseline-registry.lock").exists()


def test_resolution_ledger_empty_schema_and_missing_file_are_read_only(tmp_path):
    ledger_path = tmp_path / "baseline_resolution_ledger.json"
    empty = main._empty_baseline_resolution_ledger()

    assert main._validate_baseline_resolution_ledger(empty) is empty
    result = main.read_baseline_resolution_ledger(ledger_path)

    assert result["status"] == "EMPTY"
    assert result["exists"] is False
    assert result["ledger"]["decisions"] == []
    assert result["integrity"]["status"] == "NOT_PERSISTED"
    assert not ledger_path.exists()


def test_resolution_ledger_rejects_unknown_schema_and_integrity_mismatch():
    ledger = main._empty_baseline_resolution_ledger()
    unsupported = main._seal_baseline_resolution_ledger(
        {**ledger, "schema_version": 2}
    )

    with pytest.raises(main.BaselineResolutionLedgerError) as raised:
        main._validate_baseline_resolution_ledger(unsupported)
    assert raised.value.code == "UNSUPPORTED_LEDGER_SCHEMA"

    corrupted = {**ledger, "manifest_id": "tampered"}
    with pytest.raises(main.BaselineResolutionLedgerError) as raised:
        main._validate_baseline_resolution_ledger(corrupted)
    assert raised.value.code == "LEDGER_INTEGRITY_MISMATCH"


@pytest.mark.parametrize("contents", ["not json", '{"schema_version":1'])
def test_resolution_ledger_rejects_malformed_file(tmp_path, contents):
    ledger_path = tmp_path / "baseline_resolution_ledger.json"
    ledger_path.write_text(contents, encoding="utf-8")

    with pytest.raises(main.BaselineResolutionLedgerError) as raised:
        main.read_baseline_resolution_ledger(ledger_path)
    assert raised.value.code == "LEDGER_READ_FAILED"


def test_resolution_ledger_rejects_duplicate_decision_ids():
    decisions = [
        _resolution_decision("RSL-DUPLICATE", "BASELINE-A", "BASELINE-B"),
        _resolution_decision("RSL-DUPLICATE", "BASELINE-C", "BASELINE-D"),
    ]

    with pytest.raises(main.BaselineResolutionLedgerError) as raised:
        main._validate_baseline_resolution_ledger(_resolution_ledger(*decisions))
    assert raised.value.code == "DUPLICATE_DECISION_ID"


def test_resolution_ledger_rejects_conflicting_active_decisions_for_source():
    decisions = [
        _resolution_decision("RSL-CONFLICT-A", "BASELINE-A", "BASELINE-B"),
        _resolution_decision("RSL-CONFLICT-B", "BASELINE-A", "BASELINE-C"),
    ]

    with pytest.raises(main.BaselineResolutionLedgerError) as raised:
        main._validate_baseline_resolution_ledger(_resolution_ledger(*decisions))
    assert raised.value.code == "CONFLICTING_SOURCE_DECISIONS"


@pytest.mark.parametrize(
    "decision,expected_code",
    [
        (_resolution_decision(source_id="MISSING-SOURCE"), "SOURCE_BASELINE_NOT_FOUND"),
        (
            _resolution_decision(representative_id="MISSING-TARGET"),
            "TARGET_BASELINE_NOT_FOUND",
        ),
    ],
)
def test_resolution_ledger_rejects_nonexistent_source_or_target(
    decision, expected_code
):
    with pytest.raises(main.BaselineResolutionLedgerError) as raised:
        main._validate_baseline_resolution_ledger(
            _resolution_ledger(decision),
            existing_baseline_ids={"BASELINE-A", "BASELINE-B"},
        )
    assert raised.value.code == expected_code


def test_resolution_ledger_rejects_self_mapping():
    decision = _resolution_decision(
        source_id="BASELINE-A", representative_id="BASELINE-A"
    )

    with pytest.raises(main.BaselineResolutionLedgerError) as raised:
        main._validate_baseline_resolution_ledger(_resolution_ledger(decision))
    assert raised.value.code == "SELF_MAPPING"


def test_resolution_ledger_rejects_cycles_in_approved_mappings():
    fingerprint = "a" * 64
    decisions = [
        _resolution_decision(
            "RSL-CYCLE-A", "BASELINE-A", "BASELINE-B", "approved", fingerprint
        ),
        _resolution_decision(
            "RSL-CYCLE-B", "BASELINE-B", "BASELINE-A", "approved", fingerprint
        ),
    ]

    with pytest.raises(main.BaselineResolutionLedgerError) as raised:
        main._validate_baseline_resolution_ledger(
            _resolution_ledger(*decisions),
            existing_baseline_ids={"BASELINE-A", "BASELINE-B"},
        )
    assert raised.value.code == "MAPPING_CYCLE"


def test_proposed_relationship_is_not_an_approved_representative(tmp_path):
    registry_root = tmp_path / "parallel_baselines"
    registry_root.mkdir()
    _write_resolution_baseline(registry_root, "BASELINE-A")
    _write_resolution_baseline(registry_root, "BASELINE-B")
    ledger_path = tmp_path / "baseline_resolution_ledger.json"
    ledger_path.write_text(
        json.dumps(_resolution_ledger(_resolution_decision()), indent=2),
        encoding="utf-8",
    )

    relationship = main.baseline_resolution_relationship(
        "BASELINE-A", ledger_path, registry_root
    )

    assert relationship["status"] == "PROPOSED"
    assert relationship["canonical_representative_id"] is None


def test_unresolved_decision_without_representative_is_valid(tmp_path):
    registry_root = tmp_path / "parallel_baselines"
    registry_root.mkdir()
    _write_resolution_baseline(registry_root, "BASELINE-A")
    decision = _resolution_decision(representative_id=None)
    ledger = _resolution_ledger(decision)

    assert main._validate_baseline_resolution_ledger(
        ledger, existing_baseline_ids=main._existing_baseline_ids(registry_root)
    ) is ledger
    assert decision["representative_baseline_id"] is None


def test_approved_relationship_and_original_evaluation_are_returned_separately(
    tmp_path,
):
    registry_root = tmp_path / "parallel_baselines"
    registry_root.mkdir()
    original_path, original_record = _write_resolution_baseline(
        registry_root, "BASELINE-A", "Original A"
    )
    _write_resolution_baseline(registry_root, "BASELINE-B", "Representative B")
    evaluation_root = tmp_path / "parallel_evaluations"
    evaluation_root.mkdir()
    original_evaluation = {
        "baseline_id": "BASELINE-A",
        "date": "2026-10-15",
        "status": "EVALUATED",
        "metrics": {"signal_count": 3},
    }
    (evaluation_root / "BASELINE-A_2026-10-15.json").write_text(
        json.dumps(original_evaluation), encoding="utf-8"
    )
    (evaluation_root / "BASELINE-B_2026-10-15.json").write_text(
        json.dumps({**original_evaluation, "baseline_id": "BASELINE-B"}),
        encoding="utf-8",
    )
    decision = _resolution_decision(status="approved", fingerprint="b" * 64)
    ledger_path = tmp_path / "baseline_resolution_ledger.json"
    ledger_path.write_text(
        json.dumps(_resolution_ledger(decision), indent=2), encoding="utf-8"
    )

    view = main.baseline_resolution_view(
        "BASELINE-A", registry_root, ledger_path, evaluation_root
    )

    assert view["baseline"] == original_record
    assert view["baseline"]["baseline_id"] == "BASELINE-A"
    assert [row["baseline_id"] for row in view["evaluations"]] == ["BASELINE-A"]
    assert view["relationship"]["canonical_representative_id"] == "BASELINE-B"
    assert original_path.read_text(encoding="utf-8") == json.dumps(
        original_record, indent=2
    )


def test_exact_id_detail_api_does_not_redirect_or_rekey_evaluations(
    tmp_path, monkeypatch
):
    registry_root = _isolated_registry(monkeypatch, tmp_path)
    original_path, original_record = _write_resolution_baseline(
        registry_root, "ORIGINAL-ID", "Original record"
    )
    _write_resolution_baseline(registry_root, "REPRESENTATIVE-ID", "Other record")
    evaluation_root = tmp_path / "parallel_evaluations"
    evaluation_root.mkdir()
    evaluation = {
        "baseline_id": "ORIGINAL-ID",
        "date": "2026-10-15",
        "status": "EVALUATED",
        "metrics": {"signal_count": 1},
    }
    (evaluation_root / "ORIGINAL-ID_2026-10-15.json").write_text(
        json.dumps(evaluation), encoding="utf-8"
    )
    ledger_path = tmp_path / "baseline_resolution_ledger.json"
    ledger_path.write_text(
        json.dumps(
            _resolution_ledger(
                _resolution_decision(
                    source_id="ORIGINAL-ID",
                    representative_id="REPRESENTATIVE-ID",
                    status="approved",
                    fingerprint="c" * 64,
                )
            ),
            indent=2,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(main, "BASELINE_RESOLUTION_LEDGER", ledger_path)
    monkeypatch.setattr(main, "EVAL_ROOT", evaluation_root)
    monkeypatch.setattr(main, "raw_matrix", lambda: [])
    monkeypatch.setattr(
        main,
        "parameterized_comparison",
        lambda: {"baselines": [{"baseline_id": "ORIGINAL-ID", "daily": []}]},
    )

    response = TestClient(main.app).get("/api/parallel/ORIGINAL-ID")

    assert response.status_code == 200
    assert response.json()["baseline"]["baseline_id"] == "ORIGINAL-ID"
    assert response.json()["baseline"]["name"] == "Original record"
    assert response.json()["evaluations"]["baseline_id"] == "ORIGINAL-ID"
    assert original_path.read_text(encoding="utf-8") == json.dumps(
        original_record, indent=2
    )


def test_resolution_ledger_atomic_write_failure_preserves_previous_version(
    tmp_path, monkeypatch
):
    registry_root = _isolated_registry(monkeypatch, tmp_path)
    for baseline_id in ("BASELINE-A", "BASELINE-B", "BASELINE-C"):
        _write_resolution_baseline(registry_root, baseline_id)
    ledger_path = tmp_path / "baseline_resolution_ledger.json"
    first = main.append_baseline_resolution_decision(
        _resolution_decision(), 0, ledger_path, registry_root
    )
    original_bytes = ledger_path.read_bytes()

    def fail_replace(source, target):
        raise OSError("simulated atomic replace failure")

    with monkeypatch.context() as failed_persistence:
        failed_persistence.setattr(main.os, "replace", fail_replace)
        with pytest.raises(main.BaselineResolutionPersistenceError) as raised:
            main.append_baseline_resolution_decision(
                _resolution_decision("RSL-TEST-2", "BASELINE-C", "BASELINE-B"),
                first["ledger_version"],
                ledger_path,
                registry_root,
            )

    assert raised.value.detail["code"] == "RESOLUTION_LEDGER_PERSISTENCE_UNCERTAIN"
    assert ledger_path.read_bytes() == original_bytes
    loaded = main.read_baseline_resolution_ledger(ledger_path, registry_root)
    assert loaded["ledger"]["ledger_version"] == 1
    assert len(loaded["ledger"]["decisions"]) == 1


def test_resolution_decision_transition_records_audited_changes(tmp_path, monkeypatch):
    registry_root = _isolated_registry(monkeypatch, tmp_path)
    _write_resolution_baseline(registry_root, "BASELINE-A")
    _write_resolution_baseline(registry_root, "BASELINE-B")
    ledger_path = tmp_path / "baseline_resolution_ledger.json"
    proposed = main.append_baseline_resolution_decision(
        _resolution_decision(), 0, ledger_path, registry_root
    )

    approved = main.update_baseline_resolution_decision(
        "RSL-TEST-1",
        {
            "status": "approved",
            "canonical_rule_fingerprint": "d" * 64,
            "reviewer": "independent-reviewer",
            "reviewed_at": "2026-10-16T12:30:00+00:00",
        },
        proposed["ledger_version"],
        "approver",
        "Approved after rule and reference review.",
        ledger_path,
        registry_root,
    )

    decision = approved["decisions"][0]
    assert decision["status"] == "approved"
    assert decision["history"][-1]["changes"]["status"] == {
        "from": "proposed",
        "to": "approved",
    }
    assert decision["history"][-1]["actor"] == "approver"
    assert main._validate_baseline_resolution_ledger(
        approved, existing_baseline_ids=main._existing_baseline_ids(registry_root)
    ) is approved


def test_concurrent_resolution_writers_cannot_overwrite_a_conflicting_version(
    tmp_path, monkeypatch
):
    registry_root = _isolated_registry(monkeypatch, tmp_path)
    for baseline_id in ("BASELINE-A", "BASELINE-B", "BASELINE-C", "BASELINE-D"):
        _write_resolution_baseline(registry_root, baseline_id)
    ledger_path = tmp_path / "baseline_resolution_ledger.json"
    start = threading.Barrier(2)

    def append(decision):
        start.wait(timeout=5)
        try:
            main.append_baseline_resolution_decision(
                decision, 0, ledger_path, registry_root
            )
            return "saved"
        except main.BaselineResolutionLedgerError as exc:
            return exc.code

    decisions = [
        _resolution_decision("RSL-CONCURRENT-A", "BASELINE-A", "BASELINE-B"),
        _resolution_decision("RSL-CONCURRENT-C", "BASELINE-C", "BASELINE-D"),
    ]
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(append, decisions))

    assert results.count("saved") == 1
    assert results.count("LEDGER_VERSION_CONFLICT") == 1
    loaded = main.read_baseline_resolution_ledger(ledger_path, registry_root)
    assert loaded["ledger"]["ledger_version"] == 1
    assert len(loaded["ledger"]["decisions"]) == 1


def test_resolution_ledger_rejects_invalid_target_status_and_missing_approval_data():
    cases = [
        (
            _resolution_decision(representative_id="../outside"),
            "INVALID_TARGET_ID",
        ),
        (_resolution_decision(status="unknown"), "INVALID_DECISION_STATUS"),
        (_resolution_decision(status="approved"), "INCOMPLETE_APPROVAL"),
    ]
    for decision, expected_code in cases:
        with pytest.raises(main.BaselineResolutionLedgerError) as raised:
            main._validate_baseline_resolution_ledger(_resolution_ledger(decision))
        assert raised.value.code == expected_code


def test_v35_resolution_view_preserves_the_original_frozen_rule():
    original = json.dumps(
        main.V35_RULE_SPEC, sort_keys=True, separators=(",", ":")
    )
    view = main.baseline_resolution_view(
        "V3.5",
        registry_root=Path(main.PARALLEL_ROOT),
        ledger_path=Path(main.PARALLEL_ROOT).parent
        / "absent-test-resolution-ledger.json",
        evaluations_root=Path(main.PARALLEL_ROOT).parent / "absent-test-evaluations",
    )

    assert view["baseline"]["experiment_id"] == "V3.5"
    assert view["relationship"]["canonical_representative_id"] is None
    assert json.dumps(main.V35_RULE_SPEC, sort_keys=True, separators=(",", ":")) == original
    assert hashlib.sha256(original.encode("utf-8")).hexdigest() == (
        "047769e34167625b0c867b498ca136087a70ce8b93effcf82f238274d6fc9c41"
    )
