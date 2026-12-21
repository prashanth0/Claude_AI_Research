"""Codex app-server v2 stdio adapter. V7 supplies an isolated channel, never a shell.
Only the account probe opens a real channel. Research factories remain empty.
"""
from __future__ import annotations

import asyncio
import json

from .research_agent import ModelUsage
from .evidence_admission import unique_fields


class CodexTurns:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader, self.writer = reader, writer
        self.counter = 0
        self.thread = self.turn = None
        self.busy = False

    async def _send(self, method: str, params: dict, *, notify=False):
        self.counter += 1
        message = {"method": method, "params": params}
        if not notify:
            message["id"] = self.counter
        self.writer.write(json.dumps(message, allow_nan=False).encode() + b"\n")
        await self.writer.drain()

    async def _read(self):
        line = await self.reader.readline()
        if not line or len(line) > 262144:
            raise ValueError("Invalid app-server frame.")
        message = json.loads(line, object_pairs_hook=unique_fields)
        if not isinstance(message, dict) or "error" in message:
            raise ValueError("App-server request failed.")
        if "method" in message and "id" in message:
            # No native approvals, dynamic tool callbacks or account changes.
            raise ValueError("Provider requested an unauthorized capability.")
        return message

    async def _request(self, method: str, params: dict):
        await self._send(method, params)
        while True:
            message = await self._read()
            if message.get("id") == self.counter:
                return message["result"]
            # Startup notifications can arrive between account replies. They carry no request id.
            # Ignore them only during the bounded status probe. _read rejects any reverse RPC.
            notice = message.get("method")
            if (method in {"account/read", "account/rateLimits/read"} and "id" not in message
                    and isinstance(notice, str) and not notice.startswith(("item/", "turn/", "thread/"))):
                continue
            if message.get("method") not in {"account/updated", "account/rateLimits/updated",
                                              "thread/started", "thread/status/changed", "turn/started",
                                              "model/verification", "configWarning", "warning"}:
                raise ValueError("Unexpected provider event.")

    async def initialize(self):
        await self._request("initialize", {"clientInfo": {"name": "v7_research", "version": "0.4.2"}})
        await self._send("initialized", {}, notify=True)

    async def subscription(self):
        # The only fields leaving this check are booleans. No identifiers, tokens or balances.
        account = (await self._request("account/read", {"refreshToken": False})).get("account")
        if not account or account.get("type") != "chatgpt":
            return False, False
        result = await self._request("account/rateLimits/read", {})
        return True, result.get("ordinaryUsageAllowed") is True

    async def begin(self, model: str):
        # Call only on a separately approved, externally isolated channel. The read-only
        # sandbox by itself does not confine reads or guarantee that no other tools exist.
        if self.thread or not all(await self.subscription()):
            raise ValueError("Subscription unavailable or thread already opened.")
        result = await self._request("thread/start", {
            "ephemeral": True, "modelProvider": "openai", "model": model, "sandbox": "read-only",
            "approvalPolicy": "never",
            "config": {"web_search": "disabled", "features.shell_tool": False,
                       "features.view_image": False, "features.multi_agent": False},
        })
        sandbox = result["sandbox"]
        if (result["modelProvider"] != "openai" or result["model"] != model
                or result["approvalPolicy"] != "never" or sandbox.get("type") != "readOnly"
                or sandbox.get("networkAccess", False) is not False
                or result.get("instructionSources") or result.get("serviceTier") not in (None, "default")):
            raise ValueError("App-server configuration mismatch.")
        self.thread = result["thread"]["id"]
        self.model = model

    async def complete_json(self, *, provider, model, stage, payload, schema,
                            max_output_tokens, system_instruction):
        if provider != "codex" or not self.thread or model != self.model or self.busy:
            raise ValueError("Invalid provider or session.")
        self.busy = True
        try:
            prompt = json.dumps({"instructions": system_instruction, "stage": stage, "input": payload},
                                ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            result = await self._request("turn/start", {
                "threadId": self.thread, "input": [{"type": "text", "text": prompt}],
                "outputSchema": schema, "approvalPolicy": "never",
            })
            self.turn = result["turn"]["id"]
            answer = None
            usage = ModelUsage()
            while True:
                frame = await self._read()
                event, p = frame.get("method"), frame.get("params", {})
                if event in {"account/rateLimits/updated", "thread/status/changed", "turn/started"}:
                    continue
                if p.get("threadId") != self.thread or p.get("turnId", self.turn) != self.turn:
                    raise ValueError("Out-of-scope provider response.")
                if event == "thread/tokenUsage/updated":
                    last = p["tokenUsage"]["last"]
                    usage = ModelUsage(input_tokens=last["inputTokens"], output_tokens=last["outputTokens"])
                elif event in {"item/started", "item/completed"}:
                    item = p["item"]
                    if item["type"] not in {"agentMessage", "userMessage", "reasoning"}:
                        raise ValueError("Native provider action blocked.")
                    if event == "item/completed" and item["type"] == "agentMessage":
                        if item.get("phase") in (None, "final_answer"):
                            answer = item["text"]
                elif event == "turn/completed":
                    if p["turn"]["id"] != self.turn or p["turn"]["status"] != "completed" or not answer:
                        raise ValueError("Incomplete provider turn.")
                    self.turn = None
                    if usage.output_tokens > max_output_tokens:
                        raise ValueError("Provider output too large.")
                    return json.loads(answer, object_pairs_hook=unique_fields), usage
                elif event not in {"item/agentMessage/delta", "item/reasoning/summaryTextDelta",
                                    "item/reasoning/summaryPartAdded", "item/reasoning/textDelta"}:
                    raise ValueError("Unsupported provider event.")
        except BaseException:
            await self.close()
            raise
        finally:
            self.busy = False

    async def close(self):
        try:
            if self.turn:
                await asyncio.wait_for(self._send("turn/interrupt",
                    {"threadId": self.thread, "turnId": self.turn}), timeout=0.5)
        finally:
            self.turn = self.thread = None
            self.writer.close()
