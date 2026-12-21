"""LangGraph plan graph for V7. Planning only: no filesystem mutation or trading execution."""
from typing import TypedDict, Any
from langgraph.graph import StateGraph, END

class PlanState(TypedDict, total=False):
    message: str
    context_scope: str
    plan: list[dict[str, Any]]
    approval_required: bool

def _inspect(state: PlanState) -> PlanState:
    return {"plan": [{"step": "inspect_project_evidence", "description": "Retrieve source files, configuration, research results and prior decisions relevant to the request.", "mutating": False}]}

def _plan(state: PlanState) -> PlanState:
    plan = list(state.get("plan", []))
    plan.extend([
        {"step": "formulate_research_or_test", "description": "Define hypothesis, data period, universe, assumptions, costs and acceptance criteria.", "mutating": False},
        {"step": "execute_allowlisted_checks", "description": "Select existing authorized tools and tests; record each result and limitation.", "mutating": False},
        {"step": "verify_integrity", "description": "Compare protected file hashes and inspect generated diffs before reporting.", "mutating": False},
    ])
    message = state.get("message", "").lower()
    if any(word in message for word in ("edit", "change file", "freeze", "delete", "promote", "overwrite", "deploy")):
        plan.append({"step": "approval_checkpoint", "description": "Require explicit user approval before file mutation, baseline promotion, deletion, or deployment.", "mutating": True})
    return {"plan": plan, "approval_required": True}

def build_plan(state: PlanState) -> PlanState:
    graph = StateGraph(PlanState)
    graph.add_node("inspect", _inspect)
    graph.add_node("plan", _plan)
    graph.set_entry_point("inspect")
    graph.add_edge("inspect", "plan")
    graph.add_edge("plan", END)
    return graph.compile().invoke(state)
