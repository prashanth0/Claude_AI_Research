"""Minimal bounded MCP stdio client for the local V7 research server."""
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import shutil
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any


BACKEND = Path(__file__).resolve().parents[1]
SERVER = BACKEND / "mcp" / "server.cjs"
SUPPORTED_PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26")


class MCPProtocolError(RuntimeError):
    """The local server did not satisfy the MCP protocol contract."""


class ToolArgumentsInvalid(ValueError):
    """A model-proposed argument object did not satisfy the discovered schema."""


def validate_json_schema(value: Any, schema: dict[str, Any], root: dict[str, Any] | None = None) -> None:
    root = root or schema
    if "$ref" in schema:
        ref = schema["$ref"]
        if not isinstance(ref, str) or not ref.startswith("#/$defs/"):
            raise ToolArgumentsInvalid("Unsupported tool schema reference.")
        name = ref.rsplit("/", 1)[-1]
        definitions = root.get("$defs", {})
        if name not in definitions:
            raise ToolArgumentsInvalid("Tool schema reference is unavailable.")
        validate_json_schema(value, definitions[name], root)
        return

    for key in ("allOf", "anyOf", "oneOf"):
        alternatives = schema.get(key)
        if alternatives is None:
            continue
        valid = 0
        failures = []
        for item in alternatives:
            try:
                validate_json_schema(value, item, root)
                valid += 1
            except ToolArgumentsInvalid as exc:
                failures.append(exc)
        required = len(alternatives) if key == "allOf" else (1 if key == "anyOf" else 1)
        if valid < required or (key == "oneOf" and valid != 1):
            raise ToolArgumentsInvalid("Tool arguments do not match the discovered schema.") from (
                failures[0] if failures else None
            )

    if "const" in schema and value != schema["const"]:
        raise ToolArgumentsInvalid("Tool argument does not match the required constant.")
    if "enum" in schema and value not in schema["enum"]:
        raise ToolArgumentsInvalid("Tool argument is outside the discovered allowed values.")

    expected = schema.get("type")
    if isinstance(expected, list):
        types = expected
    elif expected is None:
        types = []
    else:
        types = [expected]
    if types:
        matches = any(
            (kind == "object" and isinstance(value, dict))
            or (kind == "array" and isinstance(value, list))
            or (kind == "string" and isinstance(value, str))
            or (kind == "boolean" and type(value) is bool)
            or (kind == "integer" and type(value) is int)
            or (kind == "number" and type(value) in (int, float))
            or (kind == "null" and value is None)
            for kind in types
        )
        if not matches:
            raise ToolArgumentsInvalid("Tool argument has the wrong type.")

    if isinstance(value, dict):
        required = schema.get("required", [])
        if any(name not in value for name in required):
            raise ToolArgumentsInvalid("Tool arguments are missing required fields.")
        properties = schema.get("properties", {})
        extra = set(value) - set(properties)
        if schema.get("additionalProperties") is False and extra:
            raise ToolArgumentsInvalid("Tool arguments contain unsupported fields.")
        for name, child in value.items():
            if name in properties:
                validate_json_schema(child, properties[name], root)
            elif isinstance(schema.get("additionalProperties"), dict):
                validate_json_schema(child, schema["additionalProperties"], root)
        if len(value) < schema.get("minProperties", 0):
            raise ToolArgumentsInvalid("Tool arguments contain too few fields.")
        if len(value) > schema.get("maxProperties", float("inf")):
            raise ToolArgumentsInvalid("Tool arguments contain too many fields.")

    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0) or len(value) > schema.get("maxItems", float("inf")):
            raise ToolArgumentsInvalid("Tool argument list is outside the permitted size.")
        if schema.get("uniqueItems") and len(value) != len({json.dumps(item, sort_keys=True) for item in value}):
            raise ToolArgumentsInvalid("Tool argument list contains duplicates.")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for item in value:
                validate_json_schema(item, item_schema, root)

    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0) or len(value) > schema.get("maxLength", float("inf")):
            raise ToolArgumentsInvalid("Tool argument text is outside the permitted length.")
        pattern = schema.get("pattern")
        if pattern and re.search(pattern, value) is None:
            raise ToolArgumentsInvalid("Tool argument text does not match the discovered format.")
        if schema.get("format") == "date-time":
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ToolArgumentsInvalid("Tool date-time argument is malformed.") from exc
            if parsed.utcoffset() is None:
                raise ToolArgumentsInvalid("Tool date-time argument must include a timezone.")
        elif schema.get("format") == "date":
            try:
                date.fromisoformat(value)
            except ValueError as exc:
                raise ToolArgumentsInvalid("Tool date argument is malformed.") from exc
        elif schema.get("format") == "uuid":
            try:
                uuid.UUID(value)
            except ValueError as exc:
                raise ToolArgumentsInvalid("Tool UUID argument is malformed.") from exc

    if type(value) in (int, float):
        if "minimum" in schema and value < schema["minimum"]:
            raise ToolArgumentsInvalid("Tool argument is below the discovered minimum.")
        if "maximum" in schema and value > schema["maximum"]:
            raise ToolArgumentsInvalid("Tool argument is above the discovered maximum.")


def _resolve_node() -> Path | None:
    """Use fixed Windows installation paths; never search an untrusted Windows PATH."""
    if sys.platform == "win32":
        candidates = (
            BACKEND.parents[1] / "Software" / "node-v22.24.0-win-x64" / "node.exe",
            Path(r"C:\Program Files\nodejs\node.exe"),
        )
    else:
        found = shutil.which("node")
        candidates = (Path(found),) if found else ()
    for candidate in candidates:
        if candidate.is_absolute() and candidate.is_file():
            return candidate
    return None


class StdioMCPClient:
    """One bounded client session; only the fixed local V7 server can be launched."""

    def __init__(
        self,
        *,
        allow_demo: bool = False,
        allow_save: bool = False,
        allow_history: bool = False,
        test_run_id: str | None = None,
        timeout_seconds: float = 15.0,
    ) -> None:
        self.allow_demo = allow_demo
        self.allow_save = allow_save
        self.allow_history = allow_history
        self.test_run_id = test_run_id
        self.timeout_seconds = timeout_seconds
        self.process: asyncio.subprocess.Process | None = None
        self._request_id = 0
        self._tools: dict[str, dict[str, Any]] = {}
        self.protocol_version: str | None = None

    async def __aenter__(self) -> "StdioMCPClient":
        node = _resolve_node()
        if node is None or not SERVER.is_file():
            raise MCPProtocolError("The local MCP runtime is unavailable.")
        flags = []
        if self.allow_demo:
            flags.append("--allow-demo")
        if self.allow_save:
            flags.append("--allow-save")
        if self.allow_history:
            flags.append("--allow-history")
        if self.test_run_id is not None:
            if not re.fullmatch(r"[a-f0-9]{32}", self.test_run_id):
                raise MCPProtocolError("The local test-run identifier is invalid.")
            flags.append(f"--test-run={self.test_run_id}")
        env = {
            key: value
            for key in ("SystemRoot", "WINDIR")
            if (value := os.environ.get(key))
        }
        try:
            self.process = await asyncio.create_subprocess_exec(
                str(node),
                str(SERVER),
                *flags,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                cwd=str(BACKEND),
                env=env,
                limit=262144,
            )
            initialized = await self._request(
                "initialize",
                {
                    "protocolVersion": SUPPORTED_PROTOCOLS[0],
                    "capabilities": {},
                    "clientInfo": {"name": "v7-research-agent", "version": "0.4.0"},
                },
            )
            if initialized.get("serverInfo", {}).get("name") != "v7-local-research":
                raise MCPProtocolError("Unexpected server identity.")
            version = initialized.get("protocolVersion")
            if version not in SUPPORTED_PROTOCOLS:
                raise MCPProtocolError("The local MCP server negotiated an unsupported protocol version.")
            self.protocol_version = version
            await self._notify("notifications/initialized")
            self._tools = await self._discover_tools()
            return self
        except (OSError, asyncio.TimeoutError, MCPProtocolError, asyncio.CancelledError):
            await self.close()
            raise

    async def __aexit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        await self.close()

    @property
    def tools(self) -> tuple[dict[str, Any], ...]:
        return tuple(self._tools.values())

    def get_tool(self, name: str) -> dict[str, Any] | None:
        return self._tools.get(name)

    async def _discover_tools(self) -> dict[str, dict[str, Any]]:
        cursor = None
        discovered: dict[str, dict[str, Any]] = {}
        for _ in range(10):
            params = {"cursor": cursor} if cursor else {}
            response = await self._request("tools/list", params)
            rows = response.get("tools")
            if not isinstance(rows, list):
                raise MCPProtocolError("The local MCP server returned an invalid tool catalog.")
            for row in rows:
                if (
                    not isinstance(row, dict)
                    or not isinstance(row.get("name"), str)
                    or not isinstance(row.get("inputSchema"), dict)
                    or not isinstance(row.get("outputSchema"), dict)
                ):
                    raise MCPProtocolError("The local MCP server returned an invalid tool definition.")
                if row["name"] in discovered:
                    raise MCPProtocolError("The local MCP server returned a duplicate tool.")
                if row.get("annotations", {}).get("openWorldHint") is not False:
                    raise MCPProtocolError("A discovered tool is not restricted to the local research environment.")
                discovered[row["name"]] = row
            cursor = response.get("nextCursor")
            if not cursor:
                return discovered
        raise MCPProtocolError("The local MCP tool catalog exceeded its page limit.")

    async def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        tool = self._tools.get(name)
        if tool is None:
            raise ToolArgumentsInvalid("The requested tool was not discovered.")
        if not isinstance(arguments, dict):
            raise ToolArgumentsInvalid("Tool arguments must be an object.")
        validate_json_schema(arguments, tool["inputSchema"])
        response = await self._request(
            "tools/call",
            {"name": name, "arguments": arguments},
        )
        result = response.get("structuredContent")
        if not isinstance(result, dict):
            content = response.get("content", [])
            text = next(
                (
                    item.get("text")
                    for item in content
                    if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str)
                ),
                None,
            )
            if text is None:
                raise MCPProtocolError("The local MCP tool returned no structured result.")
            try:
                result = json.loads(text)
            except json.JSONDecodeError as exc:
                raise MCPProtocolError("The local MCP tool returned malformed JSON.") from exc
        validate_json_schema(result, tool["outputSchema"])
        return result

    async def _notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        await self._write(
            {"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {})}
        )

    async def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        self._request_id += 1
        request_id = self._request_id
        await self._write({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        if self.process is None or self.process.stdout is None:
            raise MCPProtocolError("The local MCP process is not running.")
        deadline = asyncio.get_running_loop().time() + self.timeout_seconds
        while True:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise MCPProtocolError("The local MCP request exceeded its time limit.")
            try:
                line = await asyncio.wait_for(self.process.stdout.readline(), timeout=remaining)
            except asyncio.TimeoutError as exc:
                raise MCPProtocolError("The local MCP request exceeded its time limit.") from exc
            if not line:
                raise MCPProtocolError("The local MCP process closed its output.")
            if len(line) > 262144:
                raise MCPProtocolError("The local MCP response exceeded its size limit.")
            try:
                message = json.loads(line)
            except json.JSONDecodeError as exc:
                raise MCPProtocolError("The local MCP process returned malformed protocol data.") from exc
            if not isinstance(message, dict):
                raise MCPProtocolError("The local MCP process returned an invalid protocol message.")
            if message.get("id") != request_id:
                continue
            if "error" in message:
                error = message.get("error")
                code = error.get("code") if isinstance(error, dict) else None
                raise MCPProtocolError(f"The local MCP request failed ({code or 'protocol error'}).")
            result = message.get("result")
            if not isinstance(result, dict):
                raise MCPProtocolError("The local MCP process returned an invalid response.")
            return result

    async def _write(self, message: dict[str, Any]) -> None:
        if self.process is None or self.process.stdin is None:
            raise MCPProtocolError("The local MCP process is not running.")
        encoded = json.dumps(message, separators=(",", ":"), ensure_ascii=False).encode("utf-8") + b"\n"
        if len(encoded) > 16384:
            raise MCPProtocolError("The local MCP request exceeded its size limit.")
        self.process.stdin.write(encoded)
        try:
            await asyncio.wait_for(self.process.stdin.drain(), timeout=self.timeout_seconds)
        except (OSError, asyncio.TimeoutError) as exc:
            raise MCPProtocolError("The local MCP process did not accept the request.") from exc

    async def close(self) -> None:
        process = self.process
        self.process = None
        if process is None:
            return
        if process.stdin is not None and not process.stdin.is_closing():
            process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), timeout=2.0)
        except asyncio.TimeoutError:
            if process.returncode is not None:
                return
            try:
                process.terminate()
            except ProcessLookupError:
                return
            try:
                await asyncio.wait_for(process.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                try:
                    process.kill()
                except ProcessLookupError:
                    return
                await process.wait()
