"""Read-only analytical stage for verified V7 demo checkpoints. No provider or I/O tools."""
from dataclasses import dataclass, field, asdict
from datetime import datetime, date, timezone, timedelta
from decimal import Decimal
from pathlib import Path
import hashlib
import json


from . import evidence_admission as gate

PIN = '6eeedd6788c5af0ca85a087b249889e4c05bf70b878e07d3e0fba02c84d00d91'
CUTOFF = datetime.fromisoformat('2025-07-16T17:00:00+05:30')
UNITS = {'close': 'currency', 'volume': 'shares', 'notice': 'event',
         'sector': 'index', 'rate': 'percent', 'ownership': 'percent'}
REQUIRES = {
    'Technical and volume': ('close', 'volume'),
    'Fundamentals': ('statements',),
    'Announcements and actions': ('notice', 'corporate actions'),
    'News and events': ('news',),
    'Sector and industry': ('sector',),
    'Macroeconomics': ('rate',),
    'Institutional ownership': ('ownership',),
    'Global markets': ('global benchmark',),
    'Quantitative': ('close', 'long sample'),
    'Relationships': ('close', 'notice', 'sector'),
}
DEPENDENCIES = {'Quantitative': ('Technical and volume',),
                'Relationships': ('Technical and volume', 'Announcements and actions', 'Sector and industry')}


@dataclass(frozen=True)
class Instrument:
    issuer: str
    exchange: str
    market: str
    currency: str
    zone: str
    calendar: str
    reporting_basis: str


DEMO = Instrument('DEMO-ONLY', 'FICTIONAL', 'India demo', 'INR', 'Asia/Kolkata',
                  'fixture dates only', 'consolidated March year end')


@dataclass(frozen=True)
class Observation:
    id: str
    metric: str
    value: Decimal
    unit: str
    issuer: str
    synthetic: bool
    version: int
    observed: datetime
    published: datetime
    available: datetime


@dataclass
class Domain:
    name: str
    required: list[str]
    status: str = 'Unavailable'
    quality: str = 'No usable evidence'
    observations: list[str] = field(default_factory=list)
    calculations: list[dict] = field(default_factory=list)
    findings: list[dict] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    hypotheses: list[dict] = field(default_factory=list)
    history: list[str] = field(default_factory=list)


QUESTIONS = dict(zip(REQUIRES, (
    'How did price and volume change over comparable observations?',
    'Which annual results and derived metrics have verified source links?',
    'Which notices and corporate actions are documented?',
    'Are independent event accounts available?',
    'How did the sector index move?',
    'Do reported macro values agree for the same vintage?',
    'What changed in ownership?',
    'Is a comparable international benchmark available?',
    'Is the sample adequate for statistical analysis?',
    'Which events and measurements coincide without implying causality?',
), strict=True))


def plan(objective, targets):
    """Explicit domain goals only. Free text is context and cannot grant new tools."""
    if not objective.strip() or not targets:
        raise ValueError('An objective and domain scope are required')
    return [dict(domain=name, question=QUESTIONS[name],
                 dependencies=list(DEPENDENCIES.get(name, ())),
                 engine='verified financial projection' if name == 'Fundamentals'
                        else 'time alignment' if name == 'Relationships'
                        else 'admission and comparison')
            for name in select(targets)]


def select(objectives):
    order = []
    def visit(name):
        if name not in REQUIRES:
            raise ValueError('Unknown domain')
        if name not in order:
            for dependency in DEPENDENCIES.get(name, ()):
                visit(dependency)
            order.append(name)
    for name in objectives:
        visit(name)
    return order


def fixture():
    raw = Path(__file__).with_name('fictional_domains_v1.json').read_bytes()
    if hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError('Changed fixture')
    permission = gate.Permission(kind='SYNTHETIC', basis='Fictional multi-domain test',
        issuer='V7', use=('synthetic_demo',), restrictions=('NO_MARKET_CLAIM',),
        decision='APPROVED', granted_on=date(2026, 12, 15))
    if gate.permission_state(permission, True, datetime.now(timezone.utc).date()) != 'SCOPED':
        raise ValueError('Missing demo permission')
    for item in json.loads(raw.decode('utf-8-sig'), parse_float=Decimal, object_pairs_hook=gate.unique_fields):
        for key in ('observed', 'published', 'available'):
            item[key] = CUTOFF.replace(day=item[key], hour=16)
        item['value'] = Decimal(item['value'])
        yield Observation(**item)


def admit(rows, identity, cutoff):
    if cutoff.utcoffset() is None:
        raise ValueError('Timezone required')
    history, rejected, latest = {}, {}, {}
    for row in rows:
        if row.id in history or row.id in rejected:
            raise ValueError('Duplicate evidence ID')
        if row.synthetic is not True:
            reason = 'Wrong evidence mode'
        elif identity != DEMO or row.issuer != identity.issuer:
            reason = 'Identity mismatch'
        elif row.metric not in UNITS:
            reason = 'Unsupported claim'
        elif row.unit != (identity.currency if row.metric == 'close' else UNITS[row.metric]):
            reason = 'Currency or unit mismatch'
        elif not row.value.is_finite() or row.version < 1:
            reason = 'Invalid value'
        elif not row.observed <= row.published <= row.available:
            reason = 'Publication order'
        elif row.available > cutoff:
            reason = 'Future information'
        elif cutoff - row.observed > timedelta(days=7):
            reason = 'Stale'
        else:
            history[row.id] = row
            key = (row.metric, row.observed)
            latest[key] = max(row.version, latest.get(key, 0))
            continue
        rejected[row.id] = reason
    groups = {}
    for row in history.values():
        if latest[row.metric, row.observed] == row.version:
            groups.setdefault(row.metric, []).append(row)
    for seq in groups.values():
        seq.sort(key=lambda r: (r.observed, r.id))
    return history, groups, rejected


def change(seq):
    first, last = seq[0], seq[-1]
    if first.observed == last.observed or first.value == 0:
        return None
    value = ((last.value / first.value - 1) * 100).quantize(Decimal('.01'))
    return dict(text=f'{last.metric} change {value}%', method='100 × (last / first − 1)',
                citations=[first.id, last.id])


def analyze(name, groups, history):
    result = Domain(name, list(REQUIRES[name]))
    result.history = [r.id for r in history.values() if r.metric in result.required]
    clean = {}
    for metric in result.required:
        seq = groups.get(metric, [])
        if not seq:
            result.missing.append(metric)
            continue
        result.observations.extend(r.id for r in seq)
        for stamp in sorted({r.observed for r in seq}):
            batch = [r for r in seq if r.observed == stamp]
            if len({r.value for r in batch}) > 1:
                result.conflicts.append(metric + ' disagrees at ' + stamp.date().isoformat()
                                        + ' · ' + ', '.join(r.id for r in batch))
        if not result.conflicts:
            clean[metric] = seq
    if result.conflicts:
        result.limitations.append('Resolve conflicting sources before interpretation.')
    elif name == 'Relationships':
        if not result.missing:
            dates = [{r.observed.date() for r in seq} for seq in clean.values()]
            for day in sorted(set.intersection(*dates)):
                ids = [r.id for seq in clean.values() for r in seq if r.observed.date() == day]
                result.findings.append(dict(text=f'Notice, close and sector level coincide on {day}.',
                                            citations=ids, kind='temporal overlap'))
                result.hypotheses.append(dict(statement='Does price movement differ on notice dates?',
                    status='Unvalidated', citations=ids,
                    validation='Compare predeclared independent event windows with matched controls.'))
            result.limitations.append('Timing alone cannot establish causation.')
            if not result.findings:
                result.missing.append('common observation date')
    elif name == 'Quantitative':
        result.limitations.append('Two points cannot support statistical inference.')
    else:
        for metric, seq in clean.items():
            r = seq[-1]
            result.findings.append(dict(text=f'{metric} · {r.value} {r.unit} on {r.observed.date()}',
                                        kind='observation', citations=[r.id]))
            if metric in ('volume', 'close', 'sector', 'ownership'):
                delta = change(seq)
                if delta:
                    result.calculations.append(delta)
                else:
                    result.missing.append('comparable ' + metric)
    return result

def financial_domain(brief, verified, sources, cutoff, catalog):
    result = Domain('Fundamentals', ['statements'])
    if not brief:
        result.missing.append('statements')
        return result
    if brief.get('synthetic') is not True or brief['issuer'] != 'Fictional Demo Group':
        raise ValueError('Wrong financial scope')
    metadata = {s['evidence_id']: s for s in sources}
    if len(metadata) != len(sources) or not brief['observations']:
        raise ValueError('Ambiguous or empty statements')
    for row in brief['observations']:
        source = metadata[row['evidence_id']]
        if source['classification'] != 'SYNTHETIC_ONLY' or source['permission'] != 'SCOPED' or not (
            datetime.fromisoformat(source['published']) <= datetime.fromisoformat(source['available']) <= cutoff):
            raise ValueError('Financial time or admission mismatch')
        key = row['citation_id']
        if key not in verified or key in catalog:
            raise ValueError('Unverified financial source')
        catalog[key] = dict(row, provenance=source)
        result.observations.append(key)
        if row['metric'] == 'revenue':
            result.findings.append(dict(kind='observation', citations=[key],
                text=f"{row['period']} revenue · {row['normalized']} {row['normalized_unit']}"))
    for row in brief['calculations']:
        key = row['citation_id']
        if key in catalog or key not in verified or not row['dependencies'] or not set(row['dependencies']) <= set(result.observations):
            raise ValueError('Unverified calculation')
        catalog[key] = row
        result.calculations.append(dict(text=f"{row['period']} {row['metric']} · {row['value']} {row['unit']}",
                                        method=row['method'], citations=[key]))
    result.history = list(result.observations)
    return result


def coordinate(objective, *, targets=tuple(REQUIRES), cutoff=CUTOFF, brief=None, verified=(), sources=()):
    """Decompose explicit domain goals into ordered local analyses. Called only after MCP checks."""
    history, groups, rejected = admit(fixture(), DEMO, cutoff)
    catalog = {k: dict(id=k, metric=r.metric, value=str(r.value), unit=r.unit,
                       effective_date=r.observed.date().isoformat(), observed=r.observed.isoformat(), published=r.published.isoformat(),
                       available=r.available.isoformat(), version=r.version, provenance=PIN,
                       classification='SYNTHETIC_ONLY') for k, r in history.items()}
    domains = []
    steps = plan(objective, targets)
    for step in steps:
        name = step["domain"]
        part = (financial_domain(brief, verified, sources, cutoff, catalog)
                if name == 'Fundamentals' else analyze(name, groups, history))
        if part.observations:
            part.status = 'Conflicted' if part.conflicts else 'Partial' if part.missing else 'Ready'
            part.quality = 'Pinned fictional evidence'
            part.limitations.append('Synthetic sample only. No market inference.')
        for claim in part.findings + part.calculations + part.hypotheses:
            if not claim['citations'] or not set(claim['citations']) <= catalog.keys():
                raise ValueError('Unsupported citation')
        domains.append(asdict(part))
    ready = sum(d['status'] == 'Ready' for d in domains)
    return dict(version='0.5A.1', objective=objective, instrument=asdict(DEMO),
                horizon='FY 2022–23 to FY 2024–25 and July 2025 context', as_of=cutoff.isoformat(),
                plan=steps, coverage=f'{ready}/{len(domains)} ready', status='Partial' if ready < len(domains) else 'Complete',
                domains=domains, catalog=catalog, rejected=rejected, fixture=PIN)


def checkpoint_view(task):
    """Read-only projection of canonical MCP records. Never accept arbitrary evidence from a client."""
    if task.status != 'COMPLETED' or task.evidence_mode != 'SYNTHETIC_DEMO' or not task.checkpoint:
        raise ValueError('Requires a completed fictional checkpoint')
    rows = {r['name']: r['result'] for r in task.checkpoint.results}
    result = coordinate(task.objective, brief=rows['generate_research_brief'],
                      verified=task.verified_citation_ids, sources=rows['list_admitted_evidence']['sources'])
    if task.checkpoint.options.cross:
        from .cross_lab import lookup as cross_view
        result['cross_lab'] = cross_view(task.checkpoint.options.cross)
    if task.checkpoint.options.external:
        from .external_lab import lookup as external_view
        result['external_lab'] = external_view(task.checkpoint.options.external)
    if task.checkpoint.options.event:
        from .event_lab import lookup as event_view
        result['event_lab'] = event_view(task.checkpoint.options.event)
    if task.checkpoint.options.fundamental:
        from .fundamental_lab import lookup as fundamental_view
        result['fundamental_lab'] = fundamental_view(task.checkpoint.options.fundamental)
    if task.checkpoint.options.technical:
        from .technical_lab import lookup
        result['technical_lab'] = lookup(task.checkpoint.options.technical)
    return result

