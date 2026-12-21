"""Bounded analytical steps called by the existing research coordinator."""
from collections import defaultdict
from typing import Protocol
from . import research_domains as domains
from .cross_sources import Dossier
from .cross_graph import key, LIMIT

OBJECTIVES={
    'Move':('Investigate an unusual stock movement','technical event market industry'),
    'Divergence':('Compare price and financial performance','technical financial'),
    'Market':('Compare company-specific and broad moves','market industry international'),
    'Quality':('Investigate changes in business quality','financial event commodity currency'),
    'Event':('Investigate a disclosed event and reaction','event technical financial'),
    'Economy':('Investigate sector and economic exposure','macro industry commodity currency international'),
    'Holders':('Investigate ownership and market behaviour','institutional market technical'),
    'Discover':('Discover cross-domain research questions','technical financial event industry market institutional macro commodity currency international')}
# Domain, measurements, proposed mechanism, discriminating evidence.
RULES={
    'technical':('Technical and volume',['return','volume'],'Changes in trading activity may accompany the move','Intraday trade and liquidity records'),
    'financial':('Fundamentals',['profitGrowth','cfoGrowth','salesGrowth','cagr'],'Cash conversion or earnings may alter expectations','Comparable subsequent audited cash and profit figures'),
    'event':('Announcements and actions',[],'New disclosures may change company expectations','Independent confirmation and matched announcement windows'),
    'industry':('Sector and industry',['sector','industry','universe'],'Industry repricing may contribute to the return','Historical sector constituents and independent peer returns'),
    'market':('Technical and volume',['market'],'Common market repricing may explain part of the move','Independent broad-market composition and factors'),
    'institutional':('Institutional ownership',['flows','rolling','ownership'],'Changes in disclosed holdings may coincide with repricing','Issuer-level dated transactions with owner class'),
    'macro':('Macroeconomics',['macro'],'Policy or inflation may affect financing conditions','Debt repricing dates and matched policy windows'),
    'commodity':('Sector and industry',['Crude','commodityContext'],'Input prices may change reported margins','Contracts, cost pass-through terms and input volumes'),
    'currency':('Global markets',['USD','currencyContext'],'Translation could change reported export receipts','Matched foreign costs and hedge settlements'),
    'international':('Global markets',['US'],'Earlier foreign closes may coincide with domestic repricing','Independent aligned exchange sessions and fixings')}
GOALS=list(OBJECTIVES)
MAX_STEPS=24
CONFOUNDERS=['Overlapping announcements','Changing index weights','Disclosure lags','Prior expectations']


class Planner(Protocol):
    def priorities(self,objective: str) -> list[str]: ...


class Scripted:
    def priorities(self,objective):
        return OBJECTIVES[objective][1].split()


class Steps:
    """Flat work list. A branch may inspect evidence but cannot enqueue another branch."""
    def __init__(self,limit=MAX_STEPS,cancelled=lambda:False):
        if type(limit)!=int or not 1<=limit<=MAX_STEPS:
            raise ValueError('Invalid step limit')
        self.limit=limit
        self.cancelled=cancelled
        self.trace=[]
        self.seen=set()

    def record(self,op,topic=None,parent=None):
        if self.cancelled():
            raise ValueError('Investigation cancelled')
        token=key(op,topic)
        if token in self.seen:
            raise ValueError('Duplicate request')
        if len(self.trace)>=self.limit:
            raise ValueError('Investigation step budget exhausted')
        self.seen.add(token)
        self.trace.append(dict(id=token,operation=op,topic=topic,parent=parent))
        return token


def dependencies(d):
    groups=defaultdict(list)
    for ref,origin in d.origins.items():
        groups[origin].append(ref)
    for name,nid in d.nodes.items():
        for ref in d.g.nodes[nid]['citations']:
            origin=d.origins[ref]
            if name not in groups[origin]:
                groups[origin].append(name)
    return dict(groups={k:sorted(v) for k,v in sorted(groups.items()) if len(v)>1},
        duplicateRows=d.values.get('duplicates',0),independentMatchingOriginals=d.accounts,
        repeated=[r.document for r in d.event_rows if r.role!='Original'],
        conflicting=[s for s in d.issues if 'Conflicting' in s],
        rule='Common inputs and repeated reports do not independently confirm a claim. Separate origins alone do not establish independence.')


def differences(d):
    v=d.values
    found=[]
    def add(kind,label,items):
        if all(k in d.nodes for k in items):
            found.append((kind,label,items))
    if 'return' in v:
        change=float(v['return'])
        if 'profitGrowth' in v and change*float(v['profitGrowth'])<0:
            add('Different horizons','Price and annual profit moved in opposite directions',['return','profitGrowth'])
        if change>0 and float(v.get('cfoGrowth',0))<0:
            add('Different horizons','Rising price alongside declining operating cash flow',['return','cfoGrowth'])
        if 'sector' in v and (float(v['sector']['equalPct'])>change or
                v['sector']['leadership']=='Leading' and float(v.get('cfoGrowth',0))<0):
            add('Relative weakness','Sector strength exceeds company performance on at least one measure',
                ['sector','return']+(['cfoGrowth'] if 'cfoGrowth' in v else []))
        if 'flows' in v and v['flows']['FPI']['net']>0 and float(v.get('market',0))<0:
            add('Scope difference','Market inflows alongside a falling benchmark',['flows','market'])
        if 'ownership' in v and float(v['ownership']['changePP']['FPI'])*change<=0:
            add('Timing difference','Price does not confirm the reported ownership change',['ownership','return'])
        if 'US' in v and float(v['US']['lastForeignPct'])*float(v['US']['nextDomesticPct'])<=0:
            add('Session difference','Foreign movement lacks domestic confirmation',['US','return'])
        if 'Crude' in v and v['Crude'].get('divergent') and 'commodityContext' in v:
            add('Exposure uncertainty','Commodity and equity diverge despite disclosed exposure',['Crude','commodityContext','return'])
        if 'currencyContext' in v and float(v['USD']['returnPct'])*change<=0:
            add('Exposure uncertainty','A simple exporter benefit assumption lacks price confirmation',['USD','currencyContext','return'])
    if d.event_rows:
        first=d.event_rows[0]
        primary='event/'+first.document
        for issue in d.issues:
            if issue.startswith(('Conflicting','News inconsistent')):
                add('Source conflict',issue,['event/'+x.document for x in d.event_rows])
        if first.subtype=='Expansion' and 'freeCash' in v and float(first.amount)>float(v['freeCash']):
            add('Resource constraint','Proposed expansion cost exceeds unrestricted cash',[primary,'freeCash'])
        if first.subtype=='Guidance' and 'FY2024' in v and float(first.amount)!=float(v['FY2024']['profit']):
            add('Expectation versus outcome','Reported profit differs from earlier guidance',[primary,'FY2024'])
        if first.subtype=='Earnings' and 'FY2024' in v and float(first.amount)!=float(v['FY2024']['profit']):
            add('Superseded disclosure','Initial announcement disagrees with later restatement',[primary,'FY2024'])
    for issue in d.issues:
        if 'Conflicting observations' in issue:
            found.append(('Withheld evidence',issue,[]))
    return found


def cited(d,items):
    return sorted({r for k in items for r in d.g.nodes[d.nodes[k]]['citations']})


def investigate(case,n,cut,objective,planner=None,steps=None):
    if objective not in OBJECTIVES:
        raise ValueError('Unknown objective')
    work=steps or Steps()
    title=OBJECTIVES[objective][0]
    priorities=(planner or Scripted()).priorities(objective)
    if not priorities or len(set(priorities))!=len(priorities) or not set(priorities)<=RULES.keys():
        raise ValueError('Invalid plan')
    parent=work.record('Plan',objective)
    initial=domains.plan(title,[RULES[k][0] for k in priorities])
    work.record('Admit and calculate',case)
    d=Dossier(case,n,cut).build()
    v=d.values
    g=d.g
    work.record('Build point-in-time graph',cut)
    conflicts=[]
    for i,(kind,text,items) in enumerate(differences(d)):
        refs=cited(d,items)
        row=dict(kind=kind,text=text,observations=items,citations=refs)
        if refs:
            node=g.node('contradiction',text,text,refs,d.period,origin='V7 comparisons',category=kind)
            row['node']=node
            for item in items:
                g.link(node,'associated_with',d.nodes[item])
        conflicts.append(row)
    work.record('Challenge initial account',objective)
    findings=[]
    explanations=[]
    gaps=[]
    rejected=[]
    topics=list(priorities)
    if 'technical' not in topics:
        topics.insert(0,'technical')
    # Use discrepant measurements to request a bounded follow-up, then return.
    challenged={k for x in conflicts for k in x['observations']}
    additions=[k for k,(_,keys,_,_) in RULES.items() if k not in topics and challenged.intersection(keys)]
    if 'event' not in topics and d.event_rows:
        additions.append('event')
    if not additions:
        additions=[k for k in RULES if k not in topics][:1]
    revision=dict(trigger='Conflicting observations' if conflicts else 'Check omitted factors',
        additional=additions,checks=['Trace shared sources','Seek counterevidence'],parent=parent)
    work.record('Revise plan',objective,parent)
    branch=work.record('Trace contested inputs',objective,parent)
    revision['sourceChecks']={k:cited(d,[k]) for k in sorted(challenged) if k in d.nodes}
    revision['investigate']=[RULES[k][2] for k in additions]
    topics.extend(additions)
    if len(topics)<len(RULES):
        # A null control is always considered, without expanding the whole universe.
        revision['remaining']=[k for k in RULES if k not in topics]
    period=d.period
    identity=['identity/'+d.issuer]
    observed=[]
    for topic in topics:
        domain,names,mechanism,need=RULES[topic]
        work.record('Inspect evidence',topic,branch if topic in additions else parent)
        if topic=='event':
            names=['event/'+r.document for r in d.event_rows if r.evidence()['citation'] in v.get('currentEvent',[])]
            names.extend(['eventReaction','eventRelationship'])
        items=[k for k in names if k in d.nodes]
        if topic=='event' and not d.accounts:
            items=[]
        if topic in ('currency','commodity') and topic+'Context' not in items:
            items=[]
        if topic=='institutional' and 'ownership' not in items:
            rejected.append(dict(topic=topic,reason='Aggregate flows cannot establish issuer purchases'))
            items=[]
        if items:
            observed.extend(items)
            evidence=cited(d,items)
            node=g.node('finding',topic,domain+' observations',evidence,period,origin='V7 deterministic projection')
            for item in items:
                g.link(d.nodes[item],'supports',node)
            findings.append(dict(node=node,topic=topic,domain=domain,observations=items,citations=evidence,
                                 available=g.nodes[node]['available'],limitations=[LIMIT]))
        else:
            rejected.append(dict(topic=topic,reason='No compatible current support'))
        contrary=[x for x in conflicts if set(x['observations']).intersection(items)]
        citations=sorted(set(cited(d,items)+[ref for x in contrary for ref in x['citations']])) or identity
        ident=g.node('explanation',topic,mechanism,citations,period,origin='Interpretation')
        if items:
            g.link(node,'supports',ident)
        for x in contrary:
            g.link(x['node'],'contradicts',ident)
        severity='Blocking' if not items else 'Material' if contrary or topic!='technical' else 'Supplementary'
        gap=g.node('gap',topic,need,citations,period,origin='V7 evidence requirement')
        g.link(ident,'requires_evidence',gap)
        gaps.append(dict(id=gap,severity=severity,missing=need,why=mechanism,depends=[ident],
            source='Original dated record with stable issuer or market scope',period=period,
            frequency='Reporting period' if topic=='financial' else 'Release and matched sessions',
            provenance='Original, revision chain, availability and independent verification',
            usefulness='Discriminate competing explanations',admission='Rights, identity, integrity and cutoff review',
            blocking=severity=='Blocking',canContinue=True,acquisition='NOT_AUTHORIZED'))
        explanations.append(dict(id=ident,topic=topic,question=title,mechanism=mechanism,
            support=items,contradictions=[x['text'] for x in contrary],dependencies=[d.nodes[k] for k in items],
            confounders=CONFOUNDERS,missing=[gap],falsification='Pattern disappears in independently matched observations.',
            horizon=period,limitations=[LIMIT],citations=citations,status='Unresolved' if items else 'Unsupported'))
    work.record('Return to parent',objective,parent)
    supported=[x for x in explanations if x['support']]
    for topic,label,parents in [('interaction','Concurrent influences may interact',supported[:3]),
                                ('unknown','Unobserved influences remain possible',[])]:
        if topic=='interaction' and len(parents)<2:
            continue
        refs=sorted({r for row in parents for r in row['citations']}) or identity
        ident=g.node('explanation',topic,label,refs,period,origin='Interpretation')
        for missing in gaps:
            missing['depends'].append(ident)
            g.link(ident,'requires_evidence',missing['id'])
        for row in parents:
            g.link(row['id'],'potentially_confounds',ident)
        explanations.append(dict(id=ident,topic=topic,question=title,mechanism=label,
            support=[k for row in parents for k in row['support']],dependencies=[p['id'] for p in parents],
            contradictions=[c for p in parents for c in p['contradictions']],confounders=CONFOUNDERS,
            missing=[x['id'] for x in gaps],falsification='A fully specified alternative explains the observation independently.',
            horizon=period,limitations=[LIMIT],citations=refs,status='Unresolved'))
    for x in explanations:
        x['alternatives']=[other['topic'] for other in explanations if other['id']!=x['id']]
    sufficient='return' in v and any(row['topic']!='technical' for row in supported)
    outcome='UNRESOLVED' if sufficient else 'INSUFFICIENT_EVIDENCE'
    plan=dict(objective=title,initial=initial,priorities=priorities,revision=revision,
        calculations=sorted(set(observed)),available=sorted(g.sources),missing=[x['id'] for x in gaps],
        contradictions=[x['text'] for x in conflicts],limit=work.limit,outputs=['Findings','Alternatives','Gaps','Unvalidated questions'])
    return d,dict(objective=objective,status=outcome,plan=plan,findings=findings,explanations=explanations,
        rejected=rejected,contradictions=conflicts,gaps=gaps,dependencies=dependencies(d)),work
