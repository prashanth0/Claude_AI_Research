from pathlib import Path
import numpy as np
import pandas as pd
from .features import normalize_yahoo

CUTOFF = pd.Timestamp('2023-01-01')
END = pd.Timestamp('2026-09-28')
HYPOTHESES = ['H01_momentum20','H02_momentum60','H03_trend200','H04_volume_momentum','H05_lowvol_momentum','H06_breakout_volume','H07_trend_momentum','H08_momentum_trend_volume']
HORIZONS = (20,40,60)
TOP_NS = (3,5,10)
COSTS = (0,10,25,50,100)
REBALANCES = (20,40,60)
BENCHMARKS = {'NIFTY50':'India','SP500':'US'}
MAX_HYPOTHESIS_WEIGHT=0.40
REGIME_MAX_INFLUENCE=0.65
REGIME_FULL_CONFIDENCE_OBS=20
WEIGHT_STABILITY=0.70
ROLLING_LOOKBACK=252

# Expanded-universe market membership is read from the approved V1.0.2 file.
MARKET_MAP={}


def _key(name):
    """Canonical symbol key: case/punctuation insensitive."""
    return ''.join(ch for ch in str(name).upper() if ch.isalnum())


def _benchmark_key_from_stem(stem):
    k = _key(stem)
    aliases = {
        'NIFTY50': 'NIFTY50',
        'NIFTY': 'NIFTY50',
        'NSEI': 'NIFTY50',
        'NIFTY50INDEX': 'NIFTY50',
        'GSPC': 'SP500',
        'SP500': 'SP500',
        'SPX': 'SP500',
        'SP500INDEX': 'SP500',
    }
    return aliases.get(k, None)


def _read_frame(path):
    raw = pd.read_csv(path, index_col=0)
    raw.index = pd.to_datetime(raw.index, format='%Y-%m-%d', errors='coerce')
    raw = raw.loc[raw.index.notna()]
    d = normalize_yahoo(raw)
    d = d[~d.index.duplicated(keep='last')].dropna(subset=['close']).sort_index()
    return d if len(d) else None


def load_data(root):
    """
    Load expanded security files plus project benchmarks.

    V1.0 expansion writes files to v10expand/data as <TICKER>.csv.
    Older project data may use lowercase or punctuation in filenames, so
    symbols are matched canonically rather than by exact filename case.
    The first valid frame wins: expanded data is preferred over legacy data.
    """
    root = Path(root).resolve()
    roots = [root / 'v10expand' / 'data', root / 'data', root.parent / 'data']
    frames = {}
    display_names = {}

    for base in roots:
        if not base.exists():
            continue
        for p in sorted(base.glob('*.csv')):
            try:
                d = _read_frame(p)
            except Exception:
                continue
            if d is None:
                continue
            k = _key(p.stem)
            # Prefer the first source (expanded universe data) and don't let
            # legacy files overwrite it.
            if k not in frames:
                frames[k] = d
                display_names[k] = p.stem

    # Expose both canonical keys and benchmark aliases expected by the engine.
    out = {}
    for k, d in frames.items():
        out[k] = d
    for k, d in list(frames.items()):
        b = _benchmark_key_from_stem(display_names[k])
        if b:
            out[b] = d

    return out


def robust_z(s):
    s=pd.Series(s,dtype=float); med=s.median(); mad=(s-med).abs().median()
    if not np.isfinite(mad) or mad<1e-12:
        sd=s.std(ddof=0); return (s-med)/(sd if np.isfinite(sd) and sd>1e-12 else 1.0)
    return (s-med)/(1.4826*mad)


def vol_median_before(frames,cutoff,tickers):
    vals=[]
    for t in tickers:
        if t in frames: vals.extend(frames[t].loc[frames[t].index<cutoff,'vol_20'].dropna().tolist())
    return float(np.median(vals)) if vals else np.nan


def signal(name,d,vm):
    if name=='H01_momentum20': return d['ret_20']
    if name=='H02_momentum60': return d['ret_60']
    if name=='H03_trend200': return d['sma_200_gap']
    if name=='H04_volume_momentum': return d['ret_20'].where(d['volume_ratio20']>1)
    if name=='H05_lowvol_momentum': return d['ret_20'].where(d['vol_20']<vm)
    if name=='H06_breakout_volume': return d['ret_20'].where((d['high60_gap']>=-0.02)&(d['volume_ratio20']>1))
    if name=='H07_trend_momentum': return d['ret_20'].where((d['sma_200_gap']>0)&(d['ret_20']>0))
    if name=='H08_momentum_trend_volume': return d['ret_20'].where((d['ret_20']>0)&(d['sma_200_gap']>0)&(d['volume_ratio20']>1))
    raise ValueError(name)


def benchmark_regime(frames,benchmark,date,bvol):
    d=frames[benchmark]; hist=d.loc[:date]
    if len(hist)<200:return 'UNKNOWN',np.nan,np.nan,np.nan
    row=hist.iloc[-1]; tr=row['sma_200_gap']; mom=row['ret_60']; vol=row['vol_20']
    if not np.isfinite(tr) or not np.isfinite(mom): return 'UNKNOWN',tr,mom,vol
    regime='BULL' if tr>0 and mom>0 else ('BEAR' if tr<0 and mom<0 else 'NEUTRAL')
    vs='HIGH_VOL' if np.isfinite(vol) and np.isfinite(bvol) and vol>bvol else 'NORMAL_VOL'
    return regime+'_'+vs,float(tr),float(mom),float(vol)


def cap_weights(w,cap=MAX_HYPOTHESIS_WEIGHT):
    w=pd.Series(w,dtype=float).fillna(0); w=w/w.sum() if w.sum()>0 else pd.Series(1/len(w),index=w.index)
    for _ in range(20):
        over=w>cap+1e-12
        if not over.any():break
        excess=float((w[over]-cap).sum()); w[over]=cap; under=~over
        if not under.any():break
        room=(cap-w[under]).clip(lower=0)
        if room.sum()<=1e-12:break
        w[under]+=excess*room/room.sum()
    return w/w.sum()


def metrics(edf):
    if edf.empty:return {}
    r=edf.daily_return.dropna(); eq=edf.equity
    total=eq.iloc[-1]/eq.iloc[0]-1; days=max((edf.index[-1]-edf.index[0]).days,1)
    cagr=(eq.iloc[-1]/eq.iloc[0])**(365.25/days)-1
    vol=r.std(ddof=1)*np.sqrt(252) if len(r)>1 else np.nan
    sharpe=r.mean()/r.std(ddof=1)*np.sqrt(252) if len(r)>1 and r.std(ddof=1)>0 else np.nan
    dd=(eq/eq.cummax()-1).min()
    return {'total_return':float(total),'cagr':float(cagr),'annualized_volatility':float(vol),'sharpe':float(sharpe),'max_drawdown':float(dd)}


class Engine:
    def __init__(self,frames,tickers,benchmark,start=CUTOFF,end=END):
        self.frames=frames; self.tickers=[t for t in tickers if t in frames]; self.benchmark=benchmark
        self.start=pd.Timestamp(start); self.end=pd.Timestamp(end); self.vm=vol_median_before(frames,self.start,self.tickers)
        self.signals={t:{h:signal(h,frames[t],self.vm) for h in HYPOTHESES} for t in self.tickers}
        self.ic={}
        self.regime_ic={}
        self._prepare_ic()

    def regime(self,dt):
        bpre=self.frames[self.benchmark].loc[self.frames[self.benchmark].index<self.start,'vol_20'].dropna()
        bvol=float(np.median(bpre)) if len(bpre) else np.nan
        return benchmark_regime(self.frames,self.benchmark,dt,bvol)[0]

    def _prepare_ic(self):
        dates=sorted(set().union(*[set(self.frames[t].index) for t in self.tickers]))
        dates=pd.DatetimeIndex([d for d in dates if self.start<=d<=self.end])
        regimes={d:self.regime(d) for d in dates}
        for h in HORIZONS:
            tab=pd.DataFrame(index=dates,columns=HYPOTHESES,dtype=float)
            rdtab=pd.DataFrame(pd.NaT,index=dates,columns=HYPOTHESES,dtype='datetime64[ns]')
            regtabs={}
            for dt in dates:
                reg=regimes[dt]
                for hyp in HYPOTHESES:
                    xs=[]; ys=[]; rds=[]
                    for t in self.tickers:
                        d=self.frames[t];
                        if dt not in d.index: continue
                        pos=d.index.get_loc(dt); pos=pos.start if isinstance(pos,slice) else pos
                        target=pos+h
                        if target>=len(d):continue
                        s=self.signals[t][hyp].get(dt,np.nan)
                        if pd.isna(s):continue
                        a=float(d.iloc[pos].close); b=float(d.iloc[target].close)
                        if a<=0:continue
                        xs.append(float(s)); ys.append(b/a-1); rds.append(d.index[target])
                    if len(xs)>=5 and np.std(xs)>0 and np.std(ys)>0:
                        tab.loc[dt,hyp]=float(np.corrcoef(xs,ys)[0,1]); rdtab.loc[dt,hyp]=max(rds)
                        if reg!='UNKNOWN':
                            regtabs.setdefault(reg,pd.DataFrame(index=dates,columns=HYPOTHESES,dtype=float)).loc[dt,hyp]=tab.loc[dt,hyp]
            self.ic[h]=(tab,rdtab); self.regime_ic[h]=regtabs

    def _mean(self,series,rd,asof):
        x=series.loc[series.index<asof]; eligible=rd.loc[x.index]<asof; x=x.loc[eligible].dropna().tail(ROLLING_LOOKBACK)
        return (float(x.mean()),len(x)) if len(x) else (np.nan,0)

    def weights(self,asof,horizon,prev=None):
        reg=self.regime(asof); rows=[]; scores=[]
        for hyp in HYPOTHESES:
            ic,n=self._mean(self.ic[horizon][0][hyp],self.ic[horizon][1][hyp],asof)
            ric=rn=np.nan
            table=self.regime_ic[horizon].get(reg)
            if table is not None: ric,rn=self._mean(table[hyp],self.ic[horizon][1][hyp],asof)
            conf=min(float(rn)/REGIME_FULL_CONFIDENCE_OBS,1.0) if np.isfinite(rn) else 0
            infl=REGIME_MAX_INFLUENCE*conf
            raw=((1-infl)*(ic if np.isfinite(ic) else 0)+infl*ric) if np.isfinite(ric) and rn>=3 else (ic if np.isfinite(ic) else 0)
            scores.append(float(raw)); rows.append((hyp,ic,ric,n,rn,conf,infl,float(raw)))
        vals=np.clip(scores,-.10,.10); ex=np.exp(vals/.05-np.max(vals/.05)); w=cap_weights(pd.Series(ex/ex.sum(),index=HYPOTHESES))
        if prev:
            p=pd.Series(prev,index=HYPOTHESES,dtype=float).fillna(0); p=p/p.sum() if p.sum()>0 else p
            if p.sum()>0:w=cap_weights(WEIGHT_STABILITY*w+(1-WEIGHT_STABILITY)*p)
        return reg,{h:float(w[h]) for h in HYPOTHESES},rows

    def scores(self,asof,weights):
        out={}
        for t in self.tickers:
            vals={h:self.signals[t][h].get(asof,np.nan) for h in HYPOTHESES}; vals={h:v for h,v in vals.items() if pd.notna(v)}
            if not vals:continue
            z=robust_z(pd.Series(vals)); out[t]=float(sum(z[h]*weights[h] for h in vals))
        return out

    def backtest(self,horizon,topn,cost_bps,rebalance):
        dates=sorted(set().union(*[set(self.frames[t].index) for t in self.tickers])); dates=pd.DatetimeIndex([d for d in dates if self.start<=d<=self.end])
        rb=list(dates[::rebalance]);
        if len(rb)<2:return pd.DataFrame(),[]
        b=self.frames[self.benchmark]; pre=b.loc[b.index<self.start,'vol_20'].dropna(); bvol=float(np.median(pre)) if len(pre) else np.nan
        capital=100000.; prev_pos={}; prev_hw=None; daily=[]; trades=[]; cost=cost_bps/10000
        for i in range(len(rb)-1):
            rbd,endd=rb[i],rb[i+1]; reg,tr,mom,vol=benchmark_regime(self.frames,self.benchmark,rbd,bvol)
            reg,hw,wr=self.weights(rbd,horizon,prev_hw); prev_hw=hw
            sc=self.scores(rbd,hw); cand=sorted(sc.items(),key=lambda x:x[1],reverse=True); selected=[t for t,s in cand if np.isfinite(s) and s>0][:topn]
            ew=1/len(selected) if selected else 0; new={t:ew for t in selected}; turnover=sum(abs(new.get(t,0)-prev_pos.get(t,0)) for t in set(new)|set(prev_pos)); tx=turnover*cost
            interval=dates[(dates>rbd)&(dates<=endd)]; value=capital*(1-tx); first=True
            for dt in interval:
                ret=0; used=0
                for t,wt in new.items():
                    d=self.frames[t]
                    if dt not in d.index:continue
                    p=d.index.get_loc(dt); p=p.start if isinstance(p,slice) else p
                    if p==0:continue
                    ret+=wt*(float(d.iloc[p].close)/float(d.iloc[p-1].close)-1); used+=1
                if used:value*=1+ret
                daily.append({'date':dt,'equity':value,'daily_return':ret if used else 0.0,'selected_count':len(selected),'turnover':turnover if first else 0,'transaction_cost':tx if first else 0,'horizon_days':horizon,'top_n':topn,'cost_bps':cost_bps,'rebalance_days':rebalance,'regime':reg})
                first=False
            capital=value; trades.append({'date':rbd,'turnover':turnover,'transaction_cost':tx,'selected':'|'.join(selected),'regime':reg,'horizon_days':horizon,'top_n':topn,'cost_bps':cost_bps,'rebalance_days':rebalance}); prev_pos=new
        e=pd.DataFrame(daily)
        return (e.drop_duplicates('date').set_index('date').sort_index() if not e.empty else e),trades
