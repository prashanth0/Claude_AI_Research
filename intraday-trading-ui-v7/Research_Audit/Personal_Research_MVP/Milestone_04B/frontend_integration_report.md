# Frontend integration

The existing standalone Angular V7 application now includes a separate **Research Agent** navigation view. The existing strategy-oriented AI Research and AI Chat tabs were not repurposed.

The view lets the user choose a supported NSE instrument, write an objective, select domains, choose actual-only or explicitly fictional synthetic mode, and opt into revalidated local history. It submits to the local research-agent API, polls task status, supports cancellation and task reopening, and displays the plan, bounded tool activity, findings with citation IDs/fingerprints, draft hypotheses, domain availability, missing information, contradictions, and limitations.

The interface prominently identifies deterministic offline execution. Genuine LLM execution is not offered as an enabled option. Unsupported domains display an unavailable-evidence marker; synthetic output remains labelled.

**Browser verification:** the V7 page was opened at `/#research-agent`, an actual-only task was submitted and polled to `INSUFFICIENT_EVIDENCE`, and the UI displayed the no-eligible-evidence reason. All observed page resources were served from `127.0.0.1:4200` or `127.0.0.1:8000`. No production or authenticated workflow was involved.

This verifies the actual localhost Angular-to-FastAPI path and unavailable-evidence presentation. It does not establish genuine company research findings or autonomous LLM capability.
