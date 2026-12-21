"""Structured draft coordination within one V7 report, without a second store."""
from dataclasses import asdict,dataclass
from itertools import combinations
from .research_agent import DraftHypothesis,_digest
from .cross_graph import LIMIT
from .cross_investigation import cited,CONFOUNDERS
from .validation_contract import from_proposal


@dataclass(frozen=True)
class Proposal:
    instrument: str
    predictors: tuple[str,...]
    sessions: int
    condition: str=''
    direction: str='positive'
    outcome: str='Subsequent close change %'

    def identity(self):
        if (not self.instrument or not self.predictors or any(not p for p in self.predictors)
                or len(set(self.predictors))!=len(self.predictors) or self.sessions not in (3,5)
                or self.direction not in ('positive','negative','null') or not self.outcome):
            raise ValueError('Invalid proposal')
        return _digest(dict(asdict(self),predictors=sorted(self.predictors),schema='cross-v1'))


def compare(a,b):
    if a.identity()==b.identity():
        return 'Exact' if a==b else 'Equivalent'
    if (a.instrument,a.outcome)!=(b.instrument,b.outcome):
        return 'Distinct'
    x,y=set(a.predictors),set(b.predictors)
    if x==y and a.condition==b.condition:
        if a.sessions==b.sessions:
            return 'Contradictory'
        if a.direction==b.direction:
            return 'Parameter variant'
    if (a.direction,a.sessions)==(b.direction,b.sessions):
        if x==y and bool(a.condition)!=bool(b.condition):
            return 'Conditional extension'
        if (x<y or y<x) and a.condition==b.condition:
            return 'Parent and child'
    return 'Shared inputs' if x & y else 'Related outcome'


def register(registry,p,version,body):
    """Keep all contiguous versions. Duplicate proposals never overwrite a draft."""
    versions=registry.setdefault(p.identity(),[])
    if type(version)!=int or not 1<=version<=len(versions)+1:
        raise ValueError('Invalid revision')
    row=dict(body,id=p.identity(),version=version)
    if version<=len(versions):
        if versions[version-1]!=row:
            raise ValueError('Conflicting revision')
    else:
        versions.append(row)
    return row


def validation(p,falsify):
    proposal=dict(universe=p.instrument,eligibility='Admitted completed sessions and comparable reporting basis',
        membership='Reconstruct membership at each observation',predictor=list(sorted(p.predictors)),
        calculation='Use named graph measures as of close. Assess joint terms with their main effects.',
        condition=p.condition,outcome=p.outcome,frequency='Daily after close',sessions=p.sessions,
        availability='Use only releases available at the observation cutoff',
        training='First 60% in time',validation='Next 20% in time',
        holdout='Final 20% untouched, purge overlapping horizons at both boundaries',
        benchmark='Aligned domestic benchmark',null='Zero incremental association',
        controls=CONFOUNDERS,costs='No trade assumed',multiplicity='Holm across the registered family',
        missing='Exclude incomplete windows and report coverage',survivorship='Retain historical exits',
        lookAhead='Lag unavailable releases and freeze each historical vintage',falsification=falsify,
        status='PROPOSAL_ONLY')
    executable=from_proposal(p.identity(),1,proposal).contract()
    return dict(proposal,executable=executable)


def coordinate(d,r,work):
    work.record('Coordinate drafts')
    registry={}
    proposals={}
    links=[]
    g=d.g
    supported={x['topic']:x for x in r['explanations'] if x['support'] and x['topic']!='interaction'}
    def propose(topics,direction='positive',condition=''):
        parents=[supported[t] for t in topics]
        items=[x['support'][0] for x in parents]
        p=Proposal('XDEMO/'+d.issuer,tuple(items),d.n,condition,direction)
        ident=p.identity()
        if ident in proposals:
            return
        refs=cited(d,items)
        contrary=[x for x in r['contradictions'] if set(items).intersection(x['observations'])]
        refs=sorted(set(refs+[ref for x in contrary for ref in x['citations']]))
        question=f"Is the association of {' and '.join(items)} with {p.outcome.lower()} over {d.n} sessions {direction}"
        question+=(' when '+condition if condition else '')+'?'
        draft=DraftHypothesis(statement=question,supporting_citation_ids=refs,limitations=[LIMIT])
        falsify=('Adjusted interval excludes zero' if direction=='null' else
                 'Adjusted holdout interval lies entirely outside the proposed direction')
        spec=validation(p,falsify)
        nid=g.node('hypothesis',ident,question,refs,d.period,origin='V7 draft',status='Unvalidated')
        vid=g.node('validation',ident,'Proposed holdout comparison',refs,d.period,origin='V7 proposal',spec=spec)
        g.link(nid,'refers_to',vid)
        required=[]
        for row in parents:
            g.link(row['id'],'associated_with',nid)
            for gap in r['gaps']:
                if gap['id'] in row['missing']:
                    required.append(gap['id'])
                    gap['depends'].append(nid)
                    g.link(nid,'requires_evidence',gap['id'])
        for x in contrary:
            g.link(x['node'],'contradicts',nid)
        related=sorted({t if t in ('technical','financial','event') else 'external' for t in topics})
        register(registry,p,1,dict(node=nid,question=draft.statement,scope=p.instrument,
            sessions=p.sessions,predictors=items,condition=condition,outcome=p.outcome,expected=direction,
            observations=items,contradictory=[x['text'] for x in contrary],alternatives=[
                x['topic'] for x in r['explanations'] if x['topic'] not in topics],
            confounders=CONFOUNDERS,requires=required,falsification=falsify,validation=spec,
            citations=refs,status='Unvalidated',limitations=draft.limitations,domains=topics,
            relatedDrafts={k:d.prior_ids[k] for k in related if k in d.prior_ids}))
        proposals[ident]=p

    if r['status']!='INSUFFICIENT_EVIDENCE':
        topics=list(supported)
        for t in topics:
            propose([t])
        pair=topics[:2]
        propose(pair)
        propose(pair,'null')
        propose(pair,'negative')
        if len(topics)>2:
            propose(topics[:3])
        if 'market' in topics:
            propose(list(dict.fromkeys(pair+['market'])),condition='market return is below zero')
        if 'event' in topics:
            propose(list(dict.fromkeys(pair+['event'])),condition='a current announcement is available')
    for i,j in combinations(proposals,2):
        a,b=proposals[i],proposals[j]
        relation=compare(a,b)
        if relation=='Parent and child' and len(a.predictors)>len(b.predictors) or relation=='Conditional extension' and a.condition:
            i,j=j,i
        if relation!='Related outcome':
            links.append(dict(left=i,right=j,relation=relation))
    r.update(hypotheses=[v[-1] for v in registry.values()],relations=links,priorDrafts=d.prior_ids)

