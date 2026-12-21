"""Narrow, provider-neutral model surface for the Fictional Demo Group investigation."""
from __future__ import annotations

from typing import Literal
from pydantic import Field

from . import financial_evidence as fin, research_tools as tools
from .research_agent import (
    AgentDecision, AgentRequest, ClaimDraft, HypothesisDraft, MODEL_SYSTEM_INSTRUCTION,
    PlanStep, ProviderStructuredModel, ResearchPlan, SENSITIVE_TEXT, StrictModel, SynthesisDraft,
    _brief_citation_ids,
)
from .research_providers import DEMO, OBJECTIVE

ALLOWED = tuple(name for name in tools.REGISTRY if name != "search_research_history")
SOURCES = {f"DEMO-FY-{year}" for year in fin.YEARS}
METRICS = tuple(rule[0] for rule in fin.RULES)
INSTRUCTION = MODEL_SYSTEM_INSTRUCTION + (
    " You have no native tools. Return a structured proposal only. Use only Fictional Demo Group. "
    "Plan independently, select necessary local tools and revise only when evidence warrants it. "
    "Supply empty arrays or empty strings for unused parameters. Verification covers the current "
    "saved brief and its calculation dependencies. Stop when sufficient. Separate interpretation "
    "from fact and hypothesis. No advice, trading, or predictions."
)


class Steps(StrictModel):
    questions: list[str] = Field(min_length=1, max_length=8)
    criteria: list[str] = Field(min_length=1, max_length=6)


class Choice(StrictModel):
    action: Literal["CALL_TOOL", "REVISE_PLAN", "FINISH"]
    tool: Literal[tuple(ALLOWED) + ("",)]
    years: list[Literal[2023, 2024, 2025]]
    metrics: list[Literal[METRICS]]
    source: str
    explanation: str


class Note(StrictModel):
    text: str
    citations: list[str]


class Assessment(StrictModel):
    interpretations: list[Note]
    hypotheses: list[Note]
    gaps: list[str]
    limitations: list[str]


def validate_request(request: AgentRequest):
    if (request.objective != OBJECTIVE or request.instrument != fin.SYMBOL or request.use_history
            or request.evidence_mode != "SYNTHETIC_DEMO" or request.requested_domains != [fin.DOMAIN]
            or (request.execution_mode != "GENUINE_LLM" and not request.routing)):
        raise ValueError("Only the approved fictional scope can use a subscription.")


def describe(catalog):
    # Never forward arbitrary server descriptions or raw schema defaults such as ticker aliases.
    contracts = {t["name"]: t for t in tools.contracts()}
    if len(catalog) != len(contracts) or {t["name"] for t in catalog} != set(contracts):
        raise ValueError("Unexpected MCP catalog.")
    visible = {}
    for spec in catalog:
        name = spec["name"]
        if any(spec[k] != contracts[name][k] for k in ("description", "inputSchema")):
            raise ValueError("Changed tool contract.")
        if name in ALLOWED:
            visible[name] = { "description": spec["description"],
                              "parameters": [k for k in spec["inputSchema"]["properties"]
                                             if k in {"years", "metric_ids", "evidence_id"}] }
    return visible


def snapshot(results):
    """Only emit cells that exactly match the independently re-admitted, pinned fixture."""
    report = fin.analyze(fin.financial_registry().evaluate(), synthetic=True)
    if not report or report.company != DEMO or report.classification != "SYNTHETIC_ONLY":
        raise ValueError("Fixture unavailable.")
    data = tools.project(report)
    expected = {r["citation_id"]: r for group in ("observations", "calculations") for r in data[group]}
    public = {"actions": [], "sources": [], "cells": {}, "verified": []}
    brief = None
    for entry in results:
        name, result = entry["name"], entry["result"]
        if name not in ALLOWED or result.get("synthetic") is not True or result["status"] not in ("OK", "UNAVAILABLE"):
            raise ValueError("Non-fictional or failed research action.")
        public["actions"].append([name, result["status"]])
        if "issuer" in result and result["issuer"] != DEMO:
            raise ValueError("Unexpected issuer.")
        for row in result.get("sources", []):
            if row["evidence_id"] not in SOURCES or row["classification"] != "SYNTHETIC_ONLY":
                raise ValueError("Unexpected source.")
            public["sources"].append(row["evidence_id"])
        for group in ("observations", "calculations"):
            for row in result.get(group, []):
                key = row["citation_id"]
                if expected.get(key) != row:
                    raise ValueError("Altered observation or calculation.")
                public["cells"][key] = [row.get("normalized", row.get("value")),
                                        row.get("normalized_unit", row["unit"]), row.get("dependencies", [])]
        if name == "generate_research_brief":
            brief = result
        for check in result.get("checks", []):
            if check["id"] not in public["cells"] or check["status"] != "VERIFIED":
                raise ValueError("Invalid citation.")
            public["verified"].append(check["id"])
    return public, brief


def action(choice, brief):
    name = choice.tool
    if (choice.action == "CALL_TOOL") != bool(name):
        raise ValueError("Invalid tool selection.")
    if (choice.years and name not in {"get_financial_statements", "calculate_financial_metrics"}
            or choice.metrics and name != "calculate_financial_metrics"
            or choice.source and name != "get_evidence_details"):
        raise ValueError("Unexpected arguments.")
    args = {}
    if name:
        args = {"synthetic": True}
        if name != "verify_research_citations":
            args["instrument"] = fin.SYMBOL  # Local MCP routing key only.
        if name == "list_admitted_evidence":
            args["domain"] = fin.DOMAIN
        if name == "get_evidence_details":
            if choice.source not in SOURCES:
                raise ValueError("Source outside the fictional dossier.")
            args["evidence_id"] = choice.source
        if choice.years:
            args["years"] = choice.years
        if choice.metrics:
            args["metric_ids"] = choice.metrics
        if name == "generate_research_brief":
            if brief:
                raise ValueError("A brief already exists.")
            args.update(research_objective=OBJECTIVE, requested_domains=[fin.DOMAIN], save=True)
        if name == "verify_research_citations":
            if not brief or not brief.get("task_id"):
                raise ValueError("No current-session brief.")
            args.update(task_id=brief["task_id"], citation_ids=_brief_citation_ids(brief))
        tools.REGISTRY[name][0].model_validate(args)
    return AgentDecision(action=choice.action, tool_name=name or None, arguments=args,
                         explanation=choice.explanation,
                         revision_reason=choice.explanation if choice.action == "REVISE_PLAN" else None)


class SubscriptionModel(ProviderStructuredModel):
    """Provider transports return data only. The orchestrator owns every actual invocation."""
    async def generate(self, stage, payload, response_model, *, max_output_tokens):
        contract = {"plan": Steps, "decision": Choice, "synthesis": Assessment}[stage]
        context, brief = snapshot(payload.get("results", []))
        if stage == "plan":
            validate_request(AgentRequest.model_validate(payload["request"]))
        if stage != "synthesis":
            context["available_tools"] = describe(payload["tools"])
        if payload.get("continuation") is not None:
            # Only canonical question IDs and bounded progress markers can enter the channel.
            progress = payload["continuation"]
            ids = {f"q{i}" for i in range(1, 9)}
            if (set(progress) != {"completed", "pending"} or
                    any(not isinstance(v, list) or len(v) > 8 or not set(v) <= ids for v in progress.values())):
                raise ValueError("Unsafe continuation.")
            context["progress"] = {key: list(ids) for key, ids in progress.items()}
        context["objective"] = OBJECTIVE
        context["company"] = DEMO
        revision = payload.get("revision", 0)
        if type(revision) is not int or not 0 <= revision <= 8:
            raise ValueError("Unsafe plan revision.")
        context["revision"] = revision
        data, usage = await self.transport.complete_json(
            provider=self.provider, model=self.model, stage=stage, payload=context,
            schema=contract.model_json_schema(), max_output_tokens=max_output_tokens,
            system_instruction=INSTRUCTION)
        value = contract.model_validate(data)
        if any(SENSITIVE_TEXT.search(t) or len(t) > 600 for t in _strings(data)):
            raise ValueError("Unsafe provider response.")
        if stage == "plan":
            result = ResearchPlan(objective=OBJECTIVE, instrument="DEMO-ONLY", market="FICTIONAL",
                requested_domains=[fin.DOMAIN], required_periods=list(fin.YEARS),
                tasks=[PlanStep(id=f"q{i}", title=f"Question {i}", objective=q)
                       for i, q in enumerate(value.questions, 1)],
                completion_criteria=value.criteria, revision=context["revision"])
        elif stage == "decision":
            result = action(value, brief)
        else:
            result = SynthesisDraft(
                claims=[ClaimDraft(kind="MODEL_INTERPRETATION", text=n.text, citation_ids=n.citations)
                        for n in value.interpretations],
                hypotheses=[HypothesisDraft(text=n.text, citation_ids=n.citations) for n in value.hypotheses],
                missing_information=value.gaps, limitations=value.limitations)
        return response_model.model_validate(result), usage


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)


class CodexResearchModel(SubscriptionModel):
    def __init__(self, model, transport):
        super().__init__("codex", model, transport)


class CopilotResearchModel(SubscriptionModel):
    def __init__(self, model, transport):
        super().__init__("copilot", model, transport)
