# V7 Level 3 — Measured Workflow Improvement

## What it adds
- Persistent learning experiment ledger: `research_workspace/ledger/agent_learning_experiments.jsonl`.
- A time-ordered split: first 70% train, final 30% holdout (at least 3 holdout cases).
- Paired baseline/candidate boolean success outcomes with an evidence reference per case.
- Promotion screening: candidate must be non-worse on train and improve holdout success rate by at least 10 percentage points with at least one additional holdout success.
- Explicit operator approval to promote a workflow preference to `agent_learning_policy.json`.
- The selected preference is added to the chat prompt as a preference only. Current evidence and safety policies take priority.
- UI to inspect experiments and review/promote eligible workflow approaches.

## Critical limits
- Cases are operator-submitted and labeled `OPERATOR_SUBMITTED_NEEDS_AUDIT`. The gate does not independently prove that evidence references are truthful, nor establish statistical significance or causality.
- Re-run with fresh unseen cases and audit the evidence before trusting a promotion.
- Promotion changes only workflow-preference metadata. It does not update Gemini/model weights, source code, trading rules, frozen V3.5, research outputs, or live-order behavior.
- No automatic promotion. Explicit confirmation is required.

## API
- `GET /api/ai/learning`
- `POST /api/ai/learning/experiments`
- `POST /api/ai/learning/experiments/{experiment_id}/promote` with `approved: true` and confirmation `PROMOTE <experiment_id>`.

Case example:
```json
[
  {"baseline_success": false, "candidate_success": true, "evidence_ref": "task-or-test-id-1"},
  {"baseline_success": true, "candidate_success": true, "evidence_ref": "task-or-test-id-2"}
]
```
Provide at least 10 cases in chronological order.

## Checks performed in the Linux test workspace
- Python syntax compilation: PASS
- Level 3 and Level 2 experience tests: 12 passed
- Level 3 + Level 2 + provider smoke tests: 15 passed
- Angular compiler/template type-check: PASS
- Full production bundle and browser test: not run for this patch; Windows runtime is the intended deployment.
