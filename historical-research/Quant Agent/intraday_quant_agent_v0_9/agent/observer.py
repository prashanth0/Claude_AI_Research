import csv
import json
from pathlib import Path
from datetime import datetime, timezone
from statistics import mean

OBS_FIELDS = [
    'observation_id','experiment_id','run_id','observed_utc','source_path',
    'rows','positive_count','negative_count','zero_count','positive_rate',
    'numeric_metrics_json','status','notes'
]

class EvidenceObserver:
    """V0.8 autonomous evidence observer.

    Discovers experiment outputs inside a configured research workspace. It
    never changes the frozen experiment or its source data. It records what
    was observed and produces an evidence snapshot for later AI reasoning.
    """
    def __init__(self, root: Path, source_root: Path | None = None):
        self.root = Path(root).resolve()
        self.source_root = Path(source_root or root).resolve()
        self.memory_dir = self.root / 'memory'
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        self.obs_csv = self.memory_dir / 'observations.csv'
        if not self.obs_csv.exists():
            with self.obs_csv.open('w', newline='', encoding='utf-8') as f:
                csv.DictWriter(f, fieldnames=OBS_FIELDS).writeheader()

    def _existing_ids(self):
        with self.obs_csv.open(newline='', encoding='utf-8') as f:
            return {r['observation_id'] for r in csv.DictReader(f)}

    def _experiment(self, experiment_id):
        p = self.root / 'memory' / 'experiments.csv'
        if not p.exists():
            raise ValueError('Research memory does not exist.')
        with p.open(newline='', encoding='utf-8') as f:
            for row in csv.DictReader(f):
                if row['experiment_id'] == experiment_id:
                    return row
        raise ValueError(f'Experiment not found in research memory: {experiment_id}')

    def _candidate_files(self, experiment_id):
        exp = self._experiment(experiment_id)
        expected = []
        try:
            expected = json.loads(exp.get('expected_outputs') or '[]')
        except Exception:
            expected = []
        candidates = []
        for name in expected:
            p = self.source_root / name
            if p.exists() and p.is_file():
                candidates.append(p)
        # Discover CSV research outputs by experiment id. Do not sweep arbitrary
        # JSON files because manifests/proposals are control-plane artifacts,
        # not evidence.
        for p in self.source_root.rglob('*.csv'):
            if experiment_id.lower() in p.name.lower() and p not in candidates:
                candidates.append(p)
        return sorted(candidates, key=lambda p: p.stat().st_mtime, reverse=True)

    @staticmethod
    def _csv_summary(path):
        with path.open(newline='', encoding='utf-8-sig') as f:
            rows = list(csv.DictReader(f))
        numeric = {}
        positive = negative = zero = 0
        numeric_cols = []
        if rows:
            for col in rows[0].keys():
                vals = []
                for r in rows:
                    try:
                        v = float(r.get(col, ''))
                        vals.append(v)
                    except (TypeError, ValueError):
                        pass
                if vals and len(vals) >= max(1, int(len(rows)*0.5)):
                    numeric_cols.append(col)
                    numeric[col] = {
                        'count': len(vals),
                        'mean': mean(vals),
                        'min': min(vals),
                        'max': max(vals)
                    }
            # Prefer a forward/return-like column for directional summary.
            preferred = [c for c in numeric_cols if any(k in c.lower() for k in ('forward','return','pnl','profit'))]
            if preferred:
                vals=[]
                c=preferred[0]
                for r in rows:
                    try: vals.append(float(r[c]))
                    except: pass
                positive=sum(v>0 for v in vals); negative=sum(v<0 for v in vals); zero=sum(v==0 for v in vals)
        return len(rows), positive, negative, zero, numeric

    @staticmethod
    def _json_summary(path):
        obj=json.loads(path.read_text(encoding='utf-8'))
        return 1, 0, 0, 0, {'json_root_type': {'value': type(obj).__name__}}

    def observe(self, experiment_id):
        exp = self._experiment(experiment_id)
        files = self._candidate_files(experiment_id)
        if not files:
            raise FileNotFoundError(
                f'No expected output found for {experiment_id} under {self.source_root}. '
                'The agent can only observe data that exists in its configured workspace.'
            )
        frozen = str(exp.get('frozen','')).lower() == 'true'
        if not frozen:
            raise ValueError('V0.8 observer only accepts frozen baseline experiments.')

        observed=[]
        existing=self._existing_ids()
        for p in files:
            stamp = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).strftime('%Y%m%d%H%M%S')
            oid=f'OBS_{experiment_id}_{stamp}_{p.name}'
            if oid in existing:
                continue
            if p.suffix.lower()=='.csv':
                rows,pos,neg,zero,metrics=self._csv_summary(p)
            else:
                rows,pos,neg,zero,metrics=self._json_summary(p)
            denom=pos+neg+zero
            positive_rate=(pos/denom) if denom else None
            notes='Observation only; insufficient evidence for strategy conclusion.'
            row={
                'observation_id':oid,'experiment_id':experiment_id,'run_id':'',
                'observed_utc':datetime.now(timezone.utc).isoformat(),
                'source_path':str(p),'rows':rows,'positive_count':pos,
                'negative_count':neg,'zero_count':zero,
                'positive_rate': '' if positive_rate is None else f'{positive_rate:.6f}',
                'numeric_metrics_json':json.dumps(metrics, sort_keys=True),
                'status':'OBSERVED','notes':notes
            }
            with self.obs_csv.open('a', newline='', encoding='utf-8') as f:
                csv.DictWriter(f, fieldnames=OBS_FIELDS).writerow(row)
            observed.append(row)
        return observed

    def report(self, experiment_id):
        with self.obs_csv.open(newline='', encoding='utf-8') as f:
            rows=[r for r in csv.DictReader(f) if r['experiment_id']==experiment_id]
        print('='*60)
        print('EVIDENCE OBSERVER V0.8')
        print('='*60)
        print(f'Experiment : {experiment_id}')
        print(f'Observations: {len(rows)}')
        if not rows:
            print('No new observations recorded.')
            return rows
        for r in rows:
            print(f"{r['observed_utc']} | rows={r['rows']} | +={r['positive_count']} | -={r['negative_count']} | source={r['source_path']}")
        return rows
