import csv,json,re
from datetime import datetime,timezone
from pathlib import Path

DATE_RE=re.compile(r'(?<!\d)(20\d{2})[-_/](0[1-9]|1[0-2])[-_/](0[1-9]|[12]\d|3[01])(?!\d)')
class V35EvaluationDateLinker:
    """Build a conservative date-link map between collected V35 days and evaluation artifacts.

    Only explicit dates found in evaluation artifact content or filenames are linked.
    File modification time is never treated as market/evaluation date. This prevents
    the agent from silently turning an undated aggregate into a dated result.
    """
    def __init__(self,agent_root,research_root):
        self.agent_root=Path(agent_root).resolve(); self.research_root=Path(research_root).resolve()
        self.collector=self.research_root/'intraday_v35_oos_collector'; self.raw=self.collector/'data'/'raw'/'oos_v35'
        self.validation=self.research_root/'intraday_v35_frozen_oos_hypothesis_validation'; self.vo=self.validation/'outputs'
        self.results=self.agent_root/'results'; self.memory=self.agent_root/'memory'; self.results.mkdir(exist_ok=True); self.memory.mkdir(exist_ok=True)
    def collection_dates(self):
        ds={}
        if self.raw.exists():
            for p in self.raw.rglob('*.csv'):
                m=re.search(r'20\d{2}-\d{2}-\d{2}',p.stem)
                if m: ds.setdefault(m.group(),[]).append(p)
        return ds
    def dates_in_text(self,text):
        out=set()
        for m in DATE_RE.finditer(text):
            try: out.add(datetime.strptime(m.group(),'%Y-%m-%d').date().isoformat())
            except ValueError: pass
        return out
    def artifact_dates(self):
        found={}
        roots=[self.vo,self.validation]
        for base in roots:
            if not base.exists(): continue
            for p in base.rglob('*'):
                if not p.is_file() or p.suffix.lower() not in {'.csv','.json','.txt','.log'}: continue
                dates=self.dates_in_text(p.name)
                try:
                    raw=p.read_text(encoding='utf-8-sig',errors='ignore')
                    dates |= self.dates_in_text(raw[:1000000])
                except Exception: pass
                for d in dates: found.setdefault(d,[]).append(str(p))
        return found
    def run(self):
        c=self.collection_dates(); e=self.artifact_dates()
        if not c: raise FileNotFoundError(f'No dated V35 prospective CSV files found under {self.raw}')
        rows=[]
        for d in sorted(c):
            linked=e.get(d,[])
            status='EVALUATION_DATE_LINKED' if linked else 'AWAITING_DATE_LINKED_EVALUATION'
            rows.append({'date':d,'raw_collected':True,'stock_files':len(c[d]),'evaluation_date_linked':bool(linked),'evaluation_artifacts':linked,'status':status})
        linked_days=sum(r['evaluation_date_linked'] for r in rows)
        maturity='EARLY_OBSERVATION' if linked_days<15 else 'INITIAL_EVIDENCE' if linked_days<30 else 'PRELIMINARY_OOS' if linked_days<60 else 'SERIOUS_REVIEW_WINDOW' if linked_days<90 else 'STRONG_PROSPECTIVE_SAMPLE'
        conclusion=('Dated evaluation artifacts are not linked to the collected days; do not infer evaluation from file timestamps. Continue collection/evaluation.' if linked_days==0 else 'Dated evaluation artifacts linked; continue prospective validation and all evidence gates.')
        snap={'observed_utc':datetime.now(timezone.utc).isoformat(),'workspace':str(self.research_root),'collection_dates':sorted(c),'evaluation_artifact_dates':sorted(e),'linked_day_count':linked_days,'days':rows,'maturity_gate':maturity,'frozen_hypothesis_unchanged':True,'conclusion':conclusion,'link_rule':'Only explicit dates in evaluation filenames/content are linked; filesystem modification time is never used.'}
        stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'); out=self.results/f'v35_evaluation_date_linkage_{stamp}.json'; out.write_text(json.dumps(snap,indent=2),encoding='utf-8')
        ledger=self.memory/'v35_evaluation_date_linkage.csv'; fields=['date','raw_collected','stock_files','evaluation_date_linked','status','recorded_utc']
        with ledger.open('w',newline='',encoding='utf-8') as f:
            w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
            for r in rows: w.writerow({**{k:r[k] for k in fields if k in r},'recorded_utc':snap['observed_utc']})
        print('='*68); print('V35 EVALUATION DATE LINKER V0.8.4'); print('='*68)
        print(f'Collector dates    : {len(c)}'); print(f'Date-linked evals  : {linked_days}'); print(f'Latest collection : {max(c)}'); print(f'Evaluation dates   : {sorted(e) if e else "NONE"}'); print(f'Maturity gate      : {maturity}'); print('Frozen baseline    : UNCHANGED'); print(f'Conclusion         : {conclusion}'); print(f'Snapshot           : {out}'); print(f'Ledger             : {ledger}')
        return snap
