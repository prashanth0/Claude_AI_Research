"""Canonical graph embedded in V7 research checkpoints. No graph store or data access."""
from datetime import datetime
from .research_agent import _digest

TYPES=set('issuer instrument sector industry geography currency commodity indicator disclosure financial technical event claim source calculation finding explanation contradiction gap hypothesis validation'.split())
FACTS=set('sector industry geography currency commodity indicator disclosure financial technical event claim'.split())
ANALYTIC={'finding','explanation','contradiction','gap','hypothesis','validation'}
LINKS={
    'supports':(FACTS|{'source','calculation','finding'}, {'finding','explanation','hypothesis'}),
    'contradicts':({'contradiction'}, {'finding','explanation','hypothesis'}),
    'derived_from':(FACTS|{'calculation'},FACTS|{'source','calculation'}),
    'refers_to':(TYPES,{'issuer','instrument','sector','industry','source','hypothesis','validation'}),
    'associated_with':(FACTS|ANALYTIC,FACTS|ANALYTIC|{'instrument','issuer','calculation'}),
    'precedes':(FACTS,FACTS),'follows':(FACTS,FACTS),
    'exposed_to':({'issuer','sector','instrument'},FACTS),
    'revises':(FACTS|{'hypothesis','source'},FACTS|{'hypothesis','source'}),
    'supersedes':(FACTS|{'hypothesis','source'},FACTS|{'hypothesis','source'}),
    'requires_evidence':({'explanation','hypothesis','finding'},{'gap'}),
    'shares_common_source':(TYPES,TYPES),
    'potentially_confounds':(FACTS|{'explanation','calculation'},{'finding','explanation','hypothesis'})}
LIMIT='Fictional. Association only.'
STATUS='SYNTHETIC_ONLY'


def stamp(t):
    value=datetime.fromisoformat(t)
    if value.utcoffset() is None:
        raise ValueError('Timezone required')
    return value


def key(*parts):
    return _digest(parts)[:24]


class Graph:
    def __init__(self,issuer,cutoff):
        self.issuer=issuer
        self.cutoff=cutoff
        self.nodes={}
        self.edges={}
        self.sources={}

    def metadata(self,refs,period,available,version,origin):
        refs=sorted(set(refs))
        if not refs or not period or not origin or type(version)!=int or version<1:
            raise ValueError('Incomplete provenance')
        if not set(refs)<=self.sources.keys():
            raise ValueError('Unresolved reference')
        latest=max((self.sources[r]['available'] for r in refs),key=stamp)
        available=available or latest
        if not stamp(latest)<=stamp(available)<=stamp(self.cutoff):
            raise ValueError('Unavailable evidence')
        return dict(citations=refs,period=period,available=available,version=version,
                    provenance=origin,admission=STATUS,limitations=[LIMIT])

    def node(self,kind,name,label,refs,period,version=1,available=None,origin='V7',**fields):
        if kind not in TYPES or not label or not name:
            raise ValueError('Unknown or incomplete node')
        nid=key(self.issuer,kind,name,version)
        data=dict(id=nid,type=kind,key=name,label=label,fields=fields,
                  **self.metadata(refs,period,available,version,origin))
        if self.nodes.setdefault(nid,data)!=data:
            raise ValueError('Conflicting canonical node')
        return nid

    def source(self,ref,record,period):
        if record.get('admission')!=STATUS or stamp(record['available'])>stamp(self.cutoff):
            raise ValueError('Not admitted')
        row=dict(source=record['source'],available=record['available'],fingerprint=record['fingerprint'],
                 period=period,admission=STATUS)
        if len(row['fingerprint'])!=64 or not row['source'] or self.sources.setdefault(ref,row)!=row:
            raise ValueError('Source collision')
        return self.node('source',ref,ref,[ref],period,origin=row['source'],fingerprint=row['fingerprint'])

    def link(self,left,rel,right,refs=None):
        if left==right or left not in self.nodes or right not in self.nodes or rel not in LINKS:
            raise ValueError('Orphan or invalid relationship')
        a,b=self.nodes[left],self.nodes[right]
        first,second=LINKS[rel]
        if a['type'] not in first or b['type'] not in second:
            raise ValueError('Incompatible edge types')
        times=stamp(a['available']),stamp(b['available'])
        if rel in ('supersedes','revises') and not (a['key']==b['key'] and a['type']==b['type']
                and a['version']==b['version']+1 and times[0]>=times[1]):
            raise ValueError('Invalid lineage')
        if (rel=='precedes' and times[0]>=times[1] or rel=='follows' and times[0]<=times[1]
                or rel=='derived_from' and times[0]<times[1]
                or rel=='supports' and times[0]>times[1]):
            raise ValueError('Invalid temporal direction')
        shared=set(a['citations']) & set(b['citations'])
        if rel=='shares_common_source' and not shared:
            raise ValueError('No common source')
        evidence=refs if refs is not None else sorted(shared or set(a['citations']+b['citations']))
        if rel=='exposed_to':
            schedule=self.nodes.get(key(self.issuer,'disclosure','schedule',1))
            targets={'policy':'macro','FPI':'ownership','US benchmark':'US'}
            if (not schedule or not any(targets.get(item[0],item[0])==b['key'] for item in schedule['fields']['value'])
                    or evidence!=['links/'+self.issuer] or evidence[0] not in self.sources):
                raise ValueError('Missing exposure schedule')
        elif not set(evidence)<=set(a['citations']+b['citations']):
            raise ValueError('Unrelated edge citation')
        eid=key(left,rel,right)
        when=max([a['available'],b['available']]+[self.sources[k]['available'] for k in evidence],key=stamp)
        row=dict(id=eid,left=left,type=rel,right=right,**self.metadata(evidence,
            a['period'] if a['period']==b['period'] else a['period']+' / '+b['period'],
            when,max(a['version'],b['version']),'V7 relationship'))
        if self.edges.setdefault(eid,row)!=row:
            raise ValueError('Edge collision')
        return eid

    def seal(self):
        data=dict(schema='05F.1',issuer=self.issuer,cutoff=self.cutoff,
            sources=dict(sorted(self.sources.items())),nodes=sorted(self.nodes.values(),key=lambda x:x['id']),
            edges=sorted(self.edges.values(),key=lambda x:x['id']))
        return dict(data,fingerprint=_digest(data))


def verify(data):
    """Reconstruct the closed data types. Application replay also checks against the current fixture."""
    try:
        g=Graph(data['issuer'],data['cutoff'])
        for ref,row in data['sources'].items():
            g.source(ref,row,row['period'])
        for row in data['nodes']:
            g.node(row['type'],row['key'],row['label'],row['citations'],row['period'],
                   row['version'],row['available'],row['provenance'],**row['fields'])
        for edge in data['edges']:
            g.link(edge['left'],edge['type'],edge['right'],edge['citations'])
        return g.seal()==data
    except (ValueError,KeyError,TypeError,AttributeError):
        return False
