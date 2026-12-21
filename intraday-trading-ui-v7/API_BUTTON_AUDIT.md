# V7 UI-to-API audit and response-state fix

## Verified UI action mappings

| UI action | Frontend handler | HTTP endpoint | Expected behavior |
|---|---|---|---|
| Top Run button with Intraday selected | `runToday()` | `POST /api/agent/run` | Starts intraday collector/research job |
| Top Run button with Delivery/Swing selected | `runDelivery()` | `POST /api/delivery/run` | Starts V1.36 → validate → V1.35 → validate |
| Delivery page Run button | `runDelivery()` | `POST /api/delivery/run` | Same Delivery/Swing pipeline |
| Auto Research toggle | `toggleAuto()` | `GET/POST /api/auto` | Reads or updates auto preference |
| AI Research Cycle buttons | `runResearchCycle()` | `POST /api/research/cycle` | Runs research cycle |
| Evaluate selected day | `runDayEvaluation()` | `POST /api/evaluation/run-day` | Evaluates selected completed day |
| Evaluate all days | `runAllEvaluations()` | `POST /api/evaluation/run-all` | Evaluates all eligible completed days |
| AI Chat send | `sendChat()` | `POST /api/ai/chat` | Sends research-aware chat request |
| AI Agent mode send | `sendChat(..., 'agentic')` | `POST /api/ai/agent` | Starts agentic research task |
| Generate candidate ideas | `refreshCandidates()` | `POST /api/parallel/generate` | Generates candidate proposals; does not freeze them |
| Freeze candidate | `freezeCandidate()` | `POST /api/parallel/freeze` | Freezes only the explicitly selected candidate |
| Review baseline | `reviewBaseline()` | `POST /api/parallel/review/{baseline_id}` | Reads a baseline health review |
| Delete candidate baseline | `deleteBaseline()` | `DELETE /api/parallel/{baseline_id}` | Deletes candidate definition only; V3.5 delete is guarded in UI |
| Create day investigation | `investigateDay()` | `POST /api/proposals` | Creates a research question, not a strategy verdict |
| Open day details | `openDay()` | `GET /api/day/{day}` | Loads selected day |
| Open stock detail | `openStock()` | `GET /api/day/{day}/stock/{ticker}` | Loads selected stock evidence |
| Load day baseline comparison | `loadDayReport()` | `GET /api/day/{day}/baselines` | Reads day-level comparison |
| Open task history | `refreshAgentWorkspace()` | `GET /api/ai/tasks`, `GET /api/ai/governance` | Reads task ledger and governance |
| Open task | `openTask()` | `GET /api/ai/tasks/{task_id}` | Reads persisted task details |

## Response handling changes

- The top Run button now dispatches to the endpoint for the currently selected lab. This avoids sending a Delivery/Swing click to the Intraday endpoint or vice versa.
- Run POSTs wait up to 20 seconds for the initial API response and show a blocking spinner while waiting.
- A timeout or unreachable backend shows a dedicated error page with retry/reload actions.
- Status GETs have a 15-second timeout and poll every 3 seconds only while a job is `RUNNING`. They stop polling when a job is idle or terminal; no continuous one-second run-status traffic.
- Delivery/Swing and Intraday keep separate endpoints and job-state displays. No backend research logic, outputs, or frozen V3.5 rules were intentionally changed.

## Verification limits

The source-level route and button mapping audit can be checked offline. A full Angular production build in the Linux packaging environment is blocked because this ZIP contains the Windows `@esbuild/win32-x64` native binary. This does not establish that the Windows build fails; run the build on the target Windows environment to complete that verification.
