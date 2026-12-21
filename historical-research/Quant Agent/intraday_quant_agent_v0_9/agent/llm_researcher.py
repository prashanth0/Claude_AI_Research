import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any, Optional

from .researcher import ResearchProposal, Researcher


class LLMResearcher:
    """V0.7 LLM-backed researcher.

    The LLM proposes hypotheses; deterministic validation and policy gates remain
    authoritative. Frozen parent experiments are never modified by this class.
    """

    def __init__(self, root: Path, model: Optional[str] = None):
        self.root = Path(root).resolve()
        self.model = model or os.getenv("OPENAI_MODEL", "gpt-5.6-luna")
        self.fallback = Researcher(self.root)

    def _context(self, experiment_id: str) -> dict[str, Any]:
        analyst = self.fallback.analyst
        analysis = analyst.analyze(experiment_id)
        summary = self.fallback.memory.summary()
        experiments = [e for e in summary.get("experiments", []) if e.get("experiment_id") == experiment_id]
        return {"analysis": asdict(analysis), "experiment": experiments[0] if experiments else {}, "memory_summary": summary}

    def _system_prompt(self) -> str:
        return """You are the research scientist inside an autonomous intraday quantitative research system.
Your job is to propose the NEXT falsifiable research experiment from evidence already produced.
You are not a trader and you must not claim profitability from incomplete evidence.
Never optimize toward a desired result. Prefer validation, falsification, robustness and causal/economic reasoning.
A frozen parent experiment must never be modified. Every proposal creates a new experiment lineage node.
No live trading, broker actions, order placement, or investment advice.
Return ONLY valid JSON matching the requested schema.
"""

    def _schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "title": {"type": "string"},
                "rationale": {"type": "string"},
                "hypothesis": {"type": "string"},
                "change_type": {"type": "string"},
                "proposed_changes": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                "required_validation": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                "guardrails": {"type": "array", "items": {"type": "string"}, "minItems": 1},
            },
            "required": ["title", "rationale", "hypothesis", "change_type", "proposed_changes", "required_validation", "guardrails"],
        }

    def _validate(self, obj: dict[str, Any]) -> None:
        required = self._schema()["required"]
        if set(obj) != set(required):
            raise ValueError(f"LLM proposal schema mismatch. Keys={sorted(obj)}")
        for key in required:
            if not isinstance(obj[key], (str if key in {"title", "rationale", "hypothesis", "change_type"} else list)):
                raise ValueError(f"Invalid type for {key}")
        if obj["change_type"] not in {"VALIDATION_FIRST", "ROBUSTNESS_TEST", "CHALLENGE_TEST", "NEW_HYPOTHESIS"}:
            raise ValueError(f"Unsupported change_type: {obj['change_type']}")

    def _call_openai(self, context: dict[str, Any]) -> dict[str, Any]:
        from openai import OpenAI

        client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
        prompt = """Propose exactly one next experiment. Use the evidence-gated analyst report and memory context below.
Do not invent observed metrics. If validation is incomplete, prioritize a robustness/validation experiment over tuning.
The proposal must be falsifiable, specify what changes, and specify validation needed.

CONTEXT:
""" + json.dumps(context, indent=2, default=str)
        response = client.responses.create(
            model=self.model,
            instructions=self._system_prompt(),
            input=prompt,
            text={"format": {"type": "json_schema", "name": "research_proposal", "strict": True, "schema": self._schema()}},
        )
        obj = json.loads(response.output_text)
        self._validate(obj)
        return obj

    def _error_summary(self, exc: Exception) -> str:
        """Return a concise, secret-safe API failure reason for diagnostics."""
        text = str(exc).replace("\n", " ").strip()
        if len(text) > 240:
            text = text[:237] + "..."
        return text or "no error message"

    def propose(self, experiment_id: str, provider: str = "auto", model: Optional[str] = None) -> tuple[ResearchProposal, str]:
        context = self._context(experiment_id)
        use_llm = provider == "openai" or (provider == "auto" and bool(os.getenv("OPENAI_API_KEY")))
        source = "llm_openai_v0.7"
        try:
            if use_llm:
                if model:
                    self.model = model
                obj = self._call_openai(context)
            else:
                obj = None
            if obj is None:
                raise RuntimeError("OPENAI_API_KEY not configured; using deterministic fallback")
        except Exception as exc:
            obj = None
            source = f"deterministic_fallback_v0.7 ({type(exc).__name__}: {self._error_summary(exc)})"

        if obj is None:
            base = self.fallback.propose(experiment_id)
            obj = {
                "title": base.title,
                "rationale": base.rationale,
                "hypothesis": base.hypothesis,
                "change_type": base.change_type,
                "proposed_changes": base.proposed_changes,
                "required_validation": base.required_validation,
                "guardrails": base.guardrails,
            }

        proposal_id = self.fallback._next_id(experiment_id)
        guardrails = list(dict.fromkeys(obj["guardrails"] + [
            "Parent experiment is immutable and frozen.",
            "No live trading or broker actions.",
            "Evidence-gated analyst remains authoritative.",
        ]))
        proposal = ResearchProposal(
            parent_experiment_id=experiment_id,
            proposal_id=proposal_id,
            title=obj["title"],
            rationale=obj["rationale"],
            hypothesis=obj["hypothesis"],
            change_type=obj["change_type"],
            proposed_changes=obj["proposed_changes"],
            required_validation=obj["required_validation"],
            guardrails=guardrails,
            source_verdict=context["analysis"]["verdict"],
            researcher_mode=source,
        )
        return proposal, source
