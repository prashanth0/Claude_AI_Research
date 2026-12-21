"""Explicit offline signals and deterministic adapter responses. No live transport imports."""
from . import provider_router as policy

STEPS = {
    "list_admitted_evidence": "Which fictional annual records are eligible?",
    "get_financial_statements": "What are the reported revenue, profit, cash flows and borrowings?",
    "calculate_financial_metrics": "How do growth, margins, cash flows and leverage compare?",
    "generate_research_brief": "Which observations and calculations belong to this investigation?",
    "verify_research_citations": "Can each record and its calculation inputs be verified?",
}
CRITERIA = ["Recheck every source and calculation before reporting."]
INTERPRETATION = "Operating cash flow and profit measure different aspects of performance. Neither establishes future solvency."
HYPOTHESIS = "Test whether the timing of working capital movements explains differences between cash flow and profit."
SUPPORT = [f"DEMO-FY-{year}/{metric}" for year in (2023, 2024, 2025) for metric in ("cfo", "pat")]
GAP = "Obtain working capital movements and debt maturities in a future approved fictional fixture."
LIMIT = "Three synthetic years cannot establish long-term debt service capacity."


def signals(cp, now):
    """Independent fixture events. Simulated ticks allow deterministic cooldown tests."""
    states = {}
    first = "copilot" if cp.options.preference == "copilot" else "codex"
    n, case = len(cp.results), cp.options.scenario
    for p in policy.PROVIDERS:
        state = policy.Signal(configured=True, authenticated=True, subscription=True, included=True,
            remaining=1, unit="simulated-window" if p == "codex" else "simulated-credit",
            observed_at=now, hard_zero_overage=True, isolated=True, structured=True,
            research_capable=True, authorized=True, mcp=True,
            retry_after=cp.failed_at.get(p, -policy.COOLDOWN)+policy.COOLDOWN)
        if n >= 1 and p == first and case in ("rate", "temporary"):
            state.health = "RATE_LIMITED" if case == "rate" else "TEMPORARILY_UNAVAILABLE"
        if ((case == "switch" and n >= 1 and p == first)
                or (case == "round_trip" and ((n == 1 and p == first) or (n >= 3 and p != first)))
                or (case == "pause" and n >= 2 and cp.recovered != p)):
            state.included, state.remaining = False, 0
        if cp.recovered == p:
            state.health, state.included, state.remaining = "OK", True, 1
        states[p] = state
    return states


def assessment():
    return dict(interpretations=[dict(text=INTERPRETATION, citations=SUPPORT)],
                hypotheses=[dict(text=HYPOTHESIS, citations=SUPPORT)], gaps=[GAP], limitations=[LIMIT])


class FixtureTurns:
    async def complete_json(self, *, provider, stage, payload, **_):
        from .research_agent import ModelUsage
        if provider not in policy.PROVIDERS:
            raise ValueError("Unknown fixture channel")
        if stage == "plan":
            answer = dict(questions=list(STEPS.values()), criteria=CRITERIA)
        elif stage == "decision":
            done = {name for name, status in payload["actions"] if status == "OK"}
            name = next((name for name in STEPS if name not in done), "")
            if name and name not in payload["available_tools"]:
                raise ValueError("Missing capability")
            answer = dict(action="CALL_TOOL" if name else "FINISH", tool=name, years=[], metrics=[],
                          source="", explanation=STEPS.get(name, "Check complete."))
        else:
            answer = assessment()
        return answer, ModelUsage()
