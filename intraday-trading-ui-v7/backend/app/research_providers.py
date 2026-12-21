"""Provider choices and the one-shot local research policy. No login, purchase or fallback."""
from __future__ import annotations

import asyncio
import hashlib
import tempfile
import importlib.util
import os
from pathlib import Path
import shutil
from types import MappingProxyType
from typing import Literal

from fastapi import HTTPException

from .research_tool_audit import safe_directory

ProviderId = Literal["deterministic_fixture", "codex", "copilot", "openai", "gemini", "local"]
FIXTURE = "deterministic_fixture"
DEMO = "Fictional Demo Group"
OBJECTIVE = (
    "Investigate Fictional Demo Group across FY 2022-23 through FY 2024-25. "
    "Assess revenue growth, profitability, operating cash flow and financial leverage. "
    "Verify citations, identify contradictory or missing evidence and draft research hypotheses."
)
SESSION_LIMITS = {"sessions": 1, "max_tool_calls": 20, "max_duration_seconds": 300,
                  "max_model_requests": 24, "max_total_tokens": 65536,
                  "max_output_tokens_per_call": 3000, "max_additional_cost_usd": 0,
                  "allow_paid_fallback": False}
# Reviewed local Codex extension binary: signed OpenAI 0.178.0-alpha.5.
CLI_DIGEST = "6f212784bac8fed8614e971c6a72e2fcbc4fdeee47fa9e2791dd5bac6bdbd1b1"
DATA = Path(__file__).resolve().parents[1] / "data" / "subscription_04c2"


def offline() -> bool:
    return os.getenv("INTRADAY_OFFLINE_MODE", "").lower() in {"1", "true", "yes", "on"}


def codex_executable() -> str | None:
    path = shutil.which("codex.exe")
    if path:
        return path
    profile = os.environ.get("USERPROFILE")
    if not profile:
        return None
    extensions = Path(profile) / ".vscode" / "extensions"
    candidates = sorted(
        extensions.glob("openai.chatgpt-*-win32-x64/bin/windows-x86_64/codex.exe"),
        reverse=True,
    )
    return str(candidates[0]) if candidates else None


async def codex_auth_status() -> str:
    """Explicit account-only probe using a fresh stdio process and no project workspace."""
    from .codex_research import CodexTurns
    if offline():
        return "Offline mode. No account check."
    exe = codex_executable()
    if not exe:
        return "Codex CLI unavailable to backend."

    def trusted():
        with open(exe, "rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest() == CLI_DIGEST

    try:
        if not await asyncio.to_thread(trusted):
            return "CLI version needs review."
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "USERPROFILE", "LOCALAPPDATA",
                                          "APPDATA", "HOME", "TEMP", "TMP") if k in os.environ}
        with tempfile.TemporaryDirectory(prefix="v7_account_") as scratch:
            proc = await asyncio.create_subprocess_exec(
                exe, "app-server", "--stdio", "-c", "analytics.enabled=false",
                "-c", "check_for_update_on_startup=false", env=env, cwd=scratch,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, limit=262144)
            try:
                async with asyncio.timeout(25):
                    session = CodexTurns(proc.stdout, proc.stdin)
                    await session.initialize()
                    signed_in, ordinary = await session.subscription()
            finally:
                proc.stdin.close()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=3)
                except asyncio.TimeoutError:
                    proc.kill()
                    await proc.wait()
        if not signed_in:
            return "ChatGPT subscription sign-in unconfirmed."
        if not ordinary:
            return "ChatGPT signed in. Included usage unavailable or unknown."
        return "ChatGPT signed in. Included usage currently allowed. Overage protection unverified."
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, AttributeError):
        return "Subscription status unavailable."


def catalog() -> list[dict]:
    cli = bool(codex_executable())
    copilot = bool(shutil.which("copilot.exe"))
    sdk = (Path(__file__).resolve().parents[3] /
           "copilot-worker-04c4a/Lib/site-packages/microsoft_copilot_sdk-2.0.14.dist-info/METADATA").is_file()
    return [
        dict(id=FIXTURE, name="Offline simulation", auth="No sign-in needed", ready=True,
             mode="DETERMINISTIC_LOCAL", reason="Deterministic policy using local MCP tools. No AI usage."),
        dict(id="codex", name="Codex app-server · ChatGPT", ready=False, mode="GENUINE_LLM",
             auth="Subscription status unchecked" if cli else "CLI unavailable to backend",
             reason="Zero additional charges, tool isolation and one-session approval are unconfirmed."),
        dict(id="copilot", name="GitHub Copilot SDK", ready=False, mode="GENUINE_LLM",
             auth="CLI present, sign-in unverified" if copilot else "CLI unavailable to backend",
             reason=("Dedicated SDK worker detected. Offline replay only. " if sdk else "Dedicated SDK worker unavailable. ")
                    + "Check included AI credits, overage controls and tool isolation."),
        dict(id="openai", name="OpenAI API", ready=False, mode="GENUINE_LLM", auth="Not checked",
             reason="Direct API spending is excluded. No fallback."),
        *[dict(id=key, name=name, ready=False, mode="GENUINE_LLM", auth="Not checked",
               reason="Adapter contract only. Execution disabled.")
          for key, name in (("gemini", "Gemini"), ("local", "Local model"))],
    ]


# Only the backend composition root can supply a reviewed, isolated channel.
# No live factories are installed, and there is no HTTP or environment switch.
APPROVED_SUBSCRIPTIONS = MappingProxyType({})


def check_selection(provider: ProviderId, mode: str) -> None:
    # A sign-in or an SDK appearing on PATH cannot grant launch permission.
    if (mode == "GENUINE_LLM" and provider in {"codex", "copilot"}
            and provider in APPROVED_SUBSCRIPTIONS and not (DATA / "reserved").exists()):
        return
    if (provider, mode) != (FIXTURE, "DETERMINISTIC_LOCAL"):
        raise HTTPException(403, detail={"code": "EXTERNAL_MODEL_NOT_AUTHORIZED",
                            "message": "Subscription launch is locked. No alternative provider was used."})


def reserve_once(root: Path, task_id: str) -> None:
    """Consume one locally authorized session before contacting the provider, even on interruption."""
    safe_directory(root, create=True)
    with (root / "reserved").open("x", encoding="ascii") as handle:
        handle.write(task_id)
        handle.flush()
        os.fsync(handle.fileno())
