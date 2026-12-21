# Backend integration

The V7 FastAPI application registers a separate `/api/research-agent` router. It does not route through the legacy `/api/ai/agent` path, which can run strategy evaluation and candidate discovery.

| Route | Behavior |
|---|---|
| `GET /readiness` | Reports deterministic-local mode, supported instruments/domains, limits, and disabled external execution without reading provider configuration or credentials. |
| `GET /tasks?limit=...` | Lists isolated local agent task records. |
| `POST /tasks` | Validates and starts one bounded local task; returns HTTP 202. |
| `GET /tasks/{task_id}` | Returns task status; completed records revalidate citations. |
| `POST /tasks/{task_id}/cancel` | Cancels a running task and persists cancellation, including cancellation-before-start. |

`backend/app/research_agent.py` uses strict Pydantic request/output models, discovers the local MCP catalog at runtime, validates tool arguments and results against discovered schemas, enforces task scope, and handles failure statuses explicitly. A single-active-task cap, repeated-action stop, duration/iteration/tool-call bounds, and explicit external-model denial were added or verified.

`backend/app/mcp_stdio_client.py` launches only the fixed local server, negotiates the installed MCP protocol, and closes the child process on completion or cancellation. The existing V7 admission, financial, citation, history, and local audit services remain the source of evidence decisions; no data files or dependencies were changed.

Task state defaults to `backend/data/research_agent_tasks` and can be redirected with `INTRADAY_RESEARCH_AGENT_TASK_ROOT`. It is separate from historical research artifacts. Actual-only findings are withheld from persistent task records; synthetic results remain labelled.

The local synthetic end-to-end test discovered all seven tools, performed five tool calls, independently checked the expected synthetic revenue citation, and completed with verified synthetic evidence. The actual-only localhost workflow found zero eligible sources and correctly returned `INSUFFICIENT_EVIDENCE`.

No external model, provider, market-data, or authenticated request was made. No strategy evaluator or registry mutation was invoked.
