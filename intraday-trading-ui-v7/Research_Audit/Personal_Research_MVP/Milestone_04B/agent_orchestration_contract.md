# Personal Research MVP 0.4B — Agent orchestration contract

## Execution boundary

- The API accepts one NSE instrument, an objective, requested domains, an evidence mode, and an explicit local-history choice.
- Default execution is `DETERMINISTIC_LOCAL`. `GENUINE_LLM` requests are rejected with HTTP 403. No provider transport or external model is connected.
- Actual evidence is the default. Synthetic access requires selecting `SYNTHETIC_DEMO`; all such results stay labelled synthetic.
- The orchestrator dynamically discovers the seven local MCP tools, verifies their closed schemas and structured results, and calls only the fixed local stdio server.
- Tool calls must retain the task's instrument and evidence mode; calls cannot add a historical cutoff or broaden requested brief domains. History search is blocked unless selected.
- At most one orchestrator task runs at once. Per-task limits are 24 model-policy calls, 8 tool calls, 12 iterations, 90 seconds, 8,192 reported tokens, and 1,024 output tokens per call. External cost limit is $0 and external model execution is false.
- Cancellation, repeated-action detection, unavailable evidence, rejected citations, and limit stops are explicit task statuses.

## Task and output

The local task record contains a task UUID, NSE instrument identity, objective, requested domains, evidence/execution mode, timestamps, status, plan revisions, sanitized tool-call summaries, findings, draft hypotheses, gaps, contradictions, unsupported claims, domain status, citations, and limitations.

Observed findings and derived calculations remain separate from draft hypotheses. Every accepted finding has verified citation IDs and evidence mode. Citation verification establishes source-record linkage; it does not certify the economic interpretation. For actual-only tasks, the persistent store strips findings and hypotheses; reopening a completed record revalidates citations before displaying the stored result.

## Domain contract

All domains can be requested to expose unsupported coverage. Only `fundamental_analysis` and `technical_analysis` have local tool contracts. Locally present examples for these domains are synthetic. Unsupported domains return unavailable/insufficient status rather than fabricated coverage.

## Important limitations

- No actual evidence is currently eligible for the selected Reliance scope; an actual-only request abstains.
- The deterministic fixture policy creates plans and tool decisions but does not reason like an LLM.
- Revalidated task history is not yet a full evidence-backed memory-retrieval system. Stale citations are excluded; substantive history reuse remains limited.
- Provider-named model classes are structured transport interfaces only. They are not wired to SDKs, credentials, or network transport.
- Cost and token usage are checked from model-reported usage after a call. External execution remains disabled; a separately authorized implementation must add preflight cost/token estimation and a hard stop before enabling any provider call.
