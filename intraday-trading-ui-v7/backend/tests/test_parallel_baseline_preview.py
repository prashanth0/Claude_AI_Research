import copy
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from app import main


@pytest.fixture
def isolated_parallel_registry(tmp_path, monkeypatch):
    agent_root = tmp_path / "agent"
    research_root = agent_root / "research_workspace"
    parallel_root = agent_root / "parallel_baselines"
    for path in (
        research_root,
        research_root / "candidate_hypotheses",
        research_root / "proposals",
        research_root / "experiments",
        research_root / "ledger",
        parallel_root,
    ):
        path.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(main, "AGENT_ROOT", agent_root)
    monkeypatch.setattr(main, "PARALLEL_ROOT", parallel_root)
    monkeypatch.setattr(main, "CANDIDATE_ROOT", research_root / "candidate_hypotheses")
    monkeypatch.setattr(main, "V5_ROOT", research_root)
    monkeypatch.setattr(main, "V5_PROPOSALS", research_root / "proposals")
    monkeypatch.setattr(main, "V5_EXPERIMENTS", research_root / "experiments")
    monkeypatch.setattr(main, "V5_LEDGER", research_root / "ledger")

    return {
        "agent_root": agent_root,
        "research_root": research_root,
        "parallel_root": parallel_root,
    }


def _rule_spec(*conditions):
    return {
        "base_v35": True,
        "additional": [
            {"feature": feature, "op": op, "value": value}
            for feature, op, value in conditions
        ],
    }


def _candidate(candidate_id="CANDIDATE-1", *conditions):
    return {
        "candidate_id": candidate_id,
        "title": "Isolated test candidate",
        "hypothesis": "A temporary regression fixture.",
        "rule_spec": _rule_spec(*conditions),
    }


def test_missing_stored_rule_is_incomplete_and_never_inferred_or_evaluated(
    isolated_parallel_registry, monkeypatch
):
    record = {
        "baseline_id": "CB-MISSING-VOLATILITY",
        "name": "V3.5 + Volatility Regime",
        "status": "FROZEN",
    }
    path = main.PARALLEL_ROOT / f"{record['baseline_id']}.json"
    original_bytes = json.dumps(record, indent=2).encode("utf-8")
    path.write_bytes(original_bytes)

    assert main._candidate_rule_spec(record) is None
    assert main._candidate_rule_spec_status(record) == ("MISSING", "rule_spec is missing")
    assert main._evaluate_baseline_day(record, "2026-01-02") == {
        "baseline_id": record["baseline_id"],
        "date": "2026-01-02",
        "status": "RULE_SPEC_MISSING",
        "rule_spec_status": "MISSING",
        "error": "rule_spec is missing",
        "metrics": {},
        "engine": main.EVALUATION_ENGINE_ID,
    }

    exclusions = main._research_exclusion_registry()
    frozen = next(x for x in exclusions["frozen"] if x["baseline_id"] == record["baseline_id"])
    assert frozen["rule_spec_status"] == "MISSING"
    assert frozen["rule_spec"] is None
    assert frozen["canonical_signature"] is None
    assert frozen["factors"] == []
    assert main._rule_signature(_rule_spec(("volatility_20", ">=", 0.0))) not in exclusions["excluded_signatures"]

    monkeypatch.setattr(main, "raw_matrix", lambda: [])
    detail = main.parallel_detail(record["baseline_id"])
    assert detail["baseline"]["rule_spec_status"] == "MISSING"
    assert "rule_spec" not in detail["baseline"]

    comparison = main.parameterized_comparison(rows_override=[{
        "baseline_id": record["baseline_id"],
        "date": "2026-01-02",
        "status": "EVALUATED",
        "metrics": {"signal_count": 99, "average_net_return": 0.25},
    }])
    compared = next(x for x in comparison["baselines"] if x["baseline_id"] == record["baseline_id"])
    assert compared["status"] == "RULE_SPEC_MISSING"
    assert compared["rule_spec_status"] == "MISSING"
    assert compared["signals"] == 0
    assert compared["days_evaluated"] == 0

    assert path.read_bytes() == original_bytes
    assert sorted(p.name for p in main.PARALLEL_ROOT.glob("*.json")) == [path.name]


def test_invalid_stored_rule_is_reported_without_execution(isolated_parallel_registry):
    record = {
        "baseline_id": "CB-INVALID-RULE",
        "name": "Invalid stored rule",
        "rule_spec": {
            "base_v35": True,
            "additional": [{"feature": "volatility_20", "op": ">=", "value": "not-a-number"}],
        },
    }

    assert main._candidate_rule_spec(record) is None
    assert main._candidate_rule_spec_status(record)[0] == "INVALID"
    result = main._evaluate_baseline_day(record, "2026-01-02")
    assert result["status"] == "RULE_SPEC_INVALID"
    assert result["rule_spec_status"] == "INVALID"
    assert result["metrics"] == {}


def test_explicit_stored_rule_and_v35_control_remain_unchanged(
    isolated_parallel_registry, monkeypatch
):
    explicit = _rule_spec(("volatility_20", ">=", 0.012))
    record = {"baseline_id": "CB-EXPLICIT", "rule_spec": explicit}
    v35_before = copy.deepcopy(main.FROZEN_BASELINE["rule_spec"])
    assert main._candidate_rule_spec(record) == explicit
    assert main._candidate_rule_spec_status(record) == ("VALID", None)

    monkeypatch.setattr(main, "UNIVERSE", ["TEST"])
    monkeypatch.setattr(main, "_load_candles", lambda _path: [])
    monkeypatch.setattr(main, "_series_features", lambda _rows: [])
    result = main._evaluate_baseline_day(record, "2026-01-02")
    assert result["status"] == "NO_SIGNALS"
    assert result["rule_spec"] == explicit

    official = main._evaluate_baseline_day(main.FROZEN_BASELINE, "2026-01-02")
    assert official["status"] == "NO_SIGNALS"
    assert official["rule_spec"] == main._canonical_rule_spec(v35_before)
    assert main.FROZEN_BASELINE["rule_spec"] == v35_before


def test_missing_rule_cannot_be_registered_or_frozen_and_keeps_registry_unchanged(
    isolated_parallel_registry
):
    existing = main.PARALLEL_ROOT / "EXISTING.json"
    existing_bytes = b'{"baseline_id":"EXISTING","rule_spec":{"base_v35":true,"additional":[]}}\n'
    existing.write_bytes(existing_bytes)
    before_paths = sorted(p.name for p in main.PARALLEL_ROOT.iterdir())

    with pytest.raises(main.BaselineRegistrationError) as registration_error:
        main.save_parallel_baseline({
            "baseline_id": "MISSING-RULE",
            "name": "V3.5 + Volatility Regime",
        })
    assert registration_error.value.detail["code"] == "INVALID_RULE_SPEC"

    with pytest.raises(main.HTTPException) as freeze_error:
        main.parallel_freeze({"candidate": {
            "candidate_id": "MISSING-RULE-CANDIDATE",
            "title": "V3.5 + Volatility Regime",
            "hypothesis": "Test missing rule rejection.",
        }})
    assert freeze_error.value.status_code == 422
    assert freeze_error.value.detail["code"] == "INVALID_RULE_SPEC"

    assert sorted(p.name for p in main.PARALLEL_ROOT.iterdir()) == before_paths
    assert existing.read_bytes() == existing_bytes


def test_backend_import_initialization_uses_dedicated_temp_roots():
    test_root = Path(os.environ["INTRADAY_AGENT_ROOT"]).parent
    assert main.AGENT_ROOT == test_root / "agent"
    assert main.PARALLEL_ROOT == test_root / "agent" / "parallel_baselines"
    assert main.CANDIDATE_ROOT == test_root / "agent" / "research_workspace" / "candidate_hypotheses"
    assert main.EVAL_ROOT == test_root / "agent" / "parallel_evaluations"
    assert main.AGENT_CHANGE_ROOT == test_root / "agent_changes"
    assert main.PARALLEL_ROOT.is_dir()
    assert main.V5_LEDGER.is_dir()


def test_preview_does_not_create_lock_file_when_absent(isolated_parallel_registry):
    rule = _rule_spec(("momentum_5m", ">=", 0.001), ("return_1m", ">=", 0.0005))

    report = main.baseline_pre_creation_report(rule, candidate_id="PREVIEW-1", source="candidate")

    assert report["decision"] in {"UNIQUE_RULE_ELIGIBLE", "DUPLICATE_REJECTED"}
    assert not (main.PARALLEL_ROOT / ".baseline-registry.lock").exists()


def test_preview_does_not_modify_existing_lock_file_contents(isolated_parallel_registry):
    lock_path = main.PARALLEL_ROOT / ".baseline-registry.lock"
    lock_path.write_bytes(b"PREVIOUS\x00DATA")
    before = lock_path.read_bytes()

    main.baseline_pre_creation_report(
        _rule_spec(("momentum_5m", ">=", 0.002)),
        candidate_id="PREVIEW-2",
        source="candidate",
    )

    assert lock_path.read_bytes() == before


def test_preview_does_not_modify_baseline_or_candidate_workspace_files(isolated_parallel_registry):
    baseline_path = main.PARALLEL_ROOT / "REGISTRY-1.json"
    candidate_path = main.CANDIDATE_ROOT / "candidate.json"
    workspace_file = main.V5_ROOT / "research_notes.json"

    baseline_payload = {
        "baseline_id": "REGISTRY-1",
        "name": "Stored baseline",
        "rule_spec": _rule_spec(("return_1m", ">=", 0.001)),
    }
    candidate_payload = {
        "candidate_id": "CAND-1",
        "title": "Candidate",
        "rule_spec": _rule_spec(("volatility_20", ">=", 0.005)),
    }
    workspace_payload = {"note": "workspace content"}

    baseline_path.write_text(json.dumps(baseline_payload, indent=2), encoding="utf-8")
    candidate_path.write_text(json.dumps(candidate_payload, indent=2), encoding="utf-8")
    workspace_file.write_text(json.dumps(workspace_payload, indent=2), encoding="utf-8")

    baseline_before = baseline_path.read_text(encoding="utf-8")
    candidate_before = candidate_path.read_text(encoding="utf-8")
    workspace_before = workspace_file.read_text(encoding="utf-8")

    main.baseline_pre_creation_report(
        _rule_spec(("momentum_15m", ">=", 0.005)),
        candidate_id="PREVIEW-3",
        source="candidate",
    )

    assert baseline_path.read_text(encoding="utf-8") == baseline_before
    assert candidate_path.read_text(encoding="utf-8") == candidate_before
    assert workspace_file.read_text(encoding="utf-8") == workspace_before


def test_preview_duplicate_and_incomplete_decisions_remain_correct(isolated_parallel_registry):
    duplicate_rule = _rule_spec(("return_1m", ">=", 0.002), ("momentum_5m", ">=", 0.001))
    existing_path = main.PARALLEL_ROOT / "EXISTING-DUPLICATE.json"
    existing_path.write_text(
        json.dumps(
            {
                "baseline_id": "EXISTING-DUPLICATE",
                "name": "Existing duplicate",
                "rule_spec": duplicate_rule,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    duplicate_report = main.baseline_pre_creation_report(duplicate_rule, candidate_id="PREVIEW-4", source="candidate")
    assert duplicate_report["decision"] == "DUPLICATE_REJECTED"
    assert duplicate_report["matching_baseline_ids"] == ["EXISTING-DUPLICATE"]

    bad_json = main.PARALLEL_ROOT / "BROKEN-REGISTRY.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    incomplete_report = main.baseline_pre_creation_report(
        _rule_spec(("momentum_15m", ">=", 0.007)),
        candidate_id="PREVIEW-5",
        source="candidate",
    )
    assert incomplete_report["decision"] == "COMPARISON_INCOMPLETE"
    assert any(item["baseline_id"] == "BROKEN-REGISTRY" for item in incomplete_report["uncomparable_records"])


def test_save_parallel_baseline_still_uses_locked_authoritative_dup_check(isolated_parallel_registry):
    duplicate_rule = _rule_spec(("rvol_20", ">=", 1.2), ("vwap_distance", ">=", 0.0005))
    existing_path = main.PARALLEL_ROOT / "EXISTING-LOCKED.json"
    existing_path.write_text(
        json.dumps(
            {
                "baseline_id": "EXISTING-LOCKED",
                "name": "Existing locked baseline",
                "rule_spec": duplicate_rule,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    with pytest.raises(main.BaselineRegistrationError) as excinfo:
        main.save_parallel_baseline(
            {
                "baseline_id": "NEW-LOCKED-BASLINE",
                "name": "New locked baseline",
                "rule_spec": duplicate_rule,
            }
        )

    assert excinfo.value.status_code == 409
    assert excinfo.value.detail["code"] == "DUPLICATE_BASELINE"
    lock_path = main.PARALLEL_ROOT / ".baseline-registry.lock"
    assert lock_path.exists()
    assert lock_path.read_bytes() == b"\0"


def test_freeze_returns_structured_error_when_replace_fails_before_save(
    isolated_parallel_registry, monkeypatch
):
    attempted_paths = []
    original_atomic_write = main._atomic_json_write

    def fail_before_replace(path, payload):
        attempted_paths.append(path)
        original_fsync = main.os.fsync

        def fail_fsync(descriptor):
            raise OSError("controlled fsync failure")

        monkeypatch.setattr(main.os, "fsync", fail_fsync)
        try:
            original_atomic_write(path, payload)
        finally:
            monkeypatch.setattr(main.os, "fsync", original_fsync)

    monkeypatch.setattr(main, "_atomic_json_write", fail_before_replace)
    with pytest.raises(main.HTTPException) as excinfo:
        main.parallel_freeze({
            "candidate": _candidate(
                "CANDIDATE-PERSIST-FAIL",
                ("momentum_5m", ">=", 0.003),
                ("return_1m", ">=", 0.001),
            )
        })

    detail = excinfo.value.detail
    assert excinfo.value.status_code == 500
    assert detail == {
        "code": "BASELINE_PERSISTENCE_FAILED",
        "message": "Baseline registration failed before a baseline file was saved.",
        "baseline_saved": False,
        "failed_stage": "baseline_persistence",
    }
    assert len(attempted_paths) == 1
    assert not attempted_paths[0].exists()
    assert not list(main.PARALLEL_ROOT.glob(".*.tmp"))


def test_freeze_reports_uncertain_replace_without_claiming_unsaved(
    isolated_parallel_registry, monkeypatch
):
    attempted_paths = []
    original_atomic_write = main._atomic_json_write

    def replace_then_raise(path, payload):
        attempted_paths.append(path)
        original_replace = main.os.replace

        def replace_and_fail(source, destination):
            original_replace(source, destination)
            raise OSError("controlled uncertain replace outcome")

        monkeypatch.setattr(main.os, "replace", replace_and_fail)
        try:
            original_atomic_write(path, payload)
        finally:
            monkeypatch.setattr(main.os, "replace", original_replace)

    monkeypatch.setattr(main, "_atomic_json_write", replace_then_raise)
    with pytest.raises(main.HTTPException) as excinfo:
        main.parallel_freeze({
            "candidate": _candidate(
                "CANDIDATE-PERSIST-UNCERTAIN",
                ("momentum_15m", ">=", 0.008),
                ("return_1m", ">=", 0.0015),
            )
        })

    detail = excinfo.value.detail
    assert excinfo.value.status_code == 500
    assert detail == {
        "code": "BASELINE_PERSISTENCE_UNCERTAIN",
        "message": "The baseline write failed after persistence may have begun. Inspect the registry before retrying.",
        "baseline_saved": None,
        "failed_stage": "baseline_persistence",
    }
    assert len(attempted_paths) == 1
    assert attempted_paths[0].is_file()
    assert json.loads(attempted_paths[0].read_text(encoding="utf-8"))["candidate_id"] == "CANDIDATE-PERSIST-UNCERTAIN"


def test_metadata_failure_after_save_is_reported_as_partial_success(
    isolated_parallel_registry, monkeypatch
):
    candidate = _candidate(
        "CANDIDATE-METADATA-FAIL",
        ("vwap_slope", ">=", 0.0003),
        ("volatility_20", ">=", 0.004),
    )
    candidate_path = main.CANDIDATE_ROOT / "candidate-metadata-failure.json"
    candidate_path.write_text(json.dumps(candidate), encoding="utf-8")
    original_write_text = Path.write_text

    def fail_candidate_metadata(path, data, *args, **kwargs):
        if path == candidate_path:
            raise OSError("controlled candidate metadata failure")
        return original_write_text(path, data, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", fail_candidate_metadata)
    with pytest.raises(main.HTTPException) as excinfo:
        main.parallel_freeze({"candidate": candidate})

    detail = excinfo.value.detail
    assert excinfo.value.status_code == 500
    assert detail["code"] == "BASELINE_FREEZE_PARTIAL_FAILURE"
    assert detail["baseline_saved"] is True
    assert detail["failed_stage"] == "candidate_metadata_update"
    assert "controlled candidate metadata failure" not in json.dumps(detail)
    baseline_path = main.PARALLEL_ROOT / f"{detail['baseline_id']}.json"
    assert baseline_path.is_file()
    assert json.loads(baseline_path.read_text(encoding="utf-8"))["candidate_id"] == "CANDIDATE-METADATA-FAIL"
    assert json.loads(candidate_path.read_text(encoding="utf-8")) == candidate


def test_separate_processes_cannot_register_the_same_canonical_rule(tmp_path):
    agent_root = tmp_path / "agent"
    barrier_root = tmp_path / "rendezvous"
    barrier_root.mkdir()
    backend_root = Path(__file__).resolve().parents[1]
    isolated_roots = {
        "INTRADAY_AGENT_ROOT": agent_root,
        "INTRADAY_LAB_ROOT": tmp_path / "lab",
        "INTRADAY_V35_EVALUATOR_ROOT": tmp_path / "evaluator",
        "INTRADAY_AGENT_CHANGE_ROOT": tmp_path / "agent_changes",
        "DELIVERY_SWING_ROOT": tmp_path / "delivery",
    }
    assert all(
        path.resolve().is_relative_to(tmp_path.resolve())
        for path in isolated_roots.values()
    )
    rule = _rule_spec(("momentum_5m", ">=", 0.012345))
    child_code = """
import json, os, sys, time
from contextlib import contextmanager
from pathlib import Path
from app import main

barrier = Path(os.environ["V7_TEST_BARRIER"])
worker = os.environ["V7_TEST_WORKER"]
original_registry_lock = main._baseline_registry_lock

@contextmanager
def synchronized_registry_lock():
    (barrier / f"ready-{worker}").write_text("ready", encoding="utf-8")
    deadline = time.monotonic() + 20
    while not all((barrier / f"ready-{index}").is_file() for index in (1, 2)):
        if time.monotonic() >= deadline:
            raise TimeoutError("Both registration processes did not reach the lock.")
        time.sleep(0.01)
    with original_registry_lock():
        yield

main._baseline_registry_lock = synchronized_registry_lock

record = {
    "baseline_id": f"PROCESS-{worker}",
    "candidate_id": f"CANDIDATE-{worker}",
    "name": "Concurrent registration fixture",
    "rule_spec": json.loads(os.environ["V7_TEST_RULE_JSON"]),
}
try:
    main.save_parallel_baseline(record)
    print(json.dumps({"status": "saved"}))
except main.BaselineRegistrationError as exc:
    print(json.dumps({"status": "rejected", "code": exc.detail.get("code")}))
"""
    env = os.environ.copy()
    for name, path in isolated_roots.items():
        path.mkdir(parents=True, exist_ok=True)
        env[name] = str(path.resolve())
    registry_root = agent_root / "parallel_baselines"
    assert not registry_root.exists()
    env.update(
        {
            "INTRADAY_PYTHON": sys.executable,
            "INTRADAY_PYTHON_EXECUTABLE": sys.executable,
            "INTRADAY_AUTO_EVALUATE": "false",
            "DELIVERY_SWING_PYTHON": sys.executable,
            "PYTHONPATH": str(backend_root),
            "PYTHONNOUSERSITE": "1",
            "V7_TEST_BARRIER": str(barrier_root.resolve()),
            "V7_TEST_RULE_JSON": json.dumps(rule),
        }
    )

    processes = []
    try:
        for worker in ("1", "2"):
            worker_env = dict(env, V7_TEST_WORKER=worker)
            processes.append(
                subprocess.Popen(
                    [sys.executable, "-c", child_code],
                    cwd=backend_root,
                    env=worker_env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
            )

        outcomes = []
        for process in processes:
            stdout, stderr = process.communicate(timeout=60)
            assert process.returncode == 0, f"child failed: {stderr}\n{stdout}"
            outcomes.append(json.loads(stdout.strip().splitlines()[-1]))
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
                try:
                    process.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.communicate(timeout=5)

    assert sorted(result["status"] for result in outcomes) == ["rejected", "saved"]
    assert [result.get("code") for result in outcomes if result["status"] == "rejected"] == [
        "DUPLICATE_BASELINE"
    ]
    registered = list(registry_root.glob("*.json"))
    assert len(registered) == 1
    stored = json.loads(registered[0].read_text(encoding="utf-8"))
    assert main._canonical_rule_signature(stored["rule_spec"]) == main._canonical_rule_signature(rule)


def test_v35_registration_and_deletion_leave_registry_unchanged(
    isolated_parallel_registry
):
    protected_registry_record = main.PARALLEL_ROOT / "HISTORICAL-FIXTURE.json"
    protected_registry_record.write_bytes(b'{"baseline_id":"HISTORICAL-FIXTURE"}\n')
    frozen_registry_record = main.PARALLEL_ROOT / "V3.5.json"
    frozen_registry_record.write_text(
        json.dumps(main.FROZEN_BASELINE, indent=2), encoding="utf-8"
    )
    registry_before = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in main.PARALLEL_ROOT.glob("*.json")
    }
    frozen_before = copy.deepcopy(main.FROZEN_BASELINE)
    frozen_rule_before = copy.deepcopy(main.FROZEN_V35_RULE_SPEC)

    with pytest.raises(main.BaselineRegistrationError) as excinfo:
        main.save_parallel_baseline(
            {
                "baseline_id": "V3.5",
                "name": "Attempted protected registration",
                "rule_spec": _rule_spec(("momentum_5m", ">=", 0.001)),
            }
        )
    assert excinfo.value.detail["code"] == "FROZEN_BASELINE_PROTECTED"

    with pytest.raises(main.HTTPException) as excinfo:
        main.parallel_delete("V3.5")
    assert excinfo.value.status_code == 400

    registry_after = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in main.PARALLEL_ROOT.glob("*.json")
    }
    assert registry_after == registry_before
    assert not (main.PARALLEL_ROOT / ".baseline-registry.lock").exists()
    assert main.FROZEN_BASELINE == frozen_before
    assert main.FROZEN_V35_RULE_SPEC == frozen_rule_before


def _write_frozen_registry_fixture():
    path = main.PARALLEL_ROOT / "V3.5.json"
    path.write_text(json.dumps(main.FROZEN_BASELINE, indent=2), encoding="utf-8")
    return path


def test_research_cycle_never_registers_candidates(
    isolated_parallel_registry, monkeypatch
):
    candidate = _candidate(
        "CYCLE-ONLY-CANDIDATE",
        ("momentum_5m", ">=", 0.021),
    )
    monkeypatch.setattr(main, "run_parameterized_evaluation", lambda: [])
    monkeypatch.setattr(main, "parameterized_comparison", lambda: {"baselines": []})
    monkeypatch.setattr(main, "ai_generate_parallel_candidates", lambda _focus: [candidate])
    registry_before = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in main.PARALLEL_ROOT.glob("*.json")
    }
    frozen_before = copy.deepcopy(main.FROZEN_BASELINE)

    result = main.research_cycle({"auto_freeze": True})

    registry_after = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in main.PARALLEL_ROOT.glob("*.json")
    }
    assert result["auto_freeze_requested"] is True
    assert result["auto_freeze"] is False
    assert result["frozen_count"] == 0
    assert result["frozen"] == []
    assert result["candidate_count"] == 1
    assert registry_after == registry_before == {}
    assert not (main.PARALLEL_ROOT / ".baseline-registry.lock").exists()
    assert (main.CANDIDATE_ROOT / "CYCLE-ONLY-CANDIDATE.json").is_file()
    assert main.FROZEN_BASELINE == frozen_before


def _protected_change_fixture(tmp_path, monkeypatch, *, rollback):
    source = Path(main.__file__).resolve()
    original = source.read_text(encoding="utf-8")
    modified = original.replace(
        'if baseline_id == "V3.5":\n        raise BaselineRegistrationError(',
        'if baseline_id != "V3.5":\n        raise BaselineRegistrationError(',
        1,
    )
    assert modified != original
    target = tmp_path / "isolated_project" / "app" / "main.py"
    target.parent.mkdir(parents=True)
    target.write_text(modified if rollback else original, encoding="utf-8")

    change_root = tmp_path / "agent_changes"
    change_root.mkdir()
    monkeypatch.setattr(main, "__file__", str(target))
    monkeypatch.setattr(main, "AGENT_CHANGE_ROOT", change_root)
    monkeypatch.setattr(
        main,
        "_agent_change_target",
        lambda _relative_path: (target, "app/main.py"),
    )

    proposal_id = "CHG_20260101_ABCDEF01"
    backup_rel = Path("backups") / f"{proposal_id}_main.py.bak"
    proposal = {
        "proposal_id": proposal_id,
        "path": "app/main.py",
        "status": "APPLIED_UNVERIFIED" if rollback else "PENDING_APPROVAL",
        "original_sha256": hashlib.sha256(original.encode("utf-8")).hexdigest(),
        "proposed_sha256": hashlib.sha256(modified.encode("utf-8")).hexdigest(),
        "original_content": original,
        "proposed_content": modified,
        "backup_path": str(backup_rel) if rollback else None,
    }
    proposal_path = change_root / f"{proposal_id}.json"
    proposal_path.write_text(json.dumps(proposal), encoding="utf-8")
    backup_path = change_root / backup_rel
    if rollback:
        backup_path.parent.mkdir(parents=True)
        backup_path.write_text(original, encoding="utf-8")
    return proposal_id, target, original, modified, proposal_path, backup_path


def test_code_change_approval_rejects_protected_v35_edits(
    tmp_path, monkeypatch, isolated_parallel_registry
):
    proposal_id, target, original, _modified, proposal_path, backup_path = (
        _protected_change_fixture(tmp_path, monkeypatch, rollback=False)
    )
    frozen_registry_record = _write_frozen_registry_fixture()
    frozen_record_before = hashlib.sha256(frozen_registry_record.read_bytes()).hexdigest()
    proposal_before = hashlib.sha256(proposal_path.read_bytes()).hexdigest()
    registry_before = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in main.PARALLEL_ROOT.glob("*.json")
    }

    with pytest.raises(main.HTTPException) as excinfo:
        main.ai_change_approve(
            proposal_id,
            {"approved": True, "confirmation": f"APPLY {proposal_id}"},
        )

    assert excinfo.value.status_code == 409
    assert "frozen V3.5" in str(excinfo.value.detail)
    assert target.read_text(encoding="utf-8") == original
    assert hashlib.sha256(proposal_path.read_bytes()).hexdigest() == proposal_before
    assert not backup_path.parent.exists()
    assert not (main.AGENT_CHANGE_ROOT / "events.jsonl").exists()
    assert hashlib.sha256(frozen_registry_record.read_bytes()).hexdigest() == frozen_record_before
    assert {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in main.PARALLEL_ROOT.glob("*.json")
    } == registry_before


def test_code_change_rollback_rejects_protected_v35_edits(
    tmp_path, monkeypatch, isolated_parallel_registry
):
    proposal_id, target, original, modified, proposal_path, backup_path = (
        _protected_change_fixture(tmp_path, monkeypatch, rollback=True)
    )
    frozen_registry_record = _write_frozen_registry_fixture()
    frozen_record_before = hashlib.sha256(frozen_registry_record.read_bytes()).hexdigest()
    target_before = hashlib.sha256(target.read_bytes()).hexdigest()
    backup_before = hashlib.sha256(backup_path.read_bytes()).hexdigest()
    proposal_before = hashlib.sha256(proposal_path.read_bytes()).hexdigest()
    registry_before = {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in main.PARALLEL_ROOT.glob("*.json")
    }

    with pytest.raises(main.HTTPException) as excinfo:
        main.ai_change_rollback(
            proposal_id,
            {"approved": True, "confirmation": f"ROLLBACK {proposal_id}"},
        )

    assert excinfo.value.status_code == 409
    assert "frozen V3.5" in str(excinfo.value.detail)
    assert target.read_text(encoding="utf-8") == modified
    assert hashlib.sha256(target.read_bytes()).hexdigest() == target_before
    assert hashlib.sha256(backup_path.read_bytes()).hexdigest() == backup_before
    assert hashlib.sha256(proposal_path.read_bytes()).hexdigest() == proposal_before
    assert not (main.AGENT_CHANGE_ROOT / "events.jsonl").exists()
    assert hashlib.sha256(frozen_registry_record.read_bytes()).hexdigest() == frozen_record_before
    assert {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in main.PARALLEL_ROOT.glob("*.json")
    } == registry_before
    assert original != modified
