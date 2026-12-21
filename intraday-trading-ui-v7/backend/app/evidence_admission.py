"""Read-only, offline evidence admission. No HTTP path accepts an evidence source or grant."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import stat
from collections import defaultdict
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

MVP = Path(__file__).resolve().parents[3] / 'Research_Audit' / 'Personal_Research_MVP'
CATALOG = MVP / 'Milestone_01' / 'dataset_evidence_eligibility.csv'
CATALOG_PIN = '2f6309bbc8e59e63e98474e6a588bcda2bb233b5da88de12f658cdff05a665ee'
COMPARISON_PIN = 'c6c73d55462fb1a57ea29aad85203bf3c1cb4231b142a9175a5e035418d03f14'
DEMO_ROOT = Path(__file__).resolve().parent / 'evidence'
SCHEMA = 'local.observations.v1'
METRICS = {'technical_analysis': {'volume', 'close'}, 'fundamental_analysis': {'reported_revenue'},
           'news_corporate_events': {'event_count'}}
Kind = Literal['PUBLIC', 'LICENSED', 'USER_OWNED', 'PROVIDER_RESTRICTED', 'SYNTHETIC', 'UNKNOWN']
Status = Literal['ADMITTED', 'SYNTHETIC_ONLY', 'QUARANTINED', 'CONFLICTING',
                 'PROVENANCE_UNVERIFIED', 'PERMISSION_UNVERIFIED', 'PERMISSION_DENIED',
                 'INTEGRITY_FAILED', 'UNSUPPORTED_SCHEMA']


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra='forbid', allow_inf_nan=False)


class Registration(Frozen):
    evidence_id: str = Field(pattern=r'^[A-Za-z0-9_.-]{1,100}$')
    source: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    domain: str
    instrument: str
    exchange: str
    start: date
    end: date
    published: datetime | None
    available: datetime | None
    acquired: datetime | None = None
    artifact: str
    sha256: str = Field(pattern='^[a-f0-9]{64}$')
    schema_version: str
    synthetic: bool
    provenance_ref: str | None = None
    limitations: tuple[str, ...] = ()


class Permission(Frozen):
    kind: Kind
    basis: str
    issuer: str
    use: tuple[str, ...]
    restrictions: tuple[str, ...] = ()
    decision: Literal['APPROVED', 'DENIED', 'UNKNOWN']
    granted_on: date | None = None
    expires: date | None = None
    third_party_restricted: bool = False


class Review(Frozen):
    # A trusted local reviewer supplies this record independently of the observation file.
    registration_hash: str
    verification_method: str
    reviewed_on: date
    provenance_ref: str
    permission: Permission | None = None


class Value(Frozen):
    date: date
    metric: str
    value: int = Field(strict=True, ge=0, le=10**18)


class Decision(Frozen):
    evidence_id: str
    source: str
    provider: str
    domain: str
    instrument: str
    exchange: str
    start: date | None = None
    end: date | None = None
    published: datetime | None = None
    available: datetime | None = None
    acquired: datetime | None = None
    artifact: str
    location: str
    sha256: str
    other_sha256: str | None = None
    schema_version: str
    availability: str
    integrity: str
    provenance: str
    permission: str
    permission_kind: Kind
    permission_scope: tuple[str, ...] = ()
    restrictions: tuple[str, ...] = ()
    permission_ref: str = ''
    retention_until: datetime | None = None
    quality: str
    verification_method: str
    verified_on: date
    limitations: tuple[str, ...] = ()
    status: Status
    reason: str
    action: str
    synthetic: bool = False


class Outcome(Frozen):
    decision: Decision
    values: tuple[Value, ...] = ()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def registration_hash(entry: Registration) -> str:
    return digest(json.dumps(entry.model_dump(mode='json'), sort_keys=True,
                             separators=(',', ':')).encode())


def unique_fields(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('Duplicate JSON member.')
        result[key] = value
    return result


def local_bytes(root: Path, name: str) -> bytes:
    return _read_leaf(root, name, r'json', 2**20)


def document_bytes(root: Path, name: str) -> bytes:
    """Only for the second, explicitly reviewed financial document pin."""
    return _read_leaf(root, name, r'(?:pdf|html|xhtml|xml|txt)', 128 * 2**20)


def _read_leaf(root: Path, name: str, suffix: str, limit: int) -> bytes:
    # Single approved leaf. Exclude absolute, drive, stream, UNC and traversal syntax.
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]*\.' + suffix, name):
        raise ValueError('Unsafe name.')
    path = root / name
    if (not root.is_absolute() or root.drive.startswith('\\\\') or '..' in root.parts or
            re.match(r'(?i)^(?:con|prn|aux|nul|com[0-9]|lpt[0-9])\.',name)):
        raise ValueError('Redirection.')
    for p in (*reversed(root.parents), root, path):
        st = p.lstat()
        if p.is_symlink() or getattr(st, 'st_file_attributes', 0) & 0x400:
            raise ValueError('Unsafe link.')
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > limit:
        raise ValueError('Unsafe file.')
    import os

    def unchanged(before, current):
        return (os.path.samestat(before, current) and
                (before.st_mode, before.st_nlink, before.st_size, before.st_mtime_ns, before.st_ctime_ns) ==
                (current.st_mode, current.st_nlink, current.st_size, current.st_mtime_ns, current.st_ctime_ns) and
                not getattr(current, 'st_file_attributes', 0) & 0x400)

    with path.open('rb') as stream:
        opened = os.fstat(stream.fileno())
        if (not os.path.samestat(st, opened) or not stat.S_ISREG(opened.st_mode)
                or opened.st_size != st.st_size or opened.st_size > limit
                or getattr(opened, 'st_file_attributes', 0) & 0x400):
            raise ValueError('Replaced file.')
        data = stream.read(limit + 1)
        if not unchanged(opened, os.fstat(stream.fileno())):
            raise ValueError('Concurrent update.')
    if len(data) != st.st_size or not unchanged(st, path.lstat()):
        raise ValueError('Concurrent update.')
    return data


def permission_state(p: Permission | None, synthetic: bool, now: date) -> str:
    if p is None:
        return 'UNVERIFIED'
    if p.third_party_restricted or p.kind == 'PROVIDER_RESTRICTED' or p.decision == 'DENIED':
        return 'DENIED'
    if p.kind == 'UNKNOWN' or p.decision != 'APPROVED' or not p.basis.strip() or not p.issuer.strip():
        return 'UNVERIFIED'
    if synthetic != (p.kind == 'SYNTHETIC'):
        return 'DENIED'
    required = {'synthetic_demo'} if synthetic else {'offline_research', 'local_retention', 'citation'}
    if not required.issubset(p.use) or not p.granted_on or p.granted_on > now or (p.expires and p.expires < now):
        return 'DENIED'
    # Uninterpreted restrictions need a separate review before access.
    understood = {'NO_REDISTRIBUTION', 'NO_EXTERNAL_AI'}
    if synthetic:
        understood.add('NO_MARKET_CLAIM')
    if not set(p.restrictions).issubset(understood):
        return 'DENIED'
    return 'SCOPED'


class Admission:
    """Trusted registrations and review records are injected at the application boundary only."""
    def __init__(self, root: Path, entries: tuple[Registration, ...], reviews: dict[str, Review]):
        self.root = root
        self.entries = tuple(entries)
        self.reviews = dict(reviews)

    def supports(self, entry: Registration) -> bool:
        return entry.schema_version == SCHEMA and entry.domain in METRICS

    def access_issue(self, entry, permission, now):
        return None

    def _one(self, entry: Registration, cutoff: datetime, now: datetime, duplicate: str | None = None) -> Outcome:
        review = self.reviews.get(entry.evidence_id)
        matched = bool(review and review.registration_hash == registration_hash(entry)
                       and review.reviewed_on <= now.date() and review.verification_method.strip())
        verified = matched and bool(entry.provenance_ref and entry.provenance_ref.strip()
                                    and review.provenance_ref == entry.provenance_ref)
        permit = review.permission if matched else None
        usage = permission_state(permit, entry.synthetic, now.date())
        fields = entry.model_dump(include=set(Registration.model_fields) - {'provenance_ref'})
        fields['other_sha256'] = getattr(entry, 'document_sha256', None)
        fields['retention_until'] = getattr(entry, 'retention_until', None)
        fields.update(location='$.observations', availability='NOT_OPENED', integrity='NOT_CHECKED',
                      provenance='VERIFIED' if verified else 'UNVERIFIED', permission=usage,
                      permission_kind=permit.kind if permit else 'UNKNOWN',
                      permission_scope=permit.use if permit else (),
                      restrictions=permit.restrictions if permit else (),
                      permission_ref=permit.basis if permit else '',
                      verification_method=review.verification_method if verified else 'No matching trusted review',
                      verified_on=review.reviewed_on if verified else now.date(), quality='NOT_CHECKED')

        def end(status, reason, action, values=()):
            return Outcome(decision=Decision(**fields, status=status, reason=reason, action=action), values=values)

        if duplicate:
            fields.update(quality=duplicate, provenance='UNVERIFIED')
            return end('CONFLICTING' if duplicate == 'CONFLICTING' else 'QUARANTINED',
                       'Ambiguous evidence identity; file not opened.', 'Reconcile registrations before access.')
        if usage == 'DENIED':
            return end('PERMISSION_DENIED', 'The rights record excludes this purpose or period.',
                       'Obtain rights from the controlling party. Owner preference cannot lift a restriction.')
        if not verified:
            return end('PROVENANCE_UNVERIFIED', 'The identity or origin is not independently bound to this entry.',
                       'Supply a matching source receipt and an independent provenance review.')
        if usage != 'SCOPED':
            return end('PERMISSION_UNVERIFIED', 'No documented permission covers this use.',
                       'Record the rights holder, applicable terms, purpose and dates before opening the file.')
        if not self.supports(entry):
            return end('UNSUPPORTED_SCHEMA', 'No approved decoder for this schema and domain.',
                       'Review the format and register a compatible decoder.')
        issue = self.access_issue(entry, permit, now)
        if issue:
            fields['permission'] = 'DENIED'
            return end('PERMISSION_DENIED', issue, 'Review permitted use and the retention deadline before access.')
        from .offline_research import SUPPORTED_INSTRUMENTS
        if (entry.exchange != 'NSE' or entry.instrument not in SUPPORTED_INSTRUMENTS or
            not entry.source.strip() or not entry.provider.strip()):
            return end('QUARANTINED', 'Unsupported instrument identity.', 'Verify the exchange and series.')
        dates = [entry.published, entry.available] + ([entry.acquired] if entry.acquired else [])
        if (any(t is None or t.utcoffset() is None for t in dates) or
            entry.start > entry.end or entry.end > entry.published.astimezone(timezone(timedelta(hours=5, minutes=30))).date() or
            entry.published > entry.available or (entry.acquired and entry.acquired < entry.available) or
            max(dates) > cutoff):
            return end('QUARANTINED', 'Coverage, publication or availability fails the time cutoff.',
                       'Verify timezone-aware release and availability times and the observation window.')
        if review.reviewed_on < max(t.astimezone(timezone.utc).date() for t in dates):
            fields['provenance'] = 'UNVERIFIED'
            return end('PROVENANCE_UNVERIFIED', 'Review predates evidence receipt or availability.',
                       'Obtain a review of the received version.')
        try:
            raw = local_bytes(self.root, entry.artifact)
        except (ValueError, OSError, RuntimeError):
            fields.update(availability='UNAVAILABLE', integrity='UNSAFE_OR_MISSING')
            return end('INTEGRITY_FAILED', 'Source missing or unsafe.', 'Restore the reviewed local artifact.')
        fields['availability'] = 'PRESENT'
        if digest(raw) != entry.sha256:
            fields['integrity'] = 'CHANGED'
            return end('INTEGRITY_FAILED', 'Reviewed SHA-256 no longer matches.', 'Investigate replacement and review a new version.')
        fields['integrity'] = 'MATCH'
        return self.decode(entry, raw, fields, end)

    def decode(self, entry, raw, fields, end) -> Outcome:
        try:
            obj = json.loads(raw, object_pairs_hook=unique_fields)
            expected = {key: getattr(entry, key) for key in
                        ('evidence_id', 'source', 'provider', 'domain', 'instrument', 'exchange', 'synthetic')}
            if not isinstance(obj, dict) or set(obj) != set(expected) | {'schema', 'observations'}:
                raise ValueError()
            if obj['schema'] != SCHEMA:
                return end('UNSUPPORTED_SCHEMA', 'Payload schema mismatch.', 'Review the actual schema.')
            if any(type(obj[k]) is not type(v) or obj[k] != v for k, v in expected.items()):
                raise ValueError()
            if not isinstance(obj['observations'], list) or not obj['observations']:
                raise ValueError()
            if any(type(r) is not dict or type(r.get('date')) is not str or
                   not re.fullmatch(r'\d{4}-\d\d-\d\d', r['date']) for r in obj['observations']):
                raise ValueError()
            values = tuple(Value.model_validate(v) for v in obj['observations'])
            if (min(r.date for r in values) != entry.start or max(r.date for r in values) != entry.end or
                any(r.metric not in METRICS[entry.domain] for r in values)):
                raise ValueError()
        except (ValueError, TypeError, ValidationError, RecursionError):
            fields['quality'] = 'INVALID'
            return end('QUARANTINED', 'Malformed record, identity or coverage mismatch.',
                       'Validate the schema, symbol, metric and date range.')
        fields['quality'] = 'CHECKED'
        return end('SYNTHETIC_ONLY' if entry.synthetic else 'ADMITTED',
                   'Demonstration scope only.' if entry.synthetic else 'Approved historical scope.',
                   'Do not infer actual market conditions.' if entry.synthetic else 'Cite dated observations only.', values)

    def evaluate(self, cutoff: datetime | None = None) -> list[Outcome]:
        now = datetime.now(timezone.utc)
        cutoff = cutoff or now
        if cutoff.utcoffset() is None or cutoff > now:
            raise ValueError('A timezone-aware historical cutoff is required.')
        identities = defaultdict(list)
        for e in self.entries:
            identities[e.evidence_id].append(registration_hash(e))
        duplicates = {k: ('CONFLICTING' if len(set(v)) > 1 else 'DUPLICATE')
                      for k, v in identities.items() if len(v) > 1}
        results = [self._one(e, cutoff, now, duplicates.get(e.evidence_id)) for e in self.entries]
        groups = defaultdict(list)
        for i, outcome in enumerate(results):
            d = outcome.decision

            for v in outcome.values:
                key = (d.synthetic, d.exchange, d.instrument, d.domain, v.metric, v.date)
                groups[key].append((i, v.value))
        problem = {}
        for key, members in groups.items():
            if len(members) < 2:
                continue
            conflict = len({v for _, v in members}) > 1
            for idx, _ in members:
                problem[idx] = problem.get(idx, False) or conflict
        for idx, conflict in problem.items():
            d = results[idx].decision.model_copy(update=dict(
                status='CONFLICTING' if conflict else 'QUARANTINED',
                quality='CONFLICTING' if conflict else 'DUPLICATE',
                reason='Contradictory observations or identity.' if conflict else 'Duplicate observation or evidence ID.',
                action='Reconcile every overlapping record before admission.'))
            results[idx] = Outcome(decision=d)
        return results


def registry() -> Admission:
    entry = Registration(evidence_id='DEMO-VOLUME-01', source='V7 demonstration', provider='Local fixtures',
        domain='technical_analysis', instrument='RELIANCE-EQ', exchange='NSE', start='2025-01-06', end='2025-01-07',
        published='2025-01-07T11:00:00Z', available='2025-01-07T11:01:00Z', acquired='2025-01-07T11:02:00Z',
        artifact='demo.json', sha256='4de2fa35b026e9213e7969d1ed2c907f4de7533dfc06f9b26c08b8c5923bc4ef',
        schema_version=SCHEMA, synthetic=True, provenance_ref='M02-GENERATED-01',
        limitations=('Invented observations for software verification only.',))
    demo = Permission(kind='SYNTHETIC', basis='M02-GENERATED-01', issuer='V7 test fixture',
                      use=('synthetic_demo',), restrictions=('NO_MARKET_CLAIM',), decision='APPROVED',
                      granted_on='2026-12-13')
    review = Review(registration_hash=registration_hash(entry), verification_method='Pinned generated fixture and schema',
                    reviewed_on='2026-12-13', provenance_ref='M02-GENERATED-01', permission=demo)
    return Admission(DEMO_ROOT, (entry,), {entry.evidence_id:review})


def pinned_bytes(path: Path, pin: str):
    if (not path.is_absolute() or path.drive.startswith('\\\\') or '..' in path.parts or
        any(getattr(p.lstat(), 'st_file_attributes', 0) & 0x400 or p.is_symlink()
            for p in (*reversed(path.parents), path)) or not path.is_file() or
        path.stat().st_nlink != 1 or path.stat().st_size > 2**22):
        raise ValueError('Unavailable metadata.')
    raw = path.read_bytes()
    if digest(raw) != pin:
        raise ValueError('Metadata integrity failed.')
    return raw


def pinned_rows(path: Path, pin: str):
    return list(csv.DictReader(io.StringIO(pinned_bytes(path, pin).decode('utf-8-sig'))))


def catalog_decisions() -> list[Decision]:
    """Legacy evidence is registered as metadata only. Never open its raw paths in V7."""
    comparison = {r['evidence_id']: r for r in pinned_rows(
        MVP / 'Milestone_02' / 'dataset_semantic_comparison.csv', COMPARISON_PIN)}
    result = []
    for line, row in enumerate(pinned_rows(CATALOG, CATALOG_PIN), 2):
        pair = row['source_collection'] == 'AI_LAB_V10EXPAND_DATA_PAIR'
        eid = row['evidence_id']
        c = comparison.get(eid) if pair else None
        if pair and (not c or c['original_sha256'] != row['left_sha256'] or
                     c['recovery_sha256'] != row['right_sha256']):
            raise ValueError('Pair identity changed.')
        conflict = pair and c['byte_identical'] == '0'
        empty = int(row['left_row_count']) == 0
        dates = [row[s+'_'+k] for s in ('left','right') for k in ('date_min','date_max') if row[s+'_'+k]]
        if conflict:
            quality = 'CONFLICTING'
            reason = (f"Date coverage differs. Original-only {c['original_only']}, recovery-only "
                      f"{c['recovery_only']}, shared dates with OHLCV changes {c['exact_ohlcv_diff_rows']}.")
            if int(c['unexplained_cells']):
                reason += ' A volume value is missing.'
        elif pair:
            quality, reason = 'IDENTICAL_BYTES', 'Matching files have no independent origin or usage approval.'
        else:
            quality = 'EMPTY' if empty else 'SESSION_UNVERIFIED'
            reason = ('Header only. ' if empty else '') + 'No contemporaneous validation input hash links this file.'
        action = ('Supply a dated source record, resolve differences and document retention and research rights.'
                  if pair else 'Supply the validation input receipts, dated instrument mapping and provider rights.')
        result.append(Decision(evidence_id=eid, source='AI Investment Lab' if pair else 'V35 raw OOS',
            provider='Unverified' if pair else 'Angel One (collector declaration)',
            domain='instrument_metadata' if pair and c['schema']=='universe' else 'technical_analysis',
            instrument=row['instrument'], exchange='Unverified' if pair else 'NSE',
            start=min(dates) if dates else None, end=max(dates) if dates else None,
            artifact=row['left_relative_path'], location=f'dataset_evidence_eligibility.csv line {line}',
            sha256=row['left_sha256'], other_sha256=row['right_sha256'] or None,
            schema_version='legacy.pair' if pair else 'legacy.minute', availability='CATALOG_SNAPSHOT',
            integrity='MATCH_AT_INSPECTION', provenance='UNVERIFIED', permission='UNVERIFIED',
            permission_kind='UNKNOWN', restrictions=('METADATA_ONLY',), quality=quality,
            verification_method='Pinned metadata and offline file comparison', verified_on='2026-12-13',
            limitations=(row['limitation'], 'Historical inventory only. No permission or publication date inferred.'),
            status='CONFLICTING' if conflict else 'QUARANTINED' if empty else 'PROVENANCE_UNVERIFIED',
            reason=reason,action=action))
    return result


def readiness(extra=()):
    rows = catalog_decisions() + [r.decision for r in registry().evaluate()] + list(extra)
    return {'mode': 'OFFLINE_DETERMINISTIC', 'sources': rows,
            'domains': sorted({d.domain for d in rows if d.status=='ADMITTED'}),
            'synthetic_domains': sorted({d.domain for d in rows if d.status=='SYNTHETIC_ONLY'})}
