"""Supplemental projection for V7's existing fictional research checkpoint."""
from datetime import datetime
from . import external_evidence as ex, external_markets as markets
from . import fundamental_lab as fund, event_lab as events
from .research_domains import Domain
from .research_agent import DraftHypothesis, _digest

SLICES={'sector':ex.sector,'macro':ex.macro,'institutional':markets.institutional,
        'global':markets.international,'currency':markets.currency,'commodity':markets.commodities}
QUESTIONS={
    'sector':'Does relative strength persist into subsequent completed sessions?',
    'macro':'Do sector differentials change after the first eligible policy release?',
    'rates':'Do issuers with higher leverage display different interest expense changes following policy revisions?',
    'institutional':'Do disclosed ownership changes coincide with different subsequent price and volume paths?',
    'commodity':'Do reported product margins move differently across documented input cost exposures?',
    'currency':'Do subsequent reported export receipts vary with matched currency movements?',
    'global':'Does the next domestic session differ after a weaker overseas close?'}
ALTERNATIVES=['Broad market repricing','Release timing','Unobserved company developments']
CONFOUNDERS=['Concurrent announcements','Sector membership changes','Currency translation','Hedge coverage']
VALIDATE='Prespecify matched issuers and calendar windows. Compare independent held-out observations with uncertainty intervals.'


def context(e,panels):
    """Subselect compatible 05B/05C/05D evidence only at this cutoff."""
    bars=e.bars(e.issuer)
    summary=dict(instrument='XDEMO/'+e.issuer,firstClose=str(bars[0].c),lastClose=str(bars[-1].c),
                 firstVolume=bars[0].v,lastVolume=bars[-1].v)
    event={'Rise':'Growth','Fall':'Debt','Divergence':'Correction','Flat':'Regulation'}[e.issuer]
    report=events.project(list(events.ev.fixtures(event)),e.issuer,e.at,5)
    latest=report['timeline'][-1]
    e.cite('event/'+event,report['timeline'],datetime.fromisoformat(latest['available']),
           'V7 05D',bundle=_digest(report),issuer=e.issuer)
    summary.update(event=latest['headline'],eventAvailable=latest['available'],eventCitation=latest['citation'])
    for issuer,scene in events.FINANCE.items():
        if issuer not in ('Rise','Divergence','Fall'):
            continue
        if issuer!=e.issuer and issuer not in panels.get('sector',{}).get('members',[[]])[-1]:
            continue
        p=fund.profile(scene)
        if p.issuer!=issuer or p.currency!='INR' or p.basis!='Consolidated':
            raise ValueError('Incompatible peer filing')
        f=fund.build(fund.filings(scene),p,'annual',e.at,quote=False)
        if f['period']!='2024-12-31' or f['status']!='SYNTHETIC_ONLY':
            raise ValueError('Unmatched annual filing')
        values={k:f['metrics'][k]['value'] for k in ('operatingMargin','cfoGrowth','debtEquity')}
        values['interestINRMillion']=f['statements']['interest']['value']
        e.cite('finance/'+issuer,values,datetime.fromisoformat(f['sources']['A3']['available']),
               'V7 05C',filings=f['sources'],basis=p.basis,period=f['period'],issuer=issuer)
        if issuer==e.issuer:
            summary['annual']=values
        else:
            summary.setdefault('peers',{})[issuer]=values
    if 'annual' in summary and summary.get('peers'):
        summary['cashGrowthPeerDifferencePP']={s:ex.num(float(summary['annual']['cfoGrowth'])-float(x['cfoGrowth']))
                                              for s,x in summary['peers'].items()}
    if 'annual' not in summary:
        e.gaps.append('No matching 05C consolidated filing')
    return summary


def links(e,panels):
    # Independent fictional disclosures. Exposures are never assigned from a price move.
    sector=panels.get('sector',{})
    declarations=[('IN','country of listing','Direct'),('US','export destination','Direct'),
        ('USD','export revenue','Direct'),('USD','import expenses','Direct'),('USD','foreign debt','Direct'),
        ('USD','partial hedge','Direct'),('policy','floating-rate debt','Direct'),
        ('US benchmark','regional comparison','Indirect')]
    if 'ownershipPct' in panels.get('institutional',{}):
        declarations.append(('FPI','disclosed shareholder group','Direct'))
    if sector:
        declarations.extend([(sector['name'],'sector','Direct'),(sector['industry'],'industry','Direct')])
    if e.scene=='Conflict':
        declarations.append(('Europe','export destination','Direct'))
    if e.scene!='NoExposure':
        declarations.extend([('Crude','transport costs','Indirect'),('Copper','input cost','Direct')])
        if e.issuer=='Divergence':
            declarations.extend([('Gas','production exposure','Direct'),('Gas','product revenue','Direct'),
                                 ('Crude','input cost','Direct')])
    else:
        e.gaps.append('No issuer commodity exposure disclosure')
    if sector:
        declarations.append(('Crude','sector freight benchmark','Indirect'))
    key='links/'+e.issuer
    geography={target for target,kind,_ in declarations if kind=='export destination'}
    if len(geography)>1:
        e.conflicts.append('Conflicting exclusive export destinations')
    e.cite(key,[list(x) for x in declarations],ex.START,'Fictional exposure schedule',issuer=e.issuer,
           effective=ex.START.isoformat(),scope='One disclosed export destination per issuer')
    result=[]
    for target,kind,degree in declarations:
        refs=[key]
        if kind in ('sector','industry','sector freight benchmark'):
            refs.append('sector/roster')
        if kind=='disclosed shareholder group':
            refs.append('holders/'+e.issuer)
        disputed=kind=='export destination' and len(geography)>1
        result.append(dict(entity=sector['name'] if kind=='sector freight benchmark' else e.issuer,
            target=target,type=kind,degree=degree,effective=ex.START.isoformat(),through=e.at.isoformat(),
            support='Fictional schedule entry for '+kind,uncertainty='Disputed' if disputed else 'Magnitude unknown',
            limitations=['No pass-through or sensitivity assumed'],contradictions=sorted(geography) if disputed else [],
            citations=refs))
    return result


def investigate(e,panels,context,relations):
    domain=Domain('External research',list(SLICES))
    findings,registry=domain.findings,{}
    def add(kind,text,calc,keys,contradiction=None,gap=None):
        refs=sorted(set(keys))
        if not refs or not set(refs)<=e.catalog.keys():
            raise ValueError('Unresolved external citation')
        stamps={k:e.catalog[k]['available'] for k in refs}
        problems=[contradiction] if contradiction else []
        if contradiction:
            e.conflicts.append(contradiction)
        missing=[gap] if gap else []
        finding=dict(kind=kind,text=text,support=[text],calculations=calc,availability=stamps,
            available=max(stamps.values(),key=datetime.fromisoformat),contradictions=problems,
            alternatives=ALTERNATIVES,missing=missing,limitations=[ex.LIMIT],validation=VALIDATE,citations=refs)
        findings.append(finding)
        if kind not in QUESTIONS:
            return
        draft=DraftHypothesis(statement=QUESTIONS[kind],supporting_citation_ids=refs,limitations=[ex.LIMIT])
        identity=_digest([context['instrument'],kind,e.n,draft.statement])
        registry.setdefault(identity,dict(id=identity,question=draft.statement,scope=context['instrument'],
            horizon=f'{e.n} completed sessions',relationship=kind+' changes and subsequent observations',
            support=[text],required=['Independent point-in-time releases','Matched controls',*refs],
            alternatives=ALTERNATIVES,confounders=CONFOUNDERS,
            falsification='No reproducible difference after matching comparable releases and exposures.',
            validation=VALIDATE,citations=refs,status='Unvalidated'))
    def refs(*prefixes):
        return [k for k in e.catalog if k.split('/')[0] in prefixes]
    stock='price/'+e.issuer
    finance='finance/'+e.issuer
    link='links/'+e.issuer
    sector=panels.get('sector')
    macro=panels.get('macro')
    annual=context.get('annual')
    if sector:
        opposite=float(sector['stockPct'])>0>float(sector['equalPct'])
        add('sector','Stock outperformed a falling sector' if opposite else 'Company and sector returns compared',
            {k:sector[k] for k in ('stockPct','equalPct','stockSectorPP','industryPct','peerPct')},
            refs('sector','price'), 'Issuer and sector moved in opposite directions' if opposite else None)
        if annual:
            tension=float(sector['equalPct'])>0>float(annual['cfoGrowth'])
            add('financial','Sector strength alongside weaker reported operating cash flow' if tension else
                'Sector performance and prior annual cash growth',dict(annualCashGrowthPct=annual['cfoGrowth'],
                peerDifferencePP=context.get('cashGrowthPeerDifferencePP'),sectorPct=sector['equalPct']),
                refs('sector','price','finance'),'Sector gains coexist with annual cash deterioration' if tension else None,
                'Annual figures predate this market window')
        if macro:
            t=datetime.fromisoformat(macro['policyAvailable'])
            after=[x for day,x in zip(e.days[1:],e.sector_returns) if day.replace(hour=9)>=t]
            if after:
                add('macro','Sector observations after the policy bulletin',
                    dict(release=t.isoformat(),eligibleSessions=len(after),sectorPct=ex.num(ex.compound(after)),
                         sectorExcessPP=ex.num(ex.compound(after)-ex.compound(e.benchmark_returns[-len(after):]))),
                    refs('sector','price')+['macro/policyNotice'],gap='Other simultaneous news may matter')
    if macro and annual:
        add('rates','Policy change beside previously disclosed debt and finance costs',
            dict(policyBP=macro['policyChangeBP'],debtEquity=annual['debtEquity'],interestINRMillion=annual['interestINRMillion']),
            [finance,link,'macro/policy'],gap='Debt repricing dates unavailable')
    inst=panels.get('institutional')
    delta=float(context['lastClose'])-float(context['firstClose'])
    if inst:
        own=inst.get('changePP',{}).get('FPI')
        mismatch=own and float(own)*delta<0
        add('institutional' if own else 'aggregate','Ownership disclosure and price window' if own else
            'Market totals alone disclose no issuer purchase',
            dict(fpiMarketNet=inst['FPI']['net'],diiMarketNet=inst['DII']['net'],ownershipChangePP=own,
                 closeChangeINR=ex.num(delta),volumeChange=context['lastVolume']-context['firstVolume']),
            refs('flows','holders')+[stock],'Ownership and price diverge' if mismatch else
            'Ownership changed while price was flat' if own and float(own) and not delta else None,
            'Market totals and volume cannot identify buyers')
    foreign=panels.get('global',{}).get('US')
    if foreign:
        add('global','US close and next domestic observation',
            {k:foreign[k] for k in ('lastForeignPct','nextDomesticPct','commonINRPct','pairedCorrelation')},
            [stock,'global/US','fixing/US',link],
            'Opposing session returns' if foreign['divergent'] else None)
    oil=panels.get('commodity',{}).get('Crude')
    fx=panels.get('currency')
    if e.issuer!='Flat' and (oil or fx):
        # Supplemental matched operating snapshots. Distinct from consolidated FY data.
        dated=[ex.Point('operations/'+e.issuer,e.issuer,t,t,t,
            dict(productMarginPct=(18 if t<ex.DAYS[12] else 15),exportUSDThousands=100+ex.DAYS.index(t)),
            'percent and USD thousands','Product desk flash disclosure') for t in (e.days[0],e.days[-1])]
        begin,end=[p.value for p in e.read(dated)]
        ops='operations/'+e.issuer
        if oil and any(x['entity']==e.issuer and x['target']=='Crude' for x in relations):
            change=end['productMarginPct']-begin['productMarginPct']
            add('commodity','Crude price and reported product margin',
                dict(crudeUSDChangePct=oil['returnPct'],marginChangePP=change),
                [link,ops,'commodity/Crude'],'Rising crude and falling product margin' if change<0<float(oil['returnPct']) else None,
                'No matched cost pass-through schedule')
        if fx:
            add('currency','FX and disclosed exports with offsetting expenses, debt and partial hedge',
                dict(usdPct=fx['returnPct'],exportChangeUSDThousands=end['exportUSDThousands']-begin['exportUSDThousands']),
                ['fx/USDINR',link,ops],gap='Net unhedged exposure unknown')
    if macro and inst and sector:
        simultaneous=inst.get('available')==macro['policyAvailable']
        add('overlap','Policy and ownership disclosures simultaneous' if simultaneous else
            'Market window and previously available policy context',
            dict(priorEvent=context['event'],eventAvailable=context['eventAvailable'],policyBP=macro['policyChangeBP'],
                policyAvailable=macro['policyAvailable'],ownershipAvailable=inst.get('available'),
                fpiNet=inst['FPI']['net'],sectorPP=sector['stockSectorPP']),
            refs('event','sector','price','flows','holders')+['macro/policy','macro/policyNotice'],gap='Timing cannot isolate a single driver')
    domain.hypotheses=list(registry.values())
    return domain


def lookup(identifier):
    prefix,scene,n,cut=identifier.split('_')
    if prefix!='EXT' or n not in ('3','5'):
        raise ValueError('Invalid selection')
    e=ex.Evidence(scene,cut,int(n))
    panels,readiness={},{}
    for key,fn in SLICES.items():
        start=len(e.gaps)
        prior=e.catalog.copy()
        try:
            panels[key]=fn(e)
            readiness[key]='Partial' if len(e.gaps)>start or (key=='commodity' and 'currency' not in panels) else 'Ready'
        except ValueError as exc:
            e.catalog=prior
            e.conflicts.append(key+' · '+str(exc))
            readiness[key]='Withheld'
    summary=context(e,panels)
    relations=links(e,panels)
    domain=investigate(e,panels,summary,relations)
    domain.observations=sorted(e.catalog)
    domain.quality='Fictional source digests and dated admission'
    domain.status='Conflicted' if e.conflicts else 'Partial' if e.gaps else 'Ready'
    domain.conflicts=e.conflicts
    domain.missing=e.gaps
    domain.limitations=[ex.LIMIT,'Aggregate flows do not establish stock-specific purchases.']
    # Each finding owns only the counterevidence cited in its own scope.
    # Cross-report conflicts and gaps remain in the domain summary.
    result=dict(version='05E.1',classification='SYNTHETIC_ONLY',selection=identifier,issuer=e.issuer,
        cutoff=e.at.isoformat(),window=e.n,dates=[str(t.date()) for t in e.days],readiness=readiness,
        coverage=str(list(readiness.values()).count('Ready'))+'/6 ready',panels=panels,context=summary,
        exposures=relations,catalog=e.catalog,**vars(domain))
    return dict(result,fingerprint=_digest(result))


def view(identifier,part=None,digest=None,ids=None):
    if identifier=='EXT_CATALOG':
        return ex.catalog()
    report=lookup(identifier)
    if not part:
        return report
    common={k:report[k] for k in ('selection','issuer','classification','fingerprint','cutoff','readiness')}
    if part=='verify':
        checks=[]
        for key in ids:
            row=report['catalog'].get(key)
            valid=row and digest==report['fingerprint']
            checks.append(dict(id=key,status='VERIFIED' if valid else 'INVALID',fingerprint=row['fingerprint'] if valid else None))
        return dict(common,checks=checks)
    if part in SLICES:
        common[part]=report['panels'].get(part)
    elif part=='exposures':
        common.update(exposures=report['exposures'],context=report['context'])
    elif part=='findings':
        common.update(findings=report['findings'],hypotheses=report['hypotheses'])
    else:
        raise ValueError('Unsupported external view')
    return dict(common,**{k:report[k] for k in ('conflicts','missing','catalog','limitations')})
