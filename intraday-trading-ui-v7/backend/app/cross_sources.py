"""Point-in-time projection of the closed V7 laboratory records."""
from dataclasses import replace,asdict
from datetime import datetime,timedelta
from decimal import Decimal
from . import external_lab as external, event_lab as events, fundamental_lab as finance, technical_lab as tech
from .cross_graph import Graph, STATUS, stamp, _digest

# Each case binds a reviewed external selection and optionally a compatible 05D scenario.
CASES={'Cash':('Leadership','Capex'),'Decline':('Disinflation','Debt'),'Resources':('Divergence','Expansion'),
       'Quiet':('Quiet','Regulation'),'Shock':('Shock','Correction'),'Policy':('Overlap','Overlap'),
       'Overnight':('Overnight','Growth'),'Reports':('Divergence','Conflict'),
       'Restatement':('Divergence','Growth'),'Revision':('Revision','Delayed'),
       'Membership':('Reclass','Delayed'),'Missing':('Missing',None),'Unknown':('Quiet',None),
       'Repeated':('Divergence','Syndicated'),'Future':('Divergence','Future'),
       'Invalid':('Divergence','Invalid'),'Withdrawal':('Divergence','Retraction'),
       'Guidance':('Divergence','Guidance'),'Conflict':('Conflict','Conflict'),
       'Split':('Divergence','Split'),'Ownership':('Divergence','Growth'),
       'Sector':('Stronger','Debt'),'Null':('NoExposure','Regulation')}
CUTS={'prior':events.ev.at('01-21','11:00'),'initial':events.ev.at('02-03','11:00'),**external.ex.CUTS}
ASSETS={s:replace(tech.VENUE,issuer=s) for s in ('Rise','Fall','Divergence','Flat')}


def filings(scene,case):
    rows=list(finance.filings(scene))
    if case=='Restatement':
        # Separate fictional amendment. Do not mutate the 05C source.
        old=rows[-1]
        values=dict(old.values,profit=Decimal(80),owners=Decimal(80),eps=Decimal(80)/old.values['weighted'])
        rows.append(replace(old,values=values,revision=1,published=events.ev.at('03-10','08:00'),
                            available=events.ev.at('03-11','08:00')))
    return rows


def compatible(asset,issuer,statement=None,event=None):
    if issuer not in ASSETS or asset!=ASSETS[issuer]:
        raise ValueError('Instrument, exchange, country, currency, schedule or basis mismatch')
    if statement and (statement.profile!=finance.Profile(issuer) or statement.interval!='annual'
                      or statement.end.month!=12 or statement.synthetic is not True):
        raise ValueError('Incompatible financial period or issuer')
    if event and (event.issuer!=issuer or event.instrument!=asset.exchange+'/'+issuer or not event.synthetic):
        raise ValueError('Incompatible instrument or event issuer')


class Dossier:
    def __init__(self,case,n,cut):
        external.ex.scope()
        if case not in CASES or n not in (3,5) or cut not in CUTS:
            raise ValueError('Unknown research scope')
        self.case,self.n,self.cut,self.at=case,n,cut,CUTS[cut]
        self.scene,self.event=CASES[case]
        self.issuer=external.ex.CASES[self.scene]
        self.asset=ASSETS[self.issuer]
        self.g=Graph(self.issuer,self.at.isoformat())
        self.values={}
        self.nodes={}
        self.issues=[]
        self.accounts=[]
        self.origins={}
        self.readiness={}
        self.prior_ids={}
        self.period=f'{n} sessions through {self.at.date()}'
        identity='identity/'+self.issuer
        self.document(identity,asdict(self.asset),tech.START,'05B instrument definition','Lab-120-v1')
        self.company=self.g.node('issuer',self.issuer,self.issuer,[identity],'Lab-120-v1')
        self.instrument=self.g.node('instrument',self.issuer,'XDEMO/'+self.issuer,[identity],'Lab-120-v1')
        self.g.link(self.instrument,'refers_to',self.company)
        self.event_rows=[]
        self.event_report=None
        self.block_price=False

    def document(self,ref,payload,at,source,period,origin=None):
        if ref in self.origins and self.origins[ref]!=(origin or ref):
            raise ValueError('Source lineage changed')
        doc=self.g.source(ref,dict(source=source,available=at.isoformat(),
                          fingerprint=_digest(payload),admission=STATUS),period)
        self.origins[ref]=origin or ref
        return doc

    def fact(self,kind,key,label,value,refs,period=None,version=1,target=None):
        node=self.g.node(kind,key,label,refs,period or self.period,version,origin='V7 lab',value=value)
        for ref in refs:
            from .cross_graph import key as identity
            self.g.link(node,'derived_from',identity(self.issuer,'source',ref,1))
        if target:
            self.g.link(node,'refers_to',target)
        self.nodes[key]=node
        self.values[key]=value
        return node

    def events(self):
        if not self.event:
            self.readiness['events']='Unavailable'
            return
        raw=list(events.ev.fixtures(self.event))
        try:
            history,latest,duplicates=events.ev.admit(raw,self.issuer,self.at)
            for row in history:
                compatible(self.asset,self.issuer,event=row)
        except ValueError:
            self.issues.append('Rejected issuer or instrument identity')
            self.readiness['events']='Rejected'
            return
        self.event_rows=history
        self.readiness['events']='Ready' if history else 'Unavailable'
        if not history:
            return
        prior={}
        for r in history:
            data=r.evidence()
            ref=data['citation']
            self.document(ref,data,r.available,r.source or 'Unverified fictional source',str(r.occurred.date()),r.origin)
            name='event/'+r.document
            node=self.fact('claim' if r.category=='News' else 'event',name,r.headline,
                dict(status=r.status,amount=r.amount,role=r.role,origin=r.origin,effective=data['effective'],
                     exDate=data['ex_date'],active=r in latest and r.status!='Retracted'),
                [ref],str(r.occurred.date()),r.version,self.company)
            if r.document in prior:
                for rel in ('revises','supersedes'):
                    self.g.link(node,rel,prior[r.document])
            prior[r.document]=node
        # 05D has separate symmetric event windows. Never substitute its
        # reaction measurement for the selected trailing session return.
        event_window=5 if self.n==5 else 2
        report=events.project(raw,self.issuer,self.at,event_window)
        self.values['eventWindowBarsEachSide']=event_window
        if self.n!=event_window:
            self.issues.append('Event drafts use 2 bars each side. Research horizon remains 3 sessions.')
        self.issues.extend(report['conflicts'])
        self.accounts=report['independent']
        self.values['duplicates']=duplicates
        self.values['currentEvent']=report['observations']
        self.values['eventHistory']=report['history']
        self.prior_ids['event']=[h['id'] for h in report['hypotheses']]
        self.event_report=report
        if any(r.category=='Corporate action' and (not r.ex_date or r.ex_date<=self.at.date()) for r in latest):
            self.block_price=True
            self.issues.append('Action adjustment unresolved')
        for r in history:
            if r.role!='Original':
                self.g.link(prior[r.document],'refers_to',self.document_id(r.origin+'/v1'))

    def document_id(self,ref):
        from .cross_graph import key
        return key(self.issuer,'source',ref,1)

    def event_context(self):
        report=self.event_report
        if not report or not self.accounts:
            return
        # Resolve cell references against their actual publication vintage. Never
        # substitute a later statement into a release-time comparison.
        name='event/'+self.event_rows[0].document
        focus=self.nodes[name]
        origin=self.g.nodes[focus]['citations']
        fin=report['financial']
        if fin:
            mapped=[]
            for ref in fin['citations']:
                cell=report['catalog'][ref]
                filing=f"filing/{cell['end'][:4]}v{cell['revision']+1}"
                doc=self.g.sources.get(filing)
                if not doc or doc['fingerprint']!=_digest(cell['id']) or doc['available']!=cell['available']:
                    raise ValueError('Event statement vintage mismatch')
                mapped.append(filing)
            payload=dict(fin,fields=fin['citations'],citations=sorted(set(origin+mapped)))
            self.fact('calculation','eventRelationship',fin['label']+' at original comparison',payload,
                      payload['citations'],fin['period'])
            self.g.link(focus,'associated_with',self.nodes['eventRelationship'])
        data=report['technical'].get('minute',{})
        if not data.get('complete') or self.block_price:
            return
        for ref in data['citations']:
            record=report['catalog'][ref]
            if (record['frame']!='minute' or record['issuer'] not in (self.issuer,'Benchmark','Sector')
                    or record['currency']!=self.asset.currency or record['treatment']!='raw/no actions'):
                raise ValueError('Incompatible event reaction')
            self.origins[ref]='bars/'+record['issuer']
            self.g.source(ref,dict(record,admission=STATUS),record['fromTime']+' to '+record['available'])
        summary={k:data[k] for k in ('first','beforePct','afterPct','volumeRatio','excessPP')}
        summary['minutesEachSide']=report['window']
        self.fact('calculation','eventReaction','Minute comparison around release',summary,
                  origin+data['citations'],report['anchor'])
        self.g.link(focus,'associated_with',self.nodes['eventReaction'])

    def technical(self):
        if self.block_price or self.case=='Invalid':
            self.readiness['technical']='Withheld'
            return
        rows=tech.aggregate(tech.series(self.issuer,self.at),'day')[-self.n-1:]
        if len(rows)!=self.n+1 or any(b.frame!='day' or b.asset!=self.asset or b.available>self.at
                or b.end>self.at or b.treatment!='raw/no actions' for b in rows):
            raise ValueError('Incomplete or incompatible observations')
        ref='bars/'+self.issuer
        values=[dict(time=r.end.isoformat(),close=str(r.c),volume=r.v) for r in rows]
        self.document(ref,values,rows[-1].available,'05B completed bars',self.period)
        self.fact('technical','closes','Daily prices and volumes',values,[ref],target=self.instrument)
        self.fact('calculation','return','Close change %',external.ex.num(external.ex.compound(
            tech.returns([r.c for r in rows]))),[ref])
        self.fact('calculation','volume','Volume change in shares',rows[-1].v-rows[0].v,[ref])
        for name in ('return','volume'):
            self.g.link(self.nodes[name],'derived_from',self.nodes['closes'])
        self.g.link(self.nodes['return'],'shares_common_source',self.nodes['volume'])
        self.readiness['technical']='Ready'
        if self.cut=='full':
            self.prior_ids['technical']=[h['id'] for h in tech.report(self.issuer,'day','full')['hypotheses']]
        for r in self.event_rows:
            event=self.nodes['event/'+r.document]
            if r.available<rows[-1].end and self.g.nodes[event]['available']<rows[-1].end.isoformat():
                self.g.link(event,'precedes',self.nodes['closes'])
                self.g.link(self.nodes['closes'],'follows',event)

    def financial(self):
        scene=events.FINANCE.get(self.issuer)
        if not scene or self.case in ('Unknown','Invalid'):
            self.readiness['financial']='Unavailable'
            return
        rows=filings(scene,self.case)
        profile=finance.profile(scene)
        current,history=finance.admit(rows,profile,self.at)
        refs=[]
        for (kind,end),versions in sorted(history.items()):
            if kind!='annual':
                continue
            previous=None
            for f in versions:
                compatible(self.asset,self.issuer,statement=f)
                ref=f'filing/{end.year}v{f.revision+1}'
                self.document(ref,f.identity(),f.available,f.source,str(end),'annual/'+str(end.year))
                v={k:str(f.values[k]) for k in ('profit','sales','cfo','cash','restricted','shares','debt')}
                node=self.fact('financial','FY'+str(end.year),'Consolidated INR million and million shares',v,
                               [ref],str(end),f.revision+1,self.company)
                if previous:
                    for rel in ('revises','supersedes'):
                        self.g.link(node,rel,previous)
                previous=node
            refs.append(ref)
        annual=finance.build(rows,profile,'annual',self.at,quote=False)
        if annual['status']!='SYNTHETIC_ONLY':
            raise ValueError('Financial consistency gate')
        if 'FY2024' not in self.values:
            self.readiness['financial']='Partial'
            self.issues.append('FY2024 unavailable at cutoff')
            return
        for k in ('profitGrowth','salesGrowth','cagr','cfoGrowth','freeCash','debtEquity'):
            provenance=refs if k=='cagr' else refs[-2:] if k.endswith('Growth') else refs[-1:]
            self.fact('calculation',k,k,annual['metrics'][k]['value'],provenance,annual['period'])
        self.g.link(self.nodes['salesGrowth'],'shares_common_source',self.nodes['cagr'])
        self.prior_ids['financial']=[h['id'] for h in annual['hypotheses']]
        self.readiness['financial']='Ready'

    def external(self):
        if self.cut not in ('early','full') or self.case in ('Unknown','Invalid') or self.block_price:
            self.readiness['external']='Unavailable'
            return
        x=external.lookup(f'EXT_{self.scene}_{self.n}_{self.cut}')
        if (x['issuer']!=self.issuer or x['context']['instrument']!='XDEMO/'+self.issuer
                or x['cutoff']!=self.at.isoformat() or x['classification']!=STATUS
                or x['context']['lastClose']!=self.values['closes'][-1]['close']):
            raise ValueError('Incompatible external evidence')
        self.readiness.update(x['readiness'])
        self.issues.extend(x['missing'])
        self.issues.extend(c for c in x['conflicts'] if ' · ' in c or 'revised' in c or 'Conflicting' in c)
        self.prior_ids['external']=[h['id'] for h in x['hypotheses']]
        def cite(ref):
            if ref not in self.g.sources:
                row=x['catalog'][ref]
                if row['admission']!=STATUS:
                    raise ValueError('Wrong scope')
                self.document(ref,row,stamp(row['available']),row['source'],self.period)
        sector=x['panels'].get('sector')
        if sector:
            for symbol in {s for group in sector['members'] for s in group}:
                if symbol not in ASSETS:
                    raise ValueError('Unrecognized constituent')
            for i,group in enumerate(sector['members']):
                if self.issuer not in group:
                    raise ValueError('Missing membership')
                if 'FY2024' in self.values:
                    schedule=x['catalog']['sector/roster']['rows']
                    terms=[p for p in schedule if p['available'][:10]<=x['dates'][i]][-1]['value'][self.issuer]
                    if Decimal(terms[2])!=Decimal(self.values['FY2024']['shares']):
                        raise ValueError('Incompatible share count')
            refs=['sector/roster',*sorted({f'price/{s}' for names in sector['members'] for s in names})]
            for ref in refs+['price/Benchmark']:
                cite(ref)
            self.origins['price/'+self.issuer]='bars/'+self.issuer
            self.fact('sector','sector',sector['name'],{k:sector[k] for k in ('equalPct','leadership','members')},refs)
            self.fact('industry','industry',sector['industry'],sector['industryPct'],refs)
            self.fact('calculation','market','Market benchmark %',sector['marketPct'],['price/Benchmark'])
            # Explicit all-roster comparison, distinct from the independent 05B benchmark path.
            universe=sorted({s for row in x['catalog']['sector/roster']['rows'] for s in row['value']})
            all_refs=['sector/roster']+['price/'+s for s in universe]
            for ref in all_refs:
                cite(ref)
            self.fact('calculation','universe','All-member comparison universe',universe,all_refs)
            self.g.link(self.nodes['sector'],'shares_common_source',self.nodes['universe'])
            self.g.link(self.nodes['sector'],'shares_common_source',self.nodes['industry'])
            self.g.link(self.instrument,'refers_to',self.nodes['sector'])
        for ref,kind,name in [('macro/inflation','indicator','inflation'),('macro/policy','indicator','policy'),
                             ('sector/roster','sector','roster'),('holders/'+self.issuer,'disclosure','ownership')]:
            if ref not in x['catalog']:
                continue
            previous={}
            for row in x['catalog'][ref]['rows']:
                version=row['revision']
                period=row['period'][:10]
                single=f'{name}/{period}v{version}'
                self.document(single,row,stamp(row['available']),row['source'],period,ref)
                nid=self.fact(kind,name+'/'+period,name,row['value'],[single],period,version)
                if period in previous:
                    for rel in ('revises','supersedes'):
                        self.g.link(nid,rel,previous[period])
                previous[period]=nid
        for area,kind,name,refs,fields in [
            ('institutional','disclosure','flows',['flows/FPI','flows/DII'],['FPI','DII']),
            ('institutional','disclosure','ownership',['holders/'+self.issuer],['changePP','institutionalPct']),
            ('macro','indicator','macro',['macro/policy','macro/inflation'],['policyChangeBP','inflationChangePP']),
            ('global','geography','US',['global/US','fixing/US'],['lastForeignPct','nextDomesticPct','localPct','commonINRPct']),
            ('currency','currency','USD',['fx/USDINR'],['returnPct','stockUSDPct']),
            ('commodity','commodity','Crude',['commodity/Crude'],['returnPct','divergent'])]:
            if not all(k in x['catalog'] for k in refs):
                continue
            part=x['panels'][area]
            if name=='ownership' and 'changePP' not in part:
                continue
            if name in ('US','Crude'):
                part=part[name]
            if name in ('US','USD','Crude'):
                refs=refs+['bars/'+self.issuer]
            if name=='Crude' and 'fx/USDINR' in x['catalog']:
                refs+=['fx/USDINR']
            for k in refs:
                cite(k)
            self.fact(kind,name,name,{k:part[k] for k in fields if k in part},refs)
        if 'flows' in self.nodes:
            self.fact('calculation','rolling','FPI rolling net',self.values['flows']['FPI']['lastThree'],['flows/FPI'])
            self.g.link(self.nodes['flows'],'shares_common_source',self.nodes['rolling'])
        for relation in x['exposures']:
            dst={'policy':'macro','US benchmark':'US','FPI':'ownership'}.get(relation['target'],relation['target'])
            if dst not in self.nodes or relation['entity']!=self.issuer or relation['contradictions']:
                continue
            ref='links/'+self.issuer
            cite(ref)
            if 'schedule' not in self.nodes:
                self.fact('disclosure','schedule','Exposure schedule',
                    [list(v) for v in x['catalog'][ref]['rows']],[ref],target=self.company)
            self.g.link(self.nodes['schedule'],'associated_with',self.nodes[dst])
            self.g.link(self.company,'exposed_to',self.nodes[dst],[ref])
        for f in x['findings']:
            if f['kind'] in ('commodity','currency'):
                for ref in f['citations']:
                    cite(ref)
                self.fact('calculation',f['kind']+'Context',f['text'],f['calculations'],f['citations'])

    def build(self):
        compatible(self.asset,self.issuer)
        self.events()
        self.technical()
        self.financial()
        self.event_context()
        self.external()
        return self
