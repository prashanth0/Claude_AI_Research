"""Read-only readiness information for the local MCP research tools."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from fastapi import APIRouter

from . import research_records as records
from . import research_tool_audit as audit
from . import research_tools as tools

router = APIRouter(prefix="/api/research-tools", tags=["local-research-tools"])
BACKEND = Path(__file__).resolve().parents[1]
FRONTEND = BACKEND.parent / "frontend"
SDK_RUNTIME = FRONTEND / "node_modules" / "@modelcontextprotocol" / "sdk" / "dist" / "cjs" / "server" / "index.js"
SDK_LOCK = FRONTEND / "package-lock.json"
SERVER = BACKEND / "mcp" / "server.cjs"
WORKER = BACKEND / "mcp" / "worker.py"
PYTHON = BACKEND / ".venv" / "Scripts" / "python.exe"
if not PYTHON.exists():
    PYTHON = BACKEND / ".venv" / "bin" / "python"


def readiness_snapshot() -> dict:
    lock = json.loads(SDK_LOCK.read_text(encoding="utf-8"))
    sdk_version = lock.get("packages", {}).get("node_modules/@modelcontextprotocol/sdk", {}).get("version")
    runtime_ready = bool(
        shutil.which("node")
        and PYTHON.is_file()
        and SDK_RUNTIME.is_file()
        and SERVER.is_file()
        and WORKER.is_file()
        and sdk_version
    )
    actual = [row for row in records.current(False) if records.eligible(row.decision, False)]
    synthetic = [row for row in records.current(True) if records.eligible(row.decision, True)]
    recent = [
        {
            "at": row["at"],
            "tool": row["tool"],
            "code": row["code"],
            "synthetic": row["synthetic"],
            "duration_ms": row["ms"],
        }
        for row in audit.read_log()[-10:]
    ]
    contracts = tools.contracts()
    return {
        "execution_mode": "OFFLINE_LOCAL_ONLY",
        "mcp_server": {
            "status": "READY_ON_DEMAND" if runtime_ready else "BLOCKED",
            "transport": "stdio",
            "process_state": "client_launched_on_demand",
            "network_endpoint_exposed": False,
            "sdk": f"@modelcontextprotocol/sdk {sdk_version}" if sdk_version else "unavailable",
        },
        "tools": [
            {
                "name": item["name"],
                "description": item["description"],
                "authorization": item["policy"]["authorization"],
                "execution_limits": item["policy"]["limits"],
            }
            for item in contracts
        ],
        "supported_domains": ["fundamental_analysis", "technical_analysis"],
        "actual_evidence": {
            "status": "AVAILABLE" if actual else "UNAVAILABLE",
            "eligible_source_count": len(actual),
        },
        "synthetic_demonstration": {
            "status": "AVAILABLE" if synthetic else "UNAVAILABLE",
            "eligible_source_count": len(synthetic),
            "requires_explicit_launch_grant_and_tool_selection": True,
        },
        "restrictions": [
            "Read-only local research except explicitly granted local task saving.",
            "No provider authentication, acquisition, external AI calls, strategy evaluation, registry mutation, or trading.",
            "Synthetic evidence is isolated from actual-evidence requests.",
            "No arbitrary filesystem, command, or SQL tools are exposed.",
        ],
        "recent_executions": recent,
    }


@router.get("/readiness")
def research_tool_readiness() -> dict:
    return readiness_snapshot()
