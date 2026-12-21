"""Point-in-time event projection for the existing V7 domain coordinator."""
from datetime import timedelta, datetime
from decimal import Decimal, localcontext
from statistics import pstdev
from . import event_evidence as ev, fundamental_lab as fund, technical_lab as tech
from .research_agent import DraftHypothesis, _digest
from .research_domains import Domain

FINANCE = {'Rise':'Growth','Divergence':'Divergence','Fall':'Weakness','Demo-Loss':'Loss'}
# Denominator, context fields, descriptive relationship
LINKS = {
    'Expansion': ('freeCash',['debtEquity'],'Planned cost / unrestricted cash'),
    'Capex': ('cfo',['fcf'],'Planned spend / operating cash flow'),
    'DebtIssue': ('debt',['debtEquity'],'New borrowing / outstanding debt'),
    'Dividend': ('fcf',['cfo'],'Proposed payout / free cash flow'),
    'Issuance': ('shares',['dilution'],'Proposed shares / historical shares'),
    'Acquisition': ('freeCash',['debtEquity','fcf'],'Purchase amount / unrestricted cash'),
    'Earnings': ('profit',['profitGrowth'],'Reported profit versus prior year'),
    'Results': ('profit',['profitGrowth'],'Reported profit versus prior year'),
    'Guidance': ('profit',[],'Reported profit less prior guidance'),
}
LIMIT = 'Fictional only. Timing does not establish causation. Proposals and forecasts are not outcomes.'
ALTERNATIVES = ['Sector repricing','Market-wide news','Prior expectations','Simultaneous announcements']


def session(t):
    day=t.replace(hour=9,minute=0,second=0,microsecond=0)
    if day not in tech.DAYS:
        return 'Between sessions' if day.weekday()>=5 else 'Calendar closure'
    if t<day:
        return 'Before open'
    return 'After close' if t>=day+120*tech.MIN else 'During session'


def num(v):
    return format(v,'.8f')


def reaction(r, cutoff, n, catalog):
    if r.category=='Corporate action' and (r.ex_date is None or r.ex_date<=cutoff.date()):
        return {},'Adjustment unresolved. Raw prices withheld. No adjustment applied.'
    if r.issuer not in tech.SCENES:
        return {},'No compatible instrument history'
    base=tech.series(r.issuer,cutoff)
    frames={}
    for frame in ('minute','hour','day'):
        rows=tech.aggregate(base,frame)
        before=[b for b in rows if b.end<=r.available][-n-1:]
        after=[b for b in rows if b.start>=r.available][:n]
        if not after:
            continue
        view=frames[frame]=dict(first=after[0].end.isoformat(),complete=False)
        if len(before)!=n+1 or len(after)!=n:
            continue
        selected=before+after
        def capture(symbol, bars):
            key=symbol+'/'+frame
            catalog[key]=dict(source=bars[0].source,issuer=symbol,frame=frame,
                fromTime=bars[0].start.isoformat(),available=bars[-1].available.isoformat(),
                count=len(bars),currency=bars[0].asset.currency,treatment=bars[0].treatment,
                fingerprint=tech.digest(bars))
        capture(r.issuer,selected)
        excess={}
        for symbol in ('Benchmark','Sector'):
            peer=tech.aggregate(tech.series(symbol,cutoff),frame)
            aligned={b.start:b for b in peer}
            matched=[aligned[b.start] for b in selected]
            capture(symbol,matched)
            excess[symbol]=num(100*tech.relative(selected,matched,n)[0])
        prev=before[-1]
        left=[b.c for b in before]
        right=[prev.c]+[b.c for b in after]
        pre,post=(100*(x[-1]/x[0]-1) for x in (left,right))
        vol1,vol2=(100*pstdev(tech.returns(x)) for x in (left,right))
        v=sum(b.v for b in before[1:])
        ratio=sum(b.v for b in after)/v if v else None
        view.update(complete=True, beforePct=num(pre),afterPct=num(post),
            gapPct=num(100*(after[0].o/prev.c-1)) if after[0].session!=prev.session else None,
            volumeRatio=num(ratio) if ratio is not None else None,
            beforeVolPct=num(vol1),afterVolPct=num(vol2),excessPP=excess,
            volatility='Expansion' if vol2>vol1 else 'Contraction' if vol2<vol1 else 'Unchanged',
            tension=bool(ratio is not None and post*(ratio-1)<0),
            bars=[dict(end=b.end.isoformat(),close=str(b.c),volume=b.v) for b in selected],
            citations=[s+'/'+frame for s in (r.issuer,'Benchmark','Sector')])
    return frames,None if any(x['complete'] for x in frames.values()) else 'Awaiting complete comparison windows'


def financial(r, cutoff, catalog):
    if r.issuer not in FINANCE or r.subtype not in LINKS:
        return {},'No compatible financial context for this report'
    scene=FINANCE[r.issuer]
    p=fund.profile(scene)
    guidance=r.subtype=='Guidance'
    earnings=r.subtype in ('Earnings','Results')
    at=cutoff if guidance else r.available
    if not r.amount or r.unit!=('million shares' if r.subtype=='Issuance' else 'INR million'):
        return {},'Missing amount or incompatible units'
    with localcontext() as ctx:
        ctx.prec=48
        data=fund.build(fund.filings(scene),p,'annual',at,quote=False)
    if data['status']!='SYNTHETIC_ONLY' or p.issuer!=r.issuer:
        return {},'Incompatible statement'
    field,extras,label=LINKS[r.subtype]
    values,refs={},set()
    for name in [field,*extras]:
        cell=data['statements'].get(name) or data['metrics'].get(name)
        if not cell:
            return {},'Missing financial dependency'
        values[name]=cell['value']+' '+cell['unit']
        refs.update(cell.get('citations') or [cell['citation']])
    cell=data['statements'].get(field) or data['metrics'][field]
    base,amount=Decimal(cell['value']),Decimal(r.amount)
    if earnings:
        values['previousProfit']=data['trend'][-2]['profit']+' INR million'
    if earnings or guidance:
        if (r.period!=data['period'] or r.metric!='profit' or r.basis!=p.basis
            or (guidance and (not r.forecasts or not r.management or r.source not in ev.OFFICIAL
                or r.authenticity!='Verified fixture' or r.available>=datetime.fromisoformat(data['sources'][cell['citation'].split('/')[0]]['published'])))):
            return {},'Await compatible independently reported results'
        if earnings and amount!=base:
            return {},'Conflicting financial result'
        result=fund.display(base-amount)+' INR million' if guidance else values['profitGrowth']
    else:
        if base<=0:
            return {},'Nonpositive comparison base'
        if field=='shares' and (r.issuer!=tech.CAPITAL.asset.issuer or tech.CAPITAL.available>at
                or tech.CAPITAL.effective>at or base*1000000!=tech.CAPITAL.shares):
            return {},'Incompatible historical share register'
        if field=='shares':
            catalog['capital/register']=dict(source=tech.CAPITAL.source,available=tech.CAPITAL.available.isoformat(),
                fingerprint=_digest([r.issuer,tech.CAPITAL.shares,str(tech.CAPITAL.effective)]))
        result=fund.display(100*amount/base)+'%'
    for ref in sorted(refs):
        src=data['sources'][ref.split('/')[0]]
        catalog[ref]=dict(src,fingerprint=src['id'],field=ref.split('/')[1])
    return dict(label=label,value=result,period=data['period'],asOf=at.isoformat(),context=values,
                citations=sorted(refs)+(['capital/register'] if field=='shares' else [])),None


def assess(history, latest, focus):
    issues=[]
    live=[r for r in latest if r.event_id==focus.event_id and r.status!='Retracted']
    for field,label in [('occurred','event dates'),('amount','reported amounts'),('management','management statements')]:
        if len({getattr(r,field) for r in live if getattr(r,field)})>1:
            issues.append('Conflicting '+label)
    if issues and any(r.source in ev.OFFICIAL for r in live) and any(r.category=='News' for r in live):
        issues.append('News inconsistent with official disclosure')
    for r in history:
        if r.revision!='Original':
            issues.append(r.revision+' of '+r.document)
        if r.causal_claim:
            issues.append('Unsupported causal explanation')
        if r.relevance=='Uncertain':
            issues.append('Ambiguous company relevance')
    originals={r.source for r in live if r.source and r.role=='Original' and r.origin==r.document
               and r.authenticity=='Verified fixture' and r.status not in ('Opinion','Unconfirmed')
               and (r.amount,r.occurred,r.headline)==(focus.amount,focus.occurred,focus.headline)}
    return issues, sorted(originals)


def question(r,n,refs,support):
    relation='Relative volume differs after '+r.subtype+' disclosures'
    text=f'Does relative volume differ over {n} completed minutes after {r.subtype} disclosures for {r.issuer}?'
    draft=DraftHypothesis(statement=text,supporting_citation_ids=refs,limitations=[LIMIT])
    return dict(id=_digest([r.instrument,r.category,r.subtype,n,relation]),question=draft.statement,
        category=r.category,scope=r.instrument,horizon=f'{n} completed minutes',support=support,
        relationship=relation,alternatives=ALTERNATIVES,confounders=ALTERNATIVES,
        required=['Independent disclosures','Matched sessions','Contemporaneous sector and benchmark bars'],
        falsification='No reproducible volume difference against matched controls.',
        validation='Prespecify comparable time slots, exclude overlaps, compare held-out volume ratios with uncertainty intervals.',
        citations=draft.supporting_citation_ids,status='Unvalidated')


def project(rows,issuer,cutoff,n):
    if n not in ev.WINDOWS:
        raise ValueError('Unsupported window')
    domain=Domain('News and events',['Structured fictional disclosure','Availability and provenance'])
    domain.limitations=[LIMIT]
    catalog={}
    out=dict(version='05D.1',classification='SYNTHETIC_ONLY',issuer=issuer,cutoff=cutoff.isoformat(),
             window=n,timeline=[],catalog=catalog,technical={},financial={},duplicates=0,independent=[],
             dependencies=['Admission','Event chronology','Technical and volume','Fundamentals','Findings'])
    try:
        history,latest,duplicates=ev.admit(rows,issuer,cutoff)
    except ValueError as exc:
        domain.status='Rejected'
        domain.missing.append(str(exc))
        return dict(out,**vars(domain))
    if not latest:
        domain.missing.append('No evidence available at cutoff')
        return dict(out,**vars(domain))
    first=history[0]
    focus=next(r for r in latest if r.document==first.document)
    issues,originals=assess(history,latest,focus)
    domain.conflicts=issues
    out.update(duplicates=duplicates,independent=originals,focus=focus.event_id,anchor=focus.available.isoformat())
    for r in history:
        item=r.evidence()
        ref=item['citation']
        quality=('Superseded' if r not in latest else 'Retracted' if r.status=='Retracted'
                 else 'Unverified' if not r.source or r.authenticity!='Verified fixture' or r.status=='Unconfirmed'
                 else 'Derivative' if r.role!='Original' else 'Official statement' if r.source in ev.OFFICIAL
                 else 'Commentary' if r.status=='Opinion' else 'Original report')
        item.update(session=session(r.available),quality=quality,current=r in latest)
        out['timeline'].append(item)
        domain.history.append(ref)
        if r in latest and r.status!='Retracted':
            domain.observations.append(ref)
        catalog[ref]=dict(source=r.source,document=r.document,available=r.available.isoformat(),fingerprint=item['fingerprint'])
    domain.quality=('Independent matching reports' if len(originals)>1 else
                    next(x['quality'] for x in out['timeline'] if x['document']==focus.document and x['current']))
    if any(r.role!='Original' for r in latest):
        domain.limitations.append('Reports derived from one source do not provide independent confirmation.')
    if not focus.source:
        domain.missing.append('Missing source identity')
    if not originals:
        domain.missing.append('No verified original account')
    if len({r.event_id for r in latest})>1:
        issues.append('Multiple overlapping events')
    if focus.status in ('Retracted','Unconfirmed','Opinion') or focus.relevance=='Uncertain' or not originals:
        domain.missing.append('No reliable direct comparison')
    else:
        for name,info in [('technical',reaction(focus,cutoff,n,catalog)),('financial',financial(focus,cutoff,catalog))]:
            out[name],gap=info
            if gap:
                domain.missing.append(gap)
        if any(x.get('tension') for x in out['technical'].values()):
            issues.append('Price and relative volume moved in opposite directions')
    domain.status='Conflicted' if issues else 'Partial' if domain.missing else 'Ready'
    refs=sorted(catalog)
    support=[focus.headline]
    minute=out['technical'].get('minute',{})
    if minute.get('complete'):
        support.append(f"{n} minutes · close change {minute['afterPct']}% · volume ratio {minute['volumeRatio']}")
    if out['financial']:
        support.append(out['financial']['label']+' · '+out['financial']['value'])
    domain.findings.append(dict(text=focus.headline,support=support,contradictions=issues,missing=domain.missing,
                                alternatives=ALTERNATIVES,limitations=domain.limitations,citations=refs))
    if minute.get('complete') and minute['volumeRatio'] is not None:
        # One canonical question per instrument, category, subtype, horizon and proposed relation.
        registry={}
        for row in latest:
            if row.event_id==focus.event_id and row.subtype==focus.subtype and row.status!='Retracted':
                idea=question(row,n,refs,support)
                registry.setdefault(idea['id'],idea)
        domain.hypotheses=list(registry.values())
    for claim in domain.findings+domain.hypotheses:
        if not claim['citations'] or not set(claim['citations'])<=catalog.keys():
            raise ValueError('Unresolved event citation')
    return dict(out,**vars(domain))


def lookup(identifier):
    prefix,scene,width,cut=identifier.split('_')
    if prefix!='EVT' or scene not in ev.CASES or cut not in ev.CUTS or width not in ('2','5'):
        raise ValueError('Unknown event selection')
    rows=list(ev.fixtures(scene))
    anchor=rows[0].available
    cutoff=min(fund.CUT,{'opening':anchor+timedelta(seconds=30),'initial':anchor+timedelta(hours=1),'full':fund.CUT}[cut])
    data=project(rows,ev.CASES[scene][0],cutoff,int(width))
    data['selection']=identifier
    return dict(data,fingerprint=_digest(data))


def verify(snapshot):
    try:
        return _digest(snapshot)==_digest(lookup(snapshot['selection']))
    except (KeyError,ValueError,TypeError):
        return False


def view(identifier, part=None, digest=None, refs=None):
    ev.check_permission()
    if identifier=='EVT_CATALOG':
        return ev.catalog()
    data=lookup(identifier)
    if part is None:
        return data
    common={k:data[k] for k in ('selection','status','classification','cutoff','issuer','window','fingerprint')}
    if part=='verify':
        matches=digest==data['fingerprint']
        return dict(common,checks=[dict(id=k,status='VERIFIED' if matches and k in data['catalog'] else 'INVALID',
                    fingerprint=data['catalog'][k]['fingerprint'] if matches and k in data['catalog'] else None)
                    for k in refs])
    keys={'timeline':['timeline','history','observations','duplicates','quality','independent'],
          'technical':['technical'],'financial':['financial'],'findings':['findings','hypotheses']}[part]
    return dict(common,**{k:data[k] for k in keys+['catalog','missing','conflicts','limitations']})
