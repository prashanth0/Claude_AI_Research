import csv, json
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean

class V35Evaluator:
    """Read-only bridge from the real V35 prospective validation outputs.

    It does not modify the frozen hypothesis or run arbitrary scripts. It discovers
    the V35 evaluator's already-produced CSV summaries, extracts dated evidence,
    and applies a conservative evidence-maturity gate.
    """
    OUTPUT_NAMES = (
        'v35_oos_focus_summary.csv',
        'v35_oos_stock_robustness.csv',
        'v35_oos_cost_sensitivity.csv',
        'v35_oos_research_manifest.json',
    )

    def __init__(self, agent_root: Path, research_root: Path):
        self.agent_root = Path(agent_root).resolve()
        self.research_root = Path(research_root).resolve()
        self.v35 = self.research_root / 'intraday_v35_frozen_oos_hypothesis_validation'
        self.outputs = self.v35 / 'outputs'
        self.results = self.agent_root / 'results'
        self.memory = self.agent_root / 'memory'
        self.results.mkdir(parents=True, exist_ok=True)
        self.memory.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _read_csv(path):
        if not path.exists():
            return []
        with path.open(newline='', encoding='utf-8-sig') as f:
            return list(csv.DictReader(f))

    @staticmethod
    def _numeric_summary(rows):
        out = {}
        if not rows:
            return out
        cols = rows[0].keys()
        for c in cols:
            vals=[]
            for r in rows:
                try:
                    v=float(r.get(c,''))
                    vals.append(v)
                except (TypeError, ValueError):
                    pass
            if vals and len(vals) >= max(1, int(len(rows)*0.5)):
                out[c]={'count':len(vals),'mean':mean(vals),'min':min(vals),'max':max(vals)}
        return out

    @staticmethod
    def _dates_from_rows(rows):
        dates=set()
        for r in rows:
            for v in r.values():
                s=str(v)
                for token in s.replace('T',' ').replace('/','-').split():
                    try:
                        dates.add(datetime.strptime(token[:10], '%Y-%m-%d').date().isoformat())
                    except ValueError:
                        pass
        return sorted(dates)

    def discover(self):
        if not self.v35.exists():
            raise FileNotFoundError(f'V35 frozen validation folder not found: {self.v35}')
        if not self.outputs.exists():
            raise FileNotFoundError(f'V35 validation outputs not found: {self.outputs}')
        found={}
        for name in self.OUTPUT_NAMES:
            p=self.outputs/name
            if p.exists():
                if p.suffix.lower()=='.csv':
                    rows=self._read_csv(p)
                    found[name]={'path':str(p),'rows':len(rows),'dates':self._dates_from_rows(rows),'numeric':self._numeric_summary(rows)}
                else:
                    try:
                        obj=json.loads(p.read_text(encoding='utf-8'))
                        found[name]={'path':str(p),'json_root_type':type(obj).__name__}
                    except Exception as e:
                        found[name]={'path':str(p),'error':str(e)}
        csv_found=[v for k,v in found.items() if k.endswith('.csv') and v.get('rows',0)>0]
        if not csv_found:
            raise FileNotFoundError('No populated V35 evaluation CSV outputs found.')
        dates=sorted({d for v in csv_found for d in v.get('dates',[])})
        return {'validation_root':str(self.v35),'outputs':found,'evidence_dates':dates,'evidence_day_count':len(dates)}

    @staticmethod
    def maturity(day_count):
        if day_count < 15:
            return 'EARLY_OBSERVATION', 'Continue prospective collection; too few days for a meaningful strategy verdict.'
        if day_count < 30:
            return 'INITIAL_EVIDENCE', 'Enough days for an early pattern check, but not a serious edge verdict.'
        if day_count < 60:
            return 'PRELIMINARY_OOS', 'Meaningful OOS accumulation; continue collection and robustness checks.'
        if day_count < 90:
            return 'SERIOUS_REVIEW_WINDOW', 'Enough prospective days for a serious review, but continue toward stronger evidence.'
        return 'STRONG_PROSPECTIVE_SAMPLE', 'Strong prospective sample size; final judgment still requires all validation gates.'

    def run(self):
        snap=self.discover()
        maturity, conclusion=self.maturity(snap['evidence_day_count'])
        snap.update({
            'status':'EVALUATED_OUTPUTS_DISCOVERED',
            'evidence_level':'V35_EVALUATION_OUTPUTS',
            'maturity_gate':maturity,
            'conclusion':conclusion,
            'frozen_hypothesis_unchanged':True,
            'observed_utc':datetime.now(timezone.utc).isoformat(),
        })
        stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        out=self.results/f'v35_evidence_analysis_{stamp}.json'
        out.write_text(json.dumps(snap,indent=2),encoding='utf-8')
        # Append a compact day-count ledger, de-duplicated by date.
        ledger=self.memory/'v35_evidence_ledger.csv'
        fields=['date','recorded_utc','source','maturity_gate','evidence_level']
        existing=set()
        if ledger.exists():
            with ledger.open(newline='',encoding='utf-8') as f:
                existing={r['date'] for r in csv.DictReader(f)}
        with ledger.open('a',newline='',encoding='utf-8') as f:
            w=csv.DictWriter(f,fieldnames=fields)
            if not ledger.exists() or ledger.stat().st_size==0: w.writeheader()
            for d in snap['evidence_dates']:
                if d not in existing:
                    w.writerow({'date':d,'recorded_utc':snap['observed_utc'],'source':str(self.outputs),'maturity_gate':maturity,'evidence_level':'V35_EVALUATION_OUTPUTS'})
        print('='*64)
        print('V35 EVALUATOR + EVIDENCE ANALYST V0.8.2')
        print('='*64)
        print(f'Validation outputs : {self.outputs}')
        print(f'Evidence dates     : {snap["evidence_day_count"]}')
        if snap['evidence_dates']:
            print(f'Date range         : {snap["evidence_dates"][0]} -> {snap["evidence_dates"][-1]}')
        print(f'Maturity gate      : {maturity}')
        print('Frozen baseline    : UNCHANGED')
        print(f'Conclusion         : {conclusion}')
        print(f'Snapshot           : {out}')
        return snap
