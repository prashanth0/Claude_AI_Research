"""Independent slices of the external Domain projection, joined on explicit close times."""
from datetime import datetime, timedelta, timezone
from statistics import pstdev
from .external_evidence import Point, DAYS, START, changes, compound, corr, num


def series(e,key,entity,values,unit,method,currency='none',country='IN',times=None):
    dates=e.days if times is None else times
    if len(values)!=len(dates) or len(set(dates))!=len(dates):
        raise ValueError('Incomplete series')
    points=[Point(key,entity,t,t,t,v,unit,method,currency,country=country) for t,v in zip(dates,values)]
    selected=e.read(points)
    if [p.period for p in selected]!=dates:
        raise ValueError('Misaligned observations')
    return [p.value for p in selected]


def ownership(total,groups):
    if total<=0 or min(groups.values())<0 or sum(groups.values())!=total:
        raise ValueError('Invalid ownership denominator or overlapping holders')
    return {k:100*v/total for k,v in groups.items()}


def institutional(e):
    # FII is an alias for FPI. Mutual funds are nested inside DII.
    out={}
    for category in ('FPI','DII'):
        values=[]
        for t in e.days[1:]:
            net=(DAYS.index(t)-9)*2
            if category=='DII':
                net=3
            elif e.scene=='Outflow':
                net=-10
            values.append(dict(buy=30+net,sell=30))
        rows=series(e,'flows/'+category,'IN aggregate',values,'INR million','Gross market totals','INR',times=e.days[1:])
        net=[r['buy']-r['sell'] for r in rows]
        run=0
        for x in reversed(net):
            if x*net[-1]<=0:
                break
            run+=1
        out[category]=dict(grossBuy=sum(r['buy'] for r in rows),grossSell=sum(r['sell'] for r in rows),
            dailyNet=net,net=sum(net),lastThree=sum(net[-3:]),sameSignSessions=run)
    out['scope']='Market totals only. FII included in FPI. Mutual funds included in DII.'
    if e.scene in ('MarketOnly','Attribution'):
        e.gaps.append('No issuer holdings or trades disclosed')
        if e.scene=='Attribution':
            e.conflicts.append('Market-wide flow cannot establish issuer purchases')
        return out
    total={'Rise':1000000,'Divergence':10000000,'Fall':10000000,'Flat':2000000}[e.issuer]
    previous=total//2 if e.scene=='Quiet' else total
    if e.scene=='Zero':
        total=0
    increase=e.scene not in ('Divergence','Outflow')
    def snapshot(size,foreign):
        return dict(total=size,FPI=size*foreign//100,DII=size//5,promoter=size//2,
                    publicOther=size*(30-foreign)//100,mutualFunds=size//10)
    times=[START,DAYS[8]]
    disclosure=[Point('holders/'+e.issuer,e.issuer,t,t+timedelta(hours=1),t+timedelta(hours=2),
                row,'shares','Disjoint owner buckets with nested funds',frequency='snapshot')
                for t,row in zip(times,[snapshot(previous,10),snapshot(total,12 if increase else 8)])]
    if e.scene=='Overlap':
        from dataclasses import replace
        disclosure[-1]=replace(disclosure[-1],published=DAYS[13].replace(hour=8),
                                available=DAYS[13].replace(hour=8,minute=30))
    current=e.read(disclosure)
    if len(current)!=2:
        e.gaps.append('Second ownership snapshot pending')
        return out
    prior,now=[p.value for p in current]
    def fractions(row):
        if not 0<=row['mutualFunds']<=row['DII']:
            raise ValueError('Fund subset invalid')
        return ownership(row['total'],{k:row[k] for k in ('FPI','DII','promoter','publicOther')})
    a,b=fractions(prior),fractions(now)
    out.update(ownershipPct={k:num(v) for k,v in b.items()},changePP={k:num(b[k]-a[k]) for k in b},
        institutionalPct=num(b['FPI']+b['DII']),publicPct=num(100-b['promoter']),
        mutualFundPct=num(100*now['mutualFunds']/total),bucketHHI=num(sum((v/100)**2 for v in b.values())),
        fpiAdjustedShares=now['FPI']-prior['FPI']*total//previous,
        effective=str(current[-1].period.date()),available=current[-1].available.isoformat())
    # Repeated disclosure of the same transaction has one stable venue trade ID.
    tickets=[dict(id='T1',kind='bulk',shares=120),dict(id='T1',kind='bulk',shares=120),
             dict(id='T2',kind='block',shares=80)]
    trades={}
    for transaction in tickets:
        if trades.setdefault(transaction['id'],transaction)!=transaction:
            raise ValueError('Conflicting trade')
    e.cite('transactions/'+e.issuer,tickets,DAYS[8],'Fictional exchange',issuer=e.issuer,
           method='Deduplicate trade IDs. Exclude from aggregate flows.',unit='shares')
    out['disclosedTradeShares']=sum(x['shares'] for x in trades.values())
    return out


# Fictional calendars. Offset change is explicit for US close after 9 March.
MARKETS={'US':('USD',16,-5),'Europe':('EUR',17,1),'Asia':('JPY',15,9),'World':('USD',20,0)}
INDICES=[100,99,101,98,102,105,103,101,104,100,102,104,103,100,98,96]


def close_time(code,day):
    _,hour,offset=MARKETS[code]
    if code=='US' and day.month==3 and day.day>=9:
        offset=-4
    return datetime(day.year,day.month,day.day,hour,tzinfo=timezone(timedelta(hours=offset)))


def fx_level(i,ccy,scene):
    if ccy=='USD':
        return 90-i if scene=='Stronger' else 70+i
    return {'EUR':91+i/2,'JPY':.55+i/100}[ccy]


def convert(asset,fx):
    if len(asset)!=len(fx) or [t for t,_ in asset]!=[t for t,_ in fx]:
        raise ValueError('Currency timestamps differ')
    if any(rate<=0 for _,rate in fx):
        raise ValueError('Invalid quote')
    return [v*r for (_,v),(_,r) in zip(asset,fx)]


def international(e):
    bars=e.bars(e.issuer)
    domestic=changes([b.c for b in bars])
    result={'India':dict(currency='INR',localPct=num(compound(domestic)),
                         lastClose=bars[-1].end.isoformat(),instrument=e.issuer)}
    for code,(ccy,_,_) in MARKETS.items():
        # Pair each domestic session with the latest fully closed foreign session before the open.
        slots=[(i,close_time(code,day.date())) for i,day in enumerate(DAYS)
               if not (code=='US' and e.scene=='Holiday' and day.date().isoformat()=='2025-03-12')]
        aligned=[max((i,t) for i,t in slots if t<=bar.start) for bar in bars]
        if len(set(aligned))!=len(aligned):
            e.gaps.append(code+' holiday. Repeated close excluded.')
            continue
        times=[t for i,t in aligned]
        if e.scene=='SessionError' and code=='US':
            times[-1]=bars[-1].end
        if any(t>row.start or t>e.at for row,t in zip(bars,times)):
            raise ValueError('Incompatible international session')
        levels=[INDICES[i] if code=='US' else 100+i*(1 if code=='Asia' else -.5)+i%3 for i,t in aligned]
        if e.scene=='Overnight' and code=='US':
            levels=[90 if i==14 else value for (i,_),value in zip(aligned,levels)]
        vals=series(e,'global/'+code,code,levels,'index points','Local close',ccy,code,times)
        fx=series(e,'fixing/'+code,ccy+'INR',[fx_level(i,ccy,e.scene) for i,t in aligned],
                  'INR per '+ccy,'Synchronous close fixing','INR',code,times)
        common=convert(list(zip(times,vals)),list(zip(times,fx)))
        local=changes(vals)
        converted=changes(common)
        result[code]=dict(currency=ccy,localPct=num(compound(local)),commonINRPct=num(compound(converted)),
            domesticExcessPP=num(compound(domestic)-compound(converted)),
            pairedCorrelation=num(corr(local,domestic)),lagOneCorrelation=num(corr(local[:-1],domestic[1:])),
            lastForeignPct=num(100*local[-1]),nextDomesticPct=num(100*domestic[-1]),
            overnightGapPct=num(100*(bars[-1].o/bars[-2].c-1)),
            divergent=local[-1]*domestic[-1]<0,lastClose=times[-1].isoformat(),
            pairs=[[t.isoformat(),bar.start.isoformat()] for t,bar in zip(times,bars)])
    return result


def currency(e):
    pair=('INR','USD') if e.scene=='Inverse' else ('USD','INR')
    base,quote=pair
    levels=[fx_level(DAYS.index(t),'USD',e.scene) for t in e.days]
    fx=series(e,'fx/'+base+quote,base+quote,levels if base=='USD' else [1/x for x in levels],
              quote+' per '+base,'Domestic close spot',quote)
    if base!='USD' or quote!='INR':
        raise ValueError('Incompatible currency convention. Expected INR per USD')
    moves=changes(fx)
    inverse=[1/x for x in fx]
    stock=[b.c for b in e.bars(e.issuer)]
    converted=convert(list(zip(e.days,stock)),list(zip(e.days,inverse)))
    return dict(pair='USD/INR',base='USD',quote='INR',start=num(fx[0]),end=num(fx[-1]),
        reciprocal=num(inverse[-1]),returnPct=num(compound(moves)),inversePct=num(compound(changes(inverse))),
        volatilityPct=num(100*pstdev(moves)),stockUSDPct=num(compound(changes(converted))),
        direction='USD appreciated' if fx[-1]>fx[0] else 'USD depreciated' if fx[-1]<fx[0] else 'Unchanged')


COMMODITIES={'Crude':('barrel','spot',None),'Gas':('MMBtu','future','2025-04-30'),
             'Gold':('ounce','spot',None),'Copper':('tonne','future','2025-05-30'),
             'Wheat':('bushel','continuous',None)}


def commodities(e):
    stock=changes([b.c for b in e.bars(e.issuer)])
    result={}
    for j,(name,(unit,kind,maturity)) in enumerate(COMMODITIES.items()):
        if e.scene=='Missing' and name=='Gas':
            e.gaps.append('Missing gas fixing')
            continue
        rows=[]
        for t in e.days:
            i=DAYS.index(t)
            value=80+10*j+i*(1 if j%2==0 else -1)+(i%3)
            if name=='Crude' and e.scene=='Shock' and i>=14:
                value+=25
            contract='2025-06-30' if name=='Gas' and e.scene=='MixedContract' and i==15 else maturity
            rows.append(Point('commodity/'+name,name,t,t,t,value,'USD/'+unit,
                kind+' '+(contract or 'as supplied'),'USD',country='Global'))
        levels=[p.value for p in e.read(rows)]
        moves=changes(levels)
        if 'fx/USDINR' not in e.catalog:
            result[name]=dict(kind=kind,maturity=maturity,returnPct=num(compound(moves)))
            continue
        fixings=[(datetime.fromisoformat(p['period']),p['value']) for p in e.catalog['fx/USDINR']['rows']]
        local=changes(convert(list(zip(e.days,levels)),fixings))
        result[name]=dict(kind=kind,maturity=maturity,unit='USD/'+unit,change=num(levels[-1]-levels[0]),
            returnPct=num(compound(moves)),volatilityPct=num(100*pstdev(moves)),
            inrPct=num(compound(local)),equityExcessPP=num(compound(stock)-compound(local)),
            rollingCorrelation=[num(corr(local[k:k+3],stock[k:k+3])) for k in range(len(stock)-2)],
            divergent=compound(local)*compound(stock)<0)
    return result
