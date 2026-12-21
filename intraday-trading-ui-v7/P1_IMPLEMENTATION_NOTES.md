# V7 P1 — AI Agent & Research Governance Foundation

## Included

- Persistent agent task records remain in the existing `research_workspace/ledger` directory.
- Added read-only API endpoints: `GET /api/ai/tasks`, `GET /api/ai/tasks/{task_id}`, and `GET /api/ai/governance`. These inspect records and policy; they do not run research.
- Agent task records now include a plan, parent task ID, checkpoints, evidence manifest, verification checks, and known limitations.
- Child continuation tasks can reuse successful parent checkpoints and rerun only steps that were not successfully completed. Reused work is marked `SKIPPED_REUSED`; it is not represented as newly executed.
- Added the V7 chat task ledger and task detail view, governance/policy view, evidence summary, and verification status.
- Chat history and the latest task are saved in browser local storage on the current browser profile. Backend task records remain on disk in the configured research workspace.
- Frozen V3.5 policy remains explicit; the agent workflow does not freeze candidates or place live orders.

## New API contracts

- `GET /api/ai/tasks?limit=50&status=SUCCEEDED` — newest persisted tasks, maximum 200.
- `GET /api/ai/tasks/{task_id}` — one task record by validated task ID.
- `GET /api/ai/governance` — frozen references, principles, declared agent permissions, and ledger location.
- `POST /api/ai/agent` now accepts optional `parent_task_id` and `context_scope` fields.

## Important limitations

- Agentic research is still a bounded synchronous workflow. This change does not claim to provide arbitrary code editing, an unrestricted universal tool runner, or true background job scheduling.
- Browser chat history is local to that browser profile; it is not synced across devices. Agent task records are persisted on the backend.
- Governance endpoint content documents the current policy; it is not a hardened security sandbox. Sensitive actions must continue to be explicitly controlled at their API/tool boundaries.
- A successful task or build is not evidence of strategy profitability. Historical evaluation does not establish a live trading edge.

## Validation performed for this build

- Python backend syntax compilation passed.
- API smoke tests passed for governance, an empty task ledger, and invalid task-ID rejection.
- Parent/child task tests passed for durable task records and reuse of completed checkpoints without repeating completed steps.
- TypeScript `tsc --noEmit -p tsconfig.app.json` passed.
- Full Angular production build could not be completed in the Linux build environment because the supplied ZIP contains the Windows `esbuild` native binary; installing the Linux binary timed out. Re-run the normal existing Windows build locally to complete the Angular template/production-build check.
