import csv
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

class V35ProspectiveConnector:
    """Discovers and records V35 prospective collection evidence.

    This connector is intentionally read-only. It never changes the frozen V35
    hypothesis or raw market data. It identifies the latest prospective date,
    validates the stock-day files and imports collector quality/run metadata.
    It does not declare a trading edge from one day.
    """
    def __init__(self, agent_root: Path, research_root: Path):
        self.agent_root = Path(agent_root).resolve()
        self.research_root = Path(research_root).resolve()
        self.collector = self.research_root / 'intraday_v35_oos_collector'
        self.raw_root = self.collector / 'data' / 'raw' / 'oos_v35'
        self.outputs = self.collector / 'outputs'
        self.memory = self.agent_root / 'memory'
        self.results = self.agent_root / 'results'
        self.memory.mkdir(parents=True, exist_ok=True)
        self.results.mkdir(parents=True, exist_ok=True)

    def discover(self):
        if not self.collector.exists():
            raise FileNotFoundError(f'V35 collector not found: {self.collector}')
        if not self.raw_root.exists():
            raise FileNotFoundError(f'V35 raw data directory not found: {self.raw_root}')

        dates = []
        for f in self.raw_root.rglob('*.csv'):
            try:
                # Expected .../<SYMBOL>/<YYYY-MM-DD>.csv
                d = f.stem
                datetime.strptime(d, '%Y-%m-%d')
                dates.append(d)
            except ValueError:
                continue
        if not dates:
            raise FileNotFoundError('No dated V35 prospective CSV files found.')
        latest = max(dates)
        files = sorted([f for f in self.raw_root.rglob(f'{latest}.csv')])
        stocks = [f.parent.name for f in files]

        quality = self._read_csv(self.outputs / 'v35_oos_stock_day_quality.csv')
        runs = self._read_csv(self.outputs / 'v35_oos_run_records.csv')
        return {
            'collector_root': str(self.collector),
            'raw_root': str(self.raw_root),
            'latest_date': latest,
            'stock_count': len(files),
            'stocks': stocks,
            'files': [str(f) for f in files],
            'quality_rows_for_date': [r for r in quality if latest in json.dumps(r)],
            'run_rows_for_date': [r for r in runs if latest in json.dumps(r)],
            'quality_file': str(self.outputs / 'v35_oos_stock_day_quality.csv') if (self.outputs / 'v35_oos_stock_day_quality.csv').exists() else '',
            'run_file': str(self.outputs / 'v35_oos_run_records.csv') if (self.outputs / 'v35_oos_run_records.csv').exists() else '',
            'status': 'DISCOVERED',
            'evidence_level': 'RAW_PROSPECTIVE_COLLECTION',
            'conclusion': 'No strategy conclusion. Raw prospective data discovered; frozen hypothesis evaluation must be run/read separately.'
        }

    @staticmethod
    def _read_csv(path):
        if not path.exists():
            return []
        with path.open(newline='', encoding='utf-8-sig') as f:
            return list(csv.DictReader(f))

    def save(self, snapshot):
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        date = snapshot['latest_date']
        out = self.results / f'v35_prospective_{date}_{stamp}.json'
        out.write_text(json.dumps(snapshot, indent=2), encoding='utf-8')
        obs = self.memory / 'prospective_observations.csv'
        fields = ['observed_utc','experiment_id','date','stock_count','status','evidence_level','source_root','notes']
        exists = obs.exists()
        with obs.open('a', newline='', encoding='utf-8') as f:
            w=csv.DictWriter(f, fieldnames=fields)
            if not exists: w.writeheader()
            w.writerow({
                'observed_utc': datetime.now(timezone.utc).isoformat(),
                'experiment_id': 'V35_FROZEN_OOS',
                'date': date,
                'stock_count': snapshot['stock_count'],
                'status': snapshot['status'],
                'evidence_level': snapshot['evidence_level'],
                'source_root': snapshot['collector_root'],
                'notes': snapshot['conclusion']
            })
        return out

    def run(self):
        snap=self.discover()
        out=self.save(snap)
        print('='*64)
        print('V35 PROSPECTIVE CONNECTOR V0.8.1')
        print('='*64)
        print(f'Workspace : {self.research_root}')
        print(f'Collector : {self.collector}')
        print(f'Date      : {snap["latest_date"]}')
        print(f'Stocks    : {snap["stock_count"]}')
        print(f'Status    : {snap["status"]}')
        print(f'Evidence  : {snap["evidence_level"]}')
        print('Conclusion: raw prospective data discovered; no strategy conclusion.')
        print(f'Snapshot  : {out}')
        return snap
