# Proposal only — genuine LLM authorization

**No model execution is authorized by this proposal.** The current Research Agent is deterministic and offline. Provider credentials/configuration were not inspected, and no provider was contacted.

## Current state

- API requests for `GENUINE_LLM` are rejected with HTTP 403.
- `EXTERNAL_MODEL_EXECUTION_ENABLED` is false and the configured maximum external cost is $0.
- Provider-named classes expose a structured transport contract only; no provider SDK client, authentication, or network transport is connected.
- Current cost/token checks consume model-reported usage after generation. They are not a pre-call spend guarantee. That is a blocker to enabling a paid provider.

## Authorization decisions needed

Before any LLM call, the owner would need to select one provider and exact model, approve which evidence and task content may be transmitted, set retention/training/privacy terms, approve a hard per-task and monthly spend ceiling, and authorize one narrowly scoped test. Provider pricing and account entitlements have not been checked, so expected cost is **unknown**.

## Engineering prerequisites

1. Implement a provider-specific structured-output transport with no secret values in request logs, task records, exceptions, or browser responses.
2. Load credentials only from an approved OS secret store or protected service identity. Never request keys, passwords, PINs, MFA secrets, or private keys in chat.
3. Add model-specific input-token counting and a maximum-output token reservation, plus published-rate cost estimation before each request. Reject calls when rates or estimates are unavailable or the remaining hard budget is exceeded.
4. Enforce one active task, a fixed request count, deadline, retry policy of zero or explicitly approved bounded retries, and cancellation that aborts the provider request.
5. Add an outbound destination allowlist and verify that no tool result can trigger browsing, data acquisition, shell access, strategy evaluation, registry mutation, or trading.
6. Define prompt-injection handling, evidence redaction, data retention, deletion, audit fields, provider response storage, and human review before factual conclusions are shown.
7. Test with synthetic-only fixtures and a provider mock first; separately verify the actual provider contract without sending market evidence.

## Proposed first authorization shape

If the owner later chooses to proceed, authorize one named provider/model, one synthetic-only research task, one local user, no retries, one concurrent request, an owner-selected dollar ceiling, and an explicit retention window. Actual company documents, historical datasets, credentials, market-data requests, strategy evaluation, and live workflows remain out of scope unless separately authorized.

No provider, region, pricing, spend, retention period, or account entitlement is assumed here. This proposal is not permission to implement or execute the call.
