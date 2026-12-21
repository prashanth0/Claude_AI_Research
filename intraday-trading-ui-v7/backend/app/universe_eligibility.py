"""Synthetic-only point-in-time universe gate. No data acquisition or admission."""
from dataclasses import dataclass
from datetime import datetime
from .validation_contract import canonical_digest

RULE = 'POINT_IN_TIME_UNIVERSE_V1'

def instant(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError('Explicit timezone required')
    return value

@dataclass(frozen=True)
class Event:
    event_id: str
    security_id: str
    exchange: str
    kind: str  # LIST, DELIST, ADD, REMOVE, CANCEL
    effective_at: str
    known_at: str
    source_reference: str
    cancels: str = ''

@dataclass(frozen=True)
class SessionObservation:
    security_id: str
    exchange: str
    session: str
    available_at: str

@dataclass(frozen=True)
class UniverseEvidence:
    universe_id: str
    events: tuple[Event, ...]
    observations: tuple[SessionObservation, ...]
    sessions: tuple[tuple[str, str], ...]  # exchange, session close timestamp
    minimum_history: int
    classification: str = 'SYNTHETIC_ONLY'

    def eligible(self, security_id, exchange, decision_at):
        if self.classification != 'SYNTHETIC_ONLY' or not self.universe_id:
            raise ValueError('Only synthetic universe evidence is supported')
        if type(self.minimum_history) is not int or self.minimum_history < 1:
            raise ValueError('Positive minimum history required')
        if not security_id or not exchange:
            raise ValueError('Stable security identity and exchange required')
        t = instant(decision_at)
        visible = [e for e in self.events if instant(e.known_at) <= t]
        ids = {}
        for e in visible:
            if not all((e.event_id,e.security_id,e.exchange,e.source_reference)) or e.event_id in ids:
                raise ValueError('Missing or duplicate event identity')
            if e.kind not in ('LIST','DELIST','ADD','REMOVE','CANCEL'):
                raise ValueError('Unknown event kind')
            instant(e.effective_at)
            if bool(e.cancels) != (e.kind == 'CANCEL'):
                raise ValueError('Invalid cancellation reference')
            ids[e.event_id] = e
        cancelled = set()
        for e in visible:
            if e.kind == 'CANCEL' and instant(e.effective_at) <= t:
                target = ids.get(e.cancels)
                if (target is None or target.kind == 'CANCEL' or target.security_id != e.security_id
                    or target.exchange != e.exchange or instant(target.known_at) >= instant(e.known_at)
                    or e.cancels in cancelled):
                    raise ValueError('Ambiguous cancellation')
                cancelled.add(e.cancels)
        applicable = [e for e in visible if e.security_id == security_id and e.exchange == exchange
                      and e.kind != 'CANCEL' and e.event_id not in cancelled and instant(e.effective_at) <= t]
        listed = member = False
        listing_start = None
        seen = set()
        for e in sorted(applicable, key=lambda e: (instant(e.effective_at), {'LIST':0,'ADD':1,'REMOVE':2,'DELIST':3}[e.kind])):
            when = instant(e.effective_at)
            key = (when, 'listing' if e.kind in ('LIST','DELIST') else 'membership')
            if key in seen:
                raise ValueError('Conflicting effective events')
            seen.add(key)
            if e.kind == 'LIST':
                if listed: raise ValueError('Duplicate listing')
                listed, listing_start = True, when
            elif e.kind == 'DELIST':
                if not listed: raise ValueError('Missing listing')
                listed = member = False
            elif e.kind == 'ADD':
                if not listed or member: raise ValueError('Invalid membership addition')
                member = True
            elif e.kind == 'REMOVE':
                if not member: raise ValueError('Missing membership addition')
                member = False
        if not listed or not member:
            return False
        calendar = set()
        for market, session in self.sessions:
            s = instant(session)
            if market == exchange and listing_start <= s <= t:
                if s in calendar: raise ValueError('Duplicate calendar session')
                calendar.add(s)
        observed = set()
        for o in self.observations:
            if o.security_id != security_id or o.exchange != exchange: continue
            if instant(o.available_at) > t: continue
            s = instant(o.session)
            if s > t or instant(o.available_at) < s: raise ValueError('Invalid observation chronology')
            if s < listing_start: continue
            if s not in calendar or s in observed: raise ValueError('Invalid or duplicate session observation')
            observed.add(s)
        return len(observed) >= self.minimum_history

    def verify_rows(self, rows):
        for row in rows:
            if not self.eligible(row.get('security_id'), row.get('exchange'), row['observed_at']):
                raise ValueError('Unverified point-in-time universe eligibility')
