"""Offline-only evidence matrix for future genuine provider execution."""
from __future__ import annotations

from pathlib import Path
from types import MappingProxyType

from . import research_providers as providers


VERDICT = "BLOCKED_WITH_EXACT_REMAINING_REQUIREMENTS"
COPILOT_SDK_VERSION = "2.0.14"
COPILOT_CLI_VERSION = "1.0.127"
COPILOT_WORKER_LOCK = "242b09488ecf8ffa932922b4ca04b878158ac17d73f9ca84aa7b018f816f90ff"


def _gate(requirement: str, state: str, evidence: str, owner_action: str) -> dict:
    if state not in {"VERIFIED", "PARTIAL", "BLOCKED", "UNKNOWN"}:
        raise ValueError("Invalid readiness state")
    return {
        "requirement": requirement,
        "state": state,
        "evidence": evidence,
        "owner_action": owner_action,
    }


def _common() -> list[dict]:
    return [
        _gate(
            "One durable task reservation",
            "VERIFIED",
            "V7 consumes one local reservation marker before a genuine provider can be contacted.",
            "Preserve the one-session authorization window; do not reset the marker.",
        ),
        _gate(
            "Read-only V7 tool broker",
            "VERIFIED",
            "The provider never receives direct MCP tool access. V7 dispatches bounded local calls, and synthetic citation verification is one-use and nonpersistent without save/history grants.",
            "Preserve the existing seven-tool catalog and the subscription path's save=false enforcement.",
        ),
        _gate(
            "Task limits",
            "VERIFIED",
            "Proposal is one session, 24 model requests, 20 MCP calls, 300 seconds, 65,536 total tokens, 3,000 output tokens per call, zero cost and no paid fallback.",
            "Approve these exact limits and no retries, unattended recovery or direct API fallback.",
        ),
        _gate(
            "Genuine provider factory",
            "BLOCKED",
            "APPROVED_SUBSCRIPTIONS is an immutable empty mapping in the current backend.",
            "Register no factory until every provider-specific prerequisite is independently verified.",
        ),
    ]


def codex() -> dict:
    executable = providers.codex_executable()
    gates = _common() + [
        _gate(
            "Local reviewed app-server binary",
            "VERIFIED" if executable else "BLOCKED",
            (
                f"Reviewed signed OpenAI 0.178.0-alpha.5 runtime discovered at {executable}; "
                f"SHA-256 {providers.CLI_DIGEST}."
                if executable
                else "No Codex runtime was discovered."
            ),
            "Do not launch; use the reviewed binary only for the separately authorized read-only entitlement check.",
        ),
        _gate(
            "Authenticated subscription entitlement",
            "UNKNOWN",
            "Owner reports ChatGPT Plus; the current offline review performs no account or entitlement read.",
            "Separately authorize one read-only account and rate-limit check for the intended personal account, with token refresh disabled.",
        ),
        _gate(
            "Included-only billing",
            "BLOCKED",
            "Existing credits can be consumed after included usage; a quota snapshot does not reserve or disable paid usage.",
            "Demonstrate a provider-enforced durable block on all additional credit use, including in-flight exhaustion, or report that no chargeable balance/path exists.",
        ),
        _gate(
            "Filesystem, shell and child-process containment",
            "BLOCKED",
            "Offline read-only configuration exists, but a previous Windows job control allowed a harmless child process.",
            "Use and independently test a dedicated restricted identity or managed isolated host with no workspace mounts and verified child/process denial.",
        ),
        _gate(
            "Provider-only network policy",
            "BLOCKED",
            "Proxy variables and negative offline checks exist; authenticated provider egress has no enforced destination allowlist.",
            "Provision a separately reviewed gateway that permits only the exact Codex service destinations and blocks localhost, DNS alternatives and unrelated egress.",
        ),
        _gate(
            "Authenticated cancellation and teardown",
            "UNKNOWN",
            "Turn interruption code exists but no authenticated turn has tested positive termination and usage reconciliation.",
            "Authorize an isolated test that proves interruption, process exit, no child survivors and reconciled usage before a research launch.",
        ),
    ]
    return {
        "provider": "codex",
        "name": "Codex app-server · ChatGPT Plus",
        "state": "BLOCKED",
        "offline_local": {
            "binary_discovered": bool(executable),
            "binary_on_path": bool(executable and Path(executable).name == "codex.exe"),
            "binary_sha256": providers.CLI_DIGEST if executable else None,
            "transport": "existing adapter, not launched",
        },
        "gates": gates,
    }


def copilot() -> dict:
    worker = Path(__file__).resolve().parents[3] / "copilot-worker-04c4a"
    worker_verified = (
        worker / "Scripts/python.exe"
    ).is_file() and (
        worker / "Lib/site-packages/microsoft_copilot_sdk-2.0.14.dist-info/METADATA"
    ).is_file()
    gates = _common() + [
        _gate(
            "Pinned SDK and worker",
            "VERIFIED" if worker_verified else "BLOCKED",
            (
                f"Copilot CLI {COPILOT_CLI_VERSION}; SDK {COPILOT_SDK_VERSION}; "
                f"14-package worker lock {COPILOT_WORKER_LOCK}."
            ),
            "Keep the worker unchanged and recheck all 1,013 dependency record hashes at execution time.",
        ),
        _gate(
            "Authenticated subscription entitlement",
            "UNKNOWN",
            "Owner reports Copilot Pro; local CLI installation and SDK protocol replay do not prove a usable personal seat or SDK entitlement.",
            "Separately authorize owner-mediated personal sign-in and a read-only entitlement/usage check; exclude organization fallback, BYOK and inherited tokens.",
        ),
        _gate(
            "Included-only billing",
            "BLOCKED",
            "No current account budget was inspected; alerts and local token limits cannot enforce zero paid usage.",
            "Confirm the applicable personal AI-credit budget is USD 0 with hard enforcement for SDK requests, no alternate payer and no pre-existing paid balance path.",
        ),
        _gate(
            "Filesystem, shell and child-process containment",
            "PARTIAL",
            "The SDK bridge rejects native tool and permission events, and the replay worker uses a disposable profile, but a venv is not OS isolation.",
            "Use the dedicated restricted identity or isolated host described for Codex and prove denied shell, file, child-process and unrelated MCP access under authenticated operation.",
        ),
        _gate(
            "Provider-only network policy",
            "BLOCKED",
            "Offline replay uses a sink proxy; an authenticated SDK network path and provider-only destination boundary are unverified.",
            "Provision a reviewed provider-only gateway and negative-test unrelated DNS, localhost and alternate egress.",
        ),
        _gate(
            "Authenticated cancellation and usage reconciliation",
            "UNKNOWN",
            "SessionBridge abort and event rejection pass offline tests; actual SDK session cancellation and final premium-usage events are unverified.",
            "Authorize an isolated abort test with positive teardown and a provider-confirmed usage receipt before launch.",
        ),
    ]
    return {
        "provider": "copilot",
        "name": "GitHub Copilot Pro · SDK",
        "state": "BLOCKED",
        "offline_local": {
            "cli_version": COPILOT_CLI_VERSION,
            "sdk_version": COPILOT_SDK_VERSION,
            "worker_lock": COPILOT_WORKER_LOCK,
            "worker_detected": worker_verified,
            "genuine_session": False,
        },
        "gates": gates,
    }


def matrix() -> dict:
    rows = (codex(), copilot())
    return {
        "verdict": VERDICT,
        "execution_authorized": False,
        "provider_factories": dict(providers.APPROVED_SUBSCRIPTIONS),
        "limits": dict(providers.SESSION_LIMITS),
        "providers": list(rows),
        "shared_invariants": [
            "Use only fictional evidence and the existing seven-tool local MCP server.",
            "The provider proposes structured actions; V7 owns every tool dispatch and citation check.",
            "No direct API, paid fallback, credential export, arbitrary terminal or code modification.",
            "Automatic initially prefers Codex only in verified simulated routing; a genuine switch requires fresh eligibility on both providers.",
            "Pause when neither provider is eligible. Never switch to bypass security, billing or ambiguity.",
        ],
    }


assert isinstance(providers.APPROVED_SUBSCRIPTIONS, MappingProxyType)
