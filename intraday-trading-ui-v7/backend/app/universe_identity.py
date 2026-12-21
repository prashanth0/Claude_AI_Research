"""Synthetic point-in-time identity and completeness controls; no admission authority."""
from dataclasses import dataclass
from .universe_eligibility import UniverseEvidence, instant

RULE_V2 = 'POINT_IN_TIME_UNIVERSE_V2'

@dataclass(frozen=True)
class Identity:
    security_id: str
    exchange: str
    symbol: str
    isin: str
    effective_from: str
    effective_until: str | None
    known_at: str
    source_reference: str
    revision_id: str
    supersedes: str = ''

@dataclass(frozen=True)
class Snapshot:
    exchange: str
    decision_at: str
    known_at: str
    members: tuple[str, ...]
    source_reference: str
    revision_id: str
    supersedes: str = ''


def current(records, t, key):
    visible = sorted((r for r in records if instant(r.known_at)<=t), key=lambda r: instant(r.known_at))
    seen, active = {}, {}
    for r in visible:
        if not r.revision_id or not r.source_reference or r.revision_id in seen:
            raise ValueError('Invalid revision identity')
        if r.supersedes:
            old = active.get(r.supersedes)
            if old is None or key(old)!=key(r) or instant(old.known_at)>=instant(r.known_at):
                raise ValueError('Invalid revision lineage')
            del active[r.supersedes]
        seen[r.revision_id]=r
        active[r.revision_id]=r
    return tuple(active.values())

@dataclass(frozen=True)
class CompleteUniverse:
    evidence: UniverseEvidence
    identities: tuple[Identity, ...]
    snapshots: tuple[Snapshot, ...]

    def members(self, exchange, decision_at):
        t=instant(decision_at)
        if self.evidence.classification!='SYNTHETIC_ONLY': raise ValueError('Synthetic only')
        snapshots=current(self.snapshots,t,lambda r:(r.exchange,instant(r.decision_at)))
        matching=[s for s in snapshots if s.exchange==exchange and instant(s.decision_at)==t]
        if len(matching)!=1: raise ValueError('Missing or ambiguous complete snapshot')
        s=matching[0]
        if not s.members or len(set(s.members))!=len(s.members): raise ValueError('Invalid snapshot members')
        # Replay membership independently of history sufficiency, using the existing event gate.
        from dataclasses import replace
        from .universe_eligibility import SessionObservation
        visible_ids={e.security_id for e in self.evidence.events if e.exchange==exchange and instant(e.known_at)<=t}
        probe=replace(self.evidence,minimum_history=1,sessions=((exchange,decision_at),),observations=tuple(SessionObservation(i,exchange,decision_at,decision_at) for i in visible_ids))
        actual={i for i in visible_ids if probe.eligible(i,exchange,decision_at)}
        if actual!=set(s.members): raise ValueError('Snapshot and event membership disagree')
        identities=current(self.identities,t,lambda r:(r.security_id,r.exchange))
        active=[]
        for r in identities:
            start=instant(r.effective_from); end=instant(r.effective_until) if r.effective_until else None
            if not all((r.security_id,r.exchange,r.symbol,r.isin)) or (end is not None and end<=start): raise ValueError('Invalid identity interval')
            if r.exchange==exchange and start<=t and (end is None or t<end): active.append(r)
        for field in ('security_id','symbol','isin'):
            if len({getattr(r,field) for r in active})!=len(active): raise ValueError('Ambiguous security mapping')
        mapping={r.security_id:r for r in active}
        if not actual<=mapping.keys(): raise ValueError('Missing dated identity')
        return mapping, actual

    def verify_rows(self, rows):
        groups={}
        for row in rows:
            key=(row['exchange'],instant(row['observed_at']))
            groups.setdefault(key,[]).append(row)
        if not groups: raise ValueError('Missing universe rows')
        # Require every supplied decision snapshot with eligible members, including wholly omitted groups.
        for snapshot in self.snapshots:
            t=instant(snapshot.decision_at)
            if instant(snapshot.known_at)<=t:
                key=(snapshot.exchange,t)
                _,members=self.members(snapshot.exchange,t.isoformat())
                if any(self.evidence.eligible(i,snapshot.exchange,t.isoformat()) for i in members) and key not in groups:
                    raise ValueError('Missing decision group')
        for (exchange,t), group in groups.items():
            mapping,members=self.members(exchange,t.isoformat())
            expected={i for i in members if self.evidence.eligible(i,exchange,t.isoformat())}
            ids=[r['security_id'] for r in group]
            if len(ids)!=len(set(ids)) or set(ids)!=expected: raise ValueError('Incomplete eligible universe rows')
            for r in group:
                m=mapping[r['security_id']]
                if (r.get('symbol'),r.get('isin'))!=(m.symbol,m.isin): raise ValueError('Identity mismatch')


RULE_V3 = 'POINT_IN_TIME_UNIVERSE_V3'

@dataclass(frozen=True)
class DecisionSchedule:
    universe_id: str
    decisions: tuple[tuple[str, str], ...]

    def keys(self):
        keys = tuple((exchange, instant(t)) for exchange, t in self.decisions)
        if not self.universe_id or not keys or any(not e for e,t in keys) or len(set(keys)) != len(keys):
            raise ValueError('Invalid decision schedule')
        return frozenset(keys)

    def fingerprint(self):
        from .validation_contract import canonical_digest
        from datetime import timezone
        return canonical_digest({'universe': self.universe_id, 'decisions': sorted((e,t.astimezone(timezone.utc).isoformat()) for e,t in self.keys())})


def verify_scheduled_rows(complete, schedule, fingerprint, rows):
    if type(schedule) is not DecisionSchedule or schedule.universe_id != complete.evidence.universe_id or schedule.fingerprint() != fingerprint:
        raise ValueError('Frozen decision schedule mismatch')
    keys = schedule.keys()
    calendar = {(e,instant(t)) for e,t in complete.evidence.sessions}
    if not keys <= calendar:
        raise ValueError('Decision outside calendar')
    groups = {}
    for row in rows:
        key = (row['exchange'], instant(row['observed_at']))
        if key not in keys: raise ValueError('Unscheduled decision')
        groups.setdefault(key, []).append(row)
    for exchange,t in sorted(keys):
        mapping,members = complete.members(exchange,t.isoformat())
        expected = {i for i in members if complete.evidence.eligible(i,exchange,t.isoformat())}
        group = groups.get((exchange,t), [])
        ids = [r['security_id'] for r in group]
        if len(ids) != len(set(ids)) or set(ids) != expected:
            raise ValueError('Missing or duplicate scheduled decision rows')
        for r in group:
            m = mapping[r['security_id']]
            if (r.get('symbol'),r.get('isin')) != (m.symbol,m.isin): raise ValueError('Identity mismatch')
