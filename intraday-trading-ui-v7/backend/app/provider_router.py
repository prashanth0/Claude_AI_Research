"""Provider-neutral eligibility and durable state. No provider I/O or credentials."""
from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

Provider = Literal["codex", "copilot"]
PROVIDERS = ("codex", "copilot")
MAX_REQUESTS, MAX_SESSIONS, MAX_CHANGES = 24, 4, 3
MAX_TOOLS, MAX_SECONDS = 20, 300
FRESH_SECONDS = 60
COOLDOWN = 15
AUTH_SECONDS = 1800


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Options(Record):
    cross: str | None = Field(None, pattern=r'^CROSS_(Cash|Decline|Resources|Quiet|Shock|Policy|Overnight|Reports|Restatement|Revision|Membership|Missing|Unknown|Repeated|Future|Invalid|Withdrawal|Guidance|Conflict|Split|Ownership|Sector|Null)_(3|5)_(prior|initial|early|full)_(Move|Divergence|Market|Quality|Event|Economy|Holders|Discover)$')
    external: str | None = Field(None, pattern=r'^EXT_(Divergence|Leadership|Reclass|Disinflation|Lag|Revision|Outflow|Quiet|MarketOnly|Overnight|Shock|Stronger|Inverse|Overlap|Missing|Conflict|Invalid|Future|NoExposure|Holiday|MixedContract|SessionError|Zero|Attribution)_(3|5)_(early|full)$')
    event: str | None = Field(None, pattern=r'^EVT_(Growth|Decline|Expansion|Capex|Debt|Dividend|Dilution|Purchase|Guidance|Regulation|Outage|Rumour|Conflict|Syndicated|Correction|Retraction|Holiday|Delayed|Future|Invalid|Overlap|Supplier|Ambiguous|Split|Analyst|Update)_(2|5)_(opening|initial|full)$')
    fundamental: str | None = Field(None, pattern=r'^FUND_(Growth|Compression|Divergence|Debt|Investment|Working|Exceptional|Dilution|Concentration|Revision|Conflict|Loss|Deficit|Missing|Mismatch|Unpriced|Bank|NBFC|Insurance|AMC|REIT|Other|Weakness|Discrepancy)_(annual|quarter)_(early|full)$')
    technical: str | None = Field(None, pattern=r'^TECH_(Rise|Fall|Range|Reverse|Divergence|Expansion|Contraction|Gap|Breakout|Failed|Flat|Dry)_(minute|hour|day|week)_(early|full)$')
    request_id: str = Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
    preference: Literal["auto", "codex", "copilot"] = "auto"
    failover: bool = True
    auto_resume: bool = False
    scenario: Literal["steady", "switch", "round_trip", "pause", "temporary", "rate"] = "steady"


class Signal(Record):
    """Every unknown mandatory property blocks use. Quota units stay provider-specific."""
    configured: bool = False
    authenticated: bool = False
    subscription: bool = False
    included: bool | None = None
    remaining: float | None = Field(default=None, ge=0)
    unit: str | None = None
    resets_at: float | None = None
    observed_at: float | None = None
    hard_zero_overage: bool = False
    isolated: bool = False
    structured: bool = False
    research_capable: bool = False
    authorized: bool = False
    mcp: bool = False
    health: Literal["OK", "RATE_LIMITED", "TEMPORARILY_UNAVAILABLE", "SECURITY_BLOCKED"] = "OK"
    retry_after: float = 0

    def state(self, now):
        if self.health == "SECURITY_BLOCKED":
            return self.health
        if not self.configured:
            return "NOT_CONFIGURED"
        if not self.authorized:
            return "DISABLED"
        if not self.authenticated:
            return "AUTHENTICATION_REQUIRED"
        if not self.subscription:
            return "SUBSCRIPTION_UNVERIFIED"
        if not self.isolated:
            return "ISOLATION_UNVERIFIED"
        if not self.hard_zero_overage:
            return "BILLING_UNVERIFIED"
        if self.observed_at is None or not 0 <= now - self.observed_at <= FRESH_SECONDS:
            return "USAGE_STALE"
        if self.included is None or self.remaining is None or not self.unit:
            return "USAGE_UNKNOWN"
        if not self.included or self.remaining <= 0:
            return "USAGE_EXHAUSTED"
        if self.resets_at is not None and self.resets_at <= now:
            return "USAGE_STALE"
        if not (self.structured and self.research_capable and self.mcp):
            return "CAPABILITY_UNAVAILABLE"
        if self.health != "OK":
            return self.health
        return "READY" if now >= self.retry_after else "COOLDOWN"


class Operation(Record):
    id: str
    at: str
    provider: Provider
    kind: Literal["plan", "decision", "synthesis", "tool"]
    status: Literal["PENDING", "COMPLETED", "FAILED", "AMBIGUOUS", "CANCELLED"] = "PENDING"


class Checkpoint(Record):
    domain_version: Literal["0.5A.1"] | None = None
    analysis: dict | None = None
    options: Options
    authorized_until: float
    owner: Provider | None = None
    sessions: int = 0
    changes: int = 0
    requests: dict[Provider, int] = Field(default_factory=lambda: dict.fromkeys(PROVIDERS, 0))
    active_seconds: float = 0
    last_active_at: float | None = None
    remaining: dict[str, float] = {}
    states: dict[Provider, str] = {}
    transitions: list[dict] = []
    operations: list[Operation] = []
    results: list[dict] = []
    fingerprints: dict[str, str] = {}
    completed: list[str] = []
    pending: list[str] = []
    cancelled: bool = False
    verified_at: str | None = None
    pause_reason: str | None = None
    recovered: Provider | None = None
    recovery_count: int = 0
    failed_at: dict[Provider, float] = {}
    simulated_time: float = 0
    revision: int = 0

    def budget(self, task):
        return dict(seconds=max(0, MAX_SECONDS - self.active_seconds),
                    tools=MAX_TOOLS-task.attempted_tools, requests=MAX_REQUESTS-task.model_calls,
                    sessions=MAX_SESSIONS-self.sessions, transitions=MAX_CHANGES-self.changes)


class Stop(RuntimeError):
    pass


def select(checkpoint, signals, now, *, available, authorized):
    if checkpoint.cancelled or not authorized or not available:
        raise Stop("TASK_NOT_ELIGIBLE")
    if set(signals) != set(PROVIDERS):
        raise Stop("UNAUTHORIZED_PROVIDER")
    states = {p: signals[p].state(now) for p in PROVIDERS}
    checkpoint.states = states
    active = checkpoint.owner
    if "SECURITY_BLOCKED" in states.values():
        raise Stop("SECURITY_BLOCKED")
    if active and states[active] == "READY":
        return active, "HEALTHY"
    if active and not checkpoint.options.failover:
        return None, "FAILOVER_DISABLED"
    first = checkpoint.options.preference
    order = PROVIDERS[::-1] if first == "copilot" else PROVIDERS
    if not active and not checkpoint.options.failover and states[order[0]] != "READY":
        return None, "FAILOVER_DISABLED"
    for provider in order:
        if states[provider] == "READY":
            if active and active != provider and checkpoint.changes >= MAX_CHANGES:
                raise Stop("TRANSITION_LIMIT")
            reason = states[active] if active else (
                "PREFERENCE" if provider == order[0] else states[order[0]])
            return provider, reason
    return None, "NO_ELIGIBLE_PROVIDER"


class UsageReceipt(Record):
    """Local adapter input only. Never accept account or quota assertions over HTTP."""
    provider: Provider
    authenticated: bool
    eligible: bool
    observed_at: float
    included: bool | None = None
    remaining: float | None = Field(default=None, ge=0)
    unit: Literal["window_percent", "ai_credits", "premium_requests"] | None = None
    resets_at: float | None = None
    paid_fallback_disabled: bool | None = None
    existing_credits_protected: bool | None = None
    enforced_mid_session: bool | None = None

    @model_validator(mode="after")
    def validate_percentage(self):
        if self.unit == "window_percent" and self.remaining is not None and self.remaining > 100:
            raise ValueError("Window percentage exceeds 100")
        return self

    def apply(self, provider, capabilities: Signal):
        # Revalidate mutable adapter input before copying into eligibility state.
        self = type(self).model_validate(self.model_dump())
        if provider != self.provider:
            raise Stop("MISATTRIBUTED_USAGE")
        if self.unit and ((provider == "codex") != (self.unit == "window_percent")):
            raise Stop("INCOMPATIBLE_USAGE_UNITS")
        safe = (self.paid_fallback_disabled is True and self.enforced_mid_session is True
                and self.existing_credits_protected is True)
        return capabilities.model_copy(update=dict(
            authenticated=self.authenticated, subscription=self.eligible, observed_at=self.observed_at,
            included=self.included, remaining=self.remaining, unit=self.unit, resets_at=self.resets_at,
            hard_zero_overage=safe))
