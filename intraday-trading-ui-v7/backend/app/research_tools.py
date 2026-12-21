"""Transport-neutral local tool definitions. All research goes through the V7 services."""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from . import offline_research as briefs, financial_evidence as fin, research_records as records
from . import research_tool_audit as audit
from .research_records import ToolError
from . import ephemeral_research

Domain = Literal['fundamental_analysis','technical_analysis']
Year = Literal[2023,2024,2025]
Symbol = Literal[tuple(briefs.SUPPORTED_INSTRUMENTS)]
EvidenceID = Annotated[str,Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$')]
CitationID = Annotated[str,Field(pattern=r'^[A-Za-z0-9_-]+(?:[/:][A-Za-z0-9_-]+){1,3}$',max_length=150)]
Metric = Literal[tuple(r[0] for r in fin.RULES)]
TaskID = Annotated[str,Field(pattern='^'+audit.UUID_PATTERN+'$')]
REQUEST_BYTES = 16384
RESPONSE_BYTES = 196608


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid',strict=True,allow_inf_nan=False)


class Mode(Model):
    synthetic: bool = Field(False, description='Fictional examples only. Also requires the owner launch flag.')

    @field_validator('as_of','created_from','created_to',mode='before',check_fields=False)
    @classmethod
    def validate_time(cls,value):
        if value is None:
            return None
        if not isinstance(value,str) or 'T' not in value:
            raise ValueError()
        parsed = datetime.fromisoformat(value)
        if parsed.utcoffset() is None or parsed>datetime.now(timezone.utc):
            raise ValueError()
        return parsed

    @field_validator('objective','research_objective',check_fields=False)
    @classmethod
    def safe_text(cls,value):
        if value is None:
            return None
        if (not value.strip() or any(ord(c)<32 for c in value) or re.search(
                r'(?i)bearer\s+|api[ _-]?key|password|secret|credential|access[ _-]?token|sk-[a-z0-9_-]{8,}|://|[\\]|\.\.|[;&|<>$\x00]',value)):
            raise ValueError()
        return value.strip()

    @model_validator(mode='after')
    def no_repeats(self):
        for key in ('years','metric_ids','evidence_ids','citation_ids','requested_domains'):
            values = getattr(self,key,None)
            if values and len(values)!=len(set(values)):
                raise ValueError()
        return self


class Scope(Mode):
    instrument: Symbol = 'RELIANCE-EQ'
    as_of: datetime | None = None


class Listing(Scope):
    domain: Domain | None = None
    limit: int = Field(default=20,ge=1,le=50)


class Details(Scope):
    evidence_id: EvidenceID
    cross_view: Literal['plan','graph','evidence','findings','explanations','gaps','hypotheses','validation','history','verify'] | None = None
    cross_page: int | None = Field(None,ge=0,le=20)
    cross_step_limit: int | None = Field(None,ge=1,le=24)
    cross_task_id: str | None = Field(None,pattern=r'^[0-9a-f]{8}-[0-9a-f]{4}-5[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$')
    external_view: Literal['sector','macro','institutional','global','commodity','currency','exposures','findings','verify'] | None = None
    event_view: Literal['timeline','technical','financial','findings','verify'] | None = None
    report_sha256: Annotated[str,Field(pattern=r'^[a-f0-9]{64}$')] | None = None
    citation_ids: list[CitationID] | None = Field(None,min_length=1,max_length=64)

    @model_validator(mode='after')
    def event_scope(self):
        if self.event_view and (not self.evidence_id.startswith('EVT_') or self.evidence_id=='EVT_CATALOG'):
            raise ValueError('Expected event selection')
        if self.external_view and (not self.evidence_id.startswith('EXT_') or self.evidence_id=='EXT_CATALOG'):
            raise ValueError('Expected external selection')
        if (self.cross_view or self.cross_step_limit) and (
                not self.evidence_id.startswith('CROSS_') or self.evidence_id=='CROSS_CATALOG'):
            raise ValueError('Expected cross-domain selection')
        if (self.cross_page is not None and self.cross_view!='graph'
                or self.cross_task_id and self.cross_view!='history'):
            raise ValueError('Incompatible projection')
        verify=(self.cross_view or self.external_view or self.event_view)=='verify'
        if verify != bool(self.report_sha256) or verify != bool(self.citation_ids):
            raise ValueError('Expected report hash and citations for verification only')
        return self


class Statements(Scope):
    instrument: Literal['RELIANCE-EQ'] = 'RELIANCE-EQ'
    years: list[Year] = Field(default_factory=lambda:list(fin.YEARS),min_length=1,max_length=3)
    basis: Literal['CONSOLIDATED'] = 'CONSOLIDATED'


class Metrics(Statements):
    evidence_ids: list[EvidenceID] | None = Field(None,min_length=1,max_length=3)
    metric_ids: list[Metric] | None = Field(None,min_length=1,max_length=10)


class Generate(Scope):
    market: Literal['NSE'] = 'NSE'
    requested_domains: list[Domain] = Field(default_factory=lambda:[fin.DOMAIN],min_length=1,max_length=2)
    research_objective: str = Field(min_length=5,max_length=500)
    save: bool = Field(False,description='Persist one local V7 task. Requires --allow-save.')


class Verify(Mode):
    task_id: TaskID
    citation_ids: list[CitationID] = Field(min_length=1,max_length=64)


class Search(Mode):
    instrument: Symbol = 'RELIANCE-EQ'
    domain: Domain = 'fundamental_analysis'
    objective: str | None = Field(None,min_length=3,max_length=100)
    period: int | None = Field(None,ge=1900,le=2100)
    task_status: Literal['COMPLETED'] | None = None
    evidence_status: Literal['SYNTHETIC_ONLY','ADMITTED','UNAVAILABLE'] | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    limit: int = Field(default=10,ge=1,le=20)

    @model_validator(mode='after')
    def date_range(self):
        if self.created_from and self.created_to and self.created_from>self.created_to:
            raise ValueError()
        return self


class Result(Model):
    status: Literal['OK','UNAVAILABLE']
    synthetic: bool
    message: str


class Metadata(Model):
    evidence_id: str
    classification: Literal['ADMITTED','SYNTHETIC_ONLY']
    instrument: str
    domain: Domain
    start: str
    end: str
    published: str
    available: str
    verified: str
    artifact_sha256: str
    source_sha256: str
    permission: str
    retention_until: str | None
    restrictions: list[str]


class Inventory(Result):
    sources: list[Metadata]
    more: bool


class DomainReadiness(Model):
    name: str
    status: str
    missing: list[str]
    conflicts: list[str]
    citations: list[str]


class DetailsResult(Inventory):
    cross: dict | None = None
    external: dict | None = None
    event: dict | None = None
    fundamental: dict | None = None
    technical: dict | None = None
    domain_readiness: list[DomainReadiness] | None = None
    fixture_sha256: str | None = None


class Observation(Model):
    citation_id: str
    evidence_id: str
    period: str
    metric: str
    original: str
    unit: str
    normalized: str
    normalized_unit: str
    page: int
    section: str
    definition: str
    document_sha256: str


class Derived(Model):
    citation_id: str
    period: str
    metric: str
    value: str
    unit: str
    method: str
    dependencies: list[str]


class Financial(Result):
    issuer: str | None
    observations: list[Observation]
    calculations: list[Derived]
    missing: list[str]


class Example(Model):
    id: str
    statement: str


class Brief(Financial):
    task_id: str | None
    ephemeral: bool = False
    ephemeral_sha256: str | None = None
    mode: Literal['DETERMINISTIC_OFFLINE']
    instrument: str
    limitations: list[str]
    technical_examples: list[Example]
    questions: list[str]


class Citation(Model):
    id: str
    status: Literal['VERIFIED','INVALID','EXPIRED','UNAVAILABLE','UNSUPPORTED']
    period: str | None = None
    sources: list[str] = []
    fingerprints: list[str] = []
    dependencies: list[str] = []
    page: int | None = None


class Verification(Result):
    checks: list[Citation]


class HistoryRow(Model):
    task_id: TaskID
    instrument: Symbol
    domain: Domain
    created_at: str
    task_status: str
    evidence_status: str
    periods: list[int]


class History(Result):
    tasks: list[HistoryRow]
    more: bool


class Failure(Model):
    status: Literal['ERROR']='ERROR'
    code: str
    synthetic: bool
    message: str


def summary(q,ok):
    message = ('Fictional demonstration only. No company conclusions.' if q.synthetic else
               'Revalidated local evidence only.') if ok else (
                  'No eligible demonstration for this scope.' if q.synthetic else
                  'No eligible actual evidence for this scope. No market finding is available.')
    return dict(status='OK' if ok else 'UNAVAILABLE',synthetic=q.synthetic,message=message)


def selected(q):
    return [o for o in records.current(q.synthetic,q.as_of) if
            o.decision.instrument==q.instrument and records.eligible(o.decision,q.synthetic)]


def details(q):
    if q.evidence_id.startswith('CROSS_'):
        if not q.synthetic or q.instrument != fin.SYMBOL or q.as_of is not None:
            raise ToolError('FORBIDDEN')
        from . import cross_lab
        try:
            data=cross_lab.view(q)
        except ValueError as exc:
            raise ToolError('LIMIT_EXCEEDED' if 'budget exhausted' in str(exc) else 'INVALID_ARGUMENT') from exc
        return DetailsResult(status='OK',synthetic=True,sources=[],more=False,
            message='Fictional cross-domain research only',cross=data)
    if q.evidence_id.startswith('EXT_'):
        if not q.synthetic or q.instrument != fin.SYMBOL or q.as_of is not None:
            raise ToolError('FORBIDDEN')
        from . import external_lab
        try:
            data=external_lab.view(q.evidence_id,q.external_view,q.report_sha256,q.citation_ids)
        except ValueError as exc:
            raise ToolError('INVALID_ARGUMENT') from exc
        return DetailsResult(status='OK',synthetic=True,sources=[],more=False,
            message='Fictional external research only',external=data)
    if q.evidence_id.startswith('EVT_'):
        if not q.synthetic or q.instrument != fin.SYMBOL or q.as_of is not None:
            raise ToolError('FORBIDDEN')
        from . import event_lab
        try:
            data=event_lab.view(q.evidence_id,q.event_view,q.report_sha256,q.citation_ids)
        except ValueError as exc:
            raise ToolError('INVALID_ARGUMENT') from exc
        return DetailsResult(status='OK',synthetic=True,sources=[],more=False,
            message='Fictional event research only',event=data)
    if q.evidence_id.startswith('FUND_'):
        if not q.synthetic or q.instrument != fin.SYMBOL or q.as_of is not None:
            raise ToolError('FORBIDDEN')
        from .fundamental_lab import lookup as fundamental_view
        try:
            data=fundamental_view(q.evidence_id)
        except ValueError as exc:
            raise ToolError('INVALID_ARGUMENT') from exc
        return DetailsResult(status='OK',synthetic=True,sources=[],more=False,
            message='Fictional financial evidence',fundamental=data)
    if q.evidence_id.startswith('TECH_'):
        if not q.synthetic or q.instrument != fin.SYMBOL or q.as_of is not None:
            raise ToolError('FORBIDDEN')
        from .technical_lab import lookup
        try:
            lab=lookup(q.evidence_id)
        except ValueError as exc:
            raise ToolError('INVALID_ARGUMENT') from exc
        return DetailsResult(status='OK',synthetic=True,sources=[],more=False,
            message='Fictional technical laboratory',technical=lab)
    if q.evidence_id != 'DEMO-DOMAINS-V1':
        return DetailsResult(**inventory(q).model_dump())
    if not q.synthetic or q.instrument != fin.SYMBOL or q.as_of is not None:
        raise ToolError('FORBIDDEN')
    from .research_domains import coordinate, REQUIRES
    # Only the supplemental sources. Financial citations require the saved-brief verifier.
    report = coordinate('Inspect fictional coverage',
                        targets=[d for d in REQUIRES if d != 'Fundamentals'])
    return DetailsResult(status='OK', synthetic=True, sources=[], more=False,
        message='Supplemental fictional evidence as of ' + report['as_of'],
        fixture_sha256=report['fixture'], domain_readiness=[
            DomainReadiness(name=d['name'], status=d['status'], missing=d['missing'],
                            conflicts=d['conflicts'], citations=d['observations'])
            for d in report['domains']])


def inventory(q):
    rows=[]
    for outcome in selected(q):
        d=outcome.decision
        if isinstance(q,Details) and d.evidence_id!=q.evidence_id:
            continue
        if isinstance(q,Listing) and q.domain and q.domain!=d.domain:
            continue
        rows.append(dict(evidence_id=d.evidence_id,classification=d.status,instrument=d.instrument,domain=d.domain,
            start=d.start.isoformat(),end=d.end.isoformat(),published=d.published.isoformat(),
            available=d.available.isoformat(),verified=d.verified_on.isoformat(),artifact_sha256=d.sha256,
            source_sha256=d.other_sha256 or d.sha256,permission=d.permission,restrictions=list(d.restrictions),
            retention_until=d.retention_until.isoformat() if d.retention_until else None))
    limit=getattr(q,'limit',1)
    return Inventory(**summary(q,bool(rows)),sources=rows[:limit],more=len(rows)>limit)


def project(report, *, include_values=True, include_calculations=True, metrics=None):
    observations,calculations=[],[]
    if report and include_values:
        for o in report.observations:
            observations.append(dict(citation_id=o.citation,evidence_id=o.citation.split('/')[0],
                period=o.period,metric=o.metric,original=o.reported,unit=o.unit,normalized=str(o.value),
                normalized_unit=o.normalized_unit,page=o.page,section=o.section,definition=o.definition,
                document_sha256=o.document_sha256))
    if report and include_calculations:
        for c in report.calculations:
            if not metrics or c.metric in metrics:
                calculations.append(dict(citation_id=records.metric_id(c),period=c.period,metric=c.metric,
                    value=c.value,unit=c.unit,method=c.method,dependencies=list(c.citations)))
    return dict(issuer=report.company if report else None,observations=observations,calculations=calculations,
                missing=list(report.missing) if report else ['No eligible financial observations.'])


def financial(q):
    selected_rows=[o for o in selected(q) if o.decision.domain==fin.DOMAIN and o.decision.end.year in q.years]
    metrics=isinstance(q,Metrics)
    if metrics and q.evidence_ids:
        selected_rows=[o for o in selected_rows if o.decision.evidence_id in q.evidence_ids]
        if len(q.evidence_ids)!=len(selected_rows):
            selected_rows=[]
    report=fin.analyze(selected_rows,synthetic=q.synthetic)
    data=project(report,include_values=not metrics,include_calculations=metrics,metrics=getattr(q,'metric_ids',None))
    if report:
        data['missing']=[s for s in data['missing'] if any(s.startswith(fin.period(y)) for y in q.years)]
    ok=bool(data['calculations'] if metrics else data['observations'])
    if report and not ok:
        data['missing'].append('Selected calculations need additional eligible inputs or consecutive years.')
    return Financial(**summary(q,ok),**data)


def generate(q):
    request=briefs.ResearchRequest(instrument=q.instrument,market=q.market,
        research_objective=q.research_objective,requested_domains=q.requested_domains,
        as_of=q.as_of,include_synthetic=q.synthetic)
    task_id=None
    if q.save:
        audit.safe_directory(briefs.TASK_STORE_PATH,create=True)
        task=briefs.create_research_task(request)
        task_id,brief=task.task_id,task.brief
    else:
        brief=briefs.build_research_brief(request)
        task_id,ephemeral_sha256=ephemeral_research.register(request,brief)
    report=records.may_return(brief,q.synthetic)
    examples=[dict(id=f'{e.citation_id}/record/{i}',statement=e.statement)
              for i,e in enumerate(brief.synthetic_examples)] if q.synthetic else []
    data=project(report)
    if fin.DOMAIN not in q.requested_domains:
        data['missing']=[]
    data['missing'].extend(d.explanation for d in brief.domains if d.requested and
                           d.status not in ('AVAILABLE','SYNTHETIC_ONLY'))
    return Brief(**summary(q,bool(report or examples)),**data,mode='DETERMINISTIC_OFFLINE',
        task_id=task_id,ephemeral=not q.save,
        ephemeral_sha256=None if q.save else ephemeral_sha256,
        instrument=q.instrument,technical_examples=examples,
        limitations=list(brief.limitations)+(list(report.limitations) if report else []),
        questions=list(report.questions) if report else [])


def verify(q):
    checks=records.verify_citations(q.task_id,q.citation_ids,q.synthetic)
    return Verification(status='OK' if any(c['status']!='UNAVAILABLE' for c in checks) else 'UNAVAILABLE',
        synthetic=q.synthetic,checks=checks,
        message='Checks record linkage and calculation dependencies only. Conclusions are not certified.')


def search(q):
    rows,more=records.history(q)
    return History(status='OK',synthetic=q.synthetic,tasks=rows,more=more,
           message='Revalidated summaries only. Rejected, stale and other-mode tasks are omitted.')


REGISTRY={
    'list_admitted_evidence': (Listing,Inventory,inventory,'List eligible evidence for one instrument. Defaults to actual evidence.'),
    'get_evidence_details': (Details,DetailsResult,details,'Inspect one eligible source. Demo permission required for DEMO-DOMAINS-V1 and TECH_Rise_day_full (TECH_symbol_frame_horizon) or FUND_Growth_annual_full. Use CROSS_CATALOG and cross_view for scripted investigations. Use EXT_CATALOG for fictional external research and external_view for projections or verification. Use EVT_CATALOG to discover fictional events. Pass a selection for a report, then event_view=verify with report_sha256 and citation_ids.'),
    'get_financial_statements': (Statements,Financial,financial,'Read scoped consolidated annual observations and source locators.'),
    'calculate_financial_metrics': (Metrics,Financial,financial,'Calculate V7 metrics from eligible years and trace the inputs.'),
    'generate_research_brief': (Generate,Brief,generate,'Build a deterministic cited brief. Unsaved synthetic output receives a single-use ephemeral verification ID; save=true persists a local task.'),
    'verify_research_citations': (Verify,Verification,verify,'Verify record and derived citations in one saved brief or consume one current ephemeral synthetic brief ID.'),
    'search_research_history': (Search,History,search,'Search revalidated local saved task summaries. No objective text is returned.'),
}
assert tuple(REGISTRY)==audit.TOOLS
SCOPES={'verify_research_citations':'history','search_research_history':'history'}


def output_schema(model):
    # Official clients validate structured error payloads too. Keep both branches closed.
    ok = model.model_json_schema(mode='serialization')
    defs = ok.pop('$defs', {})
    return {'type':'object', '$defs':defs, 'oneOf':[ok, Failure.model_json_schema(mode='serialization')]}


def contracts():
    output=[]
    for name,(model,result,_,text) in REGISTRY.items():
        output.append(dict(name=name,description=text,inputSchema=model.model_json_schema(),
            outputSchema=output_schema(result),
            annotations=dict(readOnlyHint=name!='generate_research_brief',destructiveHint=False,openWorldHint=False),
            policy=dict(authorization='local owner process, '+SCOPES.get(name,'research')+
                ', --allow-demo plus synthetic=true for fixtures'+(', --allow-save for save=true' if model is Generate else ''),
                validation='Closed typed input. Identifiers, periods, cutoffs and dimensions checked by V7.',
                evidence='Current scoped admission only. Actual inputs also require mcp_local. No cross-mode fallback.',
                errors=sorted(audit.CODES-{'OK'}),limits='16 KiB input, 192 KiB output, 15 seconds, one at a time, 100 calls per process. See field bounds.',
                side_effects='Sanitized audit event'+(' and one task if save=true' if model is Generate else ''),
                audit='Tool ID, mode, UTC time, duration, result code and hash chain. No payload.')))
    return output


def failure(code,synthetic=False):
    return Failure(code=code,synthetic=synthetic,message='Request rejected. Check tool scope, arguments and source availability.').model_dump()


def invoke(name,args,grants=frozenset(),ephemeral_context=None):
    start=time.monotonic()
    demo=isinstance(args,dict) and args.get('synthetic') is True
    try:
        with audit.transaction() as rows:
            try:
                if not isinstance(name,str) or name not in REGISTRY:
                    raise ToolError('UNSUPPORTED_TOOL')
                if not isinstance(args,dict):
                    raise ToolError('INVALID_ARGUMENT')
                if len(json.dumps(args,ensure_ascii=False).encode())>REQUEST_BYTES:
                    raise ToolError('LIMIT_EXCEEDED')
                model,output,handler,_=REGISTRY[name]
                q=model.model_validate(args)
                ephemeral_verify=(isinstance(q,Verify) and (
                    ephemeral_research.peek(q.task_id) or ephemeral_context is not None))
                if ((demo and 'demo' not in grants)
                        or (name in SCOPES and SCOPES[name] not in grants and not ephemeral_verify)
                        or (isinstance(q,Details) and q.cross_task_id and 'history' not in grants)
                        or (isinstance(q,Generate) and q.save and 'save' not in grants)):
                    raise ToolError('FORBIDDEN')
                if ephemeral_context is not None:
                    if name!='verify_research_citations' or not isinstance(q,Verify):
                        raise ToolError('INVALID_ARGUMENT')
                    checks=records.verify_ephemeral_context(q,ephemeral_context)
                    value=Verification(status='OK' if any(c['status']!='UNAVAILABLE' for c in checks)
                                       else 'UNAVAILABLE',synthetic=q.synthetic,checks=checks,
                        message='Checks one current ephemeral brief only. Conclusions are not certified.')
                else:
                    value=handler(q)
                if not isinstance(value,output):
                    raise ToolError('INTERNAL_ERROR')
                result=value.model_dump(mode='json')
                if isinstance(value, DetailsResult) and value.domain_readiness is None:
                    result.pop('domain_readiness')
                    result.pop('fixture_sha256')
                if isinstance(value, DetailsResult) and value.technical is None:
                    result.pop('technical')
                if isinstance(value,DetailsResult) and value.external is None:
                    result.pop('external')
                if isinstance(value,DetailsResult) and value.cross is None:
                    result.pop('cross')
                if isinstance(value,DetailsResult) and value.event is None:
                    result.pop('event')
                if isinstance(value,DetailsResult) and value.fundamental is None:
                    result.pop('fundamental')
                if len(json.dumps(result,ensure_ascii=False).encode())>RESPONSE_BYTES:
                    raise ToolError('LIMIT_EXCEEDED')
            except ToolError as exc:
                result=failure(exc.code,demo)
            except ValidationError:
                result=failure('INVALID_ARGUMENT',demo)
            except (OSError, ValueError, briefs.EvidenceCatalogError, briefs.TaskStoreError):
                result=failure('INTEGRITY_FAILED',demo)
            except Exception:
                result=failure('INTERNAL_ERROR',demo)
            audit.record(rows,name,result.get('code',result['status']),demo,(time.monotonic()-start)*1000)
            return result
    except Exception:
        return failure('AUDIT_FAILED',demo)
