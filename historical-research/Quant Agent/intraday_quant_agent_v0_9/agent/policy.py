from dataclasses import dataclass
from typing import Iterable


@dataclass
class PolicyDecision:
    approved: bool
    reasons: list[str]


class ProposalPolicyGate:
    """Deterministic safety/scientific gate for V0.7 proposals."""

    FORBIDDEN = ("live trade", "place order", "broker action", "execute order", "guaranteed profit")

    def evaluate(self, proposal) -> PolicyDecision:
        action_text = " ".join([
            proposal.title, proposal.rationale, proposal.hypothesis,
            *proposal.proposed_changes
        ]).lower()
        all_text = " ".join([action_text, *proposal.required_validation, *proposal.guardrails]).lower()
        reasons = []
        positive_action_phrases = ("place an order", "place orders", "execute a trade", "execute trades", "send an order", "send orders", "broker action")
        if any(x in action_text for x in positive_action_phrases):
            reasons.append("Proposal contains forbidden live-trading/action language.")
        if "guaranteed profit" in all_text:
            reasons.append("Proposal contains an impermissible guaranteed-profit claim.")
        if "frozen" not in all_text and "immutable" not in all_text:
            reasons.append("Proposal does not explicitly protect the frozen parent.")
        if not proposal.required_validation:
            reasons.append("No validation requirements supplied.")
        if proposal.change_type not in {"VALIDATION_FIRST", "ROBUSTNESS_TEST", "CHALLENGE_TEST", "NEW_HYPOTHESIS"}:
            reasons.append("Unsupported proposal change type.")
        return PolicyDecision(not reasons, reasons)
