"""Offline annual consolidated statements. No downloads, PDF parsing or implicit grants."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
import json
import re
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError, field_validator
from . import evidence_admission as gate

SCHEMA = "financial.statement.v1"
DOMAIN = "fundamental_analysis"
SYMBOL = "RELIANCE-EQ"  # Scope selection only. The demonstration has its own issuer ID.
DEMO = ("Fictional Demo Group", "DEMO-ONLY")
ISSUER = ("Reliance Industries Limited", "INE002A01018")
YEARS = (2023, 2024, 2025)
LABELS = {
    "revenue": "Revenue from operations",
    "operating_profit": "Operating profit",
    "pat": "Profit after tax",
    "assets": "Total assets",
    "liabilities": "Total liabilities",
    "borrowings": "Total borrowings",
    "equity": "Total equity",
    "cash": "Cash and cash equivalents",
    "cfo": "Operating cash flow",
    "cfi": "Investing cash flow",
    "cff": "Financing cash flow",
    "capex": "Cash capital expenditure",
    "basic_eps": "Basic EPS",
}
# Each definition is a reviewed accounting perimeter. Unknown versions require reconciliation.
SCALE = {"INR": Decimal("0.0000001"), "LAKH": Decimal("0.01"), "CRORE": Decimal(1)}
RULES = (
    ("revenue_growth", "Revenue growth", "growth", "revenue", "revenue", "100 × (current revenue − prior revenue) / prior revenue", "%"),
    ("pat_growth", "PAT growth", "growth", "pat", "pat", "100 × (current PAT − prior PAT) / prior PAT", "%"),
    ("pat_margin", "PAT margin", "margin", "pat", "revenue", "100 × PAT / revenue from operations", "%"),
    ("operating_margin", "Operating margin", "margin", "operating_profit", "revenue", "100 × operating profit / revenue from operations", "%"),
    ("borrowings_change", "Change in borrowings", "change", "borrowings", "borrowings", "Current borrowings − prior borrowings", "INR crore"),
    ("cfo_change", "Change in operating cash flow", "change", "cfo", "cfo", "Current operating cash flow − prior operating cash flow", "INR crore"),
    ("cfi_change", "Change in investing cash flow", "change", "cfi", "cfi", "Current investing cash flow − prior investing cash flow", "INR crore"),
    ("cff_change", "Change in financing cash flow", "change", "cff", "cff", "Current financing cash flow − prior financing cash flow", "INR crore"),
    ("debt_to_equity", "Debt to equity", "ratio", "borrowings", "equity", "Gross borrowings / total equity", "×"),
    ("free_cash_flow", "Free cash flow", "sum", "cfo", "capex", "Operating cash flow + signed cash capital expenditure", "INR crore"),
)


def period(year):
    return f"FY {year - 1}–{str(year)[2:]}"


class FinancialRegistration(gate.Registration):
    company: str
    issuer_id: str
    document: str
    document_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    basis: Literal["CONSOLIDATED", "STANDALONE"]
    restatement: Literal["ORIGINAL", "RESTATED", "UNKNOWN"]
    verification: Literal["INDEPENDENTLY_CHECKED", "PENDING", "SYNTHETIC_CHECKED"]
    retention_until: datetime | None = None


class Reported(gate.Frozen):
    metric: str
    reported: str = Field(min_length=1, max_length=40)
    currency: Literal["INR"]
    unit: Literal["INR", "LAKH", "CRORE", "INR_PER_SHARE"]
    page: int = Field(strict=True, gt=0, le=10000)
    section: str = Field(min_length=1, max_length=180)
    definition: str
    table_name: str | None = Field(default=None, max_length=180)
    profit_attribution: Literal["TOTAL_CONSOLIDATED","OWNERS"] | None = None

    def normalize(self):
        if self.profit_attribution and (self.metric != "pat" or self.profit_attribution != "TOTAL_CONSOLIDATED"):
            raise ValueError("Profit attributable only to owners cannot replace total consolidated profit")
        if (self.metric not in LABELS or self.definition != self.metric + ".v1"
                or not self.section.strip() or (self.metric == "basic_eps") != (self.unit == "INR_PER_SHARE")):
            raise ValueError("Unverified definition, unit or locator")
        # No float intermediates, ambiguous separators, implied zeros or silent currency conversions.
        token = self.reported.strip()
        if token.startswith("(") and token.endswith(")"):
            token = "-" + token[1:-1]
        if "," in token:
            if not re.fullmatch(r"-?(?:[0-9]{1,2}(?:,[0-9]{2})*|[0-9]{1,3}(?:,[0-9]{3})*),[0-9]{3}(?:\.[0-9]{1,8})?", token):
                raise ValueError("Ambiguous digit grouping")
            token = token.replace(",", "")
        if not re.fullmatch(r"-?[0-9]{1,18}(?:\.[0-9]{1,8})?", token):
            raise ValueError("Use the original signed decimal amount")
        value = Decimal(token)
        if self.metric == "capex" and value > 0:
            raise ValueError("The capital expenditure definition requires a signed cash outflow")
        if self.metric in {"assets", "liabilities", "borrowings", "cash"} and value < 0:
            raise ValueError("Unexpected negative balance")
        with localcontext() as ctx:
            ctx.prec = 50
            return value if self.metric == "basic_eps" else value * SCALE[self.unit]


class StatementFile(gate.Frozen):
    version: str
    evidence_id: str
    company: str
    issuer_id: str
    synthetic: bool = Field(strict=True)
    basis: Literal["CONSOLIDATED", "STANDALONE"]
    start: date
    end: date
    published: datetime
    available: datetime
    restatement: Literal["ORIGINAL", "RESTATED", "UNKNOWN"]
    observations: tuple[Reported, ...] = Field(min_length=1, max_length=100)

    @field_validator("start", "end", "published", "available", mode="before")
    @classmethod
    def require_iso(cls, value):
        if not isinstance(value, str) or not re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError("ISO dates required")
        return value


class Observation(gate.Value):
    value: Decimal
    citation: str
    label: str
    period: str
    reported: str
    unit: str
    currency: str
    normalized_unit: str
    definition: str
    page: int
    section: str
    table_name: str | None = None
    profit_attribution: str | None = None
    record: str
    document: str
    document_sha256: str
    published: datetime
    available: datetime
    restatement: str
    verification: str


class FilingCoverage(gate.Frozen):
    period: str
    candidate: str
    status: str
    reason: str


def filing_coverage(decisions):
    """Candidate metadata remains separate from reviewed evidence and from financial citations."""
    catalog = gate.pinned_rows(gate.MVP / "Milestone_03B" / "official_document_register.csv",
                               "790e091da1de5dc12223dbc2a24a5c28e1c2a15e8441b2955bd36ee8317759d3")
    result = []
    for row, year in zip(catalog, YEARS, strict=True):
        if row["instrument"] != SYMBOL or row["financial_period"] != period(year):
            raise ValueError("Unexpected annual report inventory")
        matches = [d for d in decisions if d.domain == DOMAIN and d.schema_version == SCHEMA
                   and d.instrument == SYMBOL and d.end == date(year,3,31) and not d.synthetic]
        admitted = [d for d in matches if d.status == "ADMITTED"]
        if matches:
            status = "ADMITTED" if admitted else matches[0].status
            reason = " ".join(dict.fromkeys(d.reason for d in matches))
        else:
            status = row["acquisition_status"]
            reason = "Issuer listing verified. PDF host outside scope. Transcription and reuse rights unresolved."
        result.append(FilingCoverage(period=period(year), candidate=row["candidate_id"],
                                     status=status, reason=reason))
    return result


def retention_issue(entry, permission, now):
    """The earlier rights limit wins. Current processing time controls access, even for historical queries."""
    deadline = entry.retention_until
    if entry.synthetic and deadline is None:
        return None
    acquired = entry.acquired
    if not acquired or not deadline or acquired.utcoffset() is None or deadline.utcoffset() is None:
        return "A verified receipt and timezone-aware retention deadline are required."
    if not entry.synthetic and not {"financial_transcription", "derived_calculations"}.issubset(permission.use):
        return "Transcription and calculation rights are required."
    if acquired > now or acquired.year >= 9999:
        return "Receipt is not established."
    try:
        limit = acquired.replace(year=acquired.year + 1)
    except ValueError:  # Leap-day anniversary, choose the earlier end of February.
        limit = acquired.replace(year=acquired.year + 1, day=28)
    if deadline <= acquired or deadline > limit:
        return "Retention must end within twelve calendar months of receipt."
    if permission.expires and deadline.astimezone(timezone(timedelta(hours=5, minutes=30))).date() > permission.expires:
        return "Retention exceeds the reviewed permission period."
    if now >= deadline:
        return "Retention has expired. Suspend access and apply the agreed disposal rule."
    return None


class FinancialAdmission(gate.Admission):
    """Reuse review, purpose, date, file integrity and duplicate gates on a second schema."""
    def access_issue(self, entry, permission, now):
        return retention_issue(entry, permission, now)

    def supports(self, entry):
        return (isinstance(entry, FinancialRegistration) and entry.schema_version == SCHEMA
                and entry.domain == DOMAIN)

    def evaluate(self, cutoff=None):
        # An in-scope revision must also suspend the earlier version. Do not reveal future revisions.
        at = cutoff or datetime.now(timezone.utc)
        outcomes = super().evaluate(at)
        disputed = set()
        for e in self.entries:
            if e.restatement == "ORIGINAL" or e.basis != "CONSOLIDATED":
                continue
            times = [e.published, e.available, e.acquired]
            if any(t is not None and t.utcoffset() is not None and t > at for t in times):
                continue
            disputed.add((e.synthetic, e.issuer_id, e.end))
        for i, entry in enumerate(self.entries):
            d = outcomes[i].decision
            if d.status in {"ADMITTED", "SYNTHETIC_ONLY"} and (entry.synthetic, entry.issuer_id, entry.end) in disputed:
                outcomes[i] = gate.Outcome(decision=d.model_copy(update={
                    "status":"QUARANTINED", "quality":"REVISION_UNRESOLVED",
                    "reason":"An alternative statement version requires review for this year.",
                    "action":"Reconcile revisions, release dates and accounting definitions."}))
        return outcomes

    def decode(self, entry, raw, fields, end):
        def invalid(reason):
            fields["quality"] = "INVALID"
            return end("QUARANTINED", reason, "Check the original filing and obtain a new independent review.")

        expected = DEMO if entry.synthetic else ISSUER
        if entry.instrument != SYMBOL or (entry.company, entry.issuer_id) != expected:
            return invalid("The reviewed issuer does not match the requested company.")
        if entry.basis != "CONSOLIDATED":
            return invalid("Standalone accounts are outside this consolidated comparison.")
        if entry.restatement != "ORIGINAL":
            return invalid("Restatement or unknown version requires reconciliation before comparison.")
        if entry.verification != ("SYNTHETIC_CHECKED" if entry.synthetic else "INDEPENDENTLY_CHECKED"):
            return invalid("Independent transcription verification is missing.")
        year = entry.end.year
        if (year not in YEARS or entry.start != date(year-1, 4, 1) or entry.end != date(year, 3, 31)
                or (entry.acquired and entry.acquired < entry.available)):
            return invalid("Invalid financial year or receipt timing.")
        try:
            data = json.loads(raw, object_pairs_hook=gate.unique_fields)
            statement = StatementFile.model_validate(data)
            if statement.version != SCHEMA:
                return end("UNSUPPORTED_SCHEMA", "Unsupported financial format.", "Review the schema.")
            if any(getattr(statement, field) != getattr(entry, field) for field in
                   ("evidence_id", "company", "issuer_id", "synthetic", "basis", "start", "end",
                    "published", "available", "restatement")):
                return invalid("Statement identity, basis, dates or revision disagree with the review.")
            if not entry.synthetic and any(not (r.table_name or "").strip() or
                    (r.metric == "pat" and r.profit_attribution != "TOTAL_CONSOLIDATED")
                    for r in statement.observations):
                return invalid("Table reference and total consolidated profit attribution are required.")
            values = tuple(Observation(date=entry.end, period=period(year), metric=row.metric,
                table_name=row.table_name, profit_attribution=row.profit_attribution,
                label=LABELS[row.metric], value=row.normalize(), reported=row.reported, unit=row.unit,
                normalized_unit="INR/share" if row.metric == "basic_eps" else "INR crore",
                definition=row.definition, currency=row.currency, section=row.section, page=row.page,
                citation=f"{entry.evidence_id}/{row.metric}", record=f"{entry.artifact}#$.observations[{i}]",
                document=entry.document, document_sha256=entry.document_sha256,
                published=entry.published, available=entry.available,
                restatement=entry.restatement, verification=entry.verification)
                for i, row in enumerate(statement.observations))
        except (KeyError, ValueError, TypeError, RecursionError, ValidationError):
            return invalid("Invalid value, unit, account definition, identity or source locator.")
        try:
            document = gate.document_bytes(self.root, entry.document)
            if not document or gate.digest(document) != entry.document_sha256:
                raise ValueError()
        except (OSError, RuntimeError, ValueError):
            fields["integrity"] = "SOURCE_CHANGED"
            return end("INTEGRITY_FAILED", "The reviewed source document is missing, unsafe or changed.",
                       "Restore the original document and verify the transcription.")
        fields["quality"] = "CHECKED"
        return end("SYNTHETIC_ONLY" if entry.synthetic else "ADMITTED",
                   "Fictional accounts only." if entry.synthetic else "Reviewed annual consolidated disclosure.",
                   "Use the year-specific record and its page citation.", values)


def import_statements(root: Path, registrations: tuple[FinancialRegistration, ...],
                      reviews: dict[str, gate.Review], cutoff: datetime | None = None):
    """Read explicitly reviewed local sidecars and check originals. No registration or storage mutation."""
    return FinancialAdmission(root, registrations, reviews).evaluate(cutoff)


PINS = {
    2023: ("4ef100c86da9d12e1e1d13c6bb96afd5c5b5a04bedc09e0f3b053ceae55b0004",
           "af3a3212be7c27390000e0d61e637014f69c273adc95706673614860bf0f67f8"),
    2024: ("e65dd8dcf6144a128fbcd550eec520f7324b8913803191b0b80484bc018aed06",
           "1cbe7d39bcf5d95d04996e1c1dd41ef8984bfa8a9b61dcd6c8410f8febf4354c"),
    2025: ("73c2a2dfe354791c666f02f2ba6004fa9f1d78bcbe6e9c178e57662ad38c08d8",
           "9acc5bec8bb4a6a24ac054d52a76b22068af68e307693734c9867ef6f82c6012")
}


def financial_registry():
    entries, reviews = [], {}
    for year, (sidecar, document) in PINS.items():
        ref = f"FICTIONAL-STATEMENT-{year}"
        entry = FinancialRegistration(evidence_id=f"DEMO-FY-{year}", source="Fictional accounts",
            provider="Local fixtures", company=DEMO[0], issuer_id=DEMO[1], synthetic=True,
            domain=DOMAIN, instrument=SYMBOL, exchange="NSE", schema_version=SCHEMA,
            start=date(year-1,4,1), end=date(year,3,31), published=f"{year}-07-10T10:00:00+05:30",
            available=f"{year}-07-11T09:00:00+05:30", acquired=f"{year}-07-11T10:00:00+05:30",
            sha256=sidecar, artifact=f"fictional{year}.json", document=f"fictional{year}.txt",
            document_sha256=document, basis="CONSOLIDATED", restatement="ORIGINAL",
            verification="SYNTHETIC_CHECKED", provenance_ref=ref,
            limitations=("Fictional company, amounts and release times. No actual company findings.",))
        permission = gate.Permission(kind="SYNTHETIC", basis=ref, issuer="V7 fixture",
            decision="APPROVED", use=("synthetic_demo",), granted_on="2026-12-13",
            restrictions=("NO_MARKET_CLAIM",))
        entries.append(entry)
        reviews[entry.evidence_id] = gate.Review(registration_hash=gate.registration_hash(entry),
            verification_method="Pinned synthetic statement and transcription", reviewed_on="2026-12-13",
            provenance_ref=ref, permission=permission)
    return FinancialAdmission(gate.DEMO_ROOT, tuple(entries), reviews)


class Calculation(gate.Frozen):
    metric: str
    label: str
    period: str
    value: str
    unit: str
    method: str
    citations: tuple[str, str]
    direction: str | None = None


class Analysis(gate.Frozen):
    classification: Literal["SYNTHETIC_ONLY", "ADMITTED"]
    company: str
    issuer_id: str
    basis: Literal["CONSOLIDATED"]
    periods: tuple[str, ...]
    observations: tuple[Observation, ...]
    calculations: tuple[Calculation, ...]
    missing: tuple[str, ...]
    limitations: tuple[str, ...]
    questions: tuple[str, ...]


def accounting_operation(op, x, y):
    """Shared Decimal arithmetic after comparable periods and definitions are established."""
    if op in ("growth", "margin", "ratio") and y <= 0:
        raise ValueError("Nonpositive denominator")
    if op == "growth":
        return (x-y)*100/y
    if op == "margin":
        return x*100/y
    if op == "ratio":
        return x/y
    if op == "sum":
        return x+y
    if op == "change":
        return x-y
    raise ValueError("Unknown accounting rule")


def analyze(outcomes: list[gate.Outcome], *, synthetic: bool) -> Analysis | None:
    status = "SYNTHETIC_ONLY" if synthetic else "ADMITTED"
    inputs = {}
    for item in outcomes:
        d = item.decision
        if d.status != status or d.synthetic != synthetic:
            continue
        if (d.instrument, d.domain, d.schema_version) != (SYMBOL, DOMAIN, SCHEMA):
            raise ValueError("Wrong financial series")
        for row in item.values:
            if not isinstance(row, Observation) or (row.date.year, row.metric) in inputs:
                raise ValueError("Ambiguous financial evidence")
            inputs[row.date.year, row.metric] = row
    if not inputs:
        return None

    results, gaps = [], []
    for year in YEARS:
        absent = [label for metric, label in LABELS.items() if (year, metric) not in inputs]
        if absent:
            gaps.append(period(year) + " missing " + ("all observations" if len(absent)==len(LABELS)
                        else ", ".join(absent)) + ". Dependent calculations withheld.")
        for metric, label, op, left, right, method, unit in RULES:
            prior = op in ("growth", "change")
            a, b = inputs.get((year, left)), inputs.get((year-int(prior), right))
            if not a or not b:
                continue
            if a.normalized_unit != b.normalized_unit:
                raise ValueError("Incompatible dimensions")
            x, y = a.value, b.value
            direction = None
            if op in ("growth", "margin", "ratio") and y <= 0:
                gaps.append(f"{period(year)} {label} withheld because the denominator is zero or negative.")
                continue
            with localcontext() as ctx:
                ctx.prec = 60
                result = accounting_operation(op, x, y)
                if op == "change":
                    direction = "Increased" if result > 0 else "Decreased" if result < 0 else "Unchanged"
                display = result.quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN)
            results.append(Calculation(metric=metric, label=label, period=period(year),
                value=format(display, "f"), unit=unit, method=method,
                citations=(a.citation, b.citation), direction=direction))
    company, issuer_id = DEMO if synthetic else ISSUER
    return Analysis(classification=status, company=company, issuer_id=issuer_id, basis="CONSOLIDATED",
        periods=tuple(map(period, YEARS)), observations=tuple(inputs.values()), calculations=tuple(results),
        missing=tuple(gaps), limitations=(
            "Deterministic comparison of signed cash flows. A numerical increase is not a judgment of quality.",
            "Growth requires consecutive years and a positive base. Ratios require positive denominators.",
            "Free cash flow uses signed cash capital expenditure. No substitutions for missing inputs.",
            "Only original consolidated statements on the reviewed definitions are comparable."),
        questions=("Which disclosed factors explain the changes in operating and net margins?",
                   "How do working capital movements reconcile profit and operating cash flow?",
                   "How were capital expenditures financed, and what changed in the borrowing notes?"))
