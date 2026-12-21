"""Local research tool audit. Only fixed vocabulary and execution timing can be retained."""
from __future__ import annotations
import hashlib
import json
import os
import re
import stat
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from .evidence_admission import local_bytes

BACKEND = Path(__file__).resolve().parents[1]
STORE = BACKEND / 'data' / 'research_tool_audit'
TOOLS = ('list_admitted_evidence', 'get_evidence_details', 'get_financial_statements',
         'calculate_financial_metrics', 'generate_research_brief', 'verify_research_citations',
         'search_research_history')
CODES = {'OK','UNAVAILABLE','INVALID_ARGUMENT','UNSUPPORTED_TOOL','FORBIDDEN','INTEGRITY_FAILED',
         'EXPIRED','UNSUPPORTED','INVALID','LIMIT_EXCEEDED','INTERNAL_ERROR','AUDIT_FAILED','STALE'}
MAX_LOG = 2000
UUID_PATTERN = r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}'


def safe_directory(path: Path, create=False):
    if not path.is_absolute() or '..' in path.parts or path.drive.startswith('\\\\'):
        raise ValueError('Invalid root')
    for part in (*reversed(path.parents), path):
        if not part.exists() and create:
            part.mkdir(exist_ok=True)
        st = part.lstat()
        if (not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode)
                or getattr(st, 'st_file_attributes', 0) & 0x400):
            raise ValueError('Unsafe local directory')


def checksum(entry):
    raw = json.dumps(entry, sort_keys=True, separators=(',', ':')).encode()
    return hashlib.sha256(raw).hexdigest()


def read_log():
    try:
        safe_directory(STORE)
    except FileNotFoundError:
        return []
    file = STORE/'events.json'
    if not file.exists():
        if (STORE/'created').exists() or file.is_symlink():
            raise ValueError('Missing log')
        return []
    rows = json.loads(local_bytes(STORE, file.name))
    if not isinstance(rows, list) or not rows or len(rows) > MAX_LOG:
        raise ValueError('Log shape')
    previous = '0'*64
    for n, row in enumerate(rows, 1):
        if (not isinstance(row, dict) or set(row) != {'seq','previous','digest','at','tool','code','ms','synthetic'}
            or row['seq'] != n or row['previous'] != previous or type(row['ms']) is not int
            or not 0 <= row['ms'] <= 60000 or type(row['synthetic']) is not bool
            or row['tool'] not in (*TOOLS,'unknown') or row['code'] not in CODES
            or not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z', row['at'])
            or row['digest'] != checksum({k:v for k,v in row.items() if k!='digest'})):
            raise ValueError('Log integrity')
        previous = row['digest']
    return rows


@contextmanager
def transaction():
    safe_directory(STORE, create=True)
    lock = STORE/'executing.lock'
    with lock.open('xb'):
        pass
    try:
        rows = read_log()
        if len(rows) >= MAX_LOG:
            raise ValueError('Audit capacity reached')
        yield rows
    finally:
        lock.unlink()


def record(rows, name, code, synthetic, ms):
    if name not in TOOLS:
        name = 'unknown'
    if code not in CODES:
        raise ValueError('Unsafe status')
    row = dict(seq=len(rows)+1, previous=rows[-1]['digest'] if rows else '0'*64,
               at=datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z'),
               tool=name, code=code, synthetic=synthetic is True, ms=min(int(ms),60000))
    row['digest'] = checksum(row)
    data = json.dumps([*rows,row],separators=(',',':')).encode()
    if len(data)>2**20:
        raise ValueError('Log full')
    if not rows:
        with (STORE/'created').open('xb'):
            pass
    tmp = STORE/(uuid.uuid4().hex+'.tmp')
    with tmp.open('xb') as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    tmp.replace(STORE/'events.json')
    if read_log()[-1] != row:
        raise ValueError('Write failed')
