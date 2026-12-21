import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path


class GeminiResearcher:
    """V0.9 Gemini reasoning layer for V35 evidence.

    Gemini interprets evidence; deterministic evidence gates remain authoritative.
    It cannot modify the frozen baseline or create live-trading actions.
    """

    def __init__(self, root: Path, model=None):
        self.root = Path(root).resolve()
        self.model = model or os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

    def _latest_linkage(self):
        files = sorted(
            (self.root / "results").glob("v35_evaluation_date_linkage_*.json")
        )
        if not files:
            raise FileNotFoundError(
                "No V0.8.4 V35 linkage snapshot found. Run link-v35 first."
            )
        return json.loads(files[-1].read_text(encoding="utf-8"))

    def _latest_reconciliation(self):
        files = sorted(
            (self.root / "results").glob("v35_evidence_reconciliation_*.json")
        )
        if not files:
            return None
        return json.loads(files[-1].read_text(encoding="utf-8"))

    def _context(self, linkage):
        ctx = {
            "linkage": linkage,
            "reconciliation": self._latest_reconciliation(),
            "frozen_baseline": "V35 frozen hypothesis; immutable",
            "rules": [
                "Raw prospective collection is not strategy evidence by itself.",
                "One or a few days cannot establish profitability.",
                "Do not infer dates from filesystem timestamps.",
                "Do not change the frozen hypothesis.",
                "Do not recommend live trading or broker actions.",
                "If evidence maturity is EARLY_OBSERVATION, produce observations/questions only; do not propose a new trading hypothesis.",
            ],
        }
        return ctx

    def _system(self):
        return """You are the research reasoning model inside an autonomous intraday quantitative research system.
Your role is to interpret evidence conservatively and help plan scientific research.
The deterministic evidence pipeline is authoritative; never override its maturity gate.
A frozen baseline is immutable. Never claim profitability from insufficient evidence. Never invent metrics, dates, sample sizes, or results.
When maturity is EARLY_OBSERVATION, output OBSERVATION_ONLY: summarize what is known, what is not known, data-quality/research risks, and what should be monitored next. Do not create a new trading hypothesis from one day.
No live trading, broker actions, orders, or investment advice.
Return only JSON matching the schema."""

    def _schema(self):
        return {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": ["OBSERVATION_ONLY", "RESEARCH_REVIEW"],
                },
                "summary": {"type": "string"},
                "observations": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                },
                "unknowns": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                },
                "risks": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                },
                "next_actions": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                },
                "hypothesis_allowed": {"type": "boolean"},
            },
            "required": [
                "mode",
                "summary",
                "observations",
                "unknowns",
                "risks",
                "next_actions",
                "hypothesis_allowed",
            ],
        }

    def _validate(self, obj, maturity):
        if set(obj) != set(self._schema()["required"]):
            raise ValueError("Gemini response schema mismatch")

        if maturity == "EARLY_OBSERVATION":
            if (
                obj["mode"] != "OBSERVATION_ONLY"
                or obj["hypothesis_allowed"] is not False
            ):
                raise ValueError(
                    "Evidence gate violation: early observation cannot generate a hypothesis"
                )

    def _fallback(self, ctx):
        linkage = ctx["linkage"]
        maturity = linkage.get("maturity_gate", "EARLY_OBSERVATION")

        return {
            "mode": (
                "OBSERVATION_ONLY"
                if maturity == "EARLY_OBSERVATION"
                else "RESEARCH_REVIEW"
            ),
            "summary": (
                f"Prospective evidence is at {maturity}. "
                "The frozen V35 baseline remains unchanged; "
                "no profitability conclusion is justified from the current evidence maturity."
            ),
            "observations": [
                f"Collector dates discovered: {len(linkage.get('collection_dates', []))}.",
                f"Date-linked evaluation days: {linkage.get('linked_day_count', 0)}.",
            ],
            "unknowns": [
                "Whether the baseline has a persistent positive edge across enough independent trading days.",
                "How performance behaves across regimes and realistic transaction costs.",
            ],
            "risks": [
                "Small sample size and multiple-testing risk.",
                "Do not treat raw prospective collection as evaluated strategy evidence.",
            ],
            "next_actions": [
                "Continue collecting and evaluating the frozen baseline without modification.",
                "Link each completed evaluation to its market date.",
                "Reassess only at predefined evidence checkpoints.",
            ],
            "hypothesis_allowed": (
                False if maturity == "EARLY_OBSERVATION" else True
            ),
        }

    def _generate_with_retry(self, client, prompt):
        """Call Gemini with bounded retry/backoff for temporary failures.

        Retry schedule:
            attempt 1: immediate
            attempt 2: after 2 seconds
            attempt 3: after 5 seconds
            attempt 4: after 10 seconds

        Permanent errors such as invalid model/authentication errors are
        not retried and are passed to the caller.
        """

        last_exc = None

        for attempt, delay in enumerate((0, 2, 5, 10), start=1):
            if delay:
                time.sleep(delay)

            try:
                return client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config={"response_mime_type": "application/json"},
                )

            except Exception as exc:
                last_exc = exc
                error_text = str(exc)

                retryable = (
                    "503" in error_text
                    or "UNAVAILABLE" in error_text
                    or "429" in error_text
                    or "RESOURCE_EXHAUSTED" in error_text
                )

                if not retryable or attempt == 4:
                    raise

        raise last_exc

    def analyze(self):
        linkage = self._latest_linkage()
        ctx = self._context(linkage)
        maturity = linkage.get("maturity_gate", "EARLY_OBSERVATION")

        obj = None
        source = "deterministic_fallback_v0.9"

        if os.getenv("GEMINI_API_KEY"):
            try:
                from google import genai

                client = genai.Client(
                    api_key=os.environ["GEMINI_API_KEY"]
                )

                prompt = (
                    self._system()
                    + "\n\nSCHEMA:\n"
                    + json.dumps(self._schema())
                    + "\n\nEVIDENCE:\n"
                    + json.dumps(ctx, indent=2, default=str)
                )

                response = self._generate_with_retry(client, prompt)

                obj = json.loads(response.text)
                self._validate(obj, maturity)

                source = f"gemini:{self.model}"

            except Exception as exc:
                source = (
                    "deterministic_fallback_v0.9 "
                    f"({type(exc).__name__}: "
                    f"{str(exc).replace(chr(10), ' ')[:220]})"
                )

        if obj is None:
            obj = self._fallback(ctx)

        result = {
            "observed_utc": datetime.now(timezone.utc).isoformat(),
            "provider": source,
            "model": self.model if source.startswith("gemini:") else None,
            "maturity_gate": maturity,
            "frozen_baseline_unchanged": True,
            "analysis": obj,
        }

        out = (
            self.root
            / "results"
            / f"gemini_v35_research_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
        )

        out.write_text(
            json.dumps(result, indent=2),
            encoding="utf-8",
        )

        print("=" * 68)
        print("GEMINI RESEARCHER V0.9")
        print("=" * 68)
        print(f"Provider           : {source}")
        print(f"Maturity gate      : {maturity}")
        print("Frozen baseline    : UNCHANGED")
        print(f"Mode               : {obj['mode']}")
        print(f"Hypothesis allowed : {obj['hypothesis_allowed']}")
        print(f"Summary            : {obj['summary']}")
        print(f"Snapshot            : {out}")

        return result