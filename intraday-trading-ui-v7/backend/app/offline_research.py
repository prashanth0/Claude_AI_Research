from __future__ import annotations

import csv
import io
from . import evidence_admission as admission
from . import financial_evidence as financial
import json
import os
import re
import uuid
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


SUPPORTED_INSTRUMENTS = (
    "RELIANCE-EQ",
    "HDFCBANK-EQ",
    "TCS-EQ",
    "INFY-EQ",
    "ICICIBANK-EQ",
    "SBIN-EQ",
    "LT-EQ",
    "ITC-EQ",
    "MARUTI-EQ",
    "AXISBANK-EQ",
)

DEFAULT_CATALOG_PATH = (
    Path(__file__).resolve().parents[3]
    / "Research_Audit"
    / "Personal_Research_MVP"
    / "Milestone_01"
    / "dataset_evidence_eligibility.csv"
)
EVIDENCE_CATALOG_PATH = DEFAULT_CATALOG_PATH
TASK_STORE_PATH = Path(
    os.environ.get(
        "INTRADAY_RESEARCH_TASK_ROOT",
        str(Path(__file__).resolve().parents[1] / "data" / "offline_research_briefs"),
    )
)

router = APIRouter(prefix="/api/research-brief", tags=["offline-research"])


class ResearchDomain(str, Enum):
    TECHNICAL_ANALYSIS = "technical_analysis"
    FUNDAMENTAL_ANALYSIS = "fundamental_analysis"
    NEWS_CORPORATE_EVENTS = "news_corporate_events"
    MACROECONOMIC_ANALYSIS = "macroeconomic_analysis"
    SECTOR_INDUSTRY_INTELLIGENCE = "sector_industry_intelligence"
    GLOBAL_MARKET_RELATIONSHIPS = "global_market_relationships"
    INSTITUTIONAL_ACTIVITY = "institutional_activity"
    QUANTITATIVE_RESEARCH = "quantitative_research"
    RISK_ASSESSMENT = "risk_assessment"
    PREVIOUS_RESEARCH_FINDINGS = "previous_research_findings"


DOMAIN_LABELS = {
    ResearchDomain.TECHNICAL_ANALYSIS: "Technical analysis",
    ResearchDomain.FUNDAMENTAL_ANALYSIS: "Fundamental analysis",
    ResearchDomain.NEWS_CORPORATE_EVENTS: "News and corporate events",
    ResearchDomain.MACROECONOMIC_ANALYSIS: "Macroeconomic analysis",
    ResearchDomain.SECTOR_INDUSTRY_INTELLIGENCE: "Sector and industry intelligence",
    ResearchDomain.GLOBAL_MARKET_RELATIONSHIPS: "Global market relationships",
    ResearchDomain.INSTITUTIONAL_ACTIVITY: "Institutional activity",
    ResearchDomain.QUANTITATIVE_RESEARCH: "Quantitative research",
    ResearchDomain.RISK_ASSESSMENT: "Risk assessment",
    ResearchDomain.PREVIOUS_RESEARCH_FINDINGS: "Previous research findings",
}
DOMAIN_SOURCE_COLLECTIONS = {
    ResearchDomain.TECHNICAL_ANALYSIS: {
        "AI_LAB_V10EXPAND_DATA_PAIR",
        "V35_RAW_OOS",
    },
    ResearchDomain.QUANTITATIVE_RESEARCH: {
        "AI_LAB_V10EXPAND_DATA_PAIR",
        "V35_RAW_OOS",
    },
    ResearchDomain.RISK_ASSESSMENT: {
        "AI_LAB_V10EXPAND_DATA_PAIR",
        "V35_RAW_OOS",
    },
}

CATALOG_FIELDS = {
    "evidence_id",
    "source_collection",
    "instrument",
    "evidence_eligibility_status",
    "left_relative_path",
    "right_relative_path",
    "left_sha256",
    "right_sha256",
    "left_date_min",
    "left_date_max",
    "right_date_min",
    "right_date_max",
    "limitation",
    "usage_status",
}
FINGERPRINT_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")


class ResearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instrument: str
    market: Literal["NSE"] = "NSE"
    research_objective: str = Field(min_length=5, max_length=500)
    requested_domains: list[ResearchDomain] = Field(min_length=1, max_length=10)

    include_synthetic: bool = Field(default=False, strict=True)
    as_of: datetime | None = None

    @field_validator("as_of")
    @classmethod
    def historical_cutoff(cls, value):
        if value is not None and (value.utcoffset() is None or value > datetime.now(timezone.utc)):
            raise ValueError("Use a timezone-aware cutoff in the past.")
        return value

    @field_validator("instrument")
    @classmethod
    def validate_instrument(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in SUPPORTED_INSTRUMENTS:
            raise ValueError("Instrument is not in the supported V7 NSE universe.")
        return normalized

    @field_validator("research_objective")
    @classmethod
    def trim_objective(cls, value: str) -> str:
        normalized = value.strip()
        if len(normalized) < 5:
            raise ValueError("Research objective must contain at least five characters after trimming.")
        return normalized

    @field_validator("requested_domains")
    @classmethod
    def require_unique_domains(
        cls, value: list[ResearchDomain]
    ) -> list[ResearchDomain]:
        if len(set(value)) != len(value):
            raise ValueError("Requested research domains must be unique.")
        return value


class EvidenceReference(BaseModel):
    source_identifier: str
    source_collection: str
    source_artifact: str
    evidence_fingerprint: str | None
    instrument: str
    observation_period: str | None
    verification_status: str
    reference_role: Literal["ELIGIBILITY_CATALOG", "ADMISSION_DECISION"]
    known_limitations: list[str]


class Demonstration(BaseModel):
    statement: str
    citation_id: str
    record: str


class ResearchFinding(BaseModel):
    record: str | None = None
    classification: Literal[
        "OBSERVED_FACT",
        "PREVIOUSLY_VALIDATED_FINDING",
        "INFERENCE",
    ]
    statement: str
    citation_ids: list[str] = Field(min_length=1)


class DraftHypothesis(BaseModel):
    statement: str
    status: Literal["DRAFT"]
    supporting_citation_ids: list[str]
    limitations: list[str]


class DomainAssessment(BaseModel):
    domain: ResearchDomain
    label: str
    requested: bool
    status: Literal[
        "AVAILABLE",
        "INSUFFICIENT_EVIDENCE",
        "UNAVAILABLE",
        "CONFLICTING",
        "SYNTHETIC_ONLY",
    ]
    finding_count: int
    evidence_reference_ids: list[str]
    explanation: str


class ResearchBrief(BaseModel):
    filing_coverage: list[financial.FilingCoverage] = Field(default_factory=list)
    financial_status: Literal["UNAVAILABLE", "PARTIAL", "AVAILABLE"] | None = None
    financials: financial.Analysis | None = None
    synthetic_financials: financial.Analysis | None = None
    admission_version: str | None = None
    admission_decisions: list[admission.Decision] = Field(default_factory=list)
    synthetic_examples: list[Demonstration] = Field(default_factory=list)
    as_of: datetime | None = None
    include_synthetic: bool = False
    execution_mode: Literal["OFFLINE_LOCAL_ONLY"]
    instrument: str
    market: Literal["NSE"]
    exchange: Literal["NSE"]
    research_objective: str
    requested_domains: list[ResearchDomain]
    domains: list[DomainAssessment]
    evidence_inventory: list[EvidenceReference]
    observed_facts: list[ResearchFinding]
    previously_validated_findings: list[ResearchFinding]
    inferences: list[ResearchFinding]
    draft_hypotheses: list[DraftHypothesis]
    missing_information: list[str]
    contradictory_evidence: list[EvidenceReference]
    limitations: list[str]


class ResearchTaskResponse(BaseModel):
    task_id: str
    status: Literal["COMPLETED"]
    created_at: str
    completed_at: str
    execution_mode: Literal["OFFLINE_LOCAL_ONLY"]
    instrument: str
    market: Literal["NSE"]
    exchange: Literal["NSE"]
    research_objective: str
    requested_domains: list[ResearchDomain]
    evidence_availability: dict[str, int]
    data_provenance: list[EvidenceReference]
    research_findings: list[ResearchFinding]
    draft_hypotheses: list[DraftHypothesis]
    missing_information: list[str]
    contradictory_evidence: list[EvidenceReference]
    limitations: list[str]
    brief: ResearchBrief


class EvidenceCatalogError(Exception):
    pass


class TaskStoreError(Exception):
    pass


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _normalise_symbol(value: str) -> str:
    return value.strip().upper().removesuffix("-EQ")


def _catalog_instruments(value: str) -> set[str]:
    try:
        parsed: Any = json.loads(value)
    except json.JSONDecodeError as exc:
        parsed = [item.strip() for item in re.split(r"[,;|]", value) if item.strip()]
    if isinstance(parsed, str):
        parsed = [parsed]
    if not isinstance(parsed, list) or not all(isinstance(item, str) for item in parsed):
        raise EvidenceCatalogError("Evidence catalog instrument metadata must be a string list.")
    return {_normalise_symbol(item) for item in parsed}


def _read_catalog(instrument: str) -> list[EvidenceReference]:
    try:
        if EVIDENCE_CATALOG_PATH == DEFAULT_CATALOG_PATH:
            raw = admission.pinned_bytes(DEFAULT_CATALOG_PATH, admission.CATALOG_PIN)
        else:
            # In-process compatibility seam for isolated legacy catalog tests.
            raw = EVIDENCE_CATALOG_PATH.read_bytes()
        with io.StringIO(raw.decode("utf-8-sig"), newline="") as catalog_file:
            reader = csv.DictReader(catalog_file)
            if not reader.fieldnames or not CATALOG_FIELDS.issubset(reader.fieldnames):
                raise EvidenceCatalogError("Evidence eligibility catalog is missing required columns.")
            references: list[EvidenceReference] = []
            wanted_symbol = _normalise_symbol(instrument)
            for row in reader:
                symbols = _catalog_instruments(row.get("instrument", ""))
                if wanted_symbol not in symbols:
                    continue
                references.extend(_references_for_row(row, instrument))
    except FileNotFoundError as exc:
        raise EvidenceCatalogError("Evidence eligibility catalog is unavailable.") from exc
    except (OSError, ValueError, csv.Error) as exc:
        raise EvidenceCatalogError("Evidence eligibility catalog could not be verified.") from exc
    return sorted(references, key=lambda reference: reference.source_identifier)


def _references_for_row(
    row: dict[str, str | None], requested_instrument: str
) -> list[EvidenceReference]:
    source_collection = row["source_collection"] or "UNKNOWN_COLLECTION"
    evidence_id = row["evidence_id"] or "UNKNOWN_EVIDENCE"
    status = row["evidence_eligibility_status"] or "UNAVAILABLE"
    usage_status = row["usage_status"] or "UNVERIFIED"
    eligibility_limitations: list[str] = []
    if status == "VERIFIED_AND_PERMITTED":
        if usage_status != "VERIFIED_AND_PERMITTED":
            eligibility_limitations.append(
                "The usage status does not independently confirm permitted use."
            )
            status = (
                usage_status
                if usage_status in {"USAGE_NOT_APPROVED", "UNVERIFIED", "CONFLICTING"}
                else "UNVERIFIED"
            )
        else:
            required_sides = (
                ("left", "right")
                if source_collection == "AI_LAB_V10EXPAND_DATA_PAIR"
                else ("left",)
            )
            if any(not row.get(f"{side}_sha256") for side in required_sides):
                status = "UNVERIFIED"
                eligibility_limitations.append(
                    "A required source SHA-256 fingerprint is missing."
                )
    if status in ("VERIFIED_AND_PERMITTED", "ADMITTED"):
        status = "UNVERIFIED"
        eligibility_limitations.append("Catalog labels cannot independently confer admission.")
    limitations = [
        row["limitation"] or "No additional limitation was recorded.",
        *eligibility_limitations,
    ]
    if usage_status != status and not (
        status == "UNVERIFIED" and usage_status == "VERIFIED_AND_PERMITTED"
    ):
        limitations.append(f"Usage status: {usage_status}.")

    if source_collection == "AI_LAB_V10EXPAND_DATA_PAIR":
        sides = (("left", "original"), ("right", "recovery"))
    else:
        sides = (("left", "raw"),)

    references: list[EvidenceReference] = []
    for side, label in sides:
        relative_path = row.get(f"{side}_relative_path")
        if not relative_path:
            continue
        fingerprint = row.get(f"{side}_sha256") or None
        if fingerprint and not FINGERPRINT_PATTERN.fullmatch(fingerprint):
            raise EvidenceCatalogError("Evidence catalog contains an invalid SHA-256 fingerprint.")
        date_min = row.get(f"{side}_date_min")
        date_max = row.get(f"{side}_date_max")
        observation_period = (
            f"{date_min or 'unknown'} to {date_max or 'unknown'}"
            if date_min or date_max
            else None
        )
        references.append(
            EvidenceReference(
                source_identifier=f"{evidence_id}:{label}",
                source_collection=source_collection,
                source_artifact=f"{source_collection}/{label}/{relative_path}",
                evidence_fingerprint=fingerprint,
                instrument=requested_instrument,
                observation_period=observation_period,
                verification_status=status,
                reference_role="ELIGIBILITY_CATALOG",
                known_limitations=list(limitations),
            )
        )
    return references


def _evidence_counts(
    references: list[EvidenceReference],
) -> dict[str, int]:
    counts: dict[str, int] = {}
    for reference in references:
        status = reference.verification_status
        counts[status] = counts.get(status, 0) + 1
    return dict(sorted(counts.items()))


def _domain_status(
    references: list[EvidenceReference], domain: ResearchDomain
) -> tuple[str, str]:
    domain_collections = DOMAIN_SOURCE_COLLECTIONS.get(domain)
    if domain_collections is None:
        return "UNAVAILABLE", "No verified and permitted source for this research domain is cataloged."
    domain_references = [
        reference
        for reference in references
        if reference.source_collection in domain_collections
    ]
    if not domain_references:
        return "INSUFFICIENT_EVIDENCE", "No eligible market observations are available for this domain."
    statuses = {reference.verification_status for reference in domain_references}
    if "SYNTHETIC" in statuses:
        return "SYNTHETIC_ONLY", "Synthetic fixture references are labelled and are not market findings."
    if "CONFLICTING" in statuses:
        return "CONFLICTING", "Conflicting dataset copies are excluded from factual findings."
    if statuses.intersection({"UNVERIFIED", "USAGE_NOT_APPROVED", "UNAVAILABLE",
                              "QUARANTINED", "PROVENANCE_UNVERIFIED"}):
        return "INSUFFICIENT_EVIDENCE", "Local records are present, but none are eligible to support a finding."
    return "INSUFFICIENT_EVIDENCE", "No eligible local evidence is available for this domain."


def build_research_brief(request: ResearchRequest, *, legacy_v2: bool = False, legacy_v3a: bool = False) -> ResearchBrief:
    references = _read_catalog(request.instrument)
    requested = set(request.requested_domains)
    facts, demonstrations, decisions = [], [], []
    adapter = admission.registry()
    scoped = (not legacy_v2 and request.instrument == financial.SYMBOL
              and ResearchDomain.FUNDAMENTAL_ANALYSIS in requested)
    financial_adapter = financial.financial_registry() if scoped else None

    def review():
        checked = adapter.evaluate(request.as_of)
        if financial_adapter is not None:
            checked += [item for item in financial_adapter.evaluate(request.as_of)
                        if not item.decision.synthetic or request.include_synthetic]
        identifiers = [item.decision.evidence_id for item in checked]
        if len(identifiers) != len(set(identifiers)):
            raise EvidenceCatalogError("Repeated evidence identifiers across admission scopes.")
        return checked

    try:
        reviewed = review()
    except ValueError as exc:
        raise EvidenceCatalogError("Invalid historical cutoff.") from exc
    by_domain = {}
    for outcome in reviewed:
        d = outcome.decision
        if d.instrument != request.instrument or d.domain not in requested:
            continue
        if d.synthetic and not request.include_synthetic:
            continue
        decisions.append(d)
        by_domain.setdefault(d.domain, []).append(d)
        references.append(EvidenceReference(
            source_identifier=d.evidence_id, source_collection=d.source,
            source_artifact=f"{d.artifact}#{d.location}", evidence_fingerprint=d.sha256,
            instrument=d.instrument, observation_period=f"{d.start} to {d.end}",
            verification_status=d.status, reference_role="ADMISSION_DECISION",
            known_limitations=[*d.limitations, d.reason, d.action]))
        if d.status not in ("ADMITTED", "SYNTHETIC_ONLY"):
            continue
        # Derive only from the same verified payload bytes. No free-form source claims.
        if d.synthetic != (d.status == "SYNTHETIC_ONLY") or not outcome.values:
            raise EvidenceCatalogError("Inconsistent evidence classification.")
        if d.schema_version == financial.SCHEMA:
            if not d.synthetic:
                for observation in outcome.values:
                    facts.append(ResearchFinding(classification="OBSERVED_FACT",
                        statement=f"{observation.period} consolidated {observation.label} "
                                  f"{observation.reported} {observation.unit}",
                        citation_ids=[d.evidence_id], record=observation.record))
            continue
        if not legacy_v2 and d.domain == financial.DOMAIN:
            raise EvidenceCatalogError("Financial observations require a checked statement and accounting basis.")
        for idx, item in enumerate(outcome.values):
            statement = f"{item.date} | {item.metric.replace('_',' ')} = {item.value:,}"
            if d.synthetic:
                demonstrations.append(Demonstration(
                    statement="Synthetic example only. " + statement,
                    citation_id=d.evidence_id, record=f"{d.artifact}#$.observations[{idx}]"))
            else:
                facts.append(ResearchFinding(
                    classification="OBSERVED_FACT",
                    statement=f"Historical record for {d.instrument} on {d.exchange} | {statement}",
                    citation_ids=[d.evidence_id], record=f"{d.artifact}#$.observations[{idx}]"))
    financial_rows = [item for item in reviewed if item.decision.schema_version == financial.SCHEMA]
    actual = financial.analyze(financial_rows, synthetic=False)
    examples = financial.analyze(financial_rows, synthetic=True)
    coverage, financial_status = [], None
    if scoped and not legacy_v3a:
        try:
            coverage = financial.filing_coverage([i.decision for i in financial_rows])
        except (ValueError, OSError, KeyError, csv.Error) as exc:
            raise EvidenceCatalogError("Annual filing metadata could not be verified.") from exc
        financial_status = ("UNAVAILABLE" if not actual else "PARTIAL" if actual.missing or
                            any(c.status != "ADMITTED" for c in coverage) else "AVAILABLE")
    if reviewed != review():
        raise EvidenceCatalogError("Evidence changed during generation. Review readiness before retrying.")

    domains = []
    missing = []
    legacy = [r for r in references if r.reference_role == 'ELIGIBILITY_CATALOG']
    if EVIDENCE_CATALOG_PATH == DEFAULT_CATALOG_PATH and legacy:
        try:
            registered = {d.evidence_id: d for d in admission.catalog_decisions()}
        except (ValueError, KeyError, OSError, csv.Error) as exc:
            raise EvidenceCatalogError("Evidence comparison could not be verified.") from exc
        if any(d.evidence_id in registered for d in decisions):
            raise EvidenceCatalogError("An evidence identifier is already registered.")
        exclusions = {}
        for ref in legacy:
            key = ref.source_identifier.rsplit(':', 1)[0]
            if key not in registered:
                raise EvidenceCatalogError("Unregistered evidence metadata.")
            d = registered[key]
            ref.verification_status = d.status
            ref.known_limitations.extend([d.reason, d.action])
            exclusions[key] = d
        decisions.extend(exclusions.values())
    for domain in ResearchDomain:
        status, explanation = _domain_status(legacy, domain)
        refs = [r.source_identifier for r in legacy
                if r.source_collection in DOMAIN_SOURCE_COLLECTIONS.get(domain, set())]
        current = by_domain.get(domain.value, [])
        ids = [d.evidence_id for d in current]
        refs.extend(ids)
        count = sum(f.citation_ids[0] in ids for f in facts)
        if count:
            status, explanation = 'AVAILABLE', 'Only scoped historical evidence supports these findings.'
        elif any(d.status=='SYNTHETIC_ONLY' for d in current):
            status, explanation = 'SYNTHETIC_ONLY', 'Demonstration only. No usable market coverage.'
        elif any(d.status=='CONFLICTING' for d in current):
            status, explanation = 'CONFLICTING', 'Conflicting evidence was excluded.'
        elif current:
            status, explanation = 'INSUFFICIENT_EVIDENCE', current[0].reason
        if domain in requested and not count:
            missing.append(f"{DOMAIN_LABELS[domain]} has no admitted market evidence.")
        domains.append(DomainAssessment(domain=domain, label=DOMAIN_LABELS[domain],
            requested=domain in requested, status=status, finding_count=count,
            evidence_reference_ids=refs, explanation=explanation))
    if not references:
        missing.append("No matching local evidence record was found in the eligibility catalog.")
    conflicting = [r for r in references if r.verification_status == 'CONFLICTING']
    rejected = [d for d in decisions if d.status not in ('ADMITTED','SYNTHETIC_ONLY')
                and d.availability != 'CATALOG_SNAPSHOT']
    missing.extend(f"{d.evidence_id} | {d.reason} {d.action}" for d in rejected)
    limitations = [
        'Deterministic offline processing only. No autonomous reasoning, strategy evaluation or external service.',
        'Catalog references describe source exclusions. They cannot support findings.',
        'Observations are dated historical records. No current market condition is inferred.',
        'Synthetic demonstrations are fictional and always excluded from factual findings.',
    ]
    if coverage:
        missing.extend(f"{c.period} consolidated report excluded. {c.reason}"
                       for c in coverage if c.status != "ADMITTED")
        if not actual:
            limitations.append("No reviewed annual statements. Annual trends and ratios cannot be established.")
    return ResearchBrief(execution_mode="OFFLINE_LOCAL_ONLY", instrument=request.instrument,
        filing_coverage=coverage, financial_status=financial_status,
        market=request.market, exchange=request.market, research_objective=request.research_objective,
        requested_domains=request.requested_domains, domains=domains, evidence_inventory=references,
        observed_facts=facts, previously_validated_findings=[], inferences=[], draft_hypotheses=[],
        missing_information=missing, contradictory_evidence=conflicting, limitations=limitations,
        admission_decisions=decisions, synthetic_examples=demonstrations,
        financials=actual, synthetic_financials=examples,
        as_of=request.as_of, include_synthetic=request.include_synthetic,
        admission_version='0.2' if legacy_v2 else '0.3A' if legacy_v3a else '0.3B')


@router.get('/readiness')
def evidence_readiness(include_financial: bool = False):
    try:
        extra = financial.financial_registry().evaluate() if include_financial else ()
        result = admission.readiness(item.decision for item in extra)
        if include_financial:
            result["filing_coverage"] = financial.filing_coverage([i.decision for i in extra])
        return result
    except (ValueError, KeyError, OSError, csv.Error) as exc:
        raise HTTPException(503, 'Evidence metadata is unavailable or changed. Review its integrity.') from exc


def create_research_task(request: ResearchRequest) -> ResearchTaskResponse:
    created_at = _utc_now()
    brief = build_research_brief(request)
    completed_at = _utc_now()
    task_id = str(uuid.uuid4())
    response = _assemble_task(request, brief, task_id, created_at, completed_at)
    _persist_task(response)
    return response


def _brief_digest(brief: ResearchBrief) -> str:
    return admission.digest(json.dumps(brief.model_dump(mode="json"), sort_keys=True,
                                       separators=(",", ":")).encode())


def _assemble_task(request, brief, task_id, created_at, completed_at):
    return ResearchTaskResponse(
        task_id=task_id,
        status="COMPLETED",
        created_at=created_at,
        completed_at=completed_at,
        execution_mode="OFFLINE_LOCAL_ONLY",
        instrument=request.instrument,
        market=request.market,
        exchange=request.market,
        research_objective=request.research_objective,
        requested_domains=request.requested_domains,
        evidence_availability=_evidence_counts(brief.evidence_inventory),
        data_provenance=brief.evidence_inventory,
        research_findings=brief.observed_facts
        + brief.previously_validated_findings
        + brief.inferences,
        draft_hypotheses=brief.draft_hypotheses,
        missing_information=brief.missing_information,
        contradictory_evidence=brief.contradictory_evidence,
        limitations=brief.limitations,
        brief=brief,
    )


def _persist_task(task: ResearchTaskResponse) -> None:
    try:
        TASK_STORE_PATH.mkdir(parents=True, exist_ok=True)
        destination = TASK_STORE_PATH / f"{task.task_id}.json"
        temporary = TASK_STORE_PATH / f".{task.task_id}.tmp"
        payload = task.model_dump(mode="json")
        if task.brief.financials:
            # Keep a revalidation receipt instead of duplicating licensed financial content.
            request = ResearchRequest(instrument=task.instrument, market=task.market,
                requested_domains=task.requested_domains, research_objective=task.research_objective,
                as_of=task.brief.as_of, include_synthetic=task.brief.include_synthetic)
            payload = dict(receipt_version="0.3B", task_id=task.task_id, created_at=task.created_at,
                           completed_at=task.completed_at, request=request.model_dump(mode="json"),
                           brief_digest=_brief_digest(task.brief))
        temporary.write_text(
            json.dumps(payload, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        temporary.replace(destination)
    except OSError as exc:
        raise TaskStoreError("Offline research task could not be persisted.") from exc


@router.get("/options")
def research_brief_options() -> dict[str, Any]:
    return {
        "execution_mode": "OFFLINE_LOCAL_ONLY",
        "instruments": [
            {"symbol": symbol, "market": "NSE", "exchange": "NSE"}
            for symbol in SUPPORTED_INSTRUMENTS
        ],
        "domains": [
            {"value": domain.value, "label": DOMAIN_LABELS[domain]}
            for domain in ResearchDomain
        ],
    }


@router.post("", response_model=ResearchTaskResponse)
def submit_research_brief(request: ResearchRequest) -> ResearchTaskResponse:
    try:
        return create_research_task(request)
    except EvidenceCatalogError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except TaskStoreError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.get("/tasks/{task_id}", response_model=ResearchTaskResponse)
def get_research_task(task_id: str) -> ResearchTaskResponse:
    try:
        normalized_id = str(uuid.UUID(task_id))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="Research task was not found.") from exc
    task_path = TASK_STORE_PATH / f"{normalized_id}.json"
    try:
        payload = json.loads(task_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Research task was not found.") from exc
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=503, detail="Research task record could not be read.") from exc
    try:
        if isinstance(payload, dict) and payload.get("receipt_version") == "0.3B":
            request = ResearchRequest.model_validate(payload.get("request"))
            fresh = build_research_brief(request)
            if (payload.get("task_id") != normalized_id or not fresh.financials or
                    _brief_digest(fresh) != payload.get("brief_digest")):
                raise HTTPException(409, "Financial evidence changed or expired. Review source permissions.")
            return _assemble_task(request, fresh, normalized_id,
                                  payload.get("created_at"), payload.get("completed_at"))
        saved = ResearchTaskResponse.model_validate(payload)
        if saved.brief.admission_version in ("0.2", "0.3A", "0.3B"):
            request = ResearchRequest(instrument=saved.instrument, market=saved.market,
                requested_domains=saved.requested_domains, research_objective=saved.research_objective,
                as_of=saved.brief.as_of, include_synthetic=saved.brief.include_synthetic)
            fresh = build_research_brief(request, legacy_v2=saved.brief.admission_version == "0.2",
                                         legacy_v3a=saved.brief.admission_version == "0.3A")
            expected = _assemble_task(request, fresh, normalized_id, saved.created_at, saved.completed_at)
            if saved.brief.admission_version in ("0.2", "0.3A"):
                # Historical envelopes may contain obsolete derived summaries.
                # Validate the evidence-bearing fields, then return only reconstructed data.
                if (saved.brief != fresh or saved.task_id != normalized_id or
                        saved.data_provenance != fresh.evidence_inventory or
                        saved.research_findings != expected.research_findings):
                    raise HTTPException(409, "Evidence or admission changed. Generate a new brief.")
                return expected
            if saved != expected:
                raise HTTPException(409, "Evidence or admission changed. Generate a new brief.")
        elif (saved.brief.financials or saved.brief.synthetic_financials or
              saved.research_findings or saved.brief.observed_facts or saved.brief.synthetic_examples or
              saved.brief.previously_validated_findings or saved.brief.inferences):
            raise HTTPException(409, "Legacy findings cannot be revalidated.")
        return saved
    except EvidenceCatalogError as exc:
        raise HTTPException(409, "Evidence changed. Review readiness.") from exc
    except ValidationError as exc:
        raise HTTPException(status_code=503, detail="Research task record is invalid.") from exc


@router.get('/history')
def research_history(instrument: str = 'RELIANCE-EQ', domain: str = 'fundamental_analysis',
                     synthetic: bool = False, objective: str | None = None, limit: int = 10):
    """Reuse the bounded, revalidated history service; no provider dispatch."""
    from . import research_tools as tools, research_records as records
    try:
        query = tools.Search(instrument=instrument, domain=domain, synthetic=synthetic,
                             objective=objective, limit=limit)
    except ValidationError as exc:
        raise HTTPException(422, 'Invalid research history scope.') from exc
    try:
        return tools.search(query)
    except (records.ToolError, OSError) as exc:
        raise HTTPException(409, 'Research history could not be safely revalidated.') from exc
