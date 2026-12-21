# Regression and acceptance report — Milestone 0.4B

## Results

- Complete V7 backend test suite: **137 passed**, with one existing Starlette/AnyIO deprecation warning.
- Focused Research Agent tests: **15 passed**.
- Existing local MCP regression tests: **7 passed**.
- Angular production build: **PASS**.
- Localhost Angular-to-FastAPI workflow: **PASS for transport and UI behavior**; the actual-only task correctly ended `INSUFFICIENT_EVIDENCE`.
- Synthetic local MCP orchestration: **PASS**; all seven tools were dynamically discovered and five bounded calls produced explicitly synthetic, citation-verified output.

The test module covers synthetic completion, actual-only abstention, unavailable fiscal periods, fiscal-range expansion, conflicting observations, invalid-citation removal, unauthorized tools, request-scope expansion, repeated actions, cancellation/concurrency limits, stale memory, malicious instructions, deterministic outputs, external-model rejection, and readiness reporting.

## Boundary checks

- No provider authentication, credentials, provider/data requests, external model requests, strategy evaluation, registry mutation, trading, or dependency changes.
- Synthetic MCP integration copied the existing fixture files into one unique `Milestone_04A/test_<id>` directory and removed that exact directory in fixture cleanup. No test-run directories remained after completion.
- Browser resource inspection found only localhost Angular and FastAPI origins.
- Backend task storage for the browser test was directed to a temporary directory, not historical research artifacts.

## Interpretation

The successful synthetic run verifies the local protocol/orchestrator path, not genuine market or issuer evidence. The browser test proves the actual UI-to-API integration for an unavailable actual-evidence request; it does not prove a positive actual-evidence workflow. This milestone does not deliver autonomous LLM reasoning.
