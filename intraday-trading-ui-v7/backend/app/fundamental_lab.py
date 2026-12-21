"""Versioned synthetic filings and point-in-time projection for the V7 coordinator."""
from dataclasses import dataclass, replace, asdict
from datetime import date, datetime, timedelta
from decimal import Decimal as D, localcontext, ROUND_HALF_EVEN
from calendar import monthrange
import ast
from . import evidence_admission as gate, financial_evidence as fin, technical_lab as lab
from .research_agent import _digest as digest

VERSION = '05C.1'
SCENES = ('Growth','Compression','Divergence','Debt','Investment','Working','Exceptional',
          'Dilution','Concentration','Revision','Conflict','Loss','Deficit','Missing',
          'Mismatch','Unpriced','Bank','NBFC','Insurance','AMC','REIT','Other','Weakness','Discrepancy')
SPECIAL = frozenset(('Bank','NBFC','Insurance','AMC','REIT','Other'))
CUT = lab.DAYS[-1]+timedelta(hours=2)
EARLY = lab.DAYS[24]+timedelta(hours=2)
FLOW = 'sales costs op ebit ebitda depreciation nopat profit owners minority exceptional cfo cfi cff spend dividends buybacks repaid acquired disposed segment segmentProfit other domestic abroad segmentSpend credit purchases related'.split()
STOCK = 'assets equity liabilities debt cash restricted current due receivables inventory payables near shares'.split()


@dataclass(frozen=True)
class Profile:
    issuer: str
    sector: str = 'Industrial'
    fiscal_end: int = 12
    currency: str = 'INR'
    scale: str = 'million'
    standard: str = 'Fictional accrual v1'
    basis: str = 'Consolidated'


@dataclass(frozen=True)
class Filing:
    profile: Profile
    start: date
    end: date
    interval: str
    published: datetime
    available: datetime
    values: dict
    revision: int = 0
    synthetic: bool = True
    auditor: str = 'Fictional review. No assurance.'
    source: str = 'DEMO-GROUP-SUPPLEMENT-05C'

    def identity(self):
        return digest({**asdict(self),'profile':asdict(self.profile),'start':str(self.start),'end':str(self.end),
                       'published':self.published.isoformat(),'available':self.available.isoformat(),
                       'values':{k:str(v) for k,v in self.values.items()}})


def bounds(year,month,length):
    end=date(year,month,monthrange(year,month)[1])
    idx=year*12+month-length
    return date(idx//12,idx%12+1,1),end


def profile(scene):
    if scene not in SCENES:
        raise ValueError('Unknown fictional company')
    issuer={'Growth':'Rise','Weakness':'Fall','Divergence':'Divergence'}.get(scene,'Demo-'+scene)
    return Profile(issuer,scene if scene in SPECIAL else 'Industrial')


def filings(scene):
    p=profile(scene)
    prior_cash=20
    prior_shares=1 if scene=="Growth" else 10
    prior_debt=80
    for i in range(3):
        active=scene if i==2 else ''
        sales=[800,1000,1200][i]
        op=[120,160,204][i]
        profit=[80,100,120][i]
        cfo=[100,130,150][i]
        spend=[40,50,60][i]
        debt=[80,90,100][i]
        equity=[400,500,600][i]
        assets=[800,1000,1200][i]
        shares=1 if scene=="Growth" else 10
        if active=='Compression':
            op=144
        if active=='Divergence':
            cfo,spend=120,20
        if active=='Debt':
            debt=260
        if active=='Investment':
            spend,assets,equity=200,1900,1000
        if active=='Exceptional':
            op,profit=140,150
        if active=='Dilution':
            shares=15
        if active=='Loss':
            profit,op=-20,-40
        if active=='Deficit':
            equity=-50
        seg=sales*(9 if active=='Concentration' else 6)//10
        cash=30+10*i
        cfi=-spend-10+5
        values=dict(sales=sales,costs=sales*6//10,op=op,ebit=op+2,ebitda=op+22,
            depreciation=20,nopat=op*.75,profit=profit,owners=profit,minority=0,
            exceptional=60 if active=='Exceptional' else 0,cfo=cfo,cfi=cfi,cff=cash-prior_cash-cfo-cfi,
            spend=spend,dividends=20,buybacks=0,repaid=10,acquired=10,disposed=5,
            segment=seg,segmentProfit=seg//5,other=sales-seg,domestic=sales*7//10,abroad=sales*3//10,
            segmentSpend=spend//2,credit=sales*8//10,purchases=sales*6//10,related=4,
            assets=assets,equity=equity,liabilities=assets-equity,debt=debt,cash=cash,restricted=5,
            current=600 if active=='Working' else 300+i*50,due=150,
            receivables=240 if active=='Working' else 80+10*i,
            inventory=225 if active=='Working' else 90+10*i,payables=60+i*5,near=debt//2,
            shares=shares,weighted=shares,issued=shares-prior_shares,interest=50 if active=='Debt' else 10,
            eps=profit/shares,drawn=debt-prior_debt+10)
        if active=='Missing':
            for k in ('credit','purchases','ebitda','interest','near','restricted','issued'):
                values.pop(k)
        if active=='Discrepancy':
            values.update(liabilities=601,other=400,minority=10,eps=5,issued=2,cff=10)
        values={k:D(str(v)) for k,v in values.items()}
        year=2022+i
        for quarter in range(1,6):
            annual=quarter==5
            start,end=bounds(year,12 if annual else quarter*3,12 if annual else 3)
            pub=datetime.combine(end,lab.START.timetz())+timedelta(days=21)
            cells=values.copy()
            if not annual:
                for k in FLOW+['eps','interest','drawn','issued']:
                    if k in cells:
                        cells[k]/=4
                cells['cash']=D(prior_cash)+D(cash-prior_cash)*quarter/4
                cells['debt']=D(prior_debt)+D(debt-prior_debt)*quarter/4
                cells['near']=cells['debt']/2
                cells['issued']=D(shares-prior_shares if quarter==1 else 0)
            rec=Filing(p,start,end,'annual' if annual else 'quarter',pub,pub+timedelta(days=1),cells)
            if active=='Mismatch':
                yield replace(rec,profile=replace(p,currency='USD',scale='thousand'),start=start+timedelta(days=1))
                continue
            yield rec
            if active in ('Revision','Conflict') and annual:
                yield replace(rec,values={**cells,'related':D(7)},revision=int(active=='Revision'),
                              published=pub+timedelta(days=32),available=pub+timedelta(days=33))
        prior_cash,prior_shares,prior_debt=cash,shares,debt


def admit(records,p,at):
    if at.utcoffset() is None or p.basis not in ('Standalone','Consolidated') or not 1<=p.fiscal_end<=12:
        raise ValueError('Invalid convention')
    grouped={}
    for f in records:
        if f.available.utcoffset() is None or f.published.utcoffset() is None:
            raise ValueError('Timezone required')
        if f.available>at:
            continue
        size={'quarter':3,'annual':12}.get(f.interval)
        if (not size or f.profile!=p or f.synthetic is not True or f.source!='DEMO-GROUP-SUPPLEMENT-05C'
            or f.revision<0 or (p.fiscal_end-f.end.month)%size
            or bounds(f.end.year,f.end.month,size)!=(f.start,f.end)
            or f.end>=f.published.date() or f.published>f.available
            or any(not isinstance(v,D) or not v.is_finite() for v in f.values.values())):
            raise ValueError('Incompatible period, identity, permission, units or timestamps')
        grouped.setdefault((f.interval,f.end),[]).append(f)
    chosen={}
    for key,versions in grouped.items():
        versions.sort(key=lambda f:f.revision)
        if any(a.revision==b.revision or a.available>=b.available for a,b in zip(versions,versions[1:])):
            raise ValueError('Conflicting observations or unordered revisions')
        chosen[key]=versions[-1]
    return chosen,grouped


# Only developer-defined formulas are traversed. No user expressions or eval.
RULES={
'Growth':{
    **{k+'Growth':f'growth({k},p_{k})' for k in ('sales','op','profit','eps','cfo','segment','receivables','inventory','expenses')},
    'expensesGrowth':'growth(expenses,p_sales-p_op)','acceleration':'salesGrowth-growth(p_sales,b_sales)','cagr':'cagr2(sales,b_sales)',
    'expenseSpread':'expensesGrowth-salesGrowth','receivableSpread':'receivablesGrowth-salesGrowth',
    'inventorySpread':'inventoryGrowth-salesGrowth'},
'Profitability':{
    'gross':'sales-costs','expenses':'sales-op','grossMargin':'pct(gross,sales)',
    'operatingMargin':'pct(op,sales)','netMargin':'pct(profit,sales)','ebitdaMargin':'pct(ebitda,sales)',
    'marginChange':'operatingMargin-pct(p_op,p_sales)','incrementalMargin':'pct(op-p_op,sales-p_sales)',
    'operatingLeverage':'opGrowth/salesGrowth','exceptionalShare':'pct(exceptional,profit)',
    'ownerShare':'pct(owners,profit)'},
'Cash flow':{
    'fcf':'cfo-spend','cashConversion':'cfo/profit','fcfMargin':'pct(fcf,sales)',
    'accrual':'profit-cfo','spendIntensity':'pct(spend,sales)','dividendCover':'fcf/dividends',
    'fcfChange':'fcf-(p_cfo-p_spend)','spendChange':'spend-p_spend','cashChange':'cfo-p_cfo',
    'financingChange':'cff-p_cff'},
'Strength':{
    'freeCash':'cash-restricted','netDebt':'debt-freeCash','debtEquity':'debt/equity',
    'debtAssets':'debt/assets','currentRatio':'current/due','quickRatio':'(freeCash+receivables)/due',
    'interestCover':'ebit/interest','debtEbitda':'debt/ebitda','netDebtEbitda':'netDebt/ebitda',
    'cashCover':'freeCash/near','dueShare':'pct(near,debt)','leverageChange':'debtEquity-p_debt/p_equity'},
'Efficiency':{
    'roe':'pct(owners,avg(equity,p_equity))','roa':'pct(profit,avg(assets,p_assets))',
    'roce':'pct(ebit,avg(assets-due,p_assets-p_due))',
    'invested':'debt+equity-freeCash','priorInvested':'p_debt+p_equity-p_cash+p_restricted',
    'roic':'pct(nopat,avg(invested,priorInvested))','assetTurnover':'sales/avg(assets,p_assets)',
    'spendDepreciation':'spend/depreciation','incrementalReturn':'pct(nopat-p_nopat,invested-priorInvested)',
    'equityMultiplier':'avg(assets,p_assets)/avg(equity,p_equity)',
    'dupont':'pct(owners,sales)*assetTurnover*equityMultiplier'},
'Working capital':{
    'wc':'current-due','owc':'receivables+inventory-payables',
    'wcChange':'wc-(p_current-p_due)','owcChange':'owc-(p_receivables+p_inventory-p_payables)',
    'collectionDays':'avg(receivables,p_receivables)*days/credit',
    'stockDays':'avg(inventory,p_inventory)*days/costs','paymentDays':'avg(payables,p_payables)*days/purchases',
    'cycle':'collectionDays+stockDays-paymentDays','reinvestment':'spend-depreciation+owcChange'},
'Allocation':{
    'segmentMix':'pct(segment,sales)','segmentMargin':'pct(segmentProfit,segment)',
    'segmentConcentration':'max(segment,other)/sales','geoConcentration':'max(domestic,abroad)/sales',
    'segmentCapex':'pct(segmentSpend,spend)','dilution':'growth(shares,p_shares)',
    'distributions':'dividends+buybacks','netAcquisitions':'acquired-disposed','netBorrowing':'drawn-repaid'},
'Valuation':{
    'marketCap':'price*shares','enterprise':'marketCap+netDebt','pe':'price/eps','pb':'marketCap/equity',
    'ps':'marketCap/sales','evEbitda':'enterprise/ebitda','evSales':'enterprise/sales',
    'earningsYield':'pct(owners,marketCap)','fcfYield':'pct(fcf,marketCap)','dividendYield':'pct(dividends,marketCap)'}}
MONEY=set('gross expenses fcf accrual fcfChange spendChange cashChange financingChange freeCash netDebt invested priorInvested wc owc wcChange owcChange reinvestment distributions netAcquisitions netBorrowing marketCap enterprise'.split())


def arithmetic(expr,read):
    def walk(node):
        if isinstance(node,ast.Name):
            return read(node.id)
        if isinstance(node,ast.BinOp):
            left,right=walk(node.left),walk(node.right)
            if isinstance(node.op,ast.Add): return left+right
            if isinstance(node.op,ast.Sub): return left-right
            if isinstance(node.op,ast.Mult): return left*right
            if isinstance(node.op,ast.Div) and right>0: return fin.accounting_operation('ratio',left,right)
            raise ValueError('Nonpositive denominator')
        key=node.func.id
        a,b=map(walk,node.args)
        if key=='max': return max(a,b)
        if key=='avg': return (a+b)/2
        if b<=0: raise ValueError('Nonpositive comparison base')
        if key=='growth': return fin.accounting_operation('growth',a,b)
        if key=='pct': return fin.accounting_operation('margin',a,b)
        if key=='cagr2' and a>0: return ((a/b).sqrt()-1)*100
        raise ValueError('Incompatible comparison')
    return walk(ast.parse(expr,mode='eval').body)


def display(v):
    return format(v.quantize(D('.0001'),rounding=ROUND_HALF_EVEN),'f')

CHECKS={
    'Balance sheet':'assets-liabilities-equity',
    'Cash reconciliation':'cash-p_cash-cfo-cfi-cff',
    'Segment totals':'sales-segment-other',
    'Geography':'sales-domestic-abroad',
    'Profit attribution':'profit-owners-minority',
    'Basic EPS':'eps-owners/weighted',
    'Share reconciliation':'shares-p_shares-issued',
    'Debt movement':'debt-p_debt-drawn+repaid',
    'Investment flows':'cfi+spend+acquired-disposed',
    'EBITDA bridge':'ebitda-ebit-depreciation'}


def reconcile(values,tolerance=D('.005')):
    results=[]
    for name,expr in CHECKS.items():
        residual=None
        try:
            residual=arithmetic(expr,values.__getitem__)
            state=('Matched' if not residual else 'Rounding difference' if abs(residual)<=tolerance else
                   'Accounting inconsistency' if name=='Balance sheet' else 'Unexplained discrepancy')
        except KeyError:
            state='Missing disclosure'
        except ValueError:
            state='Methodology difference'
        results.append(dict(check=name,state=state,formula=expr,
                            difference=display(residual) if residual is not None else None))
    return results


def build(records,p,interval,cutoff,quote=True):
    selected,history=admit(records,p,cutoff)
    ordered=sorted((f for (kind,_),f in selected.items() if kind==interval),key=lambda f:f.end)
    if interval not in ('annual','quarter') or not ordered:
        raise ValueError('No available filing')
    current=ordered[-1]
    if any(a.end+timedelta(days=1)!=b.start for a,b in zip(ordered,ordered[1:])):
        raise ValueError('Discontinuous reporting periods')
    annual=interval=='annual'
    output=dict(version=VERSION,company=asdict(p),interval=interval,period=str(current.end),
                cutoff=cutoff.isoformat(),status='SYNTHETIC_ONLY',auditor=current.auditor,
                statements={},metrics={},checks=[],findings=[],hypotheses=[],bridge=None,
                gaps=['No organic growth split, adjusted earnings, forecast or cost-of-capital evidence.'],
                sources={},trend=[],revisions=[])
    sources=output['sources']
    values,refs={},{}
    for i,f in enumerate(ordered):
        key='A' if annual else 'Q'
        key+=str(i+1)
        sources[key]=dict(id=f.identity(),start=str(f.start),end=str(f.end),source=f.source,
                          published=f.published.isoformat(),available=f.available.isoformat(),revision=f.revision)
        output['trend'].append(dict(period=str(f.end),**{label:str(f.values[field]) if field in f.values else None
            for label,field in [('sales','sales'),('profit','profit'),('cashFlow','cfo')]}))
        offset=len(ordered)-1-i
        for name,value in f.values.items():
            if offset<3 or (offset==4 and not annual):
                alias={0:'',1:'p_',2:'b_',4:'y_'}[offset]+name
                values[alias]=value
                refs[alias]=[key+'/'+name]
            if not offset:
                unit='shares (million)' if name in ('shares','issued','weighted') else p.currency if name=='eps' else p.currency+' '+p.scale
                section=('Balance sheet' if name in STOCK else 'Cash flows' if name in
                    ('cfo','cfi','cff','spend','buybacks','dividends','acquired','disposed','repaid','drawn')
                    else 'Income' if name in ('sales','op','ebit','ebitda','profit','owners','eps','interest','costs','minority','exceptional')
                    else 'Notes')
                output['statements'][name]=dict(value=str(value),unit=unit,section=section,citation=key+'/'+name)
        for old in history[interval,f.end][:-1]:
            output['revisions'].append(dict(period=str(f.end),original=old.identity(),replacement=f.identity(),
                changes={k:[str(v),str(f.values.get(k))] for k,v in old.values.items() if f.values.get(k)!=v}))
    values['days']=D((current.end-current.start).days+1)
    refs['days']=[key+'/dates']
    output['checks']=reconcile(values)
    for check in output['checks']:
        names=[node.id for node in ast.walk(ast.parse(check['formula'],mode='eval')) if isinstance(node,ast.Name)]
        check['citations']=sorted({c for name in names for c in refs.get(name,[])})
    if output['revisions']:
        output['checks'].append(dict(check='Filing version',state='Restatement',difference=None,formula='compare original and revised fields'))
    if any(c['state'] in ('Unexplained discrepancy','Accounting inconsistency') for c in output['checks']):
        output['status']='Review required'
        output['gaps'].append('Resolve reconciliation discrepancies before interpreting this filing.')
        return output
    if p.sector!='Industrial':
        output['status']='Sector review required'
        output['gaps'].append('Industrial metrics withheld. A reviewed '+p.sector+' definition set is required.')
        return output

    if annual and quote and p.issuer.startswith('Demo-') and p==Profile(p.issuer) and cutoff in (EARLY,CUT):
        # Point-in-time invented price for non-technical demo issuers only.
        price=D(125 if cutoff==EARLY else 130)
        sources['P']=dict(id=digest([p.issuer,str(price),str(cutoff)]),available=cutoff.isoformat(),
                          source='Fictional INR close, no actions')
        refs['price']=['P/close']
        values['price']=price
    if annual and quote and p.issuer in lab.SCENES and p.currency=='INR' and p.scale=='million' and p.basis=='Consolidated':
        horizon='early' if cutoff==EARLY else 'full'
        snap=lab.report(p.issuer,'day',horizon)
        asof=datetime.fromisoformat(snap['metadata']['cutoff'])
        register=snap['metadata'].get('capital')
        if register and D(register['shares'])!=current.values['shares']*1000000:
            raise ValueError('Share register mismatch')
        if current.available<=asof<=cutoff and snap['metadata']['instrument']['issuer']==p.issuer:
            if datetime.fromisoformat(snap['chart'][-6]['time'])<current.available:
                raise ValueError('Financial evidence unavailable at window start')
            sources['P']=dict(id=snap['citation'],available=asof.isoformat(),source='05B daily close')
            refs['price']=['P/close']
            values['price']=D(str(snap['chart'][-1]['close']))
            output['bridge']=dict(price=str(values['price']),priceReturn=snap['metrics']['ROC']['value'],
                excess=snap['metrics']['Benchmark excess']['value'],asOf=asof.isoformat(),
                citation=snap['citation'],note='Five completed daily intervals. Co-occurrence cannot establish causality.')
    if 'price' in values:
        output['statements']['price']=dict(value=str(values['price']),unit=p.currency,section='Quote',citation='P/close')
    if 'price' not in values:
        output['gaps'].append('No compatible annual valuation quote. No forward or annualized quarterly valuation.')
    if not annual and len(ordered)>=4:
        for field in ('sales','op','profit','cfo'):
            for j in range(4):
                name='q'+str(j)+'_'+field
                if field not in ordered[-1-j].values:
                    continue
                values[name]=ordered[-1-j].values[field]
                refs[name]=['Q'+str(len(ordered)-j)+'/'+field]
    formulas={k:(group,e) for group,items in RULES.items() for k,e in items.items()
              if annual or (group!='Valuation' and k!='cagr')}
    if annual:
        formulas['priorROA']=('Efficiency','pct(p_profit,avg(p_assets,b_assets))')
    if not annual:
        for field in ('sales','op','profit','eps','cfo'):
            formulas[field+'YoY']=('Growth',f'growth({field},y_{field})')
            if field!='eps':
                formulas[field+'TTM']=('Growth','+'.join(f'q{i}_{field}' for i in range(4)))
    def resolve(name):
        if name in values:
            return values[name]
        if name not in formulas:
            raise ValueError('Missing '+name)
        group,expr=formulas[name]
        used=set()
        def read(k):
            number=resolve(k)
            used.update(refs[k])
            return number
        if name in ('roe','dupont','equityMultiplier') and min(read('equity'),read('p_equity'))<=0:
            raise ValueError('Nonpositive equity')
        if name in ('roic','incrementalReturn') and min(read('invested'),read('priorInvested'))<=0:
            raise ValueError('Nonpositive invested capital')
        if name in ('pe','earningsYield') and read('owners')<=0:
            raise ValueError('Nonpositive earnings')
        v=arithmetic(expr,read)
        refs[name]=sorted(used)
        values[name]=v
        unit=('pp' if name.endswith('Spread') or name in ('marginChange','acceleration') else
              '%' if expr.startswith(('pct(','growth(','cagr2(')) else
              p.currency+' '+p.scale if name in MONEY or name.endswith('TTM') else
              'days' if name.endswith('Days') or name=='cycle' else '×')
        output['metrics'][name]=dict(value=display(v),unit=unit,group=group,formula=expr,
            citations=refs[name],available=max(sources[c.split('/')[0]]['available'] for c in used))
        return v
    for name in formulas:
        try:
            resolve(name)
        except ValueError as exc:
            output['gaps'].append(name+' · '+str(exc))

    def note(text,fields,counter,alternative,missing):
        metrics=output['metrics']
        if not all(k in metrics for k in fields):
            return
        cites=sorted({c for k in fields for c in refs[k]})
        output['findings'].append(dict(observation=text,kind='Descriptive relationship',period=str(current.end),
            support={k:metrics[k]['value'] for k in fields},contradiction=counter,alternative=alternative,
            missing=missing,limitations='Fictional comparison. No causal, solvency or misconduct conclusion.',
            validation='Check subsequent comparable filings and reconcile the underlying notes.',
            available=max(metrics[k]['available'] for k in fields),citations=cites))
    def positive(*keys):
        return all(values.get(k,D(0))>0 for k in keys)
    if positive('profitGrowth','salesGrowth'):
        note('Revenue and reported earnings grew.', ['salesGrowth','profitGrowth'],
             'Persistence is untested.','Acquisition scope or price changes','Like-for-like sales')
    if positive('salesGrowth') and values.get('marginChange',0)<0:
        note('Sales rose while operating margin narrowed.', ['salesGrowth','marginChange'],
             'Lower margin despite sales growth','Product mix or input inflation','Unit costs')
    if positive('profitGrowth') and values.get('cashChange',0)<0:
        note('Earnings rose while operating cash flow fell.', ['profitGrowth','cashChange','cashConversion'],
             'Weaker operating cash generation','Collection timing or supplier payments','Cash-flow bridge')
    if positive('fcfChange') and values.get('spendChange',0)<0 and values.get('cashChange',0)<=0:
        note('Lower capital spending more than offset the operating cash decline.', ['fcfChange','spendChange','cashChange'],
             'Operating cash did not improve','Delayed project payments','Project milestones')
    if positive('leverageChange','profitGrowth'):
        note('Leverage increased alongside earnings.', ['leverageChange','profitGrowth','interestCover'],
             'Higher debt relative to equity','Refinancing or investment cycle','Covenants and maturity ladder')
    if positive('receivableSpread','inventorySpread'):
        note('Receivables and inventory outgrew sales.', ['receivableSpread','inventorySpread','owcChange'],
             'More funds tied up','Seasonal stock build','Receivables ageing')
    if positive('exceptionalShare','profitGrowth') and values.get('opGrowth',0)<0:
        note('An exceptional item accompanies profit growth.', ['exceptionalShare','profitGrowth','opGrowth'],
             'Operating profit fell','Timing of a disposal','Recurring tax and item definitions')
    if values.get('segmentConcentration',0)>=D('.8'):
        note('One segment accounts for most sales.', ['segmentConcentration','segmentMix'],
             'No evidence of customer diversification','Segment regrouping','Customer mix')
    if positive('inventorySpread') and values.get('acceleration',0)<0:
        note('Inventory outgrew sales during slowing revenue growth.', ['inventorySpread','acceleration'],
             'More stock per unit of sales','Advance purchases','Inventory ageing and commitments')
    if positive('dilution'):
        note('Outstanding shares increased.', ['dilution','profitGrowth','epsGrowth'],
             'Per-share growth can differ from profit growth','Equity issuance','Issue dates and terms')
    if annual and positive('spendChange') and 'roa' in values and 'priorROA' in values:
        if values['roa']<values['priorROA']:
            note('Asset returns declined as capital spending rose.', ['roa','spendChange','priorROA'],
                 'Investment rose before returns improved','Long project ramp-up','Commissioning dates')
    if output['bridge'] and 'profitGrowth' in values:
        bridge=output['bridge']
        direction='rose' if bridge['priceReturn']>0 else 'fell' if bridge['priceReturn']<0 else 'was flat'
        note('Price '+direction+' after the filing became available.', ['marketCap','profitGrowth','cfoGrowth'],
             'Different horizons prevent attribution.','Benchmark or industry changes','Matched event windows')
        if bridge['excess']>0 and values.get('cashChange',0)<0:
            note('Relative strength coincided with declining operating cash flow.',
                 ['marketCap','cashChange','cashConversion'],'Cash weakness despite relative strength',
                 'Sector rotation','Independent sector return series')
    for finding in output['findings']:
        text=finding['observation']
        output['hypotheses'].append(dict(id=digest([asdict(p),interval,text]),scope=p.issuer,horizon=interval,
            question='Does this relationship recur in independent periods?',relationship=text,
            observations=finding['support'],required=finding['missing'],alternative=finding['alternative'],
            confounders=['Seasonality','Changes in reporting scope'],falsification='No recurrence after matching comparable periods',
            validation='Predefine a holdout and compare period-aligned observations with uncertainty intervals.',
            citations=finding['citations'],status='Unvalidated'))
    return output


def lookup(identifier):
    prefix,scene,interval,horizon=identifier.split('_')
    if prefix!='FUND' or interval not in ('annual','quarter') or horizon not in ('early','full'):
        raise ValueError('Invalid selection')
    p=profile(scene)
    permission=gate.Permission(kind='SYNTHETIC',basis='Fictional filings',issuer='V7',use=('synthetic_demo',),
        restrictions=('NO_MARKET_CLAIM',),decision='APPROVED',granted_on=date(2026,12,15))
    if gate.permission_state(permission,True,date.today())!='SCOPED':
        raise ValueError('Permission')
    cutoff=EARLY if horizon=='early' else CUT
    with localcontext() as ctx:
        ctx.prec=48
        try:
            result=build(filings(scene),p,interval,cutoff,scene!='Unpriced')
        except ValueError as exc:
            if scene not in ('Conflict','Mismatch'):
                raise
            result=dict(version=VERSION,company=asdict(p),status='Rejected',interval=interval,
                period='Unavailable',cutoff=cutoff.isoformat(),gaps=[str(exc)],statements={},metrics={},
                sources={},findings=[],checks=[],hypotheses=[],revisions=[],bridge=None,trend=[])
    return dict(result,selection=identifier,fingerprint=digest(result))


def verify(snapshot):
    try:
        return digest(snapshot)==digest(lookup(snapshot['selection']))
    except (ValueError,KeyError,TypeError):
        return False


def revenue_pilot(observation,document_sha256):
    """Local read-only rehearsal against an already admitted synthetic source only."""
    from pathlib import Path
    from hashlib import sha256
    source=Path(__file__).parent/'evidence/fictional2025.txt'
    if sha256(source.read_bytes()).hexdigest()!=document_sha256:
        raise ValueError('Source digest')
    admitted=fin.financial_registry().evaluate()
    row=next((r for o in admitted if o.decision.status=='SYNTHETIC_ONLY'
              and o.decision.evidence_id=='DEMO-FY-2025' for r in o.values if r.metric=='revenue'),None)
    if not row or row.document_sha256!=document_sha256:
        raise ValueError('Admission failed')
    item=fin.Reported.model_validate(observation)
    line=f'Page {item.page} | {item.section} | Revenue from operations | {item.reported} | {item.currency} | {item.unit} | {item.definition}'
    if (item.metric!='revenue' or item.normalize()!=row.value or item.page!=row.page
            or line not in source.read_text(encoding='utf8').splitlines()):
        raise ValueError('Transcription mismatch')
    return {'mode':'SYNTHETIC_ONLY','citation':row.citation,'value':str(row.value),'sha256':document_sha256}

