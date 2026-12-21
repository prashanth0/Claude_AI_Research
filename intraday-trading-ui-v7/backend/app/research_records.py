"""Revalidated citation and history services shared by local research clients."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import re
from pathlib import Path
from fastapi import HTTPException

from . import offline_research as briefs, financial_evidence as finance, evidence_admission as gate
from .research_tool_audit import safe_directory, UUID_PATTERN
from . import ephemeral_research

DOMAINS = ('fundamental_analysis','technical_analysis')


class ToolError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def current(synthetic, cutoff=None):
    """Only explicitly selected registrations reach the gate. Real output also requires MCP-use rights."""
    rows = []
    for registry in (finance.financial_registry(), gate.registry()):
        entries = tuple(e for e in registry.entries if e.synthetic == synthetic)
        rows.extend(type(registry)(registry.root, entries, registry.reviews).evaluate(cutoff))
    return rows


def eligible(d, synthetic):
    return (d.synthetic == synthetic and d.status == ('SYNTHETIC_ONLY' if synthetic else 'ADMITTED')
            and d.permission == 'SCOPED' and d.provenance == 'VERIFIED' and d.integrity == 'MATCH'
            and (synthetic or 'mcp_local' in d.permission_scope))


def may_return(brief, synthetic):
    if brief.include_synthetic != synthetic:
        raise ToolError('FORBIDDEN')
    for d in brief.admission_decisions:
        if d.status in ('ADMITTED','SYNTHETIC_ONLY') and not eligible(d, d.synthetic):
            raise ToolError('FORBIDDEN')
    # Only the selected branch is projected. A real brief must have reviewed cited inputs.
    allowed = {d.evidence_id for d in brief.admission_decisions if eligible(d, synthetic)}
    model = brief.synthetic_financials if synthetic else brief.financials
    if model and (model.classification != ('SYNTHETIC_ONLY' if synthetic else 'ADMITTED')
                  or any(o.citation.split('/')[0] not in allowed for o in model.observations)):
        raise ToolError('FORBIDDEN')
    if synthetic and any(o.citation_id not in allowed for o in brief.synthetic_examples):
        raise ToolError('FORBIDDEN')
    if not synthetic and any(not set(o.citation_ids).issubset(allowed) for o in brief.observed_facts):
        raise ToolError('FORBIDDEN')
    return model


def metric_id(row):
    return f"calc:{year_of(row.period)}:{row.metric}"


def year_of(period):
    return next(y for y in finance.YEARS if finance.period(y)==period)


def safe_task(task_id):
    if not re.fullmatch(UUID_PATTERN,task_id):
        raise ToolError('INVALID_ARGUMENT')
    home = briefs.TASK_STORE_PATH
    safe_directory(home)
    raw = gate.local_bytes(home,task_id+'.json')
    record = json.loads(raw, object_pairs_hook=gate.unique_fields)
    if not isinstance(record,dict) or record.get('task_id') != task_id:
        raise ToolError('INVALID')
    return record


def checked_task(task_id, synthetic):
    try:
        record = safe_task(task_id)
        if record.get('receipt_version') == '0.3B':
            mode = record.get('request',{}).get('include_synthetic')
        else:
            saved = record.get('brief',{})
            if saved.get('admission_version') not in ('0.2','0.3A','0.3B'):
                raise ToolError('UNSUPPORTED')
            mode = saved.get('include_synthetic', False)
        if mode is not synthetic:
            raise ToolError('UNAVAILABLE')
        task = briefs.get_research_task(task_id)
        if safe_task(task_id) != record:
            raise ToolError('INVALID')
        may_return(task.brief, synthetic)
        return task
    except FileNotFoundError:
        raise ToolError('UNAVAILABLE') from None
    except HTTPException as exc:
        if exc.status_code == 404:
            raise ToolError('UNAVAILABLE') from None
        raise ToolError('STALE') from None
    except (ValueError,OSError,AttributeError,KeyError,TypeError,RecursionError):
        raise ToolError('INVALID') from None


def _link_table(brief, synthetic):
    report = may_return(brief, synthetic)
    sources = {d.evidence_id:d for d in brief.admission_decisions if eligible(d,synthetic)}
    links = {}
    if report:
        for row in report.observations:
            eid = row.citation.split('/')[0]
            decision = sources[eid]
            if (row.citation != eid+'/'+row.metric or decision.end != row.date
                    or row.period != finance.period(row.date.year) or row.document_sha256 != decision.other_sha256
                    or row.published != decision.published or row.available != decision.available):
                raise ToolError('INVALID')
            links[row.citation] = dict(period=row.period, sources=[eid], fingerprints=[row.document_sha256],
                                       dependencies=[], page=row.page)
        for calc in report.calculations:
            refs = [links.get(c) for c in calc.citations]
            if not all(refs) or refs[0]['period'] != calc.period:
                raise ToolError('INVALID')
            links[metric_id(calc)] = dict(period=calc.period, dependencies=list(calc.citations),
                sources=[r['sources'][0] for r in refs],fingerprints=[r['fingerprints'][0] for r in refs])
    if synthetic:
        for i,example in enumerate(brief.synthetic_examples):
            d = sources[example.citation_id]
            links[f'{d.evidence_id}/record/{i}']=dict(period=str(d.end), dependencies=[],
                sources=[d.evidence_id], fingerprints=[d.sha256])
    return links


def _failure(task_id, synthetic, code, citation):
    if code != 'STALE':
        return code if code in ('UNAVAILABLE','UNSUPPORTED','EXPIRED') else 'INVALID'
    # On a stale record only return a reason. Never use its observations as results.
    try:
        data = safe_task(task_id).get('brief',{})
        dependencies = [citation]
        if citation.startswith('calc:'):
            report = data.get('synthetic_financials' if synthetic else 'financials') or {}
            for item in report.get('calculations',[]):
                if metric_id(finance.Calculation.model_validate(item)) == citation:
                    dependencies = item['citations']
                    break
        ids = {ref.split('/')[0] for ref in dependencies}
        now = datetime.now(timezone.utc)
        for reg in (finance.financial_registry(),gate.registry()):
            for e in reg.entries:
                if e.evidence_id not in ids or e.synthetic != synthetic:
                    continue
                review = reg.reviews.get(e.evidence_id)
                grant = review.permission if review else None
                expiry = getattr(e,'retention_until',None)
                if (expiry and expiry<=now) or (grant and grant.expires and grant.expires<now.date()):
                    return 'EXPIRED'
                if not grant or gate.permission_state(grant,synthetic,now.date())!='SCOPED':
                    return 'UNAVAILABLE'
    except (ValueError,TypeError,AttributeError,KeyError,OSError,ToolError):
        pass
    return 'INVALID'


def verify_citations(task_id, citations, synthetic):
    """Replay the saved brief, including source hashes, record locators, calculations and current grants."""
    try:
        if ephemeral_research.peek(task_id):
            try:
                request, original = ephemeral_research.consume(task_id)
                if request.include_synthetic is not synthetic:
                    raise ephemeral_research.EphemeralError("Evidence mode mismatch")
                fresh = briefs.build_research_brief(request)
                if fresh != original or briefs._brief_digest(fresh) != briefs._brief_digest(original):
                    raise ephemeral_research.EphemeralError("Ephemeral evidence changed")
                links = _link_table(fresh, synthetic)
            except (ephemeral_research.EphemeralError, briefs.EvidenceCatalogError, ValueError) as exc:
                raise ToolError('STALE') from exc
        else:
            task = checked_task(task_id,synthetic)
            links = _link_table(task.brief,synthetic)
    except ToolError as exc:
        return [dict(id=cid, status=_failure(task_id,synthetic,exc.code,cid)) for cid in citations]
    checks = []
    for cid in citations:
        if cid in links:
            checks.append(dict(id=cid,status='VERIFIED',**links[cid]))
        elif ':' in cid and not cid.startswith('calc:'):
            checks.append(dict(id=cid,status='UNSUPPORTED'))
        else:
            checks.append(dict(id=cid,status='INVALID' if links else 'UNAVAILABLE'))
    return checks


def verify_ephemeral_context(query, context):
    try:
        if not isinstance(context, dict) or set(context) != {
            "task_id", "arguments", "brief_sha256"
        }:
            raise ToolError("INVALID_ARGUMENT")
        if context["task_id"] != query.task_id:
            raise ToolError("INVALID")
        from . import research_tools as tools
        generated = tools.Generate.model_validate(context["arguments"])
        if generated.save or generated.synthetic is not query.synthetic:
            raise ToolError("UNAVAILABLE")
        request = briefs.ResearchRequest(
            instrument=generated.instrument,
            market=generated.market,
            research_objective=generated.research_objective,
            requested_domains=generated.requested_domains,
            as_of=generated.as_of,
            include_synthetic=generated.synthetic,
        )
        fresh = briefs.build_research_brief(request)
        if briefs._brief_digest(fresh) != context["brief_sha256"]:
            raise ToolError("STALE")
        links = _link_table(fresh, query.synthetic)
    except (ToolError, ValueError, TypeError, AttributeError, KeyError, briefs.EvidenceCatalogError):
        return [dict(id=cid, status="INVALID") for cid in query.citation_ids]
    checks = []
    for cid in query.citation_ids:
        if cid in links:
            checks.append(dict(id=cid, status="VERIFIED", **links[cid]))
        elif ":" in cid and not cid.startswith("calc:"):
            checks.append(dict(id=cid, status="UNSUPPORTED"))
        else:
            checks.append(dict(id=cid, status="INVALID" if links else "UNAVAILABLE"))
    return checks


def history(query):
    home=briefs.TASK_STORE_PATH
    try:
        safe_directory(home)
    except FileNotFoundError:
        return [],False
    candidates=[]
    with os.scandir(home) as files:
        for n,item in enumerate(files):
            if n>=500:
                raise ToolError('LIMIT_EXCEEDED')
            if re.fullmatch(UUID_PATTERN+r'\.json',item.name):
                candidates.append(item.name[:-5])
    if len(candidates)>80:
        raise ToolError('LIMIT_EXCEEDED')
    results=[]
    for task_id in candidates:
        try:
            task=checked_task(task_id,query.synthetic)
            if task.instrument!=query.instrument or query.domain not in task.requested_domains:
                continue
            if query.objective and query.objective.casefold() not in task.research_objective.casefold():
                continue
            created=datetime.fromisoformat(task.created_at)
            if (not created.tzinfo or (query.created_from and created<query.created_from) or
                    (query.created_to and created>query.created_to)):
                continue
            if query.task_status and query.task_status!=task.status:
                continue
            docs=[d for d in task.brief.admission_decisions if eligible(d,query.synthetic) and d.domain==query.domain]
            if query.period and not any(d.end and d.end.year==query.period for d in docs):
                continue
            state=docs[0].status if docs else 'UNAVAILABLE'
            if query.evidence_status and state!=query.evidence_status:
                continue
            results.append(dict(task_id=task_id,instrument=task.instrument,domain=query.domain,
                created_at=created.isoformat(),task_status=task.status,evidence_status=state,
                periods=sorted({d.end.year for d in docs if d.end})))
        except (ValueError,TypeError,ToolError):
            continue
    results.sort(key=lambda row:(row['created_at'],row['task_id']), reverse=True)
    return results[:query.limit],len(results)>query.limit
