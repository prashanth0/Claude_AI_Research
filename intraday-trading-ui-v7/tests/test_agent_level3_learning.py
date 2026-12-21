"""Level 3 measured workflow improvement tests; all writes isolated to tmp_path."""
import importlib, json, sys
from pathlib import Path
import pytest
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
main = importlib.import_module("backend.app.main")

@pytest.fixture
def learning_store(tmp_path, monkeypatch):
    ledger = tmp_path / "ledger"; ledger.mkdir()
    monkeypatch.setattr(main, "V5_LEDGER", ledger)
    monkeypatch.setattr(main, "LEARNING_EXPERIMENTS_PATH", ledger / "agent_learning_experiments.jsonl")
    monkeypatch.setattr(main, "LEARNING_POLICY_PATH", ledger / "agent_learning_policy.json")
    return ledger

def cases(baseline, candidate, n=10):
    return [{"baseline_success": baseline, "candidate_success": candidate, "evidence_ref": f"test-case-{i}"} for i in range(n)]

def test_candidate_evaluated_on_time_ordered_holdout(learning_store):
    result = main.ai_learning_create({"candidate_name":"lesson-first workflow", "cases":cases(False, True)})
    e = result["experiment"]
    assert e["status"] == "ELIGIBLE_FOR_REVIEW"
    assert e["train_count"] == 7 and e["holdout_count"] == 3
    assert e["holdout_delta"] == 1.0
    assert e["evidence_quality"] == "OPERATOR_SUBMITTED_NEEDS_AUDIT"

def test_poor_candidate_not_promotable(learning_store):
    result = main.ai_learning_create({"candidate_name":"worse workflow", "cases":cases(True, False)})
    assert result["experiment"]["status"] == "NOT_PROMOTABLE"
    with pytest.raises(main.HTTPException) as exc:
        main.ai_learning_promote(result["experiment"]["experiment_id"], {"approved":True,"confirmation":f"PROMOTE {result['experiment']['experiment_id']}"})
    assert exc.value.status_code == 409

def test_requires_minimum_cases_and_evidence_refs(learning_store):
    with pytest.raises(main.HTTPException) as exc:
        main.ai_learning_create({"candidate_name":"tiny", "cases":cases(True, True, 9)})
    assert exc.value.status_code == 400
    bad = cases(True, True); bad[0].pop("evidence_ref")
    with pytest.raises(main.HTTPException) as exc:
        main.ai_learning_create({"candidate_name":"missing evidence", "cases":bad})
    assert exc.value.status_code == 400

def test_rejects_integer_instead_of_boolean(learning_store):
    bad = cases(True, True); bad[0]["candidate_success"] = 1
    with pytest.raises(main.HTTPException):
        main.ai_learning_create({"candidate_name":"bad types", "cases":bad})

def test_promotion_requires_exact_explicit_approval(learning_store):
    e = main.ai_learning_create({"candidate_name":"verified workflow preference", "cases":cases(False, True)})["experiment"]
    with pytest.raises(main.HTTPException) as exc:
        main.ai_learning_promote(e["experiment_id"], {"approved":True,"confirmation":"yes"})
    assert exc.value.status_code == 400
    result = main.ai_learning_promote(e["experiment_id"], {"approved":True,"confirmation":f"PROMOTE {e['experiment_id']}"})
    assert result["promoted"] is True
    assert json.loads((learning_store / "agent_learning_policy.json").read_text())["active_approach"] == "verified workflow preference"

def test_policy_is_used_as_preference_in_chat_prompt(learning_store):
    (learning_store / "agent_learning_policy.json").write_text(json.dumps({"active_approach":"inspect failing test before editing"}))
    prompt = main._build_chat_prompt("test", [], targeted_context={"fixture":"safe"})
    assert "inspect failing test before editing" in prompt
    assert "Do not infer that this approach is profitable" in prompt

def test_learning_endpoints_are_registered():
    paths = {r.path for r in main.app.routes}
    assert "/api/ai/learning" in paths
    assert "/api/ai/learning/experiments" in paths
    assert "/api/ai/learning/experiments/{experiment_id}/promote" in paths
