"""Closed fictional evidence. A story identifies an event, a document identifies one reporting chain."""
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, timedelta
from typing import Protocol
from decimal import Decimal, InvalidOperation
from . import evidence_admission as gate, technical_lab as tech
from .research_agent import _digest

CATEGORIES = {
    'Announcement': 'Results Earnings Guidance Capex Expansion Order Contract Acquisition Merger Disposal Financing DebtIssue Repayment Management Disclosure Litigation Auditor Disruption Risk'.split(),
    'Corporate action': 'Dividend Split Bonus Rights Buyback Issuance Demerger Merger CapitalChange'.split(),
    'News': 'Company Industry Regulatory Economy Supply Commodity Competition Market Earnings Analyst Rumour'.split()
}
# Scene -> issuer, subtype, status, headline, amount (INR million except issuance).
CASES = {
    'Growth': ('Rise','Earnings','Confirmed','FY 2024 consolidated profit increased',120),
    'Decline': ('Demo-Loss','Results','Confirmed','FY 2024 consolidated loss reported',-20),
    'Expansion': ('Rise','Expansion','Proposed','New factory under review',70),
    'Capex': ('Divergence','Capex','Proposed','Plant investment proposed',60),
    'Debt': ('Fall','DebtIssue','Confirmed','Bond placement announced',40),
    'Dividend': ('Rise','Dividend','Proposed','Total cash distribution proposed',30),
    'Dilution': ('Rise','Issuance','Proposed','New share placement proposed',0.25),
    'Purchase': ('Rise','Acquisition','Conditional','Plant purchase subject to clearance',80),
    'Guidance': ('Rise','Guidance','Proposed','Management expects FY 2024 consolidated profit',110),
    'Regulation': ('Flat','Regulatory','Confirmed','Industrial licence requirement published',None),
    'Outage': ('Gap','Disruption','Confirmed','Production suspended at one plant',None),
    'Rumour': ('Fall','Rumour','Unconfirmed','Unverified takeover report',None),
    'Conflict': ('Rise','Order','Confirmed','Equipment order signed',50),
    'Syndicated': ('Rise','Contract','Completed','Delivery accepted by buyer',40),
    'Correction': ('Divergence','Capex','Proposed','Capacity investment proposed',90),
    'Retraction': ('Rise','Company','Unconfirmed','Plant closure reported',None),
    'Holiday': ('Rise','Management','Confirmed','New director appointed',None),
    'Delayed': ('Rise','Disclosure','Confirmed','Operational review released',None),
    'Future': ('Rise','Risk','Confirmed','Contingent exposure disclosed',None),
    'Invalid': ('Rise','Disposal','Completed','Equipment sold',10),
    'Overlap': ('Divergence','Capex','Proposed','New production line proposed',75),
    'Supplier': ('Fall','Supply','Confirmed','Supplier stopped deliveries',None),
    'Ambiguous': ('Flat','Industry','Unconfirmed','Similar trading names in report',None),
    'Split': ('Rise','Split','Confirmed','Two-for-one split announced',None),
    'Analyst': ('Rise','Analyst','Opinion','Commentator discusses expansion',None),
    'Update': ('Rise','Acquisition','Conditional','Acquisition awaiting approval',35),
}
CUTS = {'opening': 'First 30 seconds after release', 'initial': 'One hour after release', 'full': '14 Mar 2025 11:00 +05:30'}
WINDOWS = (2,5)
SCENES = tuple(CASES)
OFFICIAL = ('Issuer','Exchange')
LINKS = {'parent','subsidiary','supplier','competitor','customer','industry','geography','instrument'}


def at(day, clock):
    return datetime.fromisoformat(f'2025-{day}T{clock}:00+05:30')


@dataclass(frozen=True)
class Report:
    story: str
    issuer: str
    instrument: str
    category: str
    subtype: str
    status: str
    document: str
    source: str
    origin: str
    role: str
    occurred: datetime
    announced: datetime | None
    published: datetime
    available: datetime
    headline: str
    amount: str | None
    unit: str = 'INR million'
    authenticity: str = 'Verified fixture'
    sector: str = 'Industrial'
    geography: str = 'Fictional domestic market'
    version: int = 1
    revision: str = 'Original'
    revised: datetime | None = None
    corrected: datetime | None = None
    effective: date | None = None
    record: date | None = None
    ex_date: date | None = None
    facts: tuple = ()
    claims: tuple = ()
    management: tuple = ()
    estimates: tuple = ()
    forecasts: tuple = ()
    opinions: tuple = ()
    interpretations: tuple = ()
    links: tuple = ()
    relevance: str = 'Direct'
    causal_claim: bool = False
    period: str | None = None
    metric: str | None = None
    basis: str | None = None
    synthetic: bool = True

    @property
    def event_id(self):
        return _digest([self.issuer,self.instrument,self.story])

    def evidence(self):
        import json
        fields = json.loads(json.dumps(asdict(self), default=lambda t: t.isoformat()))
        return dict(fields, event_id=self.event_id, fingerprint=_digest(fields),
                    admission='SYNTHETIC_ONLY',citation=f'{self.document}/v{self.version}',
                    limitations=['Fictional structured report. Announced intentions may change.'])


class StructuredExtractor(Protocol):
    """Future adapter boundary. Candidates still require admission."""
    def extract(self, document_id: str) -> tuple[Report,...]: ...


def catalog():
    return dict(classification='SYNTHETIC_ONLY', windows=WINDOWS, cutoffs=CUTS, categories=CATEGORIES,
                cases=[dict(scenario=k,issuer=v[0],selection=f'EVT_{k}_5_full') for k,v in CASES.items()])


def fixtures(scene):
    issuer,kind,status,title,value = CASES[scene]
    category = next(k for k,items in CATEGORIES.items() if kind in items)
    release = {'Guidance':at('01-13','08:15'), 'Holiday':at('01-15','10:00'),
               'Outage':at('03-13','17:00'), 'Growth':at('01-22','09:00'),
               'Decline':at('01-22','09:00'), 'Delayed':at('02-07','18:00'),
               'Debt':at('02-03','08:00'), 'Future':at('03-17','10:00')}.get(scene,at('02-03','09:30'))
    pub = release-timedelta(days=2) if scene=='Delayed' else release
    news = category=='News'
    doc = 'FIC-'+scene
    uncertain = status in ('Unconfirmed','Opinion')
    r = Report(scene,issuer,'XDEMO/'+issuer,category,kind,status,doc,'Wire' if news else 'Issuer',
               doc,'Original',pub-timedelta(hours=1),None if news else pub,pub,release,title,
               str(value) if value is not None else None,unit='million shares' if kind=='Issuance' else 'INR million',
               facts=() if uncertain else (title,), claims=(title,) if uncertain else (),
               links=(('instrument','XDEMO/'+issuer,doc),))
    if category=='Corporate action':
        r=replace(r,record=date(2025,2,12),ex_date=date(2025,2,11),effective=date(2025,2,13))
    if scene in ('Guidance','Growth','Decline'):
        r=replace(r,period='2024-12-31',metric='profit',basis='Consolidated')
    if scene=='Guidance':
        r=replace(r,management=(title,),forecasts=('110 INR million',),facts=('Management issued guidance',))
    if scene=='Analyst':
        r=replace(r,opinions=('Capacity appears sufficient',),estimates=('Cost estimate 70 INR million',),
                  forecasts=('Orders could slow',),interpretations=('Expansion may reflect replacement demand',))
    if scene=='Invalid':
        r=replace(r,issuer='Unknown')
    if scene=='Rumour':
        r=replace(r,authenticity='Unknown',source='',causal_claim=True,interpretations=('Rumour caused the price move',))
    if scene=='Ambiguous':
        r=replace(r,relevance='Uncertain',links=())
    if scene=='Supplier':
        r=replace(r,relevance='Indirect',links=(('supplier','Fictional Metals',doc),
            ('instrument','XDEMO/Metals',doc),('industry','Fabrication',doc),('geography','West',doc)))
    if scene=='Purchase':
        r=replace(r,links=r.links+(('parent','Fictional Holdings',doc),('subsidiary','Fictional Works',doc),
                                  ('competitor','Fictional Machinery',doc),('customer','Fictional Builder',doc)))
    if scene=='Conflict':
        r=replace(r,management=('Order unconditional',))
    yield r
    later = release+timedelta(minutes=2)
    if scene=='Syndicated':
        yield r
        for role in ('Syndicated','Repeated','Secondary','Original'):
            yield replace(r,document=doc+role,source='Desk'+role,role=role,
                          links=(('instrument',r.instrument,doc+role),),
                          origin=doc+role if role=='Original' else doc,published=later,available=later)
    if scene=='Conflict':
        yield replace(r,document=doc+'Wire',origin=doc+'Wire',source='Wire',role='Original',
            links=(('instrument',r.instrument,doc+'Wire'),),category='News',subtype='Company',amount='65',occurred=pub-timedelta(days=1),
            published=later,available=later,management=('Order conditional',),facts=(),
            claims=('Conditions outstanding',),headline='Order terms disputed')
    if scene in ('Retraction','Correction','Update'):
        rev=release+timedelta(days=1)
        changes={'Retraction':dict(status='Retracted',claims=(),headline='Closure report withdrawn'),
                 'Correction':dict(amount='60',corrected=rev),
                 'Update':dict(status='Completed',headline='Acquisition completed',facts=('Acquisition completed',))}
        yield replace(r,version=2,revision=scene,revised=rev,published=rev,available=rev+timedelta(hours=1),
                      **changes[scene])
    if scene=='Overlap':
        for suffix,kind,headline in [('B','Capex','Separate warehouse project'),('C','Financing','Loan proposal')]:
            key=doc+suffix
            yield replace(r,story=scene+suffix,document=key,origin=key,subtype=kind,headline=headline,
                          facts=(headline,),links=(('instrument',r.instrument,key),),published=later,available=later)


def check_permission():
    p=gate.Permission(kind='SYNTHETIC',basis='Fictional event fixtures',issuer='V7',use=('synthetic_demo',),
                      restrictions=('NO_MARKET_CLAIM',),decision='APPROVED',granted_on=date(2026,12,16))
    if gate.permission_state(p,True,date.today())!='SCOPED':
        raise ValueError('Permission')


def validate_terms(r):
    if (r.status not in ('Confirmed','Conditional','Completed','Proposed','Unconfirmed','Opinion','Retracted')
            or r.role not in ('Original','Repeated','Syndicated','Secondary')
            or (r.role=='Original')!=(r.origin==r.document)
            or (r.relevance=='Indirect' and not any(link[0]!='instrument' for link in r.links))
            or (r.category=='Corporate action' and any(
                value and value<r.announced.date() for value in (r.record,r.ex_date,r.effective)
                if r.announced and r.status in ('Proposed','Conditional')))):
        raise ValueError('Inconsistent event terms or reporting lineage')
    if r.amount is not None:
        try:
            if not Decimal(r.amount).is_finite():
                raise ValueError('Invalid reported amount')
        except InvalidOperation as exc:
            raise ValueError('Invalid reported amount') from exc


def admit(rows, issuer, cutoff):
    check_permission()
    if cutoff.utcoffset() is None:
        raise ValueError('Timezone required')
    history, latest, duplicates = {}, {}, 0
    for r in sorted(rows,key=lambda x:(x.available,x.role!="Original",x.document,x.version)):
        if r.available>cutoff:
            continue
        if (r.synthetic is not True or issuer not in {x[0] for x in CASES.values()} or r.issuer!=issuer
            or r.instrument!='XDEMO/'+issuer or not r.story or not r.document or not r.origin
            or r.subtype not in CATEGORIES.get(r.category,()) or not r.headline
            or any(t.utcoffset() is None or t>r.published for t in
                   [r.occurred,r.announced,r.revised,r.corrected] if t is not None)
            or r.published>r.available or r.relevance not in ('Direct','Indirect','Uncertain')
            or (not r.links and r.relevance!='Uncertain')
            or any(kind not in LINKS or not name or doc!=r.document for kind,name,doc in r.links)
            or (r.relevance=='Direct' and ('instrument',r.instrument,r.document) not in r.links)):
            raise ValueError('Identity, relationship, mode or chronology conflict')
        validate_terms(r)
        if r.role!='Original':
            source=latest.get(r.origin)
            if not source or source.role!='Original' or source.event_id!=r.event_id or source.published>r.published:
                raise ValueError('Unresolved original disclosure')
        key=r.document,r.version
        if key in history:
            if history[key]!=r:
                raise ValueError('Conflicting document version')
            duplicates+=1
            continue
        prev=latest.get(r.document)
        if prev:
            if (r.version!=prev.version+1 or prev.event_id!=r.event_id or prev.source!=r.source
                or r.origin!=prev.origin or r.available<=prev.available or not r.revised
                or r.revised<prev.published or r.revision not in ('Update','Correction','Retraction')
                or (r.revision=='Correction')!=(r.corrected is not None)
                or (r.revision=='Retraction')!=(r.status=='Retracted')):
                raise ValueError('Invalid revision chain')
        elif r.version!=1 or r.revision!='Original' or r.revised or r.corrected:
            raise ValueError('Missing original')
        history[key]=latest[r.document]=r
    return list(history.values()),list(latest.values()),duplicates
