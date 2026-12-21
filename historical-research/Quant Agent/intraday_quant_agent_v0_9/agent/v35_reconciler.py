import csv, json
from datetime import datetime, timezone
from pathlib import Path

class V35EvidenceReconciler:
    """Reconcile V35 raw prospective collection dates with evaluation evidence dates.

    Raw collection proves that data was collected. Evaluation outputs prove that
    an evaluation artifact exists only when a date can be tied to the artifact.
    Aggregate outputs without dates are never promoted to dated evidence.
    Read-only: never modifies the trading project or frozen hypothesis.
    """
    def __init__(self, agent_root: Path, research_root: Path):
        self.agent_root = Path(agent_root).resolve()
        self.research_root = Path(research_root).resolve()
        self.collector = self.research_root / 'intraday_v35_oos_collector'
        self.raw_root = self.collector / 'data' / 'raw' / 'oos_v35'
        self.collector_outputs = self.collector / 'outputs'
        self.validation = self.research_root / 'intraday_v35_frozen_oos_hypothesis_validation'
        self.validation_outputs = self.validation / 'outputs'
        self.results = self.agent_root / 'results'
        self.memory = self.agent_root / 'memory'
        self.results.mkdir(parents=True, exist_ok=True)
        self.memory.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _read_csv(path):
        if not path.exists(): return []
        with path.open(newline='', encoding='utf-8-sig') as f:
            return list(csv.DictReader(f))

    @staticmethod
    def _date_tokens(value):
        found=set()
        s=str(value).replace('T',' ').replace('/','-')
        for token in s.split():
            token=token.strip(',;[]()')
            try:
                found.add(datetime.strptime(token[:10], '%Y-%m-%d').date().isoformat())
            except ValueError:
                pass
        return found

    @classmethod
    def _dates_from_rows(cls, rows):
        dates=set()
        for row in rows:
            for value in row.values(): dates |= cls._date_tokens(value)
        return sorted(dates)

    def collection_dates(self):
        dates={}
        if not self.raw_root.exists(): return dates
        for f in self.raw_root.rglob('*.csv'):
            try: d=datetime.strptime(f.stem, '%Y-%m-%d').date().isoformat()
            except ValueError: continue
            dates.setdefault(d, []).append(f)
        return dates

    def evaluation_evidence(self):
        evidence={}
        if not self.validation_outputs.exists(): return evidence
        for p in sorted(self.validation_outputs.glob('*.csv')):
            rows=self._read_csv(p)
            for d in self._dates_from_rows(rows):
                evidence.setdefault(d, []).append(p)
        return evidence

    def run(self):
        if not self.collector.exists(): raise FileNotFoundError(f'V35 collector not found: {self.collector}')
        collection=self.collection_dates()
        evaluation=self.evaluation_evidence()
        if not collection:
            raise FileNotFoundError(f'No dated V35 prospective CSV files found under {self.raw_root}')
        dates=sorted(collection)
        rows=[]
        for d in dates:
            files=collection[d]
            eval_files=evaluation.get(d, [])
            status='EVALUATED' if eval_files else 'COLLECTED_NOT_DATE_LINKED_TO_EVALUATION'
            rows.append({
                'date': d,
                'raw_collected': True,
                'stock_files': len(files),
                'evaluation_date_linked': bool(eval_files),
                'evaluation_files': [str(p) for p in eval_files],
                'status': status,
            })
        evaluated_days=sum(r['evaluation_date_linked'] for r in rows)
        collected_days=len(rows)
        if evaluated_days == 0:
            maturity='EARLY_OBSERVATION'
            conclusion='Prospective data is being collected, but no dated evaluation evidence is linked yet; continue collection/evaluation.'
        elif evaluated_days < 15:
            maturity='EARLY_OBSERVATION'
            conclusion='Dated evaluation evidence exists, but too few prospective days for a meaningful strategy verdict.'
        elif evaluated_days < 30:
            maturity='INITIAL_EVIDENCE'
            conclusion='Early prospective evidence exists; continue collection and validation.'
        elif evaluated_days < 60:
            maturity='PRELIMINARY_OOS'
            conclusion='Meaningful OOS accumulation; continue robustness and prospective validation.'
        elif evaluated_days < 90:
            maturity='SERIOUS_REVIEW_WINDOW'
            conclusion='Serious prospective sample; continue toward stronger evidence and full validation gates.'
        else:
            maturity='STRONG_PROSPECTIVE_SAMPLE'
            conclusion='Strong prospective sample; final judgment still requires all validation gates.'
        snap={
            'reconciled_utc': datetime.now(timezone.utc).isoformat(),
            'workspace': str(self.research_root),
            'collector_root': str(self.collector),
            'validation_root': str(self.validation),
            'collection_dates': dates,
            'evaluation_dates': sorted(evaluation),
            'collected_day_count': collected_days,
            'evaluated_day_count': evaluated_days,
            'days': rows,
            'maturity_gate': maturity,
            'frozen_hypothesis_unchanged': True,
            'conclusion': conclusion,
            'source_rule': 'Raw collection is not treated as evaluated evidence; evaluation evidence must be date-linked.',
        }
        stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        out=self.results/f'v35_evidence_reconciliation_{stamp}.json'
        out.write_text(json.dumps(snap, indent=2), encoding='utf-8')
        ledger=self.memory/'v35_evidence_ledger.csv'
        fields=['date','raw_collected','stock_files','evaluation_date_linked','status','recorded_utc']
        existing={}
        if ledger.exists():
            with ledger.open(newline='',encoding='utf-8') as f:
                existing={r.get('date'):r for r in csv.DictReader(f)}
        with ledger.open('w', newline='', encoding='utf-8') as f:
            w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
            for r in rows:
                w.writerow({'date':r['date'],'raw_collected':r['raw_collected'],'stock_files':r['stock_files'],'evaluation_date_linked':r['evaluation_date_linked'],'status':r['status'],'recorded_utc':snap['reconciled_utc']})
        print('='*68)
        print('V35 EVIDENCE RECONCILER V0.8.3')
        print('='*68)
        print(f'Collector dates    : {collected_days}')
        print(f'Evaluation dates   : {evaluated_days}')
        print(f'Latest collection : {dates[-1]}')
        if evaluation: print(f'Evaluated range    : {min(evaluation)} -> {max(evaluation)}')
        else: print('Evaluated range    : NONE (no dated evaluation evidence)')
        print(f'Maturity gate      : {maturity}')
        print('Frozen baseline    : UNCHANGED')
        print(f'Conclusion         : {conclusion}')
        print(f'Snapshot           : {out}')
        print(f'Ledger             : {ledger}')
        return snap
