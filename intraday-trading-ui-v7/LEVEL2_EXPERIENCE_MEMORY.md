# V7 Level 2 — Persistent Experience Memory

This patch adds a persistent experience ledger to the existing V7 chat and agent.

## Behaviour
- Agent research task outcomes are recorded with status, task reference, and a bounded reusable lesson.
- Code-change verification results are recorded as verified success/failure metadata. Raw stdout/stderr and full prompts are not copied into the memory ledger.
- AI failure diagnoses are saved as **unverified diagnoses**. A diagnosis is not considered a fix until a separate proposal is approved, applied, and verified.
- Relevant lessons are retrieved using bounded lexical similarity and added to future chat prompts. The prompt explicitly says current project evidence takes precedence and past lessons must be checked for applicability.
- Lessons persist in `research_workspace/ledger/agent_experience_memory.jsonl` under the configured agent root.
- The chat UI exposes a searchable lesson list and a manual lesson form. Manual entries cannot claim independently verified success/failure.
- Secret-like API key text is rejected. Memory reads and retrieval are bounded; malformed ledger lines are ignored.

## What this is not
- It does not fine-tune Gemini or change model weights.
- It does not autonomously rewrite the agent, freeze candidates, or place orders.
- It does not blindly execute a previous repair. Changes still use the approval-gated change workflow and verification.

## Apply
Stop V7, back up `backend/app/main.py`, `frontend/src/app/api.service.ts`, `frontend/src/app/app.component.ts`, and `frontend/src/app/app.component.html`, then extract the patch over the existing V7 project preserving relative paths. Restart using the existing Windows startup method. Do not replace `.env`, dependencies, frozen V3.5, market data, or research outputs.

## Checks performed in the patch workspace
- `python -m py_compile backend/app/main.py`: passed.
- `python -m pytest tests/test_agent_experience_memory.py tests/test_provider_smoke.py -q`: 8 passed.
- Angular compiler/template check (`node node_modules/@angular/compiler-cli/bundles/src/bin/ngc.js -p frontend/tsconfig.app.json`): passed.
- Full Angular production bundle remains unverified in this Linux runner because the supplied `node_modules` contains `@esbuild/win32-x64`; the Linux-native `ng build` fails before compilation. Run the normal Windows build to validate the target runtime.
- The pre-existing Playwright browser test is blocked in this runner with `ERR_BLOCKED_BY_ADMINISTRATOR`; it is not counted as passed.
