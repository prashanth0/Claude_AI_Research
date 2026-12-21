from __future__ import annotations
import ast, csv, hashlib, json, logging, os, subprocess, threading, uuid, textwrap, re, time, tempfile
from contextlib import contextmanager
from datetime import datetime, date
from pathlib import Path
from typing import Any
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from app.offline_research import SUPPORTED_INSTRUMENTS, router as offline_research_router
from app.research_mcp import router as research_mcp_router
from app.research_agent import router as research_agent_router

# Optional local environment file. Never ship a real API key in the ZIP.
def _load_local_env():
    env_path = Path(__file__).resolve().parents[1] / ".env"
    if not env_path.exists():
        return
    try:
        for raw in env_path.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip("\"").strip("'")
            if key and key not in os.environ:
                os.environ[key] = value
    except Exception:
        pass

if os.getenv("INTRADAY_OFFLINE_MODE", "").strip().lower() not in ("1", "true", "yes", "on"):
    _load_local_env()
_logger = logging.getLogger(__name__)

DEFAULT_LAB_ROOT = r"C:\Users\HP USER\Desktop\intraday-trading-lab"
DEFAULT_AGENT_ROOT = r"C:\Users\HP USER\Desktop\Quant Agent\intraday_quant_agent_v0_13"
DEFAULT_PYTHON = r"C:\Users\HP USER\Desktop\intraday-trading-lab\.venv\Scripts\python.exe"
LAB_ROOT = Path(os.getenv("INTRADAY_LAB_ROOT", DEFAULT_LAB_ROOT))
AGENT_ROOT = Path(os.getenv("INTRADAY_AGENT_ROOT", DEFAULT_AGENT_ROOT))
PYTHON = os.getenv("INTRADAY_PYTHON", DEFAULT_PYTHON)
QUANT_ROOT = AGENT_ROOT.parent
RAW_ROOT = LAB_ROOT / "intraday_v35_oos_collector" / "data" / "raw" / "oos_v35"
VALIDATION_ROOT = LAB_ROOT / "intraday_v35_frozen_oos_hypothesis_validation" / "outputs"
CONTROLLER_RESULTS = AGENT_ROOT / "results"
# Existing V35 evaluator package created in the Quant Agent research track.
V35_EVALUATOR_ROOT = Path(os.getenv("INTRADAY_V35_EVALUATOR_ROOT", str(QUANT_ROOT / "intraday_quant_agent_v0_8_2")))
AUTO_EVALUATE = os.getenv("INTRADAY_AUTO_EVALUATE", "true").lower() in ("1", "true", "yes", "on")
AUTO_CONFIG = AGENT_ROOT / "ui_auto_mode.json"
V5_ROOT = AGENT_ROOT / "research_workspace"
V5_PROPOSALS = V5_ROOT / "proposals"
V5_EXPERIMENTS = V5_ROOT / "experiments"
V5_LEDGER = V5_ROOT / "ledger"
PARALLEL_ROOT = AGENT_ROOT / "parallel_baselines"
BASELINE_RESOLUTION_LEDGER = AGENT_ROOT / "baseline_resolution_ledger.json"
CANDIDATE_ROOT = AGENT_ROOT / "research_workspace" / "candidate_hypotheses"
PARALLEL_ROOT.mkdir(parents=True, exist_ok=True)
for p in (V5_PROPOSALS, V5_EXPERIMENTS, V5_LEDGER, CANDIDATE_ROOT): p.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Intraday Trading Lab API", version="0.8.0")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:4200","http://127.0.0.1:4200"], allow_methods=["*"], allow_headers=["*"])
app.include_router(offline_research_router)
app.include_router(research_mcp_router)
app.include_router(research_agent_router)
_lock = threading.Lock()
_run = {"status":"IDLE","started_at":None,"finished_at":None,"exit_code":None,"output":"","error":"","command":"","collection_status":None,"collection_complete":False,"collection_attempts":0,"collection_final":None}

UNIVERSE = list(SUPPORTED_INSTRUMENTS)
EXPECTED = 375

FROZEN_BASELINE = {
    "experiment_id":"V3.5",
    "name":"Frozen V3.5 interaction hypothesis",
    "parent_experiment_id":"",
    "status":"FROZEN",
    "hypothesis":"Under 12:00–15:00 + MARKET_STRONG + BREADTH_IMBALANCE_POSITIVE + STOCK_RETURN_1M_POSITIVE, test whether forward intraday return is repeatably positive.",
    "market":"NSE",
    "universe":"V35 10-stock prospective universe",
    "timeframe":"1-minute intraday",
    "start_date":"2026-10-05",
    "end_date":"OPEN_PROSPECTIVE",
    "features":["time_window","market_state","breadth_state","stock_return_1m"],
    "target":"forward intraday return",
    "rule_spec": {"base_v35": True},
    "cost_model":"Realistic costs/spread/slippage required",
    "validation":"OOS + walk-forward + robustness + costs + benchmark + prospective validation",
    "frozen":True,
    "source":"FROZEN_V35_REFERENCE",
}

def now(): return datetime.now().isoformat(timespec="seconds")

def load_auto():
    default={"enabled":False,"schedule":"AFTER_SESSION","note":"UI auto-run uses the existing Windows Task Scheduler/controller; it never changes V3.5 rules."}
    try:
        if AUTO_CONFIG.exists(): return {**default, **json.loads(AUTO_CONFIG.read_text(encoding="utf-8"))}
    except Exception: pass
    return default

def save_auto(enabled):
    AUTO_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    AUTO_CONFIG.write_text(json.dumps({"enabled":enabled,"schedule":"AFTER_SESSION","updated_at":now()},indent=2),encoding="utf-8")

def parse_date(s):
    try: return datetime.strptime(s[:10], "%Y-%m-%d").date().isoformat()
    except Exception: return None

EVAL_FORWARD_MINUTES = 5
EVAL_ROUND_TRIP_COST = 0.001
V35_SIGNAL_START_MIN = 12 * 60
V35_SIGNAL_END_MIN = 15 * 60
V35_FORWARD_MINUTES = EVAL_FORWARD_MINUTES
V35_BASE_FACTORS = [
    "time_window: 12:00–15:00",
    "market_state: MARKET_STRONG",
    "breadth_state: BREADTH_IMBALANCE_POSITIVE",
    "stock_return_1m: POSITIVE",
]

def _signal_window_missing_minutes(path):
    """Check the actual V3.5 signal/evaluation window using parsed clock time.

    CSV timestamps may be ISO strings, timezone-aware strings, or plain
    HH:MM:SS values. We only care about minute-of-day, not string positions.
    """
    if not path.exists():
        return []
    present=set()
    try:
        with path.open(newline="", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                ts=str(r.get("timestamp") or r.get("time") or r.get("datetime") or r.get("date") or "").strip()
                m=re.search(r'(?:T|\s)(\d{1,2}):(\d{2})(?::\d{2}(?:\.\d+)?)?(?:[+-]\d{2}:?\d{2}|Z)?$', ts)
                if not m:
                    m=re.search(r'(\d{1,2}):(\d{2})(?::\d{2})?', ts)
                if m:
                    present.add(int(m.group(1))*60+int(m.group(2)))
    except Exception:
        return ["UNREADABLE_FILE"]
    start=V35_SIGNAL_START_MIN
    end=V35_SIGNAL_END_MIN + int(V35_FORWARD_MINUTES)
    return [
        f"{minute//60:02d}:{minute%60:02d}"
        for minute in range(start, end + 1)
        if minute not in present
    ]

def raw_matrix():
    matrix=[]
    if not RAW_ROOT.exists(): return matrix
    dates=sorted({parse_date(f.stem) for p in RAW_ROOT.glob("*") if p.is_dir() for f in p.glob("*.csv") if parse_date(f.stem)}, reverse=True)
    for d in dates:
        stocks=[]
        for ticker in UNIVERSE:
            p=RAW_ROOT/ticker/f"{d}.csv"; rows=0
            if p.exists():
                try:
                    with p.open(encoding="utf-8") as f: rows=max(0,sum(1 for _ in f)-1)
                except Exception: rows=0
            missing_signal=_signal_window_missing_minutes(p) if p.exists() else []
            signal_complete=bool(p.exists()) and not missing_signal
            stocks.append({
                "ticker":ticker,
                "exists":p.exists(),
                "rows":rows,
                "expected":EXPECTED,
                "coverage":round(rows/EXPECTED,4) if rows else 0,
                "status":"COMPLETE" if rows>=EXPECTED else ("PARTIAL" if rows>0 else "MISSING"),
                "signal_window_status":"COMPLETE" if signal_complete else ("INCOMPLETE" if p.exists() else "MISSING"),
                "signal_window_missing":missing_signal[:30],
            })
        matrix.append({
            "date":d,
            "stock_days":sum(1 for x in stocks if x["exists"]),
            "complete":sum(1 for x in stocks if x["rows"]>=EXPECTED),
            "signal_window_complete":sum(1 for x in stocks if x["signal_window_status"]=="COMPLETE"),
            "signal_window_eligible":sum(1 for x in stocks if x["signal_window_status"]=="COMPLETE")==len(UNIVERSE),
            "stocks":stocks
        })
    return matrix

def flatten(obj):
    out={}
    if isinstance(obj,dict):
        for k,v in obj.items():
            out[k.lower()]=v
            if isinstance(v,(dict,list)): out.update(flatten(v))
    elif isinstance(obj,list):
        for v in obj: out.update(flatten(v))
    return out

def latest_controller():
    if not CONTROLLER_RESULTS.exists(): return None
    files=list(CONTROLLER_RESULTS.glob("*.json"))
    if not files: return None
    p=max(files,key=lambda x:x.stat().st_mtime)
    try: f=flatten(json.loads(p.read_text(encoding="utf-8-sig")))
    except Exception as e: return {"file":str(p),"read_error":str(e)}
    return {"file":str(p),"run_id":f.get("run_id") or p.stem,"maturity_gate":str(f.get("maturity_gate") or "UNKNOWN"),"mode":str(f.get("mode") or "UNKNOWN"),"decision":str(f.get("decision") or "UNKNOWN"),"modified":datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")}

def csv_rows(path: Path):
    if not path.exists(): return []
    try:
        with path.open(newline="",encoding="utf-8-sig") as f: return list(csv.DictReader(f))
    except Exception: return []

def registry_sources():
    candidates=[AGENT_ROOT, QUANT_ROOT/"intraday_quant_agent_v0_6", QUANT_ROOT/"intraday_quant_agent_v0_5"]
    return [p for p in candidates if (p/"memory"/"experiments.csv").exists()]

def registry():
    items=[]; results=[]; lineage=[]; seen=set()
    for root in registry_sources():
        for row in csv_rows(root/"memory"/"experiments.csv"):
            eid=row.get("experiment_id","")
            if eid and eid not in seen:
                row["source_root"]=str(root); row["source_type"]="PERSISTED_MEMORY"; row["features"]=json.loads(row.get("features") or "[]") if row.get("features") else []
                seen.add(eid); items.append(row)
        results.extend(csv_rows(root/"memory"/"experiment_results.csv"))
        lineage.extend(csv_rows(root/"memory"/"lineage.csv"))
    for p in sorted(V5_EXPERIMENTS.glob("*.json")):
        try:
            row=json.loads(p.read_text(encoding="utf-8")); eid=row.get("experiment_id")
            if eid and eid not in seen: row["source_root"]=str(V5_ROOT); row["source_type"]="V5_WORKSPACE"; seen.add(eid); items.append(row)
        except Exception: pass
    items.insert(0,FROZEN_BASELINE)
    return {"experiments":items,"results":results,"lineage":lineage,"counts":{"experiments":len(items),"runs":len(results),"lineage_edges":len(lineage)},"sources":[str(x) for x in registry_sources()],"v5_workspace":str(V5_ROOT)}

def proposals():
    out=[]
    for p in sorted(V5_PROPOSALS.glob("*.json"),reverse=True):
        try: out.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception: pass
    return out

def make_proposal(parent_id, title, rationale, hypothesis, change_type, changes, validation, guardrails):
    pid=f"PROP_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6].upper()}"
    proposal={"proposal_id":pid,"parent_experiment_id":parent_id,"title":title.strip(),"rationale":rationale.strip(),"hypothesis":hypothesis.strip(),"change_type":change_type,"proposed_changes":changes,"required_validation":validation,"guardrails":guardrails,"source_verdict":"USER_AUTHORED_PLANNING_PROPOSAL","researcher_mode":"v5_workspace_rule_based_planner","status":"PROPOSED_NOT_EXECUTED","created_at":now()}
    (V5_PROPOSALS/f"{pid}.json").write_text(json.dumps(proposal,indent=2),encoding="utf-8")
    with (V5_LEDGER/"proposals.jsonl").open("a",encoding="utf-8") as f: f.write(json.dumps(proposal)+"\n")
    return proposal

def create_experiment_from_proposal(proposal):
    eid=f"AI-{proposal['proposal_id'].replace('PROP_','H')[:18]}"
    experiment={"experiment_id":eid,"parent_experiment_id":proposal["parent_experiment_id"],"name":proposal["title"],"status":"CREATED","hypothesis":proposal["hypothesis"],"change_type":proposal["change_type"],"proposed_changes":proposal["proposed_changes"],"required_validation":proposal["required_validation"],"guardrails":proposal["guardrails"],"frozen":True,"execution_status":"PLANNING_ONLY","created_at":now(),"proposal_id":proposal["proposal_id"]}
    path=V5_EXPERIMENTS/f"{eid}.json"; path.write_text(json.dumps(experiment,indent=2),encoding="utf-8")
    proposal["promoted_to_experiment_id"]=eid; proposal["status"]="FROZEN_PLANNING_EXPERIMENT_CREATED"; proposal["updated_at"]=now()
    (V5_PROPOSALS/f"{proposal['proposal_id']}.json").write_text(json.dumps(proposal,indent=2),encoding="utf-8")
    return experiment


def load_parallel_baselines():
    out=[]
    for p in sorted(PARALLEL_ROOT.glob("*.json")):
        try: out.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception: pass
    return out

class BaselineRegistrationError(Exception):
    def __init__(self, detail, status_code=409):
        super().__init__(detail.get("message", "Baseline registration failed."))
        self.detail = detail
        self.status_code = status_code


class BaselinePersistenceError(BaselineRegistrationError):
    def __init__(self, detail):
        super().__init__(detail, 500)


class _AtomicBaselineWriteError(Exception):
    def __init__(self, may_have_persisted):
        super().__init__("Atomic baseline write failed.")
        self.may_have_persisted = may_have_persisted


_baseline_registration_thread_lock = threading.Lock()


@contextmanager
def _baseline_registry_lock():
    """Serialize registry writes across threads and processes."""
    PARALLEL_ROOT.mkdir(parents=True, exist_ok=True)
    lock_path = PARALLEL_ROOT / ".baseline-registry.lock"
    with _baseline_registration_thread_lock:
        with lock_path.open("a+b") as handle:
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                deadline = time.monotonic() + 30
                while True:
                    try:
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                        break
                    except OSError as exc:
                        if exc.errno not in (13, 36):
                            raise
                        if time.monotonic() >= deadline:
                            raise TimeoutError(f"Timed out locking baseline registry: {lock_path}") from exc
                        time.sleep(0.05)
                try:
                    yield
                finally:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                deadline = time.monotonic() + 30
                while True:
                    try:
                        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError as exc:
                        if time.monotonic() >= deadline:
                            raise TimeoutError(f"Timed out locking baseline registry: {lock_path}") from exc
                        time.sleep(0.05)
                try:
                    yield
                finally:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _atomic_json_write(path, payload):
    temporary_path = None
    replacement_attempted = False
    failure = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{path.stem}.", suffix=".tmp", dir=str(path.parent)
        )
        temporary_path = Path(temporary_name)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        replacement_attempted = True
        os.replace(temporary_path, path)
    except Exception as exc:
        failure = exc
    finally:
        try:
            if temporary_path is not None and temporary_path.exists():
                temporary_path.unlink()
        except Exception as exc:
            if failure is None:
                failure = exc
            else:
                _logger.exception("Could not clean up temporary baseline file %s", temporary_path)
    if failure is not None:
        raise _AtomicBaselineWriteError(replacement_attempted) from failure


BASELINE_RESOLUTION_SCHEMA_VERSION = 1
_BASELINE_RESOLUTION_STATUSES = {"proposed", "approved", "rejected", "superseded"}
_BASELINE_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
_BASELINE_FINGERPRINT_PATTERN = re.compile(r"[0-9a-f]{64}")
_BASELINE_RESOLUTION_PROPOSAL_GROUPS = (
    {
        "group_id": "return_1m_nonnegative",
        "canonical_rule_spec": {
            "base_v35": True,
            "additional": [{"feature": "return_1m", "op": ">=", "value": 0}],
        },
        "fingerprint": "a3d229ef3a4cb0a43c967195a23ca7317c46e95e97fc427d674aeaab2ef19c0c",
        "representative_id": "CB-20261008_125855-028C9",
        "source_ids": (
            "CB-20261008_125857-8BDFC",
            "CB-20261008_125901-503AF",
            "CB-20261008_125906-5DF2E",
            "CB-20261008_125918-CFDF0",
            "CB-20261008_125919-F3AA1",
            "CB-20261008_125922-22834",
            "CB-20261008_125923-1DB1B",
        ),
    },
    {
        "group_id": "vwap_distance_nonnegative",
        "canonical_rule_spec": {
            "base_v35": True,
            "additional": [{"feature": "vwap_distance", "op": ">=", "value": 0}],
        },
        "fingerprint": "a085cf13ad39585b39dc042647b860bcd755b087ea16d61730dabbc6b32baff3",
        "representative_id": "CB-20261008_125833-C4DA0",
        "source_ids": ("CB-20261008_125907-39987",),
    },
    {
        "group_id": "rvol_20_at_least_1_2_stored_spec",
        "canonical_rule_spec": {
            "base_v35": True,
            "additional": [{"feature": "rvol_20", "op": ">=", "value": 1.2}],
        },
        "fingerprint": "66b068e228137e141b93e94e3b9c8c20b555856250380746bfcbc39320c7ec48",
        "representative_id": "CB-20261008_125914-33894",
        "source_ids": ("CB-20261008_125915-6F723",),
    },
)
_BASELINE_RESOLUTION_UNRESOLVED_IDS = (
    "CB-20261008_102738-FDCA1",
    "CB-20261008_102748-F354C",
    "CB-20261008_102808-96188",
    "CB-20261008_114420-82F3B",
)
_BASELINE_RESOLUTION_INVENTORY_ONLY_IDS = (
    "CB-20261008_125835-438A6",
    "CB-20261008_125837-D76A0",
)


class BaselineResolutionLedgerError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


class BaselineResolutionPersistenceError(RuntimeError):
    def __init__(self, detail):
        super().__init__(detail["message"])
        self.detail = detail


def _baseline_resolution_ledger_payload(ledger):
    return {key: value for key, value in ledger.items() if key != "integrity"}


def _baseline_resolution_integrity(ledger):
    encoded = json.dumps(
        _baseline_resolution_ledger_payload(ledger),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return {"algorithm": "sha256", "digest": hashlib.sha256(encoded).hexdigest()}


def _seal_baseline_resolution_ledger(ledger):
    sealed = dict(ledger)
    sealed.pop("integrity", None)
    sealed["integrity"] = _baseline_resolution_integrity(sealed)
    return sealed


def _empty_baseline_resolution_ledger():
    return _seal_baseline_resolution_ledger({
        "schema_version": BASELINE_RESOLUTION_SCHEMA_VERSION,
        "manifest_id": "baseline-resolution-ledger-v1",
        "ledger_version": 0,
        "decisions": [],
    })


def _resolution_timestamp_is_valid(value):
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def _validate_baseline_resolution_ledger(ledger, existing_baseline_ids=None):
    if not isinstance(ledger, dict):
        raise BaselineResolutionLedgerError(
            "INVALID_LEDGER", "Resolution ledger must be a JSON object."
        )
    required_ledger_fields = {
        "schema_version", "manifest_id", "ledger_version", "decisions", "integrity"
    }
    if set(ledger) != required_ledger_fields:
        raise BaselineResolutionLedgerError(
            "INVALID_LEDGER_FIELDS",
            "Resolution ledger fields do not match schema version 1.",
        )
    if type(ledger["schema_version"]) is not int or ledger["schema_version"] != BASELINE_RESOLUTION_SCHEMA_VERSION:
        raise BaselineResolutionLedgerError(
            "UNSUPPORTED_LEDGER_SCHEMA",
            f"Unsupported resolution ledger schema_version: {ledger['schema_version']!r}.",
        )
    if not isinstance(ledger["manifest_id"], str) or not ledger["manifest_id"].strip():
        raise BaselineResolutionLedgerError(
            "INVALID_MANIFEST_ID", "Resolution ledger manifest_id must be non-empty."
        )
    if type(ledger["ledger_version"]) is not int or ledger["ledger_version"] < 0:
        raise BaselineResolutionLedgerError(
            "INVALID_LEDGER_VERSION", "Resolution ledger ledger_version must be a non-negative integer."
        )
    if not isinstance(ledger["decisions"], list):
        raise BaselineResolutionLedgerError(
            "INVALID_DECISIONS", "Resolution ledger decisions must be a list."
        )

    supplied_integrity = ledger["integrity"]
    expected_integrity = _baseline_resolution_integrity(ledger)
    if (
        not isinstance(supplied_integrity, dict)
        or supplied_integrity != expected_integrity
    ):
        raise BaselineResolutionLedgerError(
            "LEDGER_INTEGRITY_MISMATCH",
            "Resolution ledger integrity metadata does not match its contents.",
        )

    decision_ids = set()
    active_by_source = {}
    approved_mappings = {}
    existing_ids = set(existing_baseline_ids) if existing_baseline_ids is not None else None
    required_decision_fields = {
        "decision_id",
        "source_baseline_id",
        "representative_baseline_id",
        "status",
        "canonical_rule_fingerprint",
        "evidence_references",
        "rationale",
        "reviewer",
        "reviewed_at",
        "created_at",
        "updated_at",
        "manifest_id",
        "history",
    }
    for index, decision in enumerate(ledger["decisions"]):
        label = f"decision {index + 1}"
        if not isinstance(decision, dict) or set(decision) != required_decision_fields:
            raise BaselineResolutionLedgerError(
                "INVALID_DECISION_FIELDS",
                f"{label} fields do not match schema version 1.",
            )
        decision_id = decision["decision_id"]
        if (
            not isinstance(decision_id, str)
            or not re.fullmatch(r"RSL-[A-Za-z0-9][A-Za-z0-9._-]*", decision_id)
        ):
            raise BaselineResolutionLedgerError(
                "INVALID_DECISION_ID", f"{label} has an invalid decision_id."
            )
        if decision_id in decision_ids:
            raise BaselineResolutionLedgerError(
                "DUPLICATE_DECISION_ID", f"decision_id {decision_id} is duplicated."
            )
        decision_ids.add(decision_id)

        source_id = decision["source_baseline_id"]
        representative_id = decision["representative_baseline_id"]
        if not isinstance(source_id, str) or not _BASELINE_ID_PATTERN.fullmatch(source_id):
            raise BaselineResolutionLedgerError(
                "INVALID_SOURCE_ID", f"{label} has an invalid source_baseline_id."
            )
        if representative_id is not None and (
            not isinstance(representative_id, str)
            or not _BASELINE_ID_PATTERN.fullmatch(representative_id)
        ):
            raise BaselineResolutionLedgerError(
                "INVALID_TARGET_ID", f"{label} has an invalid representative_baseline_id."
            )
        if representative_id == source_id:
            raise BaselineResolutionLedgerError(
                "SELF_MAPPING", f"{label} cannot map a baseline to itself."
            )

        status = decision["status"]
        if not isinstance(status, str) or status not in _BASELINE_RESOLUTION_STATUSES:
            raise BaselineResolutionLedgerError(
                "INVALID_DECISION_STATUS", f"{label} has an unsupported status."
            )
        fingerprint = decision["canonical_rule_fingerprint"]
        if fingerprint is not None and (
            not isinstance(fingerprint, str)
            or not _BASELINE_FINGERPRINT_PATTERN.fullmatch(fingerprint)
        ):
            raise BaselineResolutionLedgerError(
                "INVALID_RULE_FINGERPRINT", f"{label} has an invalid canonical fingerprint."
            )
        if status == "approved" and (representative_id is None or fingerprint is None):
            raise BaselineResolutionLedgerError(
                "INCOMPLETE_APPROVAL",
                f"{label} approval requires a representative and canonical rule fingerprint.",
            )

        evidence = decision["evidence_references"]
        if (
            not isinstance(evidence, list)
            or any(not isinstance(item, str) or not item.strip() for item in evidence)
        ):
            raise BaselineResolutionLedgerError(
                "INVALID_EVIDENCE_REFERENCES",
                f"{label} evidence_references must be a list of non-empty strings.",
            )
        if not isinstance(decision["rationale"], str) or not decision["rationale"].strip():
            raise BaselineResolutionLedgerError(
                "INVALID_RATIONALE", f"{label} rationale must be non-empty."
            )
        if not isinstance(decision["manifest_id"], str) or not decision["manifest_id"].strip():
            raise BaselineResolutionLedgerError(
                "INVALID_DECISION_MANIFEST", f"{label} manifest_id must be non-empty."
            )
        if not _resolution_timestamp_is_valid(decision["created_at"]) or not _resolution_timestamp_is_valid(decision["updated_at"]):
            raise BaselineResolutionLedgerError(
                "INVALID_DECISION_TIMESTAMP", f"{label} created_at and updated_at must be ISO timestamps."
            )
        reviewer = decision["reviewer"]
        reviewed_at = decision["reviewed_at"]
        if reviewer is not None and (not isinstance(reviewer, str) or not reviewer.strip()):
            raise BaselineResolutionLedgerError(
                "INVALID_REVIEWER", f"{label} reviewer must be null or non-empty text."
            )
        if reviewed_at is not None and not _resolution_timestamp_is_valid(reviewed_at):
            raise BaselineResolutionLedgerError(
                "INVALID_REVIEW_TIMESTAMP", f"{label} reviewed_at must be null or an ISO timestamp."
            )
        if status == "approved" and (not reviewer or not reviewed_at):
            raise BaselineResolutionLedgerError(
                "MISSING_APPROVAL_METADATA",
                f"{label} approval requires reviewer and reviewed_at metadata.",
            )

        history = decision["history"]
        if not isinstance(history, list) or not history:
            raise BaselineResolutionLedgerError(
                "INVALID_DECISION_HISTORY", f"{label} history must contain an audit event."
            )
        for event in history:
            if (
                not isinstance(event, dict)
                or set(event) != {"event", "timestamp", "actor", "note", "changes"}
                or not isinstance(event["event"], str)
                or not event["event"].strip()
                or not _resolution_timestamp_is_valid(event["timestamp"])
                or not isinstance(event["actor"], str)
                or not event["actor"].strip()
                or not isinstance(event["note"], str)
                or not isinstance(event["changes"], dict)
            ):
                raise BaselineResolutionLedgerError(
                    "INVALID_DECISION_HISTORY",
                    f"{label} contains a malformed audit event.",
                )

        if existing_ids is not None:
            if source_id not in existing_ids:
                raise BaselineResolutionLedgerError(
                    "SOURCE_BASELINE_NOT_FOUND",
                    f"{label} source baseline {source_id} does not exist.",
                )
            if representative_id is not None and representative_id not in existing_ids:
                raise BaselineResolutionLedgerError(
                    "TARGET_BASELINE_NOT_FOUND",
                    f"{label} representative baseline {representative_id} does not exist.",
                )

        if status in {"proposed", "approved"}:
            if source_id in active_by_source:
                raise BaselineResolutionLedgerError(
                    "CONFLICTING_SOURCE_DECISIONS",
                    f"Source baseline {source_id} has multiple active decisions.",
                )
            active_by_source[source_id] = decision_id
        if status == "approved":
            approved_mappings[source_id] = representative_id

    for source_id in approved_mappings:
        visited = set()
        current_id = source_id
        while current_id in approved_mappings:
            if current_id in visited:
                raise BaselineResolutionLedgerError(
                    "MAPPING_CYCLE",
                    f"Approved resolution mappings contain a cycle involving {current_id}.",
                )
            visited.add(current_id)
            current_id = approved_mappings[current_id]

    return ledger


def _existing_baseline_ids(registry_root=None):
    root = Path(registry_root) if registry_root is not None else PARALLEL_ROOT
    baseline_ids = {"V3.5"}
    for path in root.glob("*.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if (
            isinstance(record, dict)
            and isinstance(record.get("baseline_id"), str)
            and record["baseline_id"] == path.stem
        ):
            baseline_ids.add(record["baseline_id"])
    return baseline_ids


def read_baseline_resolution_ledger(ledger_path=None, registry_root=None):
    path = Path(ledger_path) if ledger_path is not None else BASELINE_RESOLUTION_LEDGER
    if not path.exists():
        empty = _empty_baseline_resolution_ledger()
        return {
            "status": "EMPTY",
            "exists": False,
            "ledger": empty,
            "integrity": {"status": "NOT_PERSISTED", **empty["integrity"]},
        }
    try:
        ledger = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BaselineResolutionLedgerError(
            "LEDGER_READ_FAILED",
            f"Could not read a valid resolution ledger at {path}: {type(exc).__name__}: {exc}",
        ) from exc
    _validate_baseline_resolution_ledger(
        ledger, existing_baseline_ids=_existing_baseline_ids(registry_root)
    )
    return {
        "status": "OK" if ledger["decisions"] else "EMPTY",
        "exists": True,
        "ledger": ledger,
        "integrity": {"status": "VALID", **ledger["integrity"]},
    }


def baseline_resolution_relationship(baseline_id, ledger_path=None, registry_root=None):
    ledger_status = read_baseline_resolution_ledger(ledger_path, registry_root)
    related = [
        decision
        for decision in ledger_status["ledger"]["decisions"]
        if decision["source_baseline_id"] == baseline_id
    ]
    approved = [decision for decision in related if decision["status"] == "approved"]
    proposed = [decision for decision in related if decision["status"] == "proposed"]
    return {
        "original_baseline_id": baseline_id,
        "status": (
            "APPROVED"
            if approved
            else "PROPOSED"
            if proposed
            else "UNRESOLVED"
            if related
            else "NO_DECISION"
        ),
        "canonical_representative_id": (
            approved[0]["representative_baseline_id"] if approved else None
        ),
        "decisions": related,
        "ledger_integrity": ledger_status["integrity"],
    }


def baseline_resolution_view(
    baseline_id, registry_root=None, ledger_path=None, evaluations_root=None
):
    registry = Path(registry_root) if registry_root is not None else PARALLEL_ROOT
    if baseline_id == "V3.5":
        original = dict(FROZEN_BASELINE)
    else:
        original_path = registry / f"{baseline_id}.json"
        try:
            original = json.loads(original_path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise BaselineResolutionLedgerError(
                "BASELINE_NOT_FOUND", f"Baseline {baseline_id} does not exist."
            ) from exc
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BaselineResolutionLedgerError(
                "BASELINE_READ_FAILED",
                f"Could not read original baseline {baseline_id}: {type(exc).__name__}: {exc}",
            ) from exc
        if not isinstance(original, dict) or original.get("baseline_id") != baseline_id:
            raise BaselineResolutionLedgerError(
                "BASELINE_ID_MISMATCH",
                f"Registry file for {baseline_id} does not contain that original baseline ID.",
            )

    evaluations = []
    evaluation_root = Path(evaluations_root) if evaluations_root is not None else EVAL_ROOT
    for path in sorted(evaluation_root.glob("*.json")) + sorted(
        (evaluation_root / "legacy_v1").glob("*.json")
    ):
        try:
            evaluation = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(evaluation, dict) and evaluation.get("baseline_id") == baseline_id:
            evaluations.append(evaluation)

    return {
        "baseline_id": baseline_id,
        "baseline": original,
        "evaluations": evaluations,
        "relationship": baseline_resolution_relationship(
            baseline_id, ledger_path, registry_root
        ),
    }


def append_baseline_resolution_decision(
    decision, expected_ledger_version, ledger_path=None, registry_root=None
):
    path = Path(ledger_path) if ledger_path is not None else BASELINE_RESOLUTION_LEDGER
    root = Path(registry_root) if registry_root is not None else PARALLEL_ROOT
    with _baseline_registry_lock():
        current_status = read_baseline_resolution_ledger(path, root)
        current = current_status["ledger"]
        if expected_ledger_version != current["ledger_version"]:
            raise BaselineResolutionLedgerError(
                "LEDGER_VERSION_CONFLICT",
                "Resolution ledger changed since the caller read it; reload before retrying.",
            )
        if not isinstance(decision, dict):
            raise BaselineResolutionLedgerError(
                "INVALID_DECISION", "Resolution decision must be an object."
            )
        updated = {
            **_baseline_resolution_ledger_payload(current),
            "ledger_version": current["ledger_version"] + 1,
            "decisions": current["decisions"] + [decision],
        }
        updated = _seal_baseline_resolution_ledger(updated)
        _validate_baseline_resolution_ledger(
            updated, existing_baseline_ids=_existing_baseline_ids(root)
        )
        try:
            _atomic_json_write(path, updated)
        except _AtomicBaselineWriteError as exc:
            raise BaselineResolutionPersistenceError({
                "code": (
                    "RESOLUTION_LEDGER_PERSISTENCE_UNCERTAIN"
                    if exc.may_have_persisted
                    else "RESOLUTION_LEDGER_PERSISTENCE_FAILED"
                ),
                "message": (
                    "Resolution ledger persistence may have completed; inspect the ledger before retrying."
                    if exc.may_have_persisted
                    else "Resolution ledger persistence failed before replacement."
                ),
                "ledger_saved": None if exc.may_have_persisted else False,
            }) from exc
    return updated


def update_baseline_resolution_decision(
    decision_id,
    updates,
    expected_ledger_version,
    actor,
    note,
    ledger_path=None,
    registry_root=None,
):
    path = Path(ledger_path) if ledger_path is not None else BASELINE_RESOLUTION_LEDGER
    root = Path(registry_root) if registry_root is not None else PARALLEL_ROOT
    if not isinstance(updates, dict) or not updates:
        raise BaselineResolutionLedgerError(
            "INVALID_DECISION_UPDATE", "Decision updates must be a non-empty object."
        )
    if not isinstance(actor, str) or not actor.strip() or not isinstance(note, str):
        raise BaselineResolutionLedgerError(
            "INVALID_AUDIT_ACTOR", "Decision updates require a non-empty actor and text note."
        )
    allowed_fields = {
        "representative_baseline_id",
        "status",
        "canonical_rule_fingerprint",
        "evidence_references",
        "rationale",
        "reviewer",
        "reviewed_at",
    }
    if set(updates) - allowed_fields:
        raise BaselineResolutionLedgerError(
            "INVALID_DECISION_UPDATE",
            "Decision update cannot change identity, source, creation, or manifest fields.",
        )

    with _baseline_registry_lock():
        current_status = read_baseline_resolution_ledger(path, root)
        current = current_status["ledger"]
        if expected_ledger_version != current["ledger_version"]:
            raise BaselineResolutionLedgerError(
                "LEDGER_VERSION_CONFLICT",
                "Resolution ledger changed since the caller read it; reload before retrying.",
            )
        updated = {
            **_baseline_resolution_ledger_payload(current),
            "ledger_version": current["ledger_version"] + 1,
            "decisions": [dict(decision) for decision in current["decisions"]],
        }
        target = next(
            (
                decision
                for decision in updated["decisions"]
                if decision["decision_id"] == decision_id
            ),
            None,
        )
        if target is None:
            raise BaselineResolutionLedgerError(
                "DECISION_NOT_FOUND", f"Resolution decision {decision_id} does not exist."
            )
        current_decision = next(
            decision
            for decision in current["decisions"]
            if decision["decision_id"] == decision_id
        )
        next_status = updates.get("status", current_decision["status"])
        if not isinstance(next_status, str) or next_status not in _BASELINE_RESOLUTION_STATUSES:
            raise BaselineResolutionLedgerError(
                "INVALID_DECISION_STATUS", "Decision update has an unsupported status."
            )
        allowed_transitions = {
            "proposed": {"approved", "rejected", "superseded"},
            "approved": {"superseded"},
            "rejected": {"superseded"},
            "superseded": set(),
        }
        if (
            next_status != current_decision["status"]
            and next_status not in allowed_transitions[current_decision["status"]]
        ):
            raise BaselineResolutionLedgerError(
                "INVALID_STATUS_TRANSITION",
                f"Cannot transition {current_decision['status']} to {next_status}.",
            )

        previous_values = {
            key: current_decision.get(key)
            for key in updates
        }
        target.update(updates)
        target["updated_at"] = now()
        target["history"] = list(target["history"]) + [{
            "event": "DECISION_UPDATED",
            "timestamp": target["updated_at"],
            "actor": actor,
            "note": note,
            "changes": {
                key: {"from": previous_values[key], "to": updates[key]}
                for key in updates
            },
        }]
        updated = _seal_baseline_resolution_ledger(updated)
        _validate_baseline_resolution_ledger(
            updated, existing_baseline_ids=_existing_baseline_ids(root)
        )
        try:
            _atomic_json_write(path, updated)
        except _AtomicBaselineWriteError as exc:
            raise BaselineResolutionPersistenceError({
                "code": (
                    "RESOLUTION_LEDGER_PERSISTENCE_UNCERTAIN"
                    if exc.may_have_persisted
                    else "RESOLUTION_LEDGER_PERSISTENCE_FAILED"
                ),
                "message": (
                    "Resolution ledger persistence may have completed; inspect the ledger before retrying."
                    if exc.may_have_persisted
                    else "Resolution ledger persistence failed before replacement."
                ),
                "ledger_saved": None if exc.may_have_persisted else False,
            }) from exc
    return updated


def _baseline_record_sort_key(record):
    baseline_id = str(record.get("baseline_id") or record.get("experiment_id") or "UNKNOWN")
    return (baseline_id != "V3.5", baseline_id.casefold(), baseline_id, str(record.get("file_path") or ""))


def save_parallel_baseline(obj):
    """Validate and atomically register a unique, explicitly specified candidate baseline."""
    if not isinstance(obj, dict):
        raise BaselineRegistrationError(
            {"code": "INVALID_BASELINE", "message": "Baseline record must be an object."}, 422
        )
    baseline_id = str(obj.get("baseline_id") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", baseline_id):
        raise BaselineRegistrationError(
            {"code": "INVALID_BASELINE_ID", "message": "A valid baseline_id is required."}, 422
        )
    if baseline_id == "V3.5":
        raise BaselineRegistrationError(
            {"code": "FROZEN_BASELINE_PROTECTED", "message": "The V3.5 reference cannot be registered or replaced."},
            409,
        )
    rule_spec = obj.get("rule_spec")
    validation_error = _candidate_rule_error(rule_spec)
    if validation_error:
        raise BaselineRegistrationError(
            {"code": "INVALID_RULE_SPEC", "message": validation_error}, 422
        )

    path = PARALLEL_ROOT / f"{baseline_id}.json"

    with _baseline_registry_lock():
        rule_spec = obj.get("rule_spec")
        validation_error = _candidate_rule_error(rule_spec)
        if validation_error:
            raise BaselineRegistrationError(
                {"code": "INVALID_RULE_SPEC", "message": validation_error}, 422
            )

        canonical_spec = _canonical_rule_spec(rule_spec)
        identity = _canonical_rule_signature(canonical_spec)
        record = dict(obj)
        record["rule_spec"] = canonical_spec
        record["canonical_signature"] = identity
        report = _baseline_pre_creation_report_locked(
            rule_spec,
            baseline_id=obj.get("candidate_id"),
            proposed_baseline_id=baseline_id,
            source=str(obj.get("rule_source") or "candidate"),
        )
        if report["decision"] == "DUPLICATE_REJECTED":
            matching_ids = report["matching_baseline_ids"]
            existing_id = matching_ids[0] if matching_ids else "UNKNOWN"
            canonical = next(
                (match for match in report["matching_baselines"] if match["baseline_id"] == existing_id),
                {},
            )
            raise BaselineRegistrationError({
                "code": "DUPLICATE_BASELINE",
                "message": f"Equivalent baseline rules are already registered as {', '.join(matching_ids)}.",
                "existing_baseline_id": existing_id,
                "canonical_baseline_id": report["canonical_baseline_id"],
                "existing_baseline_path": canonical.get("file_path"),
                "matching_baseline_ids": matching_ids,
                "normalized_rule_identity": identity,
                "comparison": "NORMALIZED_RULE_SPEC_IDENTITY",
                "pre_creation_report": report,
            }, 409)
        if report["decision"] == "COMPARISON_INCOMPLETE":
            raise BaselineRegistrationError({
                "code": "BASELINE_COMPARISON_INCOMPLETE",
                "message": "Baseline registration is blocked because the candidate or one or more existing records cannot be compared safely.",
                "normalized_rule_identity": identity,
                "pre_creation_report": report,
            }, 409)

        if path.exists():
            raise BaselineRegistrationError({
                "code": "BASELINE_ID_CONFLICT",
                "message": f"Baseline ID {baseline_id} already exists; existing records are never overwritten.",
                "existing_baseline_id": baseline_id,
                "existing_baseline_path": str(path),
                "normalized_rule_identity": identity,
            }, 409)

        record["pre_creation_report"] = report
        try:
            _atomic_json_write(path, record)
        except Exception as exc:
            may_have_persisted = (
                exc.may_have_persisted
                if isinstance(exc, _AtomicBaselineWriteError)
                else True
            )

            if not may_have_persisted:
                detail = {
                    "code": "BASELINE_PERSISTENCE_FAILED",
                    "message": "Baseline registration failed before a baseline file was saved.",
                    "baseline_saved": False,
                    "failed_stage": "baseline_persistence",
                }
            else:
                detail = {
                    "code": "BASELINE_PERSISTENCE_UNCERTAIN",
                    "message": "The baseline write failed after persistence may have begun. Inspect the registry before retrying.",
                    "baseline_saved": None,
                    "failed_stage": "baseline_persistence",
                }
            _logger.exception("Baseline persistence failed for %s", path)
            raise BaselinePersistenceError(detail) from exc
    return record



def _canonical_rule_signature(rule_spec):
    """Return stable canonical JSON; registration validates executability before using it."""
    return json.dumps(
        _canonical_rule_spec(rule_spec),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _baseline_pre_creation_report_locked(
    rule_spec, baseline_id=None, proposed_baseline_id=None, source="candidate"
):
    """Compare one proposed rule against a stable registry snapshot while the lock is held."""
    validation_error = _candidate_rule_error(rule_spec)
    if validation_error:
        return {
            "candidate_id": baseline_id,
            "proposed_baseline_id": proposed_baseline_id,
            "source": source,
            "rule_spec": rule_spec,
            "canonical_rule_spec": None,
            "plain_english_rule": None,
            "canonical_rule_identity": None,
            "canonical_baseline_id": None,
            "existing_baseline_count_checked": 0,
            "matching_baseline_ids": [],
            "matching_baselines": [],
            "uncomparable_records": [],
            "decision": "COMPARISON_INCOMPLETE",
            "comparison_error": validation_error,
        }

    canonical_spec = _canonical_rule_spec(rule_spec)
    identity = _canonical_rule_signature(canonical_spec)
    frozen_spec = FROZEN_V35_RULE_SPEC
    base_description = (
        "Protected V3.5 base rule: "
        + ", ".join(
            f"{key}={json.dumps(value, sort_keys=True)}"
            for key, value in sorted(frozen_spec.items())
        )
        + "."
        if canonical_spec.get("base_v35") is True
        else "No protected V3.5 base."
    )
    additional = canonical_spec.get("additional", [])
    additional_description = (
        "; ".join(
            f"{condition['feature']} {condition['op']} {condition['value']}"
            for condition in additional
        )
        if additional else "no additional conditions"
    )
    evaluation = canonical_spec.get("evaluation")
    categorized_settings = {
        "time_window": canonical_spec.get("time_window"),
        "market_regime_conditions": {
            key: canonical_spec[key]
            for key in ("market_regime", "market_state", "market_strong")
            if key in canonical_spec
        },
        "market_breadth_conditions": {
            key: canonical_spec[key]
            for key in ("market_breadth", "breadth", "breadth_positive")
            if key in canonical_spec
        },
        "stock_level_conditions": additional,
        "evaluation_settings": evaluation,
    }
    known_settings = {
        "base_v35", "additional", "time_window", "market_regime", "market_state",
        "market_strong", "market_breadth", "breadth", "breadth_positive", "evaluation",
    }
    other_settings = {
        key: value for key, value in canonical_spec.items() if key not in known_settings
    }
    if other_settings:
        categorized_settings["other_rule_settings"] = other_settings
    plain_english = f"{base_description} Additional stock-level conditions: {additional_description}."
    for label, value in categorized_settings.items():
        if value is not None and value != [] and value != {}:
            plain_english += f" {label.replace('_', ' ').capitalize()}: {json.dumps(value, sort_keys=True)}."

    existing = [{
        **dict(FROZEN_BASELINE),
        "baseline_id": "V3.5",
        "file_path": "app.main:FROZEN_BASELINE",
        "source": "FROZEN_BASELINE",
    }]
    uncomparable = []
    paths = sorted(PARALLEL_ROOT.glob("*.json"))
    for path in paths:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            uncomparable.append({
                "baseline_id": path.stem,
                "file_path": str(path),
                "reason": f"Could not read valid JSON: {type(exc).__name__}: {exc}",
            })
            continue
        if not isinstance(record, dict):
            uncomparable.append({
                "baseline_id": path.stem,
                "file_path": str(path),
                "reason": "Baseline JSON must contain an object.",
            })
            continue
        record = {**record, "file_path": str(path), "source": "parallel_baselines"}
        existing.append(record)

    matches = []
    for record in existing:
        existing_id = str(record.get("baseline_id") or record.get("experiment_id") or "UNKNOWN")
        existing_spec = record.get("rule_spec")
        if not isinstance(existing_spec, dict):
            uncomparable.append({
                "baseline_id": existing_id,
                "file_path": record["file_path"],
                "reason": "rule_spec is missing or is not an object.",
            })
            continue
        if record["source"] != "FROZEN_BASELINE":
            existing_error = _candidate_rule_error(existing_spec)
            if existing_error:
                uncomparable.append({
                    "baseline_id": existing_id,
                    "file_path": record["file_path"],
                    "reason": f"Candidate rule_spec is incomplete or unsupported: {existing_error}",
                })
                continue
        try:
            comparison_spec = (
                {"base_v35": True, "additional": []}
                if record["source"] == "FROZEN_BASELINE"
                else existing_spec
            )
            existing_identity = _canonical_rule_signature(comparison_spec)
            json.dumps(existing_spec, sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            uncomparable.append({
                "baseline_id": existing_id,
                "file_path": record["file_path"],
                "reason": f"rule_spec is not safely comparable: {type(exc).__name__}: {exc}",
            })
            continue
        if existing_identity == identity:
            matches.append({
                "baseline_id": existing_id,
                "file_path": record["file_path"],
                "match_type": (
                    "EXACT_RULE_SPEC_MATCH"
                    if json.dumps(existing_spec, sort_keys=True, separators=(",", ":"), allow_nan=False)
                    == json.dumps(rule_spec, sort_keys=True, separators=(",", ":"), allow_nan=False)
                    else "NORMALIZED_RULE_MATCH"
                ),
            })

    matches.sort(key=lambda item: (
        item["baseline_id"] != "V3.5",
        item["baseline_id"].casefold(),
        item["baseline_id"],
        item["file_path"],
    ))
    if matches:
        decision = "DUPLICATE_REJECTED"
    elif uncomparable:
        decision = "COMPARISON_INCOMPLETE"
    else:
        decision = "UNIQUE_RULE_ELIGIBLE"

    return {
        "candidate_id": baseline_id,
        "proposed_baseline_id": proposed_baseline_id,
        "source": source,
        "rule_spec": rule_spec,
        "canonical_rule_spec": canonical_spec,
        "plain_english_rule": plain_english,
        "rule_components": {
            "base_rule_reference": "V3.5" if canonical_spec.get("base_v35") is True else None,
            "frozen_v35_rule_spec": frozen_spec if canonical_spec.get("base_v35") is True else None,
            **categorized_settings,
        },
        "canonical_rule_identity": identity,
        "canonical_baseline_id": (
            matches[0]["baseline_id"]
            if len(matches) == 1 and not uncomparable
            else None
        ),
        "existing_baseline_count_checked": len(paths) + 1,
        "matching_baseline_ids": [match["baseline_id"] for match in matches],
        "matching_baselines": matches,
        "uncomparable_records": uncomparable,
        "decision": decision,
    }


def baseline_pre_creation_report(
    rule_spec, candidate_id=None, proposed_baseline_id=None, source="candidate"
):
    """Return a read-only comparison report for a proposed baseline rule.

    This path intentionally does not acquire the registry file lock. The preview
    and advisory prechecks must remain filesystem side-effect free, so they read
    the current registry snapshot without creating or updating the lock file.

    If the registry is changing concurrently, the snapshot may include a transient
    or partially written JSON file. Those records are surfaced in
    ``uncomparable_records`` and the report falls back to
    ``COMPARISON_INCOMPLETE`` rather than silently omitting the record from the
    duplicate scan.
    """
    return _baseline_pre_creation_report_locked(
        rule_spec,
        baseline_id=candidate_id,
        proposed_baseline_id=proposed_baseline_id,
        source=source,
    )


def baseline_duplicate_audit():
    """Read-only audit of normalized rule identities and definitions that cannot be compared."""
    records = [{
        **dict(FROZEN_BASELINE),
        "file_path": "app.main:FROZEN_BASELINE",
        "source": "FROZEN_BASELINE",
    }]
    uncomparable = []
    json_paths = sorted(PARALLEL_ROOT.glob("*.json"))
    for path in json_paths:
        try:
            baseline = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            uncomparable.append({
                "baseline_id": path.stem,
                "file_path": str(path),
                "reason": f"Could not read valid JSON: {type(exc).__name__}: {exc}",
            })
            continue
        if not isinstance(baseline, dict):
            uncomparable.append({
                "baseline_id": path.stem,
                "file_path": str(path),
                "reason": "Baseline JSON must contain an object.",
            })
            continue
        records.append({**baseline, "file_path": str(path), "source": "parallel_baselines"})

    groups = {}
    entries = []
    for baseline in records:
        baseline_id = str(baseline.get("baseline_id") or baseline.get("experiment_id") or "UNKNOWN")
        spec = baseline.get("rule_spec")
        if not isinstance(spec, dict):
            uncomparable.append({
                "baseline_id": baseline_id,
                "file_path": baseline["file_path"],
                "reason": "rule_spec is missing or is not an object; title-based inference is not used.",
            })
            continue
        if baseline["source"] != "FROZEN_BASELINE":
            validation_error = _candidate_rule_error(spec)
            if validation_error:
                uncomparable.append({
                    "baseline_id": baseline_id,
                    "file_path": baseline["file_path"],
                    "reason": f"Candidate rule_spec is incomplete or unsupported: {validation_error}",
                })
                continue
        try:
            identity = _canonical_rule_signature(spec)
            exact_identity = json.dumps(spec, sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            uncomparable.append({
                "baseline_id": baseline_id,
                "file_path": baseline["file_path"],
                "reason": f"rule_spec is not safely comparable: {type(exc).__name__}: {exc}",
            })
            continue
        entry = {
            "baseline_id": baseline_id,
            "name": baseline.get("name") or baseline.get("title") or baseline_id,
            "source": baseline["source"],
            "file_path": baseline["file_path"],
            "rule_spec": spec,
            "signature": identity,
            "normalized_rule_identity": identity,
            "exact_rule_identity": exact_identity,
        }
        entries.append(entry)
        groups.setdefault(identity, []).append(entry)

    duplicate_groups = []
    for identity, members in groups.items():
        if len(members) > 1:
            ordered = sorted(members, key=_baseline_record_sort_key)
            classification = (
                "EXACT_RULE_SPEC_DUPLICATE"
                if len({entry["exact_rule_identity"] for entry in ordered}) == 1
                else "NORMALIZED_RULE_EQUIVALENT_DUPLICATE"
            )
            duplicate_groups.append({
                "canonical_baseline_id": ordered[0]["baseline_id"],
                "canonical_file_path": ordered[0]["file_path"],
                "duplicate_baseline_ids": [entry["baseline_id"] for entry in ordered[1:]],
                "members": [{
                    "baseline_id": entry["baseline_id"],
                    "name": entry["name"],
                    "source": entry["source"],
                    "file_path": entry["file_path"],
                } for entry in ordered],
                "rule_spec": ordered[0]["rule_spec"],
                "signature": identity,
                "normalized_rule_identity": identity,
                "status": classification,
                "classification": classification,
            })
    duplicate_groups.sort(key=lambda group: (group["canonical_baseline_id"].casefold(), group["canonical_file_path"]))

    v35_matches = [
        entry for entry in entries
        if entry["baseline_id"] == "V3.5" and entry["source"] == "FROZEN_BASELINE"
    ]
    potential_members = []
    for entry in entries:
        if entry["baseline_id"] == "V3.5" or not isinstance(entry["rule_spec"], dict):
            continue
        spec = entry["rule_spec"]
        if _candidate_rule_error(spec) is None:
            canonical = _canonical_rule_spec(spec)
            if canonical.get("base_v35") is True and not canonical.get("additional"):
                potential_members.append(entry)
    potentially_equivalent_groups = []
    if v35_matches and potential_members:
        ordered = sorted(potential_members, key=_baseline_record_sort_key)
        potentially_equivalent_groups.append({
            "canonical_baseline_id": "V3.5",
            "canonical_file_path": "app.main:FROZEN_BASELINE",
            "potentially_equivalent_baseline_ids": [entry["baseline_id"] for entry in ordered],
            "members": [{
                "baseline_id": "V3.5",
                "file_path": "app.main:FROZEN_BASELINE",
            }] + [{
                "baseline_id": entry["baseline_id"],
                "file_path": entry["file_path"],
            } for entry in ordered],
            "status": "POTENTIAL_EQUIVALENCE_UNPROVEN",
            "reason": "An empty base_v35 candidate extension may evaluate like V3.5, but the rule schemas and authoritative evaluator definitions are not proven interchangeable.",
        })

    frozen_rule_unchanged = FROZEN_BASELINE.get("rule_spec") == FROZEN_V35_RULE_SPEC
    return {
        "status": "DUPLICATES_FOUND" if duplicate_groups else "NO_EXACT_DUPLICATES_FOUND",
        "read_only": True,
        "baseline_count": len(records),
        "records_examined": 1 + len(json_paths),
        "baseline_files_examined": len(json_paths),
        "unique_rule_count": len(groups),
        "duplicate_group_count": len(duplicate_groups),
        "duplicate_baselines_count": sum(len(group["duplicate_baseline_ids"]) for group in duplicate_groups),
        "duplicate_groups": duplicate_groups,
        "potentially_equivalent_groups": potentially_equivalent_groups,
        "uncomparable_count": len(uncomparable),
        "uncomparable_records": uncomparable,
        "frozen_v35": {
            "present": bool(v35_matches),
            "original_rule_definition_unchanged": frozen_rule_unchanged,
            "canonical_rule_spec": FROZEN_V35_RULE_SPEC,
        },
        "canonical_selection_rule": "Prefer V3.5 when it is an exact-identity member; otherwise choose the lexicographically smallest baseline ID, then file path. Selection is read-only.",
        "baselines": [{key: value for key, value in entry.items() if key != "signature"} for entry in entries],
        "limitations": [
            "Identity normalizes JSON object key order and candidate condition order/value formatting only where the V7 evaluator confirms conjunction and numeric-float semantics.",
            "Different rule expressions or schemas are not mathematically equated; uncertain V3.5 relationships are reported as potential equivalence only.",
            "Missing, malformed, and unsupported rule specifications are listed without title-based inference.",
            "The audit does not modify or delete baseline files.",
        ],
    }


def baseline_resolution_proposal_preview():
    """Validate the Stage 6 proposal against current records without persisting decisions."""
    try:
        ledger_status = read_baseline_resolution_ledger()
    except BaselineResolutionLedgerError as exc:
        raise HTTPException(status_code=409, detail={
            "code": exc.code,
            "message": f"Resolution preview blocked: {exc.message}",
        }) from exc

    audit = baseline_duplicate_audit()
    actual_groups = {
        group["normalized_rule_identity"]: group
        for group in audit["duplicate_groups"]
    }
    actual_identities = {
        record["baseline_id"]: record["normalized_rule_identity"]
        for record in audit["baselines"]
    }
    actual_records = {
        record["baseline_id"]: record
        for record in audit["baselines"]
        if record["source"] == "parallel_baselines"
    }
    ledger_decisions = ledger_status["ledger"]["decisions"]
    preview_groups = []

    for proposal in _BASELINE_RESOLUTION_PROPOSAL_GROUPS:
        expected_signature = _canonical_rule_signature(
            proposal["canonical_rule_spec"]
        )
        expected_fingerprint = hashlib.sha256(
            expected_signature.encode("utf-8")
        ).hexdigest()
        group = actual_groups.get(expected_signature)
        actual_fingerprint = (
            hashlib.sha256(group["normalized_rule_identity"].encode("utf-8")).hexdigest()
            if group is not None
            else None
        )
        expected_ids = {
            proposal["representative_id"],
            *proposal["source_ids"],
        }
        actual_ids = (
            {member["baseline_id"] for member in group["members"]}
            if group is not None
            else set()
        )
        group_valid = (
            group is not None
            and expected_fingerprint == proposal["fingerprint"]
            and actual_fingerprint == proposal["fingerprint"]
            and actual_ids == expected_ids
            and all(
                actual_identities.get(baseline_id) == expected_signature
                for baseline_id in expected_ids
            )
        )

        relationships = []
        for source_id in proposal["source_ids"]:
            decisions = [
                decision
                for decision in ledger_decisions
                if decision["source_baseline_id"] == source_id
            ]
            active_decision = next(
                (
                    decision for decision in reversed(decisions)
                    if decision["status"] in {"proposed", "approved"}
                ),
                None,
            )
            latest_decision = decisions[-1] if decisions else None
            decision = active_decision or latest_decision
            decision_matches = (
                decision is None
                or (
                    decision["representative_baseline_id"]
                    == proposal["representative_id"]
                    and decision["canonical_rule_fingerprint"]
                    == proposal["fingerprint"]
                )
            )
            if not group_valid or not decision_matches:
                approval_state = "CONFLICT"
            elif decision is None:
                approval_state = "NOT_RECORDED"
            else:
                approval_state = decision["status"].upper()
            relationships.append({
                "source_baseline_id": source_id,
                "proposed_representative_id": proposal["representative_id"],
                "canonical_rule_fingerprint": proposal["fingerprint"],
                "proposal_status": "PROPOSED" if group_valid else "CONFLICT",
                "approval_state": approval_state,
                "activation_state": "NOT_ACTIVATED",
                "decision_id": decision["decision_id"] if decision else None,
            })

        preview_groups.append({
            "group_id": proposal["group_id"],
            "status": "PROPOSED" if group_valid else "CONFLICT",
            "representative_id": proposal["representative_id"],
            "source_ids": list(proposal["source_ids"]),
            "canonical_rule_spec": proposal["canonical_rule_spec"],
            "canonical_rule_fingerprint": proposal["fingerprint"],
            "registry_members": sorted(actual_ids),
            "relationships": relationships,
        })

    roles = {}
    for proposal in _BASELINE_RESOLUTION_PROPOSAL_GROUPS:
        roles[proposal["representative_id"]] = "PROPOSED_REPRESENTATIVE"
        for source_id in proposal["source_ids"]:
            roles[source_id] = "PROPOSED_SUPERSEDED_CANDIDATE"

    inventory = []
    for baseline_id, record in actual_records.items():
        classification = roles.get(baseline_id)
        if classification is None:
            classification = (
                "UNIQUE_COMPARABLE_NOT_PROPOSED"
                if baseline_id in _BASELINE_RESOLUTION_INVENTORY_ONLY_IDS
                else "UNCLASSIFIED_REGISTRY_RECORD"
            )
        inventory.append({
            "baseline_id": baseline_id,
            "classification": classification,
            "canonical_rule_fingerprint": hashlib.sha256(
                record["normalized_rule_identity"].encode("utf-8")
            ).hexdigest(),
        })
    unresolved_records = []
    for record in audit["uncomparable_records"]:
        baseline_id = record["baseline_id"]
        if baseline_id not in _BASELINE_RESOLUTION_UNRESOLVED_IDS:
            classification = "UNCLASSIFIED_UNCOMPARABLE_RECORD"
        else:
            classification = "UNRESOLVED_UNCOMPARABLE"
        unresolved_records.append({
            "baseline_id": baseline_id,
            "classification": classification,
            "reason": record["reason"],
        })
        inventory.append({
            "baseline_id": baseline_id,
            "classification": classification,
            "canonical_rule_fingerprint": None,
            "reason": record["reason"],
        })

    expected_inventory_ids = {
        proposal["representative_id"]
        for proposal in _BASELINE_RESOLUTION_PROPOSAL_GROUPS
    }
    expected_inventory_ids.update(
        baseline_id
        for proposal in _BASELINE_RESOLUTION_PROPOSAL_GROUPS
        for baseline_id in proposal["source_ids"]
    )
    expected_inventory_ids.update(_BASELINE_RESOLUTION_UNRESOLVED_IDS)
    expected_inventory_ids.update(_BASELINE_RESOLUTION_INVENTORY_ONLY_IDS)
    inventory_ids = [record["baseline_id"] for record in inventory]
    inventory_valid = (
        len(inventory_ids) == len(set(inventory_ids))
        and set(inventory_ids) == expected_inventory_ids
        and all(
            record["classification"] != "UNCLASSIFIED_REGISTRY_RECORD"
            and record["classification"] != "UNCLASSIFIED_UNCOMPARABLE_RECORD"
            for record in inventory
        )
    )

    return {
        "status": (
            "READY_FOR_REVIEW"
            if inventory_valid
            and all(group["status"] == "PROPOSED" for group in preview_groups)
            else "CONFLICT"
        ),
        "read_only": True,
        "approval_required": True,
        "activation_supported": False,
        "ledger": {
            "status": ledger_status["status"],
            "exists": ledger_status["exists"],
            "integrity": ledger_status["integrity"],
        },
        "groups": preview_groups,
        "relationship_count": sum(
            len(group["relationships"]) for group in preview_groups
        ),
        "registry_inventory_status": "COMPLETE" if inventory_valid else "CONFLICT",
        "registry_record_count": len(inventory),
        "registry_inventory": sorted(
            inventory, key=lambda item: item["baseline_id"]
        ),
        "unresolved_records": sorted(
            unresolved_records, key=lambda item: item["baseline_id"]
        ),
    }


def baseline_observation_matrix():
    """Truthful observation layer: reports collection coverage and only uses explicit evaluation artifacts for performance claims."""
    days=raw_matrix()
    baselines=[FROZEN_BASELINE]+load_parallel_baselines()
    out=[]
    for d in days:
        row={"date":d["date"],"data_complete":d["stock_days"]==10,"stock_days":d["stock_days"],"complete_candles":d["complete"],"baselines":[]}
        for b in baselines:
            bid=b.get("baseline_id") or b.get("experiment_id")
            row["baselines"].append({"baseline_id":bid,"name":b.get("name") or b.get("title"),"status":"OBSERVING" if b.get("frozen") else b.get("status","UNKNOWN"),"performance":baseline_daily_status(d["date"],bid)})
        out.append(row)
    return out


def _candidate_condition_from_label(label):
    m=str(label).lower()
    if "relative volume" in m: return {"feature":"rvol_20","op":">=","value":1.2}
    if "vwap position" in m or "session vwap" in m or "distance from vwap" in m: return {"feature":"vwap_distance","op":">=","value":0.0}
    if "vwap slope" in m: return {"feature":"vwap_slope","op":">=","value":0.0}
    if "momentum 5" in m: return {"feature":"momentum_5m","op":">=","value":0.0}
    if "momentum 15" in m: return {"feature":"momentum_15m","op":">=","value":0.0}
    if "volume acceleration" in m: return {"feature":"rvol_20","op":">=","value":1.5}
    if "volatility" in m: return {"feature":"volatility_20","op":">=","value":0.0}
    if "consecutive" in m: return {"feature":"return_1m","op":">=","value":0.0}
    return {"feature":"return_1m","op":">=","value":0.0}

def _normalize_condition(cond):
    if not isinstance(cond, dict):
        return None
    feature=str(cond.get("feature", "")).strip()
    op=str(cond.get("op", ">=")).strip()
    value=cond.get("value")
    if not feature:
        return None
    try:
        if isinstance(value, bool):
            value_norm=value
        else:
            value_norm=float(value)
            if value_norm.is_integer():
                value_norm=int(value_norm)
    except Exception as exc:
        value_norm=str(value).strip()
    normalized={"feature":feature,"op":op,"value":value_norm}
    for key, extra_value in cond.items():
        if key not in {"feature", "op", "value"}:
            normalized[str(key)]=extra_value
    return normalized

_ALLOWED_CANDIDATE_FEATURES = {
    "rvol_20", "vwap_distance", "vwap_slope", "momentum_5m",
    "momentum_15m", "volatility_20", "return_1m",
}
_ALLOWED_CANDIDATE_OPERATORS = {">=", ">", "<=", "<", "=="}

def _canonical_rule_spec(rule_spec):
    """Normalize rule formatting and sort conjunctive conditions without dropping any."""
    rule_spec=rule_spec if isinstance(rule_spec, dict) else {}
    base=bool(rule_spec.get("base_v35", True))
    additional=[]
    for cond in rule_spec.get("additional",[]) or []:
        c=_normalize_condition(cond)
        if not c:
            continue
        additional.append(c)
    additional=sorted(additional,key=lambda x:json.dumps(x,sort_keys=True,separators=(",",":")))
    canonical={"base_v35":base,"additional":additional}
    for key, value in rule_spec.items():
        if key not in {"base_v35", "additional"}:
            canonical[str(key)]=value
    return canonical

def _candidate_rule_error(rule_spec):
    """Return a clear validation error for a malformed or non-executable candidate rule."""
    if not isinstance(rule_spec, dict):
        return "rule_spec must be an object"
    if rule_spec.get("base_v35") is not True:
        return "candidate must preserve base_v35=true; V3.5 cannot be replaced"
    if "additional" not in rule_spec:
        return "rule_spec.additional is required"
    conditions=rule_spec["additional"]
    if not isinstance(conditions, list):
        return "rule_spec.additional must be a list"
    for i, raw in enumerate(conditions):
        if not isinstance(raw, dict) or not {"feature", "op", "value"}.issubset(raw):
            return f"additional condition {i+1} must define feature, op and value"
        c=_normalize_condition(raw)
        if not c:
            return f"additional condition {i+1} is invalid"
        if c["feature"] not in _ALLOWED_CANDIDATE_FEATURES:
            return f"unsupported feature in condition {i+1}: {c['feature']}"
        if c["op"] not in _ALLOWED_CANDIDATE_OPERATORS:
            return f"unsupported operator in condition {i+1}: {c['op']}"
        if isinstance(c["value"], bool):
            return f"condition {i+1} value must be numeric"
        try:
            value=float(c["value"])
        except (TypeError, ValueError, OverflowError):
            return f"condition {i+1} value must be numeric"
        if value != value or value in (float("inf"), float("-inf")):
            return f"condition {i+1} value must be finite"
    try:
        json.dumps(rule_spec, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError, OverflowError):
        return "rule_spec must contain only JSON-safe finite values"
    return None

def _rule_signature(rule_spec):
    return _canonical_rule_signature(rule_spec)

def _baseline_factors(baseline):
    """Human-readable factor lineage for a frozen baseline."""
    rule=_candidate_rule_spec(baseline)
    if rule is None:
        return []
    spec=_canonical_rule_spec(rule)
    factors=list(V35_BASE_FACTORS) if spec["base_v35"] else []
    for c in spec["additional"]:
        factors.append(f"{c['feature']} {c['op']} {c['value']}")
    return factors

def _research_exclusion_registry():
    """Build the research exclusion set from frozen baselines and prior candidate artifacts."""
    frozen=[FROZEN_BASELINE]+load_parallel_baselines()
    frozen_entries=[]
    signatures=set()
    titles=set()
    hypotheses=set()
    for b in frozen:
        rule_status, _ = _candidate_rule_spec_status(b)
        rule = _candidate_rule_spec(b)
        spec=_canonical_rule_spec(rule) if rule is not None else None
        sig=_rule_signature(spec) if spec is not None else None
        if sig is not None:
            signatures.add(sig)
        title=str(b.get("name") or b.get("title") or "").strip().lower()
        hyp=str(b.get("hypothesis") or "").strip().lower()
        if title: titles.add(title)
        if hyp: hypotheses.add(hyp)
        frozen_entries.append({
            "baseline_id":b.get("baseline_id") or b.get("experiment_id"),
            "name":b.get("name") or b.get("title"),
            "status":b.get("status","FROZEN"),
            "factors":_baseline_factors(b),
            "rule_spec":spec,
            "canonical_signature":sig,
            "rule_spec_status":rule_status,
        })

    # Previously proposed candidates are also excluded so repeated clicks do not
    # recreate the same research ideas before the user freezes them.
    prior_entries=[]
    prior_signatures=set(signatures)
    prior_titles=set(titles)
    prior_hypotheses=set(hypotheses)
    for c in load_candidate_hypotheses():
        rule_status, _ = _candidate_rule_spec_status(c)
        rule = _candidate_rule_spec(c)
        spec=_canonical_rule_spec(rule) if rule is not None else None
        sig=_rule_signature(spec) if spec is not None else None
        if sig is not None:
            prior_signatures.add(sig)
        title=str(c.get("title") or "").strip().lower()
        hyp=str(c.get("hypothesis") or "").strip().lower()
        if title: prior_titles.add(title)
        if hyp: prior_hypotheses.add(hyp)
        prior_entries.append({
            "candidate_id":c.get("candidate_id"),
            "status":c.get("status","PROPOSED"),
            "factors":_baseline_factors(c),
            "canonical_signature":sig,
            "rule_spec_status":rule_status,
        })
    return {
        "frozen":frozen_entries,
        "prior_candidates":prior_entries,
        "excluded_signatures":prior_signatures,
        "excluded_titles":prior_titles,
        "excluded_hypotheses":prior_hypotheses,
    }

def _filter_new_candidates(candidates, exclusions):
    new=[]
    seen=set(exclusions["excluded_signatures"])
    seen_titles=set(exclusions["excluded_titles"])
    seen_hypotheses=set(exclusions["excluded_hypotheses"])
    for c in candidates or []:
        raw_spec=c.get("rule_spec") or {"base_v35":True,"additional":[]}
        if _candidate_rule_error(raw_spec):
            continue
        spec=_canonical_rule_spec(raw_spec)
        sig=_rule_signature(spec)
        title=str(c.get("title") or "").strip().lower()
        hyp=str(c.get("hypothesis") or "").strip().lower()
        # A candidate is new only if its executable factor combination is new.
        if sig in seen or title in seen_titles or hyp in seen_hypotheses:
            continue
        c["rule_spec"]=spec
        c["canonical_signature"]=sig
        c["factors"]=_baseline_factors(c)
        new.append(c)
        seen.add(sig)
        if title: seen_titles.add(title)
        if hyp: seen_hypotheses.add(hyp)
    return new

def generate_parallel_candidates():
    """Generate a large, deterministic library of genuinely distinct rule combinations.

    This is deliberately broader than the first small research menu.  It is used as a
    safe fallback when the AI provider is unavailable and as a second-pass source when
    the AI returns only combinations that are already excluded.
    """
    feature_specs = [
        ("Relative Volume", "rvol_20", [1.1, 1.2, 1.5, 2.0], "Participation strength"),
        ("VWAP Distance", "vwap_distance", [0.0, 0.0005, 0.001, 0.002], "Price positioning versus VWAP"),
        ("VWAP Slope", "vwap_slope", [0.0, 0.0001, 0.0005], "Directional VWAP slope"),
        ("Momentum 5m", "momentum_5m", [0.0, 0.001, 0.002, 0.005], "Short-window persistence"),
        ("Momentum 15m", "momentum_15m", [0.0, 0.002, 0.005, 0.01], "Longer intraday persistence"),
        ("Volatility 20", "volatility_20", [0.001, 0.002, 0.005, 0.01], "Stock volatility regime"),
        ("Return 1m", "return_1m", [0.0, 0.0005, 0.001, 0.002], "Immediate price confirmation"),
    ]
    # Bounded combinations: singles, pairs and selected triples.  This gives the
    # research button a large search space without becoming an unbounded optimizer.
    out=[]
    import itertools
    for name, feature, thresholds, reason in feature_specs:
        for threshold in thresholds:
            out.append(_make_generated_candidate(
                [(feature, ">=", threshold)],
                f"{name} >= {threshold:g}", reason, "INTERACTION"))

    for i in range(len(feature_specs)):
        for j in range(i + 1, len(feature_specs)):
            a,b=feature_specs[i],feature_specs[j]
            # Pair a small number of economically distinct thresholds rather than
            # every Cartesian product.
            ta=a[2][1:3] if len(a[2]) > 2 else a[2]
            tb=b[2][1:3] if len(b[2]) > 2 else b[2]
            for va in ta:
                for vb in tb:
                    out.append(_make_generated_candidate(
                        [(a[1], ">=", va), (b[1], ">=", vb)],
                        f"{a[0]} >= {va:g} + {b[0]} >= {vb:g}",
                        f"Test whether {a[0]} >= {va:g} and {b[0]} >= {vb:g} add incremental information together.",
                        "MULTI_FEATURE"))

    # A curated triple layer gives the agent additional room after many candidates
    # have already been frozen/observed.
    triples=[
        ("rvol_20",1.2,"vwap_distance",0.0005,"momentum_5m",0.001),
        ("rvol_20",1.5,"vwap_slope",0.0001,"momentum_15m",0.002),
        ("rvol_20",1.2,"momentum_5m",0.001,"return_1m",0.0005),
        ("vwap_distance",0.0005,"vwap_slope",0.0001,"momentum_15m",0.002),
        ("vwap_distance",0.001,"momentum_5m",0.002,"return_1m",0.001),
        ("volatility_20",0.005,"rvol_20",1.5,"momentum_5m",0.001),
        ("volatility_20",0.005,"vwap_distance",0.0005,"return_1m",0.0005),
        ("momentum_5m",0.002,"momentum_15m",0.005,"rvol_20",1.2),
        ("momentum_15m",0.005,"vwap_slope",0.0001,"rvol_20",1.2),
        ("return_1m",0.001,"rvol_20",1.5,"vwap_distance",0.001),
    ]
    for f1,v1,f2,v2,f3,v3 in triples:
        out.append(_make_generated_candidate(
            [(f1,">=",v1),(f2,">=",v2),(f3,">=",v3)],
            " + ".join(f"{name} >= {value:g}" for name, feature, thresholds, reason2 in feature_specs for value in ([v1] if feature==f1 else [v2] if feature==f2 else [v3] if feature==f3 else [])),
            f"Test whether {f1} >= {v1:g}, {f2} >= {v2:g}, and {f3} >= {v3:g} add incremental information together.",
            "MULTI_FEATURE"))
    return out

def _make_generated_candidate(conditions, label, reason, change_type):
    spec={"base_v35":True,"additional":[{"feature":f,"op":op,"value":v} for f,op,v in conditions]}
    title=f"V3.5 + {label}"
    return {
        "title":title,
        "hypothesis":reason,
        "change_type":change_type,
        "why_considered":reason,
        "research_basis":["Existing V3.5 frozen interaction structure","Predeclared intraday feature family","New executable factor combination"],
        "backend_reasoning":["Preserve V3.5 as the immutable control","Add only predeclared conditions","Test incremental information rather than replacing the baseline","Require unseen, cost, regime and prospective validation"],
        "proposed_changes":["Keep V3.5 frozen conditions unchanged",f"Add condition set: {label}","Compare incremental signal quality against V3.5"],
        "validation":["Historical split","Unseen split","Walk-forward","Costs/slippage","Benchmark comparison","Regime robustness","Prospective parallel observation"],
        "guardrails":["Freeze the exact rule before prospective evaluation","Do not tune from target-day outcome","No look-ahead or future-derived thresholds","New candidate gets its own ID and lineage"],
        "rule_spec":spec,
    }

def freeze_parallel_candidate(candidate,parent_id="V3.5"):
    title=str(candidate.get("title","")).strip(); hypothesis=str(candidate.get("hypothesis","")).strip()
    raw_spec=candidate.get("rule_spec")
    report = baseline_pre_creation_report(
        raw_spec,
        candidate_id=candidate.get("candidate_id"),
        source="candidate",
    )
    if report["decision"] != "UNIQUE_RULE_ELIGIBLE":
        status_code = 422 if report.get("comparison_error") else 409
        error_code = (
            "INVALID_RULE_SPEC" if report.get("comparison_error")
            else "DUPLICATE_BASELINE" if report["decision"] == "DUPLICATE_REJECTED"
            else "BASELINE_COMPARISON_INCOMPLETE"
        )
        raise HTTPException(status_code=status_code, detail={
            "code": error_code,
            "message": (
                "Candidate rule is invalid."
                if report.get("comparison_error")
                else "Candidate rule cannot be registered until comparison is complete."
            ),
            "existing_baseline_id": (
                report["matching_baselines"][0]["baseline_id"]
                if report["matching_baselines"] else None
            ),
            "canonical_baseline_id": report["canonical_baseline_id"],
            "existing_baseline_path": (
                report["matching_baselines"][0]["file_path"]
                if report["matching_baselines"] else None
            ),
            "matching_baseline_ids": report["matching_baseline_ids"],
            "canonical_rule_identity": report["canonical_rule_identity"],
            "normalized_rule_identity": report["canonical_rule_identity"],
            "pre_creation_report": report,
        })
    candidate_spec=_canonical_rule_spec(raw_spec)
    candidate_sig=_rule_signature(candidate_spec)
    bid=f"CB-{datetime.now().strftime('%Y%m%d_%H%M%S')}-{uuid.uuid4().hex[:5].upper()}"
    obj={"baseline_id":bid,"candidate_id":candidate.get("candidate_id"),"rule_source":"candidate","name":title,"parent_experiment_id":parent_id,"parent_baseline_id":parent_id,"status":"FROZEN_CANDIDATE_OBSERVING","frozen":True,"official_baseline":False,"hypothesis":hypothesis,"change_type":candidate.get("change_type","NEW_HYPOTHESIS"),"why_considered":candidate.get("why_considered",""),"research_basis":candidate.get("research_basis",[]),"backend_reasoning":candidate.get("backend_reasoning",[]),"proposed_changes":candidate.get("proposed_changes",[]),"required_validation":candidate.get("validation",[]),"guardrails":candidate.get("guardrails",[]),"observation_start":datetime.now().date().isoformat(),"created_at":now(),"research_origin":"AI_RESEARCH_WORKSPACE","candidate_status":"FROZEN_OBSERVING","rule_spec":candidate_spec,"canonical_signature":candidate_sig,"factors":_baseline_factors({"rule_spec":candidate_spec})}
    obj=save_parallel_baseline(obj)
    current_candidate_id=str(candidate.get("candidate_id") or "")
    try:
        for p in CANDIDATE_ROOT.glob("*.json"):
            c=_safe_json_file(p) if '_safe_json_file' in globals() else None
            if c and current_candidate_id and str(c.get("candidate_id") or "")==current_candidate_id:
                c["status"]="FROZEN"; c["baseline_id"]=bid; c["canonical_signature"]=candidate_sig; c["updated_at"]=now(); p.write_text(json.dumps(c,indent=2),encoding="utf-8")
    except Exception as exc:
        _logger.exception("Baseline %s was saved but candidate metadata update failed", bid)
        raise HTTPException(status_code=500, detail={
            "code": "BASELINE_FREEZE_PARTIAL_FAILURE",
            "message": "The baseline was saved, but candidate metadata could not be updated; the baseline was not rolled back.",
            "baseline_id": bid,
            "baseline_saved": True,
            "failed_stage": "candidate_metadata_update",
            "error": "See server logs for the underlying metadata write failure.",
        }) from exc
    return obj

def snapshot():
    matrix=raw_matrix(); complete_days=sum(1 for d in matrix if d["stock_days"]==len(UNIVERSE)); ctrl=latest_controller(); reg=registry()
    return {"api_status":"OK","frozen_baseline":"V3.5","frozen":True,"frozen_hypothesis":FROZEN_BASELINE["hypothesis"],"maturity_gate":(ctrl or {}).get("maturity_gate","EARLY_OBSERVATION"),"mode":(ctrl or {}).get("mode","OBSERVATION_ONLY"),"decision":(ctrl or {}).get("decision","WAITING_FOR_CONTROLLER"),"oos_days":complete_days,"target_days":15,"stocks":10,"latest_collection_date":matrix[0]["date"] if matrix else None,"current_date":datetime.now().date().isoformat(),"prospective_days":[{"date":d["date"],"status":"COMPLETE" if d["stock_days"]==len(UNIVERSE) else ("PARTIAL" if d["stock_days"] else "MISSING"),"stock_days":d["stock_days"],"complete":d["complete"],"signal_window_complete":d.get("signal_window_complete",0),"signal_window_eligible":d.get("signal_window_eligible",False)} for d in matrix],"matrix":matrix,"latest_controller_run":ctrl,"run":_run.copy(),"auto_mode":load_auto(),"experiment_counts":reg["counts"],"parallel_baselines":load_parallel_baselines(),"observation_matrix":baseline_observation_matrix(),"evaluation":evaluation_state() if "evaluation_state" in globals() else {"configured":evaluator_package_available(),"auto_evaluate":AUTO_EVALUATE},"research_engine":{"parallel_baselines":len(load_parallel_baselines()),"completed_days":complete_days,"daily_evaluation_ready":complete_days>0,"can_run_research_cycle":complete_days>0}}

def evaluator_package_available():
    return (V35_EVALUATOR_ROOT / "agent" / "v35_evaluator.py").exists() and (V35_EVALUATOR_ROOT / "agent" / "cli.py").exists()

def run_existing_v35_evaluator():
    """Run the project's existing V35 evaluator read-only after collection.

    This is intentionally the existing V0.8.2 evaluator, not a replacement
    implementation of the frozen rule. It reads the already-produced V35
    validation artifacts and writes a dated evidence-analysis snapshot.
    """
    if not evaluator_package_available():
        return {"status":"NOT_AVAILABLE","message":f"V35 evaluator package not found at {V35_EVALUATOR_ROOT}"}
    cmd=[PYTHON,"-m","agent.cli","evaluate-v35","--source-root",str(LAB_ROOT)]
    try:
        p=subprocess.run(cmd,cwd=str(V35_EVALUATOR_ROOT),capture_output=True,text=True,timeout=1800,shell=False)
        out=(p.stdout or "")+("\n"+p.stderr if p.stderr else "")
        return {"status":"SUCCEEDED" if p.returncode==0 else "FAILED","exit_code":p.returncode,"output":out[-16000:],"evaluator_root":str(V35_EVALUATOR_ROOT),"command":" ".join(cmd)}
    except Exception as e:
        return {"status":"FAILED","message":str(e),"evaluator_root":str(V35_EVALUATOR_ROOT)}

def evaluation_state():
    comp=parameterized_comparison()
    return {"configured":evaluator_package_available(),"parameterized_engine":True,"auto_evaluate":AUTO_EVALUATE,"evaluator_root":str(V35_EVALUATOR_ROOT),"forward_minutes":EVAL_FORWARD_MINUTES,"round_trip_cost":EVAL_ROUND_TRIP_COST,"comparison":comp}

def _current_day_collection_status():
    """Return the current NSE session's raw collection status without changing any files."""
    local_now = datetime.now().astimezone()
    day = local_now.date().isoformat()
    row = next((x for x in raw_matrix() if x.get("date") == day), None)
    if not row:
        return {"date": day, "stock_days": 0, "complete": 0, "complete_day": False, "stocks": []}
    return {
        "date": day,
        "stock_days": row.get("stock_days", 0),
        "complete": row.get("complete", 0),
        "complete_day": row.get("complete", 0) >= len(UNIVERSE),
        "signal_window_complete": row.get("signal_window_complete", 0),
        "signal_window_eligible": row.get("signal_window_eligible", False),
        "stocks": row.get("stocks", []),
    }

def _retry_current_day_collection(max_attempts=3, delay_seconds=10):
    """Retry only today's raw V35 collection until all 10 stocks are complete or attempts are exhausted.

    Partial current-day files are deleted before each retry so the official collector can request
    them again. No prior prospective date is touched and no candles are synthesized.
    """
    import time as _time
    collector_root = LAB_ROOT / "intraday_v35_oos_collector"
    collector_script = collector_root / "run_v35_oos_collector.py"
    if not collector_script.exists():
        return {"status":"COLLECTOR_NOT_FOUND","attempts":0,"final":_current_day_collection_status(),"runs":[]}

    runs=[]
    initial=_current_day_collection_status()
    if initial["complete_day"]:
        return {"status":"ALREADY_COMPLETE","attempts":0,"final":initial,"runs":runs}

    for attempt in range(1, max_attempts + 1):
        repair=repair_current_day_partial_v35_files()
        cmd=[PYTHON, str(collector_script)]
        try:
            proc=subprocess.run(cmd,cwd=str(collector_root),capture_output=True,text=True,timeout=900,shell=False)
            output=(proc.stdout or "")+("\n"+proc.stderr if proc.stderr else "")
            status=_current_day_collection_status()
            runs.append({"attempt":attempt,"collector_exit_code":proc.returncode,"repair":repair,"collection":status,"output":output[-8000:]})
        except Exception as exc:
            status=_current_day_collection_status()
            runs.append({"attempt":attempt,"collector_exit_code":-1,"repair":repair,"collection":status,"error":str(exc)})

        if status["complete_day"]:
            return {"status":"COMPLETE","attempts":attempt,"final":status,"runs":runs}
        if attempt < max_attempts:
            _time.sleep(delay_seconds)

    return {"status":"INCOMPLETE_AFTER_RETRIES","attempts":max_attempts,"final":_current_day_collection_status(),"runs":runs}

def worker():
    cmd=[PYTHON,"-m","agent.cli","run-v35-guarded","--workspace",str(LAB_ROOT),"--v09-root",str(QUANT_ROOT/"intraday_quant_agent_v0_9"),"--collector-root",str(LAB_ROOT/"intraday_v35_oos_collector"),"--collector-python",PYTHON]
    with _lock:
        _run.update(status="RUNNING",started_at=now(),finished_at=None,exit_code=None,output="",error="",command=" ".join(f'"{x}"' if " " in x else x for x in cmd))
    try:
        # Run the official guarded V35 controller exactly once. Do not repeatedly
        # delete/re-request partial files: October 8 demonstrated that the upstream
        # source consistently returns the same six end-of-session gaps.
        p=subprocess.run(cmd,cwd=str(AGENT_ROOT),capture_output=True,text=True,timeout=1800,shell=False)
        out=(p.stdout or "")+("\n"+p.stderr if p.stderr else "")
        final_status=_current_day_collection_status()
        collection_complete=bool(final_status.get("complete_day"))
        with _lock:
            _run.update(
                status="SUCCEEDED" if p.returncode==0 else "FAILED",
                finished_at=now(),
                exit_code=p.returncode,
                output=out[-30000:],
                collection_status="SIGNAL_WINDOW_ELIGIBLE" if collection_complete else "SESSION_PARTIAL_SIGNAL_CHECK_REQUIRED",
                collection_complete=collection_complete,
                collection_attempts=1,
                collection_final=final_status,
            )
    except Exception as e:
        with _lock: _run.update(status="FAILED",finished_at=now(),exit_code=-1,error=str(e))
    if _run.get("status")=="SUCCEEDED" and AUTO_EVALUATE:
        ev=run_existing_v35_evaluator()
        # Parameterized evaluator is the source for parallel baseline comparisons.
        try:
            pe=run_parameterized_evaluation()
            pe_status="SUCCEEDED"
        except Exception as e:
            pe_status="FAILED"; pe={"error":str(e)}
        with _lock:
            _run["evaluator_status"]=ev.get("status")
            _run["parameterized_evaluator_status"]=pe_status
            _run["evaluator_output"]=(ev.get("output",ev.get("message",""))[-12000:] + "\nParameterized evaluator: " + pe_status)

@app.get("/api/health")
def health(): return {"status":"ok","lab_root_exists":LAB_ROOT.exists(),"agent_root_exists":AGENT_ROOT.exists(),"python_exists":Path(PYTHON).exists(),"version":app.version,"v35_evaluator_available":evaluator_package_available()}
@app.get("/api/research/snapshot")
def research_snapshot(): return snapshot()
@app.get("/api/prospective/matrix")
def prospective_matrix(): return raw_matrix()
@app.get("/api/agent/latest")
def agent_latest(): return latest_controller() or {"status":"NO_CONTROLLER_RUN_FOUND"}
@app.get("/api/agent/run")
def agent_run(): return _run.copy()
@app.post("/api/agent/run")
def agent_run_now():
    if not LAB_ROOT.exists(): raise HTTPException(503,"Intraday Trading Lab root does not exist; configure INTRADAY_LAB_ROOT.")
    with _lock:
        if _run["status"]=="RUNNING": return {"status":"ALREADY_RUNNING"}
    threading.Thread(target=worker,daemon=True).start(); return {"status":"STARTED"}
@app.get("/api/auto")
def auto_status(): return load_auto()
@app.post("/api/auto")
def auto_toggle(payload: dict): save_auto(bool(payload.get("enabled",False))); return load_auto()
@app.get("/api/experiments")
def experiments(): return registry()
@app.get("/api/proposals")
def proposal_list(): return {"proposals":proposals(),"workspace":str(V5_ROOT)}
@app.post("/api/proposals")
def proposal_create(payload: dict):
    required=["parent_experiment_id","title","rationale","hypothesis","change_type"]
    if any(not str(payload.get(k,"")).strip() for k in required): raise HTTPException(400,"parent_experiment_id, title, rationale, hypothesis and change_type are required.")
    return make_proposal(payload["parent_experiment_id"],payload["title"],payload["rationale"],payload["hypothesis"],payload["change_type"],payload.get("proposed_changes",[]),payload.get("required_validation",[]),payload.get("guardrails",[]))
@app.post("/api/proposals/{proposal_id}/create-experiment")
def proposal_to_experiment(proposal_id: str):
    p=V5_PROPOSALS/f"{proposal_id}.json"
    if not p.exists(): raise HTTPException(404,"Proposal not found.")
    proposal=json.loads(p.read_text(encoding="utf-8"))
    if proposal.get("status")!="PROPOSED_NOT_EXECUTED": raise HTTPException(409,"This proposal has already been promoted or is no longer in an editable proposal state.")
    return create_experiment_from_proposal(proposal)
@app.post("/api/proposals/generate")
def generate_proposal(payload: dict):
    parent=payload.get("parent_experiment_id","V3.5")
    focus=payload.get("focus","robustness")
    templates={
      "robustness":("Test whether V3.5 survives robustness checks","The frozen baseline is still in prospective validation. This branch must not tune V3.5; it should test a clearly bounded robustness question on separate data.","A bounded robustness variant of the V3.5 research question remains informative under predefined unseen-data, cost, regime and benchmark gates."),
      "failure":("Characterize when V3.5 fails","Understanding failure conditions can improve decision support without changing the frozen baseline.","The V3.5 signal has identifiable market, breadth, time-of-day or volatility conditions associated with materially weaker forward outcomes."),
      "alternative":("Test an independent intraday interaction","A genuinely different interaction can be researched as a separate branch rather than modifying V3.5.","An independently defined intraday interaction has repeatable forward-return information after costs and unseen-data validation."),
    }
    title,rationale,hypothesis=templates.get(focus,templates["robustness"])
    return make_proposal(parent,title,rationale,hypothesis,"ROBUSTNESS_TEST" if focus=="robustness" else ("FAILURE_ANALYSIS" if focus=="failure" else "NEW_HYPOTHESIS"),["Keep V3.5 immutable.","Predefine the exact rule before evaluation.","Use a new experiment ID and lineage."],["Genuine OOS or untouched historical split","Realistic costs/spread/slippage","Benchmark/no-signal comparison","Regime and parameter robustness","Leakage and survivorship checks"],["Do not edit V3.5.","Do not promote on one day.","No live trading.","Stop if evidence is insufficient."])



# ---------------- PARALLEL BASELINES / DAILY OBSERVATION ----------------
def load_candidate_hypotheses():
    out=[]
    for p in sorted(CANDIDATE_ROOT.glob("*.json"), reverse=True):
        obj=_safe_json_file(p) if '_safe_json_file' in globals() else None
        if obj: out.append(obj)
    return out

def baseline_daily_status(day: str, baseline_id: str):
    """State for one baseline/day, using only the current evaluator methodology."""
    b = FROZEN_BASELINE if baseline_id == "V3.5" else next((x for x in load_parallel_baselines() if x.get("baseline_id") == baseline_id), None)
    if not b:
        return {"baseline_id": baseline_id, "status": "UNKNOWN", "label": "Unknown baseline", "eligible": False}
    rule_status, rule_error = _candidate_rule_spec_status(b)
    if rule_status != "VALID":
        return {
            "baseline_id": baseline_id,
            "status": f"RULE_SPEC_{rule_status}",
            "label": "Stored rule specification is missing or invalid",
            "eligible": False,
            "rule_spec_status": rule_status,
            "error": rule_error,
        }
    observation_start = b.get("observation_start")
    if observation_start and day < observation_start:
        return {"baseline_id": baseline_id, "status": "NOT_STARTED", "label": "Not observing on this day", "eligible": False, "observation_start": observation_start}
    match = next((r for r in load_parameterized_evaluations(day) if r.get("baseline_id") == baseline_id), None)
    if not match:
        legacy = next((r for r in load_parameterized_evaluations(day, include_legacy=True)
                       if r.get("baseline_id") == baseline_id), None)
        if legacy:
            return {"baseline_id": baseline_id, "status": "STALE", "label": "Re-evaluation required", "eligible": True,
                    "metrics": legacy.get("metrics", {}), "legacy_engine": legacy.get("engine", "legacy/unknown"),
                    "observation_start": observation_start}
        return {"baseline_id": baseline_id, "status": "PENDING", "label": "Pending evaluation", "eligible": True, "observation_start": observation_start}
    m = match.get("metrics", {}) or {}
    if match.get("status") == "FAILED":
        return {"baseline_id": baseline_id, "status": "FAILED", "label": "Evaluation failed", "eligible": True, "metrics": m, "error": match.get("error")}
    count = m.get("signal_count")
    if count is None:
        return {"baseline_id": baseline_id, "status": "PENDING", "label": "Pending — signal count missing", "eligible": True, "metrics": m}
    try:
        n = int(count)
    except (TypeError, ValueError):
        return {"baseline_id": baseline_id, "status": "PENDING", "label": "Pending — invalid signal count", "eligible": True, "metrics": m}
    if n < 0:
        return {"baseline_id": baseline_id, "status": "PENDING", "label": "Pending — invalid signal count", "eligible": True, "metrics": m}
    if n == 0:
        return {"baseline_id": baseline_id, "status": "NO_SIGNAL", "label": "No qualifying signal", "eligible": True, "metrics": m}
    net = m.get("average_net_return", m.get("average_return"))
    if net is None:
        return {"baseline_id": baseline_id, "status": "PENDING", "label": "Pending — average net return missing", "eligible": True, "metrics": m}
    try:
        net = float(net)
    except (TypeError, ValueError):
        return {"baseline_id": baseline_id, "status": "PENDING", "label": "Pending — invalid average net return", "eligible": True, "metrics": m}
    if net > 0:
        status, label = "POSITIVE", "Positive average net signal return"
    elif net < 0:
        status, label = "NEGATIVE", "Negative average net signal return"
    else:
        status, label = "FLAT", "Flat average net signal return"
    return {"baseline_id": baseline_id, "status": status, "label": label, "eligible": True, "metrics": m, "rule_spec": match.get("rule_spec"), "engine": match.get("engine")}

def daily_baseline_report(day: str):
    comp = parameterized_comparison(day)
    comparison_rows = {x.get("baseline_id"): x for x in comp.get("baselines", [])}
    eval_rows = {x.get("baseline_id"): x for x in load_parameterized_evaluations(day)}
    v35_eval = eval_rows.get("V3.5")
    v35_signatures = {(x.get("ticker"), x.get("timestamp")) for x in (v35_eval or {}).get("signals", [])}
    rows=[]
    for b in [FROZEN_BASELINE] + load_parallel_baselines():
        bid=b.get("baseline_id") or b.get("experiment_id")
        st=baseline_daily_status(day,bid)
        ev=eval_rows.get(bid)
        m=(ev or {}).get("metrics", {}) or {}
        net=m.get("average_net_return", m.get("average_return"))
        sum_net=m.get("sum_net_signal_returns", m.get("total_signal_return"))
        v35_metrics=(v35_eval or {}).get("metrics", {}) or {}
        v35_avg=v35_metrics.get("average_net_return", v35_metrics.get("average_return"))
        signatures={(x.get("ticker"), x.get("timestamp")) for x in (ev or {}).get("signals", [])}
        has_comparable_v35=ev is not None and v35_eval is not None
        same_signal_set=(signatures == v35_signatures) if has_comparable_v35 else None
        overlap_count=len(signatures & v35_signatures) if has_comparable_v35 else None
        denom=len(v35_signatures) if has_comparable_v35 else 0
        rows.append({
            **st, "name":b.get("name") or bid, "official":bid=="V3.5",
            "signals":m.get("signal_count"), "raw_qualifying_signals":m.get("raw_qualifying_signal_count"),
            "overlapping_signals_skipped":m.get("skipped_overlapping_signals"),
            "win_rate":m.get("win_rate"), "average_net_return":net,
            "net_return":net, "sum_net_signal_returns":sum_net, "cost":m.get("cost_total"),
            "vs_v35_average_net_return":(net-v35_avg) if net is not None and v35_avg is not None and bid!="V3.5" else None,
            "same_signal_set_as_v35":same_signal_set, "signals_overlapping_v35":overlap_count,
            "v35_signal_set_size":denom if has_comparable_v35 else None,
            "return_aggregation":m.get("return_aggregation"),
        })
    status_counts={}
    for row in rows: status_counts[row.get("status","UNKNOWN")]=status_counts.get(row.get("status","UNKNOWN"),0)+1
    stale_count=status_counts.get("STALE",0)
    return {
        "day":day, "baselines":rows, "status_counts":status_counts, "v35_rule":V35_RULE_SPEC,
        "evaluation_contract":{"forward_minutes":EVAL_FORWARD_MINUTES,"round_trip_cost":EVAL_ROUND_TRIP_COST,
                                "engine":EVALUATION_ENGINE_ID,"overlap_policy":"Skip a new signal for the same ticker while the previous five-minute observation is open."},
        "return_semantics":{"average_net_return":"Mean per-signal forward return after the configured round-trip cost; used for Positive/Negative classification.",
                              "sum_net_signal_returns":"Sum of non-overlapping per-ticker signal returns. This is not a compounded portfolio return.",
                              "portfolio_return":"Not calculated; position sizing, capital allocation and cross-ticker portfolio constraints are not specified."},
        "stale_evidence_count":stale_count,
        "explanation":"Statuses use the current V2 non-overlapping per-ticker signal evaluator. Older artifacts are retained but marked stale until explicitly re-evaluated. These are signal-sample statistics, not portfolio returns.",
    }

@app.get("/api/day/{day}/baselines")
def day_baseline_report(day: str):
    return daily_baseline_report(day)

@app.post("/api/research/cycle")
def research_cycle(payload: dict):
    """Run a bounded, failure-safe research cycle.

    The endpoint always returns a structured result instead of turning a
    recoverable research/provider problem into an HTTP 500. V3.5 is never
    modified. AI failure falls back to deterministic candidates.
    """
    auto_freeze = bool((payload or {}).get("auto_freeze", False))
    cycle_id=f"CYCLE-{datetime.now().strftime('%Y%m%d_%H%M%S')}-{uuid.uuid4().hex[:5].upper()}"
    errors=[]; recommendations=[]; frozen=[]; candidates=[]; rows=[]; comp={"baselines":[]}
    try:
        rows=run_parameterized_evaluation()
    except Exception as e:
        errors.append(f"Parameterized evaluation: {type(e).__name__}: {e}")
    try:
        comp=parameterized_comparison()
    except Exception as e:
        errors.append(f"Comparison: {type(e).__name__}: {e}")
        comp={"baselines":[]}

    weak=[]
    try:
        for b in [FROZEN_BASELINE]+load_parallel_baselines():
            bid=b.get("baseline_id") or b.get("experiment_id")
            x=next((z for z in comp.get("baselines",[]) if z.get("baseline_id")==bid),{})
            diff=x.get("difference_vs_v35")
            if bid!="V3.5" and x.get("days_evaluated",0)>=1 and diff is not None and diff<=0:
                weak.append(bid)
                recommendations.append({
                    "type":"IMPROVEMENT_REVIEW","baseline_id":bid,
                    "message":f"{bid} is not currently ahead of V3.5 on the evaluated sample.",
                    "actions":["Review signal concentration by stock/day","Test whether the added feature contributes incremental information","Consider removing the added condition if it does not survive unseen validation"]
                })
    except Exception as e:
        errors.append(f"Baseline health review: {type(e).__name__}: {e}")

    source="RULE_BASED_FALLBACK"
    exclusions=_research_exclusion_registry()
    try:
        candidates=ai_generate_parallel_candidates("find_better_combinations")
        source="AI_RESEARCHER"
    except Exception as e:
        errors.append(f"AI provider/researcher: {type(e).__name__}: {e}")
        try:
            candidates=_filter_new_candidates(generate_parallel_candidates()[:30], exclusions)
            recommendations.append({"type":"AI_FALLBACK","message":"AI generation was unavailable, so the bounded deterministic research library was used. Frozen and previously proposed combinations were excluded.","actions":["Review the new candidates","Freeze only exact rules worth observing","Use AI Chat after configuring the provider if deeper reasoning is needed"]})
        except Exception as e2:
            errors.append(f"Fallback candidate generation: {type(e2).__name__}: {e2}")
            candidates=[]
    candidates=_filter_new_candidates(candidates, exclusions)

    for c in candidates:
        c.setdefault("status","PROPOSED")
        c.setdefault("candidate_id",f"HYP-{datetime.now().strftime('%Y%m%d_%H%M%S')}-{uuid.uuid4().hex[:5].upper()}")
        c.setdefault("created_at",now())
        c["source"]=source
        try:
            (CANDIDATE_ROOT/f"{c['candidate_id']}.json").write_text(json.dumps(c,indent=2),encoding="utf-8")
        except Exception as e:
            errors.append(f"Save candidate {c.get('candidate_id')}: {type(e).__name__}: {e}")

    # Safety invariant: research cycles may propose candidates but never freeze them,
    # even if an older client submits auto_freeze=true. Freezing is a separate
    # explicit human action through /api/parallel/freeze.
    auto_freeze_requested = auto_freeze
    auto_freeze = False


    result={
        "status":"PARTIAL_SUCCESS" if errors else "SUCCEEDED",
        "cycle_id":cycle_id,"created_at":now(),
        "evaluated_rows":len(rows),"baseline_count":len(comp.get("baselines",[])),
        "weak_baselines":weak,"candidate_count":len(candidates),
        "source":source,"auto_freeze":False,"auto_freeze_requested":auto_freeze_requested,
        "requires_human_approval":True,"frozen_count":0,
        "recommendations":recommendations,"candidates":candidates,"frozen":frozen,
        "errors":errors,
        "next_action":"Review candidates and freeze only exact rules worth observing in parallel.",
        "message":"Research cycle completed safely. No frozen baseline was modified." if not errors else "Research cycle completed with recoverable issues. No frozen baseline was modified."
    }
    try:
        (V5_LEDGER/f"research_cycle_{cycle_id}.json").write_text(json.dumps(result,indent=2),encoding="utf-8")
    except Exception:
        pass
    return result

@app.get("/api/parallel")
def parallel_state():
    return {"official_baseline":FROZEN_BASELINE,"candidate_baselines":load_parallel_baselines(),"candidate_hypotheses":load_candidate_hypotheses(),"days":baseline_observation_matrix()}


@app.get("/api/parallel/resolution-preview")
def parallel_resolution_preview():
    return baseline_resolution_proposal_preview()


@app.post("/api/parallel/generate")
def parallel_generate(payload: dict):
    focus=str(payload.get("focus","find_better_combinations"))
    exclusions=_research_exclusion_registry()
    try:
        candidates=ai_generate_parallel_candidates(focus)
        source="AI_RESEARCHER"
    except Exception as e:
        raw=generate_parallel_candidates()
        candidates=_filter_new_candidates(raw,exclusions)
        source="RULE_BASED_FALLBACK"
        warning=str(e)
    # Final guard is always applied here, regardless of AI/fallback source.
    candidates=_filter_new_candidates(candidates, exclusions)
    for c in candidates:
        c["status"]="PROPOSED"
        c["candidate_id"]=c.get("candidate_id") or f"HYP-{datetime.now().strftime('%Y%m%d_%H%M%S')}-{uuid.uuid4().hex[:5].upper()}"
        c["created_at"]=now()
        c["source"]=source
        (CANDIDATE_ROOT/f"{c['candidate_id']}.json").write_text(json.dumps(c,indent=2),encoding="utf-8")
    result={"focus":focus,"candidates":candidates,"status":"CANDIDATES_READY","source":source,"excluded_frozen_baselines":exclusions["frozen"],"excluded_prior_candidates":exclusions["prior_candidates"],"new_candidate_count":len(candidates),"note":"Only genuinely new executable factor combinations are returned. Frozen baselines and previously proposed combinations are excluded."}
    if 'warning' in locals(): result["warning"]=warning
    return result

@app.post("/api/parallel/freeze")
def parallel_freeze(payload: dict):
    candidate=payload.get("candidate") or {}
    if not isinstance(candidate, dict):
        raise HTTPException(422, detail={
            "code": "INVALID_CANDIDATE",
            "message": "candidate must be an object containing a complete rule_spec.",
        })
    if not candidate.get("title") or not candidate.get("hypothesis"):
        raise HTTPException(400,"Candidate title and hypothesis are required.")
    try:
        obj=freeze_parallel_candidate(candidate,str(payload.get("parent_id") or "V3.5"))
    except BaselineRegistrationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)
    except HTTPException:
        raise
    except Exception as exc:
        _logger.exception("Unexpected error during baseline freeze")
        raise HTTPException(status_code=500, detail={
            "code": "BASELINE_FREEZE_FAILED",
            "message": "Baseline registration failed unexpectedly. Check server logs before retrying.",
        }) from exc
    return obj


@app.post("/api/parallel/freeze/preview")
def parallel_freeze_preview(payload: dict):
    candidate = payload.get("candidate") or {}
    if not isinstance(candidate, dict):
        raise HTTPException(422, detail={
            "code": "INVALID_CANDIDATE",
            "message": "candidate must be an object containing a complete rule_spec.",
        })
    return baseline_pre_creation_report(
        candidate.get("rule_spec"),
        candidate_id=candidate.get("candidate_id"),
        source="candidate",
    )


@app.delete("/api/parallel/{baseline_id}")
def parallel_delete(baseline_id: str):
    if baseline_id=="V3.5": raise HTTPException(400,"V3.5 is the official frozen baseline and cannot be deleted.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", str(baseline_id or "")):
        raise HTTPException(400,"Invalid baseline_id.")
    root=PARALLEL_ROOT.resolve()
    p=root/f"{baseline_id}.json"
    resolved=p.resolve()
    if resolved.parent!=root or p.is_symlink():
        raise HTTPException(400,"Invalid baseline path.")
    with _baseline_registry_lock():
        if not resolved.is_file(): raise HTTPException(404,"Candidate baseline not found.")
        obj=_safe_json_file(resolved) or {}; resolved.unlink()
    return {"status":"DELETED","baseline_id":baseline_id,"name":obj.get("name",baseline_id)}

@app.get("/api/parallel/{baseline_id}")
def parallel_detail(baseline_id: str):
    if baseline_id=="V3.5": b=FROZEN_BASELINE
    else:
        p=PARALLEL_ROOT/f"{baseline_id}.json"
        if not p.exists(): raise HTTPException(404,"Baseline not found.")
        b=_safe_json_file(p) or {}
    b=dict(b)
    rule_status, rule_error = _candidate_rule_spec_status(b)
    b["rule_spec_status"] = rule_status
    if rule_error:
        b["rule_spec_error"] = rule_error
    days=raw_matrix()
    comp=parameterized_comparison()
    match=next((x for x in comp.get("baselines",[]) if x["baseline_id"]==baseline_id),None)
    daily=(match or {}).get("daily",[])
    series=[{"date":x.get("date"),"return":x.get("metrics",{}).get("average_net_return", x.get("metrics",{}).get("average_return")),"win_rate":x.get("metrics",{}).get("win_rate"),"count":x.get("metrics",{}).get("signal_count"),"cost":x.get("metrics",{}).get("cost_total")} for x in daily if x.get("metrics",{}).get("average_net_return", x.get("metrics",{}).get("average_return")) is not None]
    official=next((x for x in comp.get("baselines",[]) if x["baseline_id"]=="V3.5"),None)
    off_by_date={x.get("date"):x.get("metrics",{}) for x in (official or {}).get("daily",[])}
    cand_by_date={x.get("date"):x.get("metrics",{}) for x in daily}
    comparisons=[]
    for d in sorted(set(cand_by_date)|set(off_by_date)):
        cm=cand_by_date.get(d,{}) or {}; om=off_by_date.get(d,{}) or {}
        cr=cm.get("average_net_return",cm.get("average_return")); orr=om.get("average_net_return",om.get("average_return"))
        comparisons.append({"date":d,"candidate_return":cr,"v35_return":orr,"difference":(cr-orr) if cr is not None and orr is not None else None,"candidate_signals":cm.get("signal_count"),"v35_signals":om.get("signal_count")})
    obs_days=[d["date"] for d in days if d["stock_days"]==10]
    daily_status=[baseline_daily_status(d,baseline_id) for d in obs_days]
    return {"baseline":b,"days_observed":obs_days,"stock_universe":UNIVERSE,"evaluations":match or {"status":"PENDING","daily":[]},"chart_series":series,"comparison_to_v35":comparisons,"daily_status":daily_status,"engine":"V7_PARAMETERIZED_LOCAL_RULE_ENGINE","evaluation_contract":{"forward_minutes":EVAL_FORWARD_MINUTES,"round_trip_cost":EVAL_ROUND_TRIP_COST},"descriptive_note":"This baseline is evaluated by executing its frozen rule_spec against each eligible completed prospective day. Performance is not inferred from whole-session price moves.","health":{"recommendation":"KEEP_OBSERVING","days_with_positive":sum(1 for x in daily_status if x.get("status")=="POSITIVE"),"days_with_negative":sum(1 for x in daily_status if x.get("status")=="NEGATIVE"),"days_with_no_signal":sum(1 for x in daily_status if x.get("status")=="NO_SIGNAL"),"days_pending":sum(1 for x in daily_status if x.get("status")=="PENDING")}}

@app.get("/api/day/{day}")
def day_detail(day: str):
    matrix=raw_matrix(); found=next((x for x in matrix if x["date"]==day),None)
    if not found: raise HTTPException(404,"No prospective collection found for that date.")
    # Calculate descriptive, non-strategy metrics from the raw candles only.
    stats=[]
    for st in found["stocks"]:
        p=RAW_ROOT/st["ticker"]/f"{day}.csv"
        if not p.exists(): continue
        try:
            rows=list(csv.DictReader(p.open(encoding="utf-8-sig")))
            prices=[]
            for r in rows:
                try: prices.append(float(r.get("close") or r.get("Close") or r.get("ltp") or 0))
                except: pass
            prices=[x for x in prices if x>0]
            ret=((prices[-1]/prices[0])-1) if len(prices)>1 and prices[0] else None
            stats.append({"ticker":st["ticker"],"coverage":st["coverage"],"return_full_session":round(ret,6) if ret is not None else None,"candles":len(rows)})
        except Exception as e: stats.append({"ticker":st["ticker"],"coverage":st["coverage"],"error":str(e)})
    return {"date":day,"collection":found,"descriptive_stock_stats":stats,"signal_window":{"start":"12:00","end":"15:00","forward_minutes":V35_FORWARD_MINUTES,"eligible":found.get("signal_window_eligible",False),"complete_stocks":found.get("signal_window_complete",0),"required_stocks":len(UNIVERSE)},"baseline_note":"These descriptive returns do not prove or replace the V3.5 signal evaluation. Full-session candle completeness is tracked separately from signal-window eligibility."}


@app.get("/api/day/{day}/stock/{ticker}")
def day_stock_detail(day: str, ticker: str):
    if ticker not in UNIVERSE: raise HTTPException(404,"Stock is outside the V35 prospective universe.")
    p=RAW_ROOT/ticker/f"{day}.csv"
    if not p.exists(): raise HTTPException(404,"No raw data file exists for this stock/day.")
    rows=[]
    try:
        with p.open(encoding="utf-8-sig") as f: raw=list(csv.DictReader(f))
        step=max(1,len(raw)//120)
        for r in raw[::step]:
            ts=r.get("time") or r.get("timestamp") or r.get("datetime") or r.get("date") or ""
            price=r.get("close") or r.get("Close") or r.get("ltp") or r.get("LTP")
            try: price=float(price)
            except Exception: continue
            rows.append({"time":ts,"price":price})
    except Exception as e: raise HTTPException(500,f"Could not read stock data: {e}")
    comp=parameterized_comparison(day)
    stock_overlays=[]
    for b in comp.get("baselines",[]):
        eval_rows=[r for r in load_parameterized_evaluations(day) if r.get("baseline_id")==b.get("baseline_id")]
        signals=[]
        for dr in eval_rows:
            signals.extend([x for x in dr.get("signals",[]) if x.get("ticker")==ticker])
        stock_overlays.append({"baseline_id":b.get("baseline_id"),"name":b.get("name"),"official":b.get("official"),"status":"EVALUATED" if signals else "NO_SIGNAL","signals":signals,"metrics":{"signal_count":len(signals),"net_return":sum((x.get("net_return") or 0) for x in signals)}})
    return {"day":day,"ticker":ticker,"series":rows,"baselines":stock_overlays,"note":"Price series is descriptive raw market data. Signal overlays and returns come from the parameterized rule engine."}

# ---------------- DATED STRATEGY EVALUATION ADAPTER ----------------
EVAL_DATE_KEYS = ["date","trading_date","session_date","signal_date","evaluation_date","start_date"]
EVAL_ID_KEYS = ["baseline_id","experiment_id","strategy_id","hypothesis_id","strategy","hypothesis","name"]

def _norm_key(k):
    return str(k).strip().lower().replace(" ","_").replace("-","_")

def _find_value(row, keys):
    normalized={_norm_key(k):v for k,v in row.items()}
    for key in keys:
        if key in normalized and str(normalized[key]).strip(): return normalized[key]
    return None

def _numeric(row, names):
    v=_find_value(row,names)
    if v is None: return None
    try: return float(str(v).replace("%",""))
    except Exception: return None

def dated_evaluation_artifacts():
    """Discover only explicit dated evaluation rows. Never derive strategy performance from raw candles."""
    found=[]
    if not VALIDATION_ROOT.exists(): return found
    for p in VALIDATION_ROOT.rglob("*.csv"):
        try:
            rows=csv_rows(p)
            for row in rows:
                d=parse_date(str(_find_value(row,EVAL_DATE_KEYS) or ""))
                if not d: continue
                eid=_find_value(row,EVAL_ID_KEYS)
                # Some official V35 summary artifacts do not repeat the baseline ID.
                # They are still attributable to the immutable V3.5 evaluator output set.
                if not eid and p.name.startswith("v35_oos_"):
                    eid="V3.5"
                if not eid: continue
                metric={
                    "return":_numeric(row,["return","total_return","forward_return","avg_forward_return","mean_forward_return"]),
                    "win_rate":_numeric(row,["win_rate","signal_win_rate"]),
                    "count":_numeric(row,["count","observations","signal_count","n"]),
                    "cost":_numeric(row,["transaction_cost","cost","total_transaction_cost"]),
                }
                found.append({"date":d,"baseline_id":str(eid),"metrics":metric,"file":str(p),"row":row})
        except Exception:
            continue
    # The existing V0.8.2 evaluator also writes dated evidence-analysis JSON.
    # These establish that a V3.5 evaluation day exists, but do not invent performance metrics.
    for p in sorted(CONTROLLER_RESULTS.glob("v35_evidence_analysis_*.json")):
        try:
            obj=json.loads(p.read_text(encoding="utf-8-sig"))
            for d in obj.get("evidence_dates",[]) or []:
                found.append({"date":str(d),"baseline_id":"V3.5","metrics":{"return":None,"win_rate":None,"count":None,"cost":None},"file":str(p),"row":{"evidence_level":obj.get("evidence_level","V35_EVALUATION_OUTPUTS")}})
        except Exception:
            continue
    return found

def strategy_day_comparison(day=None):
    rows=dated_evaluation_artifacts()
    if day: rows=[r for r in rows if r["date"]==day]
    baselines=[{"baseline_id":"V3.5","name":"V3.5 Frozen Baseline","official":True}]
    baselines += [{"baseline_id":b["baseline_id"],"name":b["name"],"official":False} for b in load_parallel_baselines()]
    out=[]
    for b in baselines:
        matches=[r for r in rows if r["baseline_id"]==b["baseline_id"] or r["baseline_id"].lower()==b["name"].lower()]
        out.append({**b,"evaluations":matches,"status":"EVALUATED" if matches else "NO_DATED_EVALUATION_LINKED"})
    return {"requested_day":day,"baselines":out,"artifact_rows":len(rows),"truth_rule":"Only explicit dated evaluator artifacts are treated as strategy performance. Raw OHLCV collection is never converted into a strategy result."}

def feature_availability_for_day(day):
    """Check whether the raw files themselves contain the frozen hypothesis feature fields."""
    needed={"market_strong":["market_strong","market_state"],"breadth_positive":["breadth_imbalance_positive","breadth_state"],"stock_return_1m":["stock_return_1m","return_1m"]}
    available={k:False for k in needed}; examples={}
    for ticker in UNIVERSE:
        p=RAW_ROOT/ticker/f"{day}.csv"
        if not p.exists(): continue
        try:
            with p.open(encoding="utf-8-sig") as f:
                r=next(csv.DictReader(f),None)
            if not r: continue
            keys={_norm_key(k) for k in r}
            for feat,aliases in needed.items():
                if any(a in keys for a in aliases): available[feat]=True; examples[feat]=next(a for a in aliases if a in keys)
        except Exception: pass
    return {"day":day,"available":available,"examples":examples,"can_reconstruct_v35":all(available.values()),"note":"If these fields are absent, the UI will not fabricate a V3.5 signal evaluation. The existing dated evaluator artifact must be linked instead."}

@app.get("/api/evaluation/day/{day}")
def evaluation_day(day: str):
    return {"comparison":parameterized_comparison(day),"feature_check":feature_availability_for_day(day)}

@app.get("/api/evaluation/all")
def evaluation_all():
    return parameterized_comparison()

@app.post("/api/evaluation/run")
def evaluation_run(payload: dict):
    """Run an optional project evaluator without assuming its command or inventing one."""
    cmd=os.getenv("INTRADAY_EVALUATOR_CMD","").strip()
    if not cmd:
        return {"status":"NOT_CONFIGURED","message":"No project evaluator command is configured. The UI will only use explicit dated evaluator artifacts until the existing V35 evaluator is connected.","comparison":strategy_day_comparison(payload.get("day"))}
    target=payload.get("day","").strip()
    full=cmd.replace("{day}",target)
    try:
        p=subprocess.run(full,cwd=str(LAB_ROOT),capture_output=True,text=True,timeout=1800,shell=True)
        return {"status":"SUCCEEDED" if p.returncode==0 else "FAILED","exit_code":p.returncode,"output":((p.stdout or "")+"\n"+(p.stderr or ""))[-16000:],"comparison":strategy_day_comparison(target)}
    except Exception as e:
        return {"status":"FAILED","message":str(e),"comparison":strategy_day_comparison(target)}

@app.get("/api/evaluation/status")
def evaluation_status():
    return evaluation_state()

@app.get("/api/evaluation/contract")
def evaluation_contract():
    return {"engine":"V7_PARAMETERIZED_LOCAL_RULE_ENGINE","forward_minutes":EVAL_FORWARD_MINUTES,"round_trip_cost":EVAL_ROUND_TRIP_COST,"slippage":"NOT_MODELED_BY_DEFAULT","v35_rule_spec":V35_RULE_SPEC,"note":"The local engine is exact to the rule_spec stored with each frozen baseline. Confirm the original V35 evaluator's forward horizon and market/breadth definitions before treating local-engine V3.5 metrics as the authoritative frozen-baseline result."}

@app.post("/api/evaluation/run-existing")
def evaluation_run_existing():
    result=run_existing_v35_evaluator()
    result["comparison"]=strategy_day_comparison()
    return result

@app.post("/api/evaluation/run-day")
def evaluation_run_day(payload: dict):
    # Validate eligibility before running any evaluator. A missing/incomplete date is not a success.
    day=str(payload.get("day","")).strip()
    if not day: raise HTTPException(400,"day is required")
    try:
        rows=run_parameterized_evaluation(day)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    except Exception as exc:
        raise HTTPException(500, f"Evaluation failed: {type(exc).__name__}: {exc}")
    if not rows:
        return {"status":"NO_DATA","day":day,"evaluated_rows":0,"comparison":None,
                "message":"No eligible evaluator rows were produced; no successful evaluation is claimed."}
    legacy=run_existing_v35_evaluator()
    comparison=parameterized_comparison(day)
    status="SUCCEEDED" if all(r.get("status") in ("EVALUATED", "NO_SIGNALS") for r in rows) else "PARTIAL_SUCCESS"
    return {"status":status,"day":day,"evaluated_rows":len(rows),"comparison":comparison,"legacy_v35_evaluator":legacy}


# ---------------- PARAMETERIZED PARALLEL EVALUATOR ----------------
EVAL_ROOT = AGENT_ROOT / "parallel_evaluations"
EVAL_ROOT.mkdir(parents=True, exist_ok=True)

V35_RULE_SPEC = {
    "time_window": {"start": "12:00", "end": "15:00"},
    "stock_return_1m": {"min": 0.0},
    # These two contextual features are deliberately explicit. If the raw files contain
    # authoritative market/breadth columns they are used; otherwise the engine derives
    # them from the same 10-stock universe and marks the evaluation as DERIVED_CONTEXT.
    "market_strong": {"method": "universe_mean_1m_return", "min": 0.0},
    "breadth_positive": {"method": "universe_positive_fraction", "min": 0.5},
}
FROZEN_V35_RULE_SPEC = json.loads(json.dumps(V35_RULE_SPEC))
FROZEN_BASELINE["rule_spec"] = json.loads(json.dumps(FROZEN_V35_RULE_SPEC))

FEATURE_ALIASES = {
    "timestamp": ["timestamp","datetime","date_time","time","ts"],
    "open": ["open","o"], "high": ["high","h"], "low": ["low","l"],
    "close": ["close","c","ltp"], "volume": ["volume","vol","v"],
    "market_strong": ["market_strong","market_state","nifty_strong","market_strength"],
    "breadth_positive": ["breadth_imbalance_positive","breadth_positive","breadth_state","breadth_strength"],
    "sector_positive": ["sector_positive","sector_state","sector_strong"],
}

def _pick(row, aliases):
    norm={_norm_key(k):v for k,v in row.items()}
    for a in aliases:
        if _norm_key(a) in norm and str(norm[_norm_key(a)]).strip()!='': return norm[_norm_key(a)]
    return None

def _float(v):
    try: return float(str(v).replace(',','').replace('%',''))
    except Exception: return None

def _load_candles(path):
    rows=[]
    if not path.exists(): return rows
    try:
        with path.open(newline='',encoding='utf-8-sig') as f:
            for r in csv.DictReader(f):
                ts=_pick(r,FEATURE_ALIASES['timestamp'])
                c=_float(_pick(r,FEATURE_ALIASES['close']))
                o=_float(_pick(r,FEATURE_ALIASES['open']))
                h=_float(_pick(r,FEATURE_ALIASES['high']))
                l=_float(_pick(r,FEATURE_ALIASES['low']))
                v=_float(_pick(r,FEATURE_ALIASES['volume']))
                if ts is None or c is None: continue
                rows.append({"ts":str(ts),"open":o if o is not None else c,"high":h if h is not None else c,"low":l if l is not None else c,"close":c,"volume":v or 0.0,
                             "market_strong_raw":_pick(r,FEATURE_ALIASES['market_strong']),"breadth_positive_raw":_pick(r,FEATURE_ALIASES['breadth_positive']),"sector_positive_raw":_pick(r,FEATURE_ALIASES['sector_positive'])})
    except Exception:
        return []
    return rows

def _time_minutes(ts):
    m=re.search(r'(\d{1,2}):(\d{2})',str(ts))
    return int(m.group(1))*60+int(m.group(2)) if m else None

def _truth(v):
    if isinstance(v,bool): return v
    if v is None: return None
    s=str(v).strip().lower()
    if s in ('true','1','yes','y','positive','strong','up'): return True
    if s in ('false','0','no','n','negative','weak','down'): return False
    try: return float(v)>0
    except Exception: return None

def _series_features(rows):
    closes=[r['close'] for r in rows]; vols=[r['volume'] for r in rows]
    out=[]; cum_pv=0.0; cum_v=0.0
    for i,r in enumerate(rows):
        c=r['close']; v=r['volume']; prev=closes[i-1] if i else None
        ret1=(c/prev-1.0) if prev else None
        ret5=(c/closes[i-5]-1.0) if i>=5 and closes[i-5] else None
        ret15=(c/closes[i-15]-1.0) if i>=15 and closes[i-15] else None
        avg20=(sum(vols[max(0,i-20):i])/min(20,i)) if i>0 else None
        rvol=(v/avg20) if avg20 and avg20>0 else None
        typical=(r['high']+r['low']+c)/3.0
        cum_pv += typical*v; cum_v += v
        vwap=cum_pv/cum_v if cum_v else c
        vwap_dist=c/vwap-1.0 if vwap else None
        window=closes[max(0,i-20):i+1]
        rets=[]
        for j in range(max(1,i-20),i+1):
            if closes[j-1]: rets.append(closes[j]/closes[j-1]-1.0)
        mean=sum(rets)/len(rets) if rets else 0
        vol=(sum((x-mean)**2 for x in rets)/len(rets))**0.5 if rets else None
        out.append({**r,"return_1m":ret1,"momentum_5m":ret5,"momentum_15m":ret15,"rvol_20":rvol,"vwap":vwap,"vwap_distance":vwap_dist,"volatility_20":vol,"time_min":_time_minutes(r['ts'])})
    return out

def _candidate_rule_spec(b):
    """Return only an explicitly stored, valid executable rule."""
    if _candidate_rule_spec_status(b)[0] != "VALID":
        return None
    return b["rule_spec"]


def _candidate_rule_spec_status(b):
    if not isinstance(b, dict) or "rule_spec" not in b or b.get("rule_spec") is None:
        return "MISSING", "rule_spec is missing"
    if (b.get("baseline_id") or b.get("experiment_id")) == "V3.5":
        if b.get("rule_spec") == FROZEN_V35_RULE_SPEC:
            return "VALID", None
        return "INVALID", "official V3.5 rule specification does not match the frozen control"
    error = _candidate_rule_error(b.get("rule_spec"))
    if error:
        return "INVALID", error
    return "VALID", None

def _compare_op(value, op, threshold):
    if value is None: return False
    try:
        if op=='>': return value>threshold
        if op=='>=': return value>=threshold
        if op=='<': return value<threshold
        if op=='<=': return value<=threshold
        if op=='==': return value==threshold
    except Exception: return False
    return False

def _context_for_day(day, stock_features):
    # Build a cross-sectional context using the same 10-stock universe at each timestamp.
    by_ts={}
    for ticker,rows in stock_features.items():
        for r in rows:
            by_ts.setdefault(r['ts'],[]).append(r)
    context={}
    for ts,rs in by_ts.items():
        returns=[r['return_1m'] for r in rs if r['return_1m'] is not None]
        mean=sum(returns)/len(returns) if returns else None
        positive=sum(1 for x in returns if x>0)/len(returns) if returns else None
        raw_market=[_truth(r.get('market_strong_raw')) for r in rs if _truth(r.get('market_strong_raw')) is not None]
        raw_breadth=[_truth(r.get('breadth_positive_raw')) for r in rs if _truth(r.get('breadth_positive_raw')) is not None]
        context[ts]={"market_strong":(sum(raw_market)/len(raw_market)>=0.5 if raw_market else (mean is not None and mean>0)),"breadth_positive":(sum(raw_breadth)/len(raw_breadth)>=0.5 if raw_breadth else (positive is not None and positive>=0.5)),"market_mean_return":mean,"breadth_fraction":positive,"context_source":"EXPLICIT_COLUMNS" if raw_market or raw_breadth else "DERIVED_FROM_10_STOCK_UNIVERSE"}
    return context

def _apply_additional(rule, row):
    for cond in rule.get('additional',[]) or []:
        f=cond.get('feature'); v=row.get(f)
        if f=='vwap_slope':
            v=row.get('vwap_slope')
        if not _compare_op(v,cond.get('op','>='),float(cond.get('value',0))): return False
    return True

EVALUATION_ENGINE_ID = "V7_PARAMETERIZED_LOCAL_RULE_ENGINE_V2_NON_OVERLAPPING"


def _evaluate_baseline_day(baseline, day, horizon_override=None, cost_override=None):
    """Evaluate a frozen rule using five-minute forward returns.

    Signals on the same ticker are de-duplicated while an earlier five-minute
    observation is still open. Cross-ticker observations remain separate signal
    samples; this function intentionally does NOT call their sum a portfolio return.
    """
    rule_status, rule_error = _candidate_rule_spec_status(baseline)
    if rule_status != "VALID":
        return {
            "baseline_id": baseline.get('baseline_id') or baseline.get('experiment_id'),
            "date": day,
            "status": f"RULE_SPEC_{rule_status}",
            "rule_spec_status": rule_status,
            "error": rule_error,
            "metrics": {},
            "engine": EVALUATION_ENGINE_ID,
        }
    rule = _canonical_rule_spec(_candidate_rule_spec(baseline))
    stocks = {}
    for ticker in UNIVERSE:
        rows = _series_features(_load_candles(RAW_ROOT / ticker / f'{day}.csv'))
        prev = None
        for r in rows:
            r['vwap_slope'] = None if prev is None else r['vwap'] - prev
            prev = r['vwap']
        stocks[ticker] = rows

    context = _context_for_day(day, stocks)
    signals = []
    raw_qualifying = 0
    skipped_overlapping = 0
    horizon = int(horizon_override if horizon_override is not None else EVAL_FORWARD_MINUTES)
    signal_cost = float(cost_override if cost_override is not None else EVAL_ROUND_TRIP_COST)
    if horizon < 1 or horizon > 60:
        raise ValueError('horizon_override must be between 1 and 60 minutes')
    if signal_cost < 0 or signal_cost > 0.02:
        raise ValueError('cost_override must be between 0 and 0.02 return units')
    next_available_index = {ticker: 0 for ticker in stocks}

    for ticker, rows in stocks.items():
        for i, r in enumerate(rows):
            t = r['time_min']
            if t is None or t < 720 or t > 900:
                continue
            c = context.get(r['ts'], {})
            if not c.get('market_strong') or not c.get('breadth_positive'):
                continue
            if r.get('return_1m') is None or r['return_1m'] <= 0:
                continue
            if not _apply_additional(rule, r):
                continue
            j = i + horizon
            if j >= len(rows):
                continue
            entry = r['close']
            exitp = rows[j]['close']
            if not entry:
                continue
            raw_qualifying += 1
            if i < next_available_index[ticker]:
                skipped_overlapping += 1
                continue
            gross = exitp / entry - 1.0
            net = gross - signal_cost
            signals.append({
                "ticker": ticker, "timestamp": r['ts'], "entry": entry,
                "exit": exitp, "gross_return": gross, "net_return": net,
                "context_source": c.get('context_source'),
                "exit_timestamp": rows[j]['ts'],
            })
            next_available_index[ticker] = j

    n = len(signals)
    wins = sum(1 for signal in signals if signal['net_return'] > 0)
    gross_sum = sum(signal['gross_return'] for signal in signals)
    net_sum = sum(signal['net_return'] for signal in signals)
    average_gross = gross_sum / n if n else None
    average_net = net_sum / n if n else None
    return {
        "baseline_id": baseline.get('baseline_id') or baseline.get('experiment_id'),
        "date": day,
        "status": "EVALUATED" if n else "NO_SIGNALS",
        "signals": signals,
        "metrics": {
            "signal_count": n,
            "raw_qualifying_signal_count": raw_qualifying,
            "skipped_overlapping_signals": skipped_overlapping,
            "win_rate": wins / n if n else None,
            "average_gross_return": average_gross,
            "average_net_return": average_net,
            "average_return": average_net,
            # Backward-compatible sum fields are explicitly signal-sample sums,
            # not compounded portfolio returns.
            "total_signal_return": net_sum,
            "sum_net_signal_returns": net_sum,
            "gross_signal_return": gross_sum,
            "sum_gross_signal_returns": gross_sum,
            "cost_total": n * signal_cost,
            "forward_minutes": horizon,
            "round_trip_cost": signal_cost,
            "return_aggregation": "SUM_OF_NON_OVERLAPPING_PER_TICKER_SIGNAL_RETURNS_NOT_PORTFOLIO_RETURN",
        },
        "context_source": sorted(set(signal['context_source'] for signal in signals)) or ["NO_SIGNALS"],
        "rule_spec": rule,
        "engine": EVALUATION_ENGINE_ID,
    }

def run_parameterized_evaluation(day=None, persist=True):
    available_days=[d['date'] for d in raw_matrix() if d.get('signal_window_eligible')]
    if day and day not in available_days:
        raise ValueError(f'{day} is not signal-window eligible; evaluation was not run.')
    requested=[day] if day else available_days
    baselines=[FROZEN_BASELINE]+load_parallel_baselines()
    all_rows=[]
    for b in baselines:
        start=b.get('observation_start') if b.get('baseline_id')!='V3.5' and b.get('baseline_id') else None
        eligible=[d for d in requested if not start or d>=start]
        for d in eligible:
            try:
                result=_evaluate_baseline_day(b,d)
            except Exception as e:
                result={"baseline_id":b.get('baseline_id') or b.get('experiment_id'),"date":d,"status":"FAILED","error":str(e),"metrics":{},"engine":EVALUATION_ENGINE_ID}
            all_rows.append(result)
    if persist:
        for row in all_rows:
            p=EVAL_ROOT/f"{row['baseline_id']}_{row['date']}.json"
            # Preserve legacy overlapping-signal evidence before replacing the active
            # artifact with the new methodology. Archived files live below a subfolder,
            # so the normal loader will not mix them into current comparisons.
            if p.exists():
                existing=_safe_json_file(p) if '_safe_json_file' in globals() else None
                if existing and existing.get("engine") != EVALUATION_ENGINE_ID:
                    archive_dir=EVAL_ROOT/"legacy_v1"
                    archive_dir.mkdir(parents=True, exist_ok=True)
                    archive_path=archive_dir/f"{p.stem}_legacy_v1.json"
                    if not archive_path.exists():
                        archive_path.write_bytes(p.read_bytes())
            p.write_text(json.dumps(row,indent=2),encoding='utf-8')
    return all_rows

def load_parameterized_evaluations(day=None, include_legacy=False):
    out=[]
    for p in sorted(EVAL_ROOT.glob('*.json')):
        obj=_safe_json_file(p) if '_safe_json_file' in globals() else None
        if not obj or (day and obj.get('date') != day):
            continue
        if include_legacy or obj.get('engine') == EVALUATION_ENGINE_ID:
            out.append(obj)
    return out

def parameterized_comparison(day=None, rows_override=None):
    rows=rows_override if rows_override is not None else load_parameterized_evaluations(day)
    by={}
    for r in rows: by.setdefault(r.get('baseline_id'),[]).append(r)
    out=[]
    for b in [FROZEN_BASELINE]+load_parallel_baselines():
        bid=b.get('baseline_id') or b.get('experiment_id')
        rule_status, rule_error = _candidate_rule_spec_status(b)
        rs=by.get(bid,[]) if rule_status == "VALID" else []
        signal_count=sum((r.get('metrics',{}).get('signal_count') or 0) for r in rs)
        wins=[r.get('metrics',{}).get('win_rate') for r in rs if r.get('metrics',{}).get('win_rate') is not None]
        sum_returns=[r.get('metrics',{}).get('sum_net_signal_returns', r.get('metrics',{}).get('total_signal_return')) for r in rs if r.get('metrics',{}).get('sum_net_signal_returns', r.get('metrics',{}).get('total_signal_return')) is not None]
        average_returns=[r.get('metrics',{}).get('average_net_return', r.get('metrics',{}).get('average_return')) for r in rs if r.get('metrics',{}).get('average_net_return', r.get('metrics',{}).get('average_return')) is not None]
        daily_summary=[{"date":r.get("date"),"status":r.get("status"),"metrics":r.get("metrics",{}),"context_source":r.get("context_source",[]),"engine":r.get("engine")} for r in rs]
        out.append({
            "baseline_id":bid,"name":b.get('name') or 'V3.5 Frozen Baseline',"official":bid=='V3.5',
            "status":("EVALUATED" if rs else "PENDING") if rule_status == "VALID" else f"RULE_SPEC_{rule_status}",
            "rule_spec_status":rule_status,"rule_spec_error":rule_error,
            "days_evaluated":len(rs),"signals":signal_count,
            "win_rate":(sum(wins)/len(wins) if wins else None),
            "sum_net_signal_returns":sum(sum_returns) if sum_returns else None,
            "average_signal_return":(sum(r.get('metrics',{}).get('average_net_return',r.get('metrics',{}).get('average_return')) * (r.get('metrics',{}).get('signal_count') or 0) for r in rs if r.get('metrics',{}).get('average_net_return',r.get('metrics',{}).get('average_return')) is not None) / signal_count if signal_count else None),
            "mean_daily_average_net_return":(sum(average_returns)/len(average_returns) if average_returns else None),
            "portfolio_return":None,
            "daily":daily_summary,
        })
    v=next((x for x in out if x['baseline_id']=='V3.5'),None)
    for x in out:
        # Backward-compatible field: this is a difference in average per-signal net
        # return, not a difference in portfolio or compounded returns.
        x['difference_vs_v35']=(x['average_signal_return']-v['average_signal_return']) if v and x['average_signal_return'] is not None and v['average_signal_return'] is not None else None
        x['comparison_metric']='average_net_return_per_non_overlapping_signal'
    return {"day":day,"baselines":out,"engine":EVALUATION_ENGINE_ID,"forward_minutes":EVAL_FORWARD_MINUTES,"round_trip_cost":EVAL_ROUND_TRIP_COST,"return_semantics":"Sum of signal returns and average per-signal return are signal-sample statistics, not portfolio returns. Portfolio return is not calculated.","note":"Current comparison uses V2 non-overlapping per-ticker signal samples. V3.5 contextual market/breadth features are explicit when present; otherwise they are derived from the 10-stock universe."}



# ---------------- READ-ONLY V3.5 LOSS ATTRIBUTION ----------------
def _attribution_time(raw, day):
    from datetime import time as clock
    if not isinstance(raw, str):
        raise ValueError("Missing timestamp")
    if re.fullmatch(r"\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?", raw):
        return datetime.combine(date.fromisoformat(day), clock.fromisoformat(raw))
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?", raw):
        raise ValueError("Unsupported timestamp; timezone conversion not established")
    result = datetime.fromisoformat(raw)
    if result.date().isoformat() != day:
        raise ValueError("Timestamp outside evaluation date")
    return result


def _attribution_summary(items):
    from math import fsum, isfinite
    gross = [x['gross_return'] for x in items]
    net = [x['net_return'] for x in items]
    count = len(items)
    g, n, cost = fsum(gross), fsum(net), fsum(a-b for a,b in zip(gross,net))
    if not all(isfinite(x) for x in (g,n,cost)):
        raise ValueError("Nonfinite attribution aggregate")
    wins = sum(x > 0 for x in net)
    return dict(signal_count=count, net_wins=wins, net_losses=sum(x < 0 for x in net),
                net_flat=sum(x == 0 for x in net), gross_losing_signals=sum(x < 0 for x in gross),
                positive_gross_but_nonpositive_net=sum(a > 0 and b <= 0 for a,b in zip(gross,net)),
                win_rate_after_cost=wins/count, average_gross_return=g/count, average_net_return=n/count,
                sum_gross_signal_returns=g, sum_net_signal_returns=n, configured_cost_sum=cost,
                configured_cost_per_signal=cost/count, cost_semantics="IMPLIED_GROSS_MINUS_NET_NOT_VERIFIED_COST")


def _loss_attribution_group(signals, key_fn):
    groups = {}
    for signal in signals:
        groups.setdefault(str(key_fn(signal) or "UNKNOWN"), []).append(signal)
    out = [dict(group=key, signals=len(items), **_attribution_summary(items)) for key,items in groups.items()]
    return sorted(out, key=lambda x: (x['sum_net_signal_returns'], x['group']))


@app.get("/api/evaluation/loss-attribution")
def evaluation_loss_attribution(day: str | None = None, baseline_id: str = "V3.5"):
    """Read-only descriptive attribution; no evaluation or evidence admission."""
    from math import isfinite
    def valid_day(value):
        return isinstance(value,str) and bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}",value)) and date.fromisoformat(value).isoformat()==value
    try:
        if day is not None and not valid_day(day): raise ValueError()
    except ValueError:
        raise HTTPException(400, "day must be a valid YYYY-MM-DD date")
    matches = [r for r in load_parameterized_evaluations(day) if r.get('baseline_id') == baseline_id and (day is None or r.get('date') == day)]
    if not matches:
        raise HTTPException(404, "No stored evaluation; no evaluation was run")
    try:
        if not all(valid_day(r.get('date')) for r in matches): raise ValueError("Invalid artifact date")
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    latest = max(r['date'] for r in matches)
    matches = [r for r in matches if r['date']==latest]
    if len(matches)!=1:
        raise HTTPException(409, "Ambiguous evaluation artifacts")
    record = matches[0]
    if record.get('engine') != EVALUATION_ENGINE_ID or record.get('status') != 'EVALUATED':
        raise HTTPException(422, "Unsupported or incomplete evaluation")
    signals = record.get('signals')
    if not isinstance(signals,list) or not signals:
        raise HTTPException(404, "No stored signal rows")
    seen=set()
    def time_bucket(signal):
        t=_attribution_time(signal['timestamp'],latest)
        start=t.hour*60+t.minute//15*15
        end=start+15
        return f"{start//60:02d}:{start%60:02d}-{end//60:02d}:{end%60:02d}"
    try:
        for signal in signals:
            if not isinstance(signal,dict): raise ValueError("Invalid signal row")
            ticker=signal.get('ticker')
            if not isinstance(ticker,str) or not ticker.strip() or ticker!=ticker.strip(): raise ValueError("Invalid ticker")
            identity=(ticker.upper(),_attribution_time(signal.get('timestamp'),latest))
            if identity in seen: raise ValueError("Duplicate signal identity")
            seen.add(identity)
            for field in ('gross_return','net_return'):
                value=signal.get(field)
                if type(value) not in (int,float) or not isfinite(value): raise ValueError("Missing or invalid "+field)
            if signal['net_return']>signal['gross_return']: raise ValueError("Negative implied deduction")
            if signal.get('context_source') is not None and not isinstance(signal['context_source'],str): raise ValueError("Invalid context source")
        summary=_attribution_summary(signals)
        ticker_rows=_loss_attribution_group(signals,lambda x:x['ticker'])
        time_rows=_loss_attribution_group(signals,time_bucket)
        context_rows=_loss_attribution_group(signals,lambda x:x.get('context_source'))
    except (ValueError, OverflowError) as exc:
        raise HTTPException(422, str(exc)) from exc
    return {
        "status": "SUCCEEDED",
        "attribution_type": "DESCRIPTIVE_SIGNAL_SAMPLE",
        "portfolio_return": None,
        "causal_attribution_established": False,
        "predictive_contribution_established": False,
        "evidence_authentication_established": False,
        "mode": "READ_ONLY_STORED_SIGNAL_ATTRIBUTION",
        "baseline_id": baseline_id,
        "day": record.get("date"),
        "engine": record.get("engine"),
        "rule_spec": record.get("rule_spec"),
        "evaluation_metrics": record.get("metrics", {}),  # stored, not independently validated
        "summary": summary,
        "by_ticker_worst_net_contributors": ticker_rows,
        "by_15_minute_entry_bucket_worst_net_contributors": time_rows,
        "by_context_source_worst_net_contributors": context_rows,
        "signals": signals,
        "limitations": [
            "Uses only the signal rows already stored by the current parameterized evaluator; it does not rerun evaluation or change the frozen V3.5 rule.",
            "Returns are per-signal sample statistics, not a portfolio return; no position sizing or capital allocation is modeled.",
            "Gross minus net is an implied deduction, not independently verified transaction cost. Stored metrics are not independently validated.",
            "Attribution shows where the observed sample's net returns were concentrated; it does not establish causal reasons or prove a repeatable edge."
        ]
    }

@app.post("/api/evaluation/run-all")
def evaluation_run_all():
    try:
        rows=run_parameterized_evaluation()
        comparison=parameterized_comparison() if rows else None
    except Exception as exc:
        return {"status":"FAILED","evaluated_rows":0,"comparison":None,
                "error":f"{type(exc).__name__}: {exc}"}
    if not rows:
        return {"status":"NO_DATA","evaluated_rows":0,"comparison":None,
                "message":"No eligible evaluator rows were produced; no successful evaluation is claimed."}
    failed_rows=sum(
        1 for row in rows
        if row.get("status") not in ("EVALUATED", "NO_SIGNALS")
    )
    status="PARTIAL_SUCCESS" if failed_rows else "SUCCEEDED"
    return {"status":status,"evaluated_rows":len(rows),"failed_rows":failed_rows,"comparison":comparison}

@app.get("/api/evaluation/parameterized")
def evaluation_parameterized(day: str|None=None):
    return parameterized_comparison(day)

# ---------------- READ-ONLY AGENT TOOL REGISTRY ----------------
# This registry is intentionally allowlisted. It never accepts Python, shell commands,
# arbitrary filesystem paths, or trading/order actions from the model.
AI_READ_ONLY_TOOLS = {
    "project_context": {"description": "Read current project configuration and evidence inventory", "input": "none"},
    "research_snapshot": {"description": "Read intraday research snapshot", "input": "none"},
    "prospective_matrix": {"description": "Read eligible prospective trading-day matrix", "input": "none"},
    "experiments": {"description": "Read registered experiments", "input": "none"},
    "baselines": {"description": "Read official and candidate baseline state", "input": "none"},
    "governance": {"description": "Read agent permissions and frozen-reference policy", "input": "none"},
    "evaluation_comparison": {"description": "Read existing evaluation comparison; optional day filter", "input": "optional day"},
}

@app.get("/api/ai/tools")
def ai_tools():
    return {"tools":[{"name":name, **spec, "mutating":False} for name,spec in AI_READ_ONLY_TOOLS.items()],
            "model_tools":[{"name":"read_project_file","description":"Read bounded, safe project source/document files during provider-native tool use","mutating":False}],
            "policy":{"arbitrary_shell":False,"arbitrary_file_write":False,"bounded_project_file_read":True,"candidate_freeze":False,"live_orders":False}}

@app.post("/api/ai/tools/{tool_name}")
def ai_run_read_only_tool(tool_name: str, payload: dict = {}):
    if tool_name not in AI_READ_ONLY_TOOLS:
        raise HTTPException(404, "Tool is not in the read-only allowlist.")
    if tool_name == "project_context":
        result = project_context()
    elif tool_name == "research_snapshot":
        result = snapshot()
    elif tool_name == "prospective_matrix":
        result = raw_matrix()
    elif tool_name == "experiments":
        result = registry()
    elif tool_name == "baselines":
        result = {"official_baseline":FROZEN_BASELINE,"candidate_baselines":load_parallel_baselines(),
                  "candidate_hypotheses":load_candidate_hypotheses()}
    elif tool_name == "governance":
        result = ai_governance()
    elif tool_name == "evaluation_comparison":
        day = str(payload.get("day") or "").strip() or None
        result = parameterized_comparison(day)
    else:
        raise HTTPException(404, "Tool is not in the read-only allowlist.")
    return {"tool":tool_name,"status":"SUCCEEDED","mutated_state":False,"result":result,"generated_at":now()}


# ---------------- AI PROJECT CHAT ----------------
PROJECT_PRINCIPLES = [
    "V3.5 is the frozen intraday baseline and must never be silently modified.",
    "Frozen hypotheses are scientific reference points; new ideas must receive new experiment IDs and lineage.",
    "Successful execution is not evidence of profitability.",
    "Historical results are not enough: unseen data, realistic costs/spread/slippage, robustness, benchmarks and prospective validation are required.",
    "The current intraday V3.5 prospective test is research/paper validation only; it does not place live orders.",
    "AI may explain evidence, identify risks and propose research questions, but must not manufacture certainty or rewrite research history.",
    "The V35 frozen hypothesis is: during 12:00–15:00, MARKET_STRONG, BREADTH_IMBALANCE_POSITIVE and STOCK_RETURN_1M_POSITIVE, test whether forward intraday return is repeatably positive.",
]

def _safe_json_file(path: Path):
    try:
        if path.exists() and path.stat().st_size < 2_000_000:
            return json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception:
        return None
    return None

def _file_excerpt(path: Path, limit=6000):
    try:
        if path.exists() and path.stat().st_size <= 1_000_000:
            return path.read_text(encoding="utf-8-sig", errors="replace")[:limit]
    except Exception:
        return ""
    return ""

def project_context():
    snap = snapshot()
    reg = registry()
    ps = proposals()
    sources = []
    sources.append({"name":"Frozen V3.5 reference","path":"in-memory project reference","type":"frozen-baseline"})
    if VALIDATION_ROOT.exists():
        for p in sorted(VALIDATION_ROOT.glob("*")):
            if p.is_file(): sources.append({"name":p.name,"path":str(p),"type":"validation-artifact"})
    if RAW_ROOT.exists():
        for p in sorted(RAW_ROOT.glob("*/2026-*.csv"))[-40:]:
            sources.append({"name":p.name,"path":str(p),"type":"prospective-raw-data"})
    for r in registry_sources():
        sources.append({"name":"experiments.csv","path":str(r/"memory"/"experiments.csv"),"type":"research-memory"})
        sources.append({"name":"experiment_results.csv","path":str(r/"memory"/"experiment_results.csv"),"type":"research-memory"})
        sources.append({"name":"lineage.csv","path":str(r/"memory"/"lineage.csv"),"type":"research-memory"})
    latest = latest_controller()
    # Include small, high-value research artifacts rather than raw candle data.
    manifests=[]
    for base in [VALIDATION_ROOT, LAB_ROOT/"intraday_v35_oos_collector", AGENT_ROOT]:
        if base.exists():
            for p in base.glob("**/*manifest*.json"):
                if p.stat().st_size < 500_000:
                    obj=_safe_json_file(p)
                    if obj is not None: manifests.append({"file":str(p),"content":obj})
    return {
        "generated_at": now(),
        "project": "Intraday Trading Lab / Agentic Quant Research Workspace",
        "lab_root": str(LAB_ROOT),
        "agent_root": str(AGENT_ROOT),
        "current_state": {
            "frozen_baseline": FROZEN_BASELINE,
            "snapshot": snap,
            "latest_controller": latest,
            "experiment_registry_counts": reg.get("counts",{}),
            "recent_experiments": reg.get("experiments",[])[:30],
            "recent_proposals": ps[:20],
        },
        "research_principles": PROJECT_PRINCIPLES,
        "artifacts": sources[-120:],
        "manifests": manifests[:10],
        "scope_note": "The context is generated from the current intraday lab and Quant Agent workspace. Raw 1-minute candle files are not dumped into the prompt; use their dates/coverage and research artifacts. If a fact is not present in this context, say that it is not currently loaded rather than inventing it.",
    }

def ai_generate_parallel_candidates(focus="find_better_combinations"):
    st=ai_status()
    if not st["configured"]:
        raise RuntimeError("AI is not configured. Set GEMINI_API_KEY or OPENAI_API_KEY to generate AI research candidates.")
    exclusions=_research_exclusion_registry()
    frozen_context=[{"baseline_id":x["baseline_id"],"name":x["name"],"factors":x["factors"],"rule_spec":x["rule_spec"],"canonical_signature":x["canonical_signature"]} for x in exclusions["frozen"]]
    prompt=f"""Generate up to 30 NEW intraday research candidates for the user's project. Focus: {focus}.

The official V3.5 baseline and all currently frozen candidate baselines are IMMUTABLE reference controls. You MUST inspect their exact factor/rule construction before proposing anything. Do not propose any already-frozen factor combination, duplicate rule, duplicate title, or duplicate hypothesis. Do not simply rename an existing baseline. A candidate is NEW only when its canonical executable rule_spec differs from every excluded signature below.

Frozen/excluded baselines:
{json.dumps(frozen_context,indent=2,default=str)}

Previously proposed candidate signatures are also excluded so repeated research runs do not recycle the same ideas.

Search for genuinely new combinations using market state, breadth, stock price/volume, VWAP, relative volume, volatility, sector confirmation, timing, failure filters, no-trade filters, and multi-feature interactions. Preserve V3.5 as the base control; new candidates may add new factors/conditions. Return diverse candidates rather than variants of the same idea. Do not use future information.

Return ONLY valid JSON as an array of objects with keys: title, hypothesis, change_type, proposed_changes (array), validation (array), guardrails (array), rule_spec. rule_spec must be an exact executable object with base_v35=true and additional as an array of feature/op/value conditions. Use only features: rvol_20, vwap_distance, vwap_slope, momentum_5m, momentum_15m, volatility_20, return_1m. Predeclare thresholds; do not tune them from prospective results. Avoid thresholds chosen from unseen results; thresholds must be predeclared or derived from training data only.

Current project context follows:
{json.dumps(project_context(),default=str)[:50000]}"""
    if st["provider"]=="gemini":
        from google import genai
        client=genai.Client(api_key=os.environ["GEMINI_API_KEY"])
        r=client.models.generate_content(model=st["model"],contents=prompt)
        raw=getattr(r,"text","") or ""
    else:
        from openai import OpenAI
        client=OpenAI(api_key=os.environ["OPENAI_API_KEY"])
        r=client.chat.completions.create(model=st["model"],messages=[{"role":"system","content":"Return only JSON."},{"role":"user","content":prompt}],temperature=0.2)
        raw=r.choices[0].message.content or ""
    raw=raw.strip()
    if raw.startswith("```"):
        raw=raw.split("\n",1)[1].rsplit("```",1)[0].strip()
    data=json.loads(raw)
    if not isinstance(data,list) or not data: raise ValueError("AI returned no candidate list")
    clean=[]
    for x in data[:30]:
        if not x.get("title") or not x.get("hypothesis"): continue
        clean.append({"title":str(x["title"]),"hypothesis":str(x["hypothesis"]),"change_type":str(x.get("change_type","NEW_HYPOTHESIS")),"proposed_changes":list(x.get("proposed_changes",[])),"validation":list(x.get("validation",[])),"guardrails":list(x.get("guardrails",[])),"rule_spec":x.get("rule_spec") or {"base_v35":True,"additional":[]}})
    if not clean: raise ValueError("AI candidates did not satisfy the required schema")
    clean=_filter_new_candidates(clean, exclusions)
    if not clean: raise ValueError("AI returned only already-tested or already-frozen combinations")
    return clean

def ai_status():
    if os.getenv("INTRADAY_OFFLINE_MODE", "").strip().lower() in ("1", "true", "yes", "on"):
        return {
            "configured": False,
            "provider": "none",
            "model": "",
            "fallback_models": [],
            "has_gemini_key": False,
            "has_openai_key": False,
            "execution_mode": "OFFLINE_LOCAL_ONLY",
        }
    provider=os.getenv("AI_PROVIDER", "auto").lower()
    has_g=bool(os.getenv("GEMINI_API_KEY"))
    has_o=bool(os.getenv("OPENAI_API_KEY"))
    if provider=="gemini": selected="gemini"; configured=has_g
    elif provider=="openai": selected="openai"; configured=has_o
    elif has_g: selected="gemini"; configured=True
    elif has_o: selected="openai"; configured=True
    else: selected="none"; configured=False
    model=os.getenv("AI_MODEL") or ("gemini-3.8-flash" if selected=="gemini" else "gpt-5.6-luna" if selected=="openai" else "")
    fallbacks=[x.strip() for x in os.getenv("AI_FALLBACK_MODELS", "").split(",") if x.strip()]
    return {"configured":configured,"provider":selected,"model":model,"fallback_models":fallbacks,"has_gemini_key":has_g,"has_openai_key":has_o}


@app.post("/api/ai/provider/smoke-test")
def ai_provider_smoke_test():
    """Make one real, minimal provider request and return a redacted diagnostic."""
    import time
    status = ai_status()
    if not status.get("configured"):
        return {"ok": False, "configured": False, "provider": status.get("provider"),
                "model": status.get("model"), "error_code": "PROVIDER_NOT_CONFIGURED",
                "message": "Configure the selected provider API key in the backend environment and restart V7."}
    started = time.monotonic()
    try:
        answer = _provider_attempt(status["provider"], status["model"],
            "Connectivity test for the V7 trading research assistant. Reply with exactly: V7_PROVIDER_OK")
        elapsed_ms = int((time.monotonic() - started) * 1000)
        return {"ok": "V7_PROVIDER_OK" in answer, "configured": True,
                "provider": status["provider"], "model": status["model"],
                "elapsed_ms": elapsed_ms,
                "message": "Live provider request succeeded." if "V7_PROVIDER_OK" in answer else "Provider responded, but the expected smoke-test marker was not returned.",
                "response_preview": answer[:160]}
    except Exception as exc:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        # Do not return exception strings: SDK errors can contain request metadata.
        name = type(exc).__name__
        if name in ("AuthenticationError", "PermissionDeniedError", "Unauthorized"):
            code, message = "AUTHENTICATION_FAILED", "The provider rejected the configured API key or permissions."
        elif name in ("RateLimitError",):
            code, message = "RATE_LIMITED", "The provider rate-limited the test request. Try again later or check quota."
        elif name in ("APITimeoutError", "TimeoutError"):
            code, message = "PROVIDER_TIMEOUT", "The provider request timed out. Check connectivity and provider status."
        elif name in ("APIConnectionError", "ConnectionError"):
            code, message = "PROVIDER_CONNECTION_FAILED", "Could not connect to the provider. Check network access and provider status."
        else:
            code, message = "PROVIDER_REQUEST_FAILED", f"Provider smoke test failed ({name}). Check backend logs for details; secrets are not returned by this endpoint."
        return {"ok": False, "configured": True, "provider": status["provider"],
                "model": status["model"], "elapsed_ms": elapsed_ms,
                "error_code": code, "message": message}


# --- Level 2: persistent, evidence-backed experience memory ---
EXPERIENCE_MEMORY_PATH = V5_LEDGER / "agent_experience_memory.jsonl"
_EXPERIENCE_LOCK = threading.Lock()
_EXPERIENCE_MAX_RECORDS = 2000

def _experience_tokens(value: str) -> set[str]:
    return {x for x in re.findall(r"[a-z0-9_./-]{3,}", str(value or "").lower()) if x not in {"the", "and", "for", "with", "from", "that", "this", "was", "are", "not", "but", "when", "then", "into", "file", "test"}}

def _read_experience_records() -> list[dict]:
    rows = []
    try:
        if EXPERIENCE_MEMORY_PATH.is_file():
            # Bound reads to avoid unbounded memory use if the ledger grows unexpectedly.
            lines = EXPERIENCE_MEMORY_PATH.read_text(encoding="utf-8").splitlines()[-_EXPERIENCE_MAX_RECORDS:]
            for line in lines:
                try:
                    item = json.loads(line)
                    if isinstance(item, dict) and item.get("lesson") and item.get("id"):
                        rows.append(item)
                except (ValueError, TypeError):
                    continue
    except OSError:
        pass
    return rows

def _record_experience(*, context: str, lesson: str, outcome: str = "OBSERVED", source: str = "unknown", evidence_ref: str = "", tags: list[str] | None = None) -> dict:
    """Append a compact lesson. Never store API keys, full prompts, or raw command output."""
    context = str(context or "").strip()[:500]
    lesson = str(lesson or "").strip()[:1200]
    outcome = str(outcome or "OBSERVED").strip().upper()[:40]
    source = str(source or "unknown").strip()[:40]
    if not context or not lesson:
        raise ValueError("context and lesson are required")
    if re.search(r"(?i)(AIza[0-9A-Za-z_-]{20,}|sk-[A-Za-z0-9_-]{16,}|GEMINI_API_KEY\s*=|OPENAI_API_KEY\s*=)", context + " " + lesson):
        raise ValueError("Experience text appears to contain a secret; remove it before saving")
    record = {"id": "EXP-" + uuid.uuid4().hex[:12].upper(), "created_at": now(), "context": context,
              "lesson": lesson, "outcome": outcome, "source": source, "evidence_ref": str(evidence_ref or "")[:120],
              "tags": [str(t)[:40] for t in (tags or [])[:12]], "uses": 0}
    V5_LEDGER.mkdir(parents=True, exist_ok=True)
    with _EXPERIENCE_LOCK:
        with EXPERIENCE_MEMORY_PATH.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record

def _retrieve_experience(question: str, limit: int = 5) -> list[dict]:
    qtokens = _experience_tokens(question)
    if not qtokens:
        return []
    scored = []
    for record in _read_experience_records():
        haystack = " ".join([record.get("context", ""), record.get("lesson", ""), " ".join(record.get("tags", []))])
        tokens = _experience_tokens(haystack)
        overlap = len(qtokens & tokens)
        if not overlap:
            continue
        score = overlap / max(1, len(qtokens))
        if record.get("outcome") in {"VERIFIED_SUCCESS", "VERIFIED_FAILURE"}:
            score += 0.05
        scored.append((score, record))
    scored.sort(key=lambda pair: (pair[0], pair[1].get("created_at", "")), reverse=True)
    return [{**record, "relevance": round(score, 3)} for score, record in scored[:max(1, min(limit, 8))]]

@app.get("/api/ai/experience")
def ai_experience_list(query: str = "", limit: int = 30):
    records = _read_experience_records()
    if query.strip():
        matches = _retrieve_experience(query, limit=min(max(limit, 1), 50))
    else:
        matches = list(reversed(records[-min(max(limit, 1), 50):]))
    return {"count": len(records), "lessons": matches, "storage": "persistent JSONL ledger", "automatic_learning": "verification outcomes and AI diagnoses; no model weights are changed"}

@app.post("/api/ai/experience")
def ai_experience_add(payload: dict):
    manual_outcome = str(payload.get("outcome", "OPERATOR_RECORDED")).upper()
    if manual_outcome not in {"OPERATOR_RECORDED", "OBSERVED"}:
        raise HTTPException(400, "Manual lessons cannot claim independently verified outcomes.")
    try:
        record = _record_experience(context=payload.get("context", ""), lesson=payload.get("lesson", ""),
            outcome=manual_outcome, source="operator", evidence_ref=payload.get("evidence_ref", ""), tags=payload.get("tags", []))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"saved": True, "lesson": record}

def _build_chat_prompt(question, history, targeted_context=None):
    ctx = targeted_context if targeted_context is not None else _chat_research_context(question)
    history_text="\n".join([f"{m.get('role','user').upper()}: {str(m.get('content',''))[:3000]}" for m in (history or [])[-8:]])
    experience = _retrieve_experience(question, limit=5)
    experience_text = json.dumps(experience, indent=2, default=str)[:9000]
    learning_policy = {"active_approach": "baseline"}
    try:
        if LEARNING_POLICY_PATH.is_file():
            stored_policy = json.loads(LEARNING_POLICY_PATH.read_text(encoding="utf-8"))
            if isinstance(stored_policy, dict): learning_policy.update(stored_policy)
    except (OSError, ValueError, NameError):
        pass
    active_approach = str(learning_policy.get("active_approach", "baseline"))[:120]
    return f"""You are the AI research assistant inside the user's Intraday Trading Lab. Answer using VERIFIED PROJECT EVIDENCE first.

IMPORTANT EVIDENCE RULES:
- The targeted evidence section is authoritative for the specific question when it contains the requested stock/day/rule result.
- Never assume the user's premise is correct. If evidence contradicts it, explicitly say so.
- Separate DATA QUALITY from SIGNAL QUALIFICATION. Partial candle coverage is not itself a failed trading condition.
- Do not invent file paths, parquet files, columns, signals, timestamps, metrics, or rule failures.
- If exact evidence is present, explain it. If exact evidence is absent, say what is missing.
- Never call a strategy profitable or proven without sufficient evidence.
- V3.5 is immutable. New ideas are separate experiments.
- Experience memory contains prior outcomes, not guaranteed truths. Check applicability against current evidence; do not blindly repeat a prior fix.
- Distinguish VERIFIED_SUCCESS / VERIFIED_FAILURE from unverified or operator-recorded lessons. If lessons conflict with current evidence, current evidence wins.

ACTIVE WORKFLOW APPROACH (preference only; current evidence and safety policies take precedence):
{active_approach}
Do not infer that this approach is profitable or universally superior.

RELEVANT PAST EXPERIENCE (retrieved by lexical similarity; verify applicability):
{experience_text}

PROJECT/TARGETED EVIDENCE:
{json.dumps(ctx, indent=2, default=str)[:70000]}

RECENT CHAT:
{history_text}

USER QUESTION:
{question}
"""


def _is_strongest_baseline_request(question: str) -> bool:
    q = str(question or "").lower()
    asks_strength = any(x in q for x in ("strongest", "best performing", "best-performing", "best baseline", "performing best", "winner"))
    asks_baseline = any(x in q for x in ("baseline", "baselines", "strategy", "strategies", "candidate"))
    return asks_strength and asks_baseline


def _strongest_baseline_evidence_answer() -> tuple[str, dict]:
    """Rank existing current-engine evidence on the latest evaluated day; never run research implicitly."""
    eval_rows = load_parameterized_evaluations()
    evaluated_dates = sorted({str(r.get("date")) for r in eval_rows if r.get("date") and r.get("engine") == EVALUATION_ENGINE_ID})
    if not evaluated_dates:
        return ("I cannot identify a strongest baseline yet because no current-engine dated evaluation is available. "
                "Run the explicit evaluation workflow, then ask this question again. I have not inferred strategy performance from raw candles."), {
                    "day": None, "baselines": [], "status": "NO_CURRENT_EVALUATION"}

    day = evaluated_dates[-1]
    report = daily_baseline_report(day)
    rows = [r for r in report.get("baselines", [])
            if r.get("status") in ("POSITIVE", "NEGATIVE", "FLAT") and r.get("average_net_return") is not None]
    if not rows:
        return (f"I cannot rank the baselines for {day}: no baseline has a usable average net return from the current evaluator. "
                "Pending, stale, failed and no-signal results are not treated as losing strategies."), report

    rows.sort(key=lambda r: float(r["average_net_return"]), reverse=True)
    best_value = float(rows[0]["average_net_return"])
    tied = [r for r in rows if abs(float(r["average_net_return"]) - best_value) <= 1e-12]
    v35 = next((r for r in rows if r.get("baseline_id") == "V3.5"), None)
    # When V3.5 ties with a candidate that selects exactly the same signals, retain V3.5
    # as the reference leader; the duplicate candidate has shown no incremental benefit.
    if v35 and any(r.get("baseline_id") == "V3.5" for r in tied):
        leader = v35
        equivalent = [r for r in tied if r.get("baseline_id") != "V3.5" and r.get("same_signal_set_as_v35") is True]
        title = "V3.5 (Frozen V3.5 interaction hypothesis)"
    else:
        leader = tied[0]
        equivalent = []
        title = f"{leader.get('name') or leader.get('baseline_id')} ({leader.get('baseline_id')})"

    metric_lines = [
        f"- Latest evaluated date: {day}",
        f"- Average net return per non-overlapping signal: {float(leader['average_net_return']):+.5%}",
        f"- Win rate after configured cost: {float(leader['win_rate']):.1%}" if leader.get("win_rate") is not None else "- Win rate after configured cost: unavailable",
        f"- Accepted signals: {leader.get('signals', 'not available')}",
    ]
    if leader.get("cost") is not None:
        metric_lines.append(f"- Configured cost total: {float(leader['cost']):.5f}")
    metrics = "\n".join(metric_lines)
    lines = [f"**Strongest relative baseline in the latest evaluated-day comparison: {title}.**", "", "Evidence:", metrics]
    if equivalent:
        lines.append("- Candidate(s) tied on the same metric and selected exactly the same signals as V3.5: " + ", ".join(f"{r.get('name')} ({r.get('baseline_id')})" for r in equivalent) + ". These are not evidence of an improvement over the frozen control.")
    if best_value < 0:
        lines += ["", "**Interpretation:** This is only the best relative result in the latest evaluated-day sample; its average net return is still negative after configured costs. No profitable edge is established."]
    else:
        lines += ["", "**Interpretation:** This is positive on the latest evaluated-day signal metric, but one-day signal evidence does not establish a profitable or repeatable strategy."]
    lines += ["", f"- Forward horizon: {report.get('evaluation_contract', {}).get('forward_minutes')} minutes; configured round-trip cost: {report.get('evaluation_contract', {}).get('round_trip_cost')}."
              , "- Sum of signal returns is not a portfolio return; portfolio return is not calculated."
              , "- This ranks existing evaluator artifacts only. It does not rerun evaluation or infer performance from raw candles."]
    return "\n".join(lines), report


def local_project_answer(question: str):
    """Reliable no-key fallback. It answers project-state questions from local artifacts without pretending to be an LLM."""
    q=question.lower()
    snap=snapshot()
    candidates=load_parallel_baselines()
    days=snap.get("prospective_days",[])
    if _is_strongest_baseline_request(question):
        answer, _evidence = _strongest_baseline_evidence_answer()
        return answer
    if "v3.5" in q or "frozen baseline" in q:
        return (f"V3.5 is the official frozen intraday baseline. Rule: {FROZEN_BASELINE['hypothesis']} "
                f"It is immutable. The project currently has {snap.get('oos_days',0)} complete prospective day(s) and "
                f"{len(candidates)} frozen candidate baseline(s). A frozen baseline is an observation rule, not a claim of profitability.")
    if "how many" in q and "day" in q or "days" in q and ("covered" in q or "observ" in q):
        return f"There are {snap.get('oos_days',0)} complete prospective day(s) currently recognized by the UI. Dates: {', '.join(d.get('date','') for d in days) or 'none yet'}."
    if "baseline" in q and ("compare" in q or "candidate" in q):
        if not candidates: return "Only V3.5 is currently frozen. No candidate baseline is being observed yet. Use AI Research → Find better combinations to generate candidates."
        lines=[f"{b.get('baseline_id')}: {b.get('name')} — parent {b.get('parent_experiment_id','V3.5')} — status {b.get('status','UNKNOWN')}" for b in candidates]
        return "Current parallel baselines:\n"+"\n".join(lines)+"\n\nTheir exact strategy performance is shown only when dated evaluator evidence exists."
    if "find" in q and "combination" in q:
        return "Open AI Research → Find better combinations. The workspace generates a bounded research sweep across VWAP, relative volume, momentum, volatility, sector, breadth, timing, failure filters and multi-feature interactions. Review each candidate before freezing it."
    return ("I can access the project state, but the configured AI provider is currently unavailable. "
            "The UI is still operational: you can inspect days, baselines, research candidates and evidence. "
            "Configure GEMINI_API_KEY or OPENAI_API_KEY in the FastAPI environment and restart the backend for full AI reasoning.")

def _provider_attempt(provider, model, prompt):
    if provider=="gemini":
        from google import genai
        client=genai.Client(api_key=os.environ["GEMINI_API_KEY"])
        response=client.models.generate_content(model=model, contents=prompt)
        text=getattr(response,"text",None) or ""
    else:
        from openai import OpenAI
        client=OpenAI(api_key=os.environ["OPENAI_API_KEY"])
        response=client.chat.completions.create(
            model=model,
            messages=[{"role":"system","content":"You are a rigorous project research assistant. Use only supplied evidence for project facts."},{"role":"user","content":prompt}],
            temperature=0.2,
        )
        text=response.choices[0].message.content or ""
    if not text.strip():
        raise RuntimeError("AI provider returned an empty response")
    return text.strip()

# --- V7 controlled code-change and verification workflow ---
AGENT_CHANGE_ROOT = Path(os.getenv(
    "INTRADAY_AGENT_CHANGE_ROOT",
    str(Path(__file__).resolve().parents[2] / ".agent_changes"),
))
AGENT_CHANGE_ROOT.mkdir(parents=True, exist_ok=True)
AGENT_CHANGE_ALLOWED_SUFFIXES = {".py", ".ts", ".html", ".scss", ".css", ".md", ".json", ".yml", ".yaml", ".toml"}
AGENT_CHANGE_BLOCKED_PARTS = {".git", ".venv", "venv", "node_modules", "data", "outputs", "raw", "ledger", "candidate_hypotheses", "research_workspace", "dist", "build", "coverage"}
AGENT_CHANGE_BLOCKED_NAMES = {".env", ".env.example", "V3.5", "v3.5", "frozen_v35", "frozen_baseline.json"}
AGENT_CHANGE_LOCK = threading.Lock()


def _agent_change_target(relative_path: str) -> tuple[Path, str]:
    raw = str(relative_path or "").replace("\\", "/").strip()
    if not raw or raw.startswith("/") or re.match(r"^[A-Za-z]:", raw) or ".." in raw.split("/"):
        raise ValueError("Only safe project-relative paths are allowed")
    parts = [p for p in raw.split("/") if p and p != "."]
    if not parts or any(p.lower() in AGENT_CHANGE_BLOCKED_PARTS or p.lower().startswith(".env") for p in parts):
        raise ValueError("This path is protected from agent changes")
    if any(p in AGENT_CHANGE_BLOCKED_NAMES for p in parts) or Path(parts[-1]).suffix.lower() not in AGENT_CHANGE_ALLOWED_SUFFIXES:
        raise ValueError("File type or name is not eligible for agent changes")
    root = Path(__file__).resolve().parents[2].resolve()
    target = root.joinpath(*parts).resolve()
    if root not in target.parents:
        raise ValueError("Target must remain inside the V7 project")
    if not target.is_file():
        raise ValueError("Only existing files can be changed; creating files is not supported in this workflow")
    if target.stat().st_size > 250_000:
        raise ValueError("Target file exceeds the change workflow size limit")
    return target, "/".join(parts)


def _protected_v35_content_error(target: Path, current: str, replacement: str) -> str | None:
    if target.resolve() != Path(__file__).resolve():
        return None

    protected_names = {
        "FROZEN_BASELINE", "V35_RULE_SPEC", "FROZEN_V35_RULE_SPEC",
        "AGENT_CHANGE_BLOCKED_NAMES",
    }
    protected_functions = {
        "_protected_v35_content_error", "_agent_change_target",
        "save_parallel_baseline", "freeze_parallel_candidate", "parallel_freeze",
        "parallel_delete",
        "ai_change_propose", "ai_change_approve", "ai_change_rollback",
    }

    def protected_nodes(content: str) -> dict[str, str]:
        tree = ast.parse(content)
        nodes = {}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in protected_functions:
                nodes[f"function:{node.name}"] = ast.dump(node, include_attributes=False)
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                assigned_names = {
                    child.id for target_node in targets
                    for child in ast.walk(target_node) if isinstance(child, ast.Name)
                }
                if assigned_names.intersection(protected_names):
                    key = ast.dump(node, include_attributes=False)
                    nodes[f"assignment:{key}"] = key
        return nodes

    try:
        if protected_nodes(current) != protected_nodes(replacement):
            return "Changes to frozen V3.5 rule definitions or their protection mechanisms are not allowed."
    except SyntaxError as exc:
        return f"Cannot safely verify protected V3.5 source: {exc}"
    return None


def _agent_change_proposal(proposal_id: str) -> dict:
    if not re.fullmatch(r"CHG_[0-9]{8}_[A-F0-9]{8}", str(proposal_id or "")):
        raise ValueError("Invalid change proposal ID")
    p = (AGENT_CHANGE_ROOT / f"{proposal_id}.json").resolve()
    if AGENT_CHANGE_ROOT.resolve() not in p.parents or not p.is_file():
        raise ValueError("Change proposal was not found")
    obj = json.loads(p.read_text(encoding="utf-8"))
    if obj.get("proposal_id") != proposal_id:
        raise ValueError("Change proposal identity mismatch")
    return obj


def _agent_change_event(proposal: dict, event: str, details: dict | None = None):
    path = AGENT_CHANGE_ROOT / "events.jsonl"
    row = {"at": now(), "proposal_id": proposal.get("proposal_id"), "event": event, "details": details or {}}
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, default=str) + "\\n")


@app.post("/api/ai/changes/propose")
def ai_change_propose(payload: dict):
    """Create a reviewable proposal; never edits the target file."""
    relative_path = str(payload.get("path") or "")
    rationale = str(payload.get("rationale") or "").strip()[:3000]
    proposed_content = payload.get("proposed_content")
    if not rationale or not isinstance(proposed_content, str):
        raise HTTPException(400, "Provide rationale and proposed_content as text.")
    if len(proposed_content.encode("utf-8")) > 250_000:
        raise HTTPException(413, "Proposed file content exceeds the size limit.")
    try:
        target, normalized = _agent_change_target(relative_path)
        original = target.read_text(encoding="utf-8")
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(400, str(exc))
    protected_error = _protected_v35_content_error(target, original, proposed_content)
    if protected_error:
        raise HTTPException(400, protected_error)
    import difflib, hashlib
    if original == proposed_content:
        raise HTTPException(400, "Proposed content has no changes.")
    proposal_id = f"CHG_{datetime.now().strftime('%Y%m%d')}_{uuid.uuid4().hex[:8].upper()}"
    proposal = {
        "proposal_id": proposal_id, "path": normalized, "rationale": rationale,
        "status": "PENDING_APPROVAL", "created_at": now(), "created_by": "V7_AI_AGENT",
        "original_sha256": hashlib.sha256(original.encode("utf-8")).hexdigest(),
        "proposed_sha256": hashlib.sha256(proposed_content.encode("utf-8")).hexdigest(),
        "original_content": original, "proposed_content": proposed_content,
        "diff": "".join(difflib.unified_diff(original.splitlines(True), proposed_content.splitlines(True), fromfile=f"a/{normalized}", tofile=f"b/{normalized}"))[:50000],
        "approval_required": True, "applied_at": None, "verification": None,
    }
    with AGENT_CHANGE_LOCK:
        (AGENT_CHANGE_ROOT / f"{proposal_id}.json").write_text(json.dumps(proposal, indent=2), encoding="utf-8")
        _agent_change_event(proposal, "PROPOSED")
    return {k: v for k, v in proposal.items() if k not in {"original_content", "proposed_content"}}


@app.get("/api/ai/changes/{proposal_id}")
def ai_change_inspect(proposal_id: str):
    try:
        p = _agent_change_proposal(proposal_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    return {k: v for k, v in p.items() if k not in {"original_content", "proposed_content"}}


@app.post("/api/ai/changes/{proposal_id}/approve")
def ai_change_approve(proposal_id: str, payload: dict):
    """Apply a previously reviewed change only after an explicit human approval request."""
    if payload.get("approved") is not True or str(payload.get("confirmation") or "") != f"APPLY {proposal_id}":
        raise HTTPException(400, f"Explicit approval required: set approved=true and confirmation='APPLY {proposal_id}'.")
    import hashlib, shutil
    try:
        proposal = _agent_change_proposal(proposal_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    if proposal.get("status") != "PENDING_APPROVAL":
        raise HTTPException(409, f"Proposal is not pending approval (status={proposal.get('status')}).")
    try:
        target, normalized = _agent_change_target(proposal["path"])
        current = target.read_text(encoding="utf-8")
    except (ValueError, UnicodeError, KeyError) as exc:
        raise HTTPException(409, f"Target is no longer eligible: {exc}")
    current_hash = hashlib.sha256(current.encode("utf-8")).hexdigest()
    if current_hash != proposal.get("original_sha256"):
        proposal["status"] = "STALE_REJECTED"
        proposal["updated_at"] = now()
        (AGENT_CHANGE_ROOT / f"{proposal_id}.json").write_text(json.dumps(proposal, indent=2), encoding="utf-8")
        _agent_change_event(proposal, "STALE_REJECTED", {"reason": "Target changed after proposal creation"})
        raise HTTPException(409, "Target changed after proposal creation. Generate and review a fresh proposal.")
    backup_dir = AGENT_CHANGE_ROOT / "backups"
    backup = backup_dir / f"{proposal_id}_{Path(normalized).name}.bak"
    with AGENT_CHANGE_LOCK:
        latest = target.read_text(encoding="utf-8")
        if hashlib.sha256(latest.encode("utf-8")).hexdigest() != proposal.get("original_sha256"):
            raise HTTPException(409, "Target changed after proposal review. Generate and review a fresh proposal.")
        protected_error = _protected_v35_content_error(target, latest, proposal["proposed_content"])
        if protected_error:
            raise HTTPException(409, protected_error)
        backup_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(target, backup)
        temp = target.with_name(target.name + f".{proposal_id}.tmp")
        try:
            temp.write_text(proposal["proposed_content"], encoding="utf-8", newline="")
            os.replace(temp, target)
        finally:
            if temp.exists(): temp.unlink()
        proposal["status"] = "APPLIED_UNVERIFIED"
        proposal["applied_at"] = now()
        proposal["backup_path"] = str(backup.relative_to(AGENT_CHANGE_ROOT))
        proposal["updated_at"] = now()
        (AGENT_CHANGE_ROOT / f"{proposal_id}.json").write_text(json.dumps(proposal, indent=2), encoding="utf-8")
        _agent_change_event(proposal, "APPLIED", {"path": normalized, "backup": proposal["backup_path"]})
    return {"proposal_id": proposal_id, "status": proposal["status"], "path": normalized, "backup_path": proposal["backup_path"], "next_step": "Run the restricted verification endpoint before treating this change as complete."}


@app.post("/api/ai/changes/{proposal_id}/verify")
def ai_change_verify(proposal_id: str, payload: dict):
    """Run a bounded allowlisted verification suite; no arbitrary command input is accepted."""
    try:
        proposal = _agent_change_proposal(proposal_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    if proposal.get("status") not in {"APPLIED_UNVERIFIED", "VERIFICATION_FAILED"}:
        raise HTTPException(409, "Only applied changes can be verified.")
    suite = str(payload.get("suite") or "focused")
    if suite not in {"focused", "syntax"}:
        raise HTTPException(400, "suite must be 'focused' or 'syntax'.")
    project_root = Path(__file__).resolve().parents[2]
    target, normalized = _agent_change_target(proposal["path"])
    commands = []
    if suite == "syntax":
        if target.suffix.lower() != ".py":
            raise HTTPException(400, "Syntax suite supports Python files only.")
        commands = [[os.getenv("INTRADAY_PYTHON_EXECUTABLE") or os.sys.executable, "-m", "py_compile", str(target)]]
    else:
        tests_dir = project_root / "tests"
        if not tests_dir.is_dir():
            raise HTTPException(503, "Project tests directory is unavailable.")
        # Only repository-owned agent-runtime tests are eligible; caller cannot supply a path or command.
        allowed_tests = [tests_dir / "test_agent_runtime.py", tests_dir / "test_agent_tool_loop.py", tests_dir / "test_agent_change_workflow.py"]
        selected = [str(p) for p in allowed_tests if p.is_file()]
        if not selected:
            raise HTTPException(503, "No approved focused agent tests are available.")
        commands = [[os.getenv("INTRADAY_PYTHON_EXECUTABLE") or os.sys.executable, "-m", "pytest", "-q", *selected]]
    results = []
    for cmd in commands:
        try:
            proc = subprocess.run(cmd, cwd=str(project_root), capture_output=True, text=True, timeout=90, shell=False)
            results.append({"command": [Path(cmd[0]).name, *cmd[1:]], "exit_code": proc.returncode, "stdout": proc.stdout[-12000:], "stderr": proc.stderr[-12000:], "status": "PASSED" if proc.returncode == 0 else "FAILED"})
        except subprocess.TimeoutExpired as exc:
            results.append({"command": [Path(cmd[0]).name, *cmd[1:]], "exit_code": None, "stdout": str(exc.stdout or "")[-12000:], "stderr": "Verification timed out after 90 seconds.", "status": "TIMEOUT"})
    ok = bool(results) and all(x["status"] == "PASSED" for x in results)
    proposal["verification"] = {"suite": suite, "status": "PASSED" if ok else "FAILED", "completed_at": now(), "results": results}
    proposal["status"] = "VERIFIED" if ok else "VERIFICATION_FAILED"
    proposal["updated_at"] = now()
    (AGENT_CHANGE_ROOT / f"{proposal_id}.json").write_text(json.dumps(proposal, indent=2), encoding="utf-8")
    _agent_change_event(proposal, "VERIFIED" if ok else "VERIFICATION_FAILED", {"suite": suite, "results": results})
    try:
        _record_experience(context=f"Code change verification for {Path(proposal.get('path', '')).suffix or 'source'} files using {suite} suite",
            lesson=(f"The approved change passed the {suite} verification suite; treat this as evidence for this exact change only." if ok else f"The approved change failed the {suite} verification suite. Inspect the recorded failure output and diagnose the root cause before preparing a repair; do not blindly retry."),
            outcome="VERIFIED_SUCCESS" if ok else "VERIFIED_FAILURE", source="change_verification",
            evidence_ref=proposal_id, tags=[suite, proposal["status"], Path(proposal.get("path", "")).suffix.lstrip(".") or "source"])
    except (ValueError, OSError):
        pass
    return {"proposal_id": proposal_id, "status": proposal["status"], "verification": proposal["verification"], "next_step": "Review test output. If failed, create a new proposal based on the actual failure; do not blindly retry."}


@app.post("/api/ai/changes/{proposal_id}/diagnose")
def ai_change_diagnose(proposal_id: str, payload: dict):
    """Use the configured AI to diagnose failed verification and prepare (not apply) a bounded repair proposal."""
    try:
        proposal = _agent_change_proposal(proposal_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    if proposal.get("status") != "VERIFICATION_FAILED" or not proposal.get("verification"):
        raise HTTPException(409, "Diagnosis requires a failed verification result.")
    attempts = int(proposal.get("repair_attempts") or 0)
    if attempts >= 2:
        raise HTTPException(429, "Repair limit reached (2 diagnosis rounds). Review the failure and make a manual decision.")
    try:
        target, normalized = _agent_change_target(proposal["path"])
        current_content = target.read_text(encoding="utf-8")
    except (ValueError, UnicodeError, KeyError) as exc:
        raise HTTPException(409, f"Target is no longer eligible for diagnosis: {exc}")
    proposal["repair_attempts"] = attempts + 1
    proposal["updated_at"] = now()
    (AGENT_CHANGE_ROOT / f"{proposal_id}.json").write_text(json.dumps(proposal, indent=2), encoding="utf-8")
    verification = json.dumps(proposal["verification"], default=str)[:16000]
    question = (
        "Diagnose this failed V7 code-change verification. Do not apply any edits or run commands. "
        "If a safe correction is clear, use the propose_code_change tool to create a new reviewable proposal "
        "for the same file; it must be based on the CURRENT file content below, not the stale original. "
        "Do not touch frozen V3.5, research data, outputs, secrets, or dependencies. If evidence is insufficient, "
        "explain the cause and request the missing information. This is bounded repair diagnosis round " + str(attempts + 1) + " of 2.\n"
        "FILE: " + normalized + "\nCURRENT FILE CONTENT:\n" + current_content[:20000] +
        "\nFAILED VERIFICATION OUTPUT:\n" + verification
    )
    answer, provider, model = call_ai(question, [], {"retrieval": {"change_proposal_id": proposal_id, "verification": proposal["verification"]}})
    _agent_change_event(proposal, "DIAGNOSED", {"repair_attempt": attempts + 1, "provider": provider, "model": model})
    try:
        _record_experience(context=f"Failure diagnosis for {Path(proposal.get('path', '')).suffix or 'source'} code change using {proposal.get('verification', {}).get('suite', 'unknown')} suite",
            lesson=("AI diagnosis (not yet proven): " + answer[:900] + "\nValidation rule: any suggested repair remains unverified until it is separately approved, applied, and passes the relevant verification suite."),
            outcome="DIAGNOSIS_RECORDED", source="ai_diagnosis", evidence_ref=proposal_id,
            tags=[proposal.get("verification", {}).get("suite", "unknown"), Path(proposal.get("path", "")).suffix.lstrip(".") or "source"])
    except (ValueError, OSError):
        pass
    return {"proposal_id": proposal_id, "repair_attempt": attempts + 1, "repair_limit": 2, "provider": provider, "model": model, "diagnosis": answer, "policy": "Any repair is a separate proposal and requires a fresh explicit human approval before applying."}


@app.post("/api/ai/changes/{proposal_id}/rollback")
def ai_change_rollback(proposal_id: str, payload: dict):
    """Restore the exact pre-change backup only after explicit approval and hash checks."""
    if payload.get("approved") is not True or str(payload.get("confirmation") or "") != f"ROLLBACK {proposal_id}":
        raise HTTPException(400, f"Explicit approval required: set approved=true and confirmation='ROLLBACK {proposal_id}'.")
    import hashlib, shutil
    try:
        proposal = _agent_change_proposal(proposal_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    if proposal.get("status") not in {"APPLIED_UNVERIFIED", "VERIFICATION_FAILED", "VERIFIED"}:
        raise HTTPException(409, f"Proposal cannot be rolled back from status={proposal.get('status')}.")
    try:
        target, normalized = _agent_change_target(proposal["path"])
        backup_rel = Path(str(proposal.get("backup_path") or ""))
        backup = (AGENT_CHANGE_ROOT / backup_rel).resolve()
        if AGENT_CHANGE_ROOT.resolve() not in backup.parents or not backup.is_file():
            raise ValueError("Recorded backup is missing or outside the backup store")
        current = target.read_text(encoding="utf-8")
        backup_content = backup.read_text(encoding="utf-8")
    except (ValueError, UnicodeError, KeyError, OSError) as exc:
        raise HTTPException(409, f"Rollback precondition failed: {exc}")
    current_hash = hashlib.sha256(current.encode("utf-8")).hexdigest()
    backup_hash = hashlib.sha256(backup_content.encode("utf-8")).hexdigest()
    if current_hash != proposal.get("proposed_sha256"):
        raise HTTPException(409, "Target has changed since this proposal was applied. Refusing to overwrite newer edits.")
    if backup_hash != proposal.get("original_sha256"):
        raise HTTPException(409, "Backup hash does not match the proposal's original content.")
    with AGENT_CHANGE_LOCK:
        latest = target.read_text(encoding="utf-8")
        if hashlib.sha256(latest.encode("utf-8")).hexdigest() != proposal.get("proposed_sha256"):
            raise HTTPException(409, "Target has changed since rollback validation. Refusing to overwrite newer edits.")
        protected_error = _protected_v35_content_error(target, latest, backup_content)
        if protected_error:
            raise HTTPException(409, protected_error)
        temp = target.with_name(target.name + f".{proposal_id}.rollback.tmp")
        try:
            temp.write_text(backup_content, encoding="utf-8", newline="")
            os.replace(temp, target)
        finally:
            if temp.exists(): temp.unlink()
        proposal["status"] = "ROLLED_BACK"
        proposal["rolled_back_at"] = now()
        proposal["updated_at"] = now()
        (AGENT_CHANGE_ROOT / f"{proposal_id}.json").write_text(json.dumps(proposal, indent=2), encoding="utf-8")
        _agent_change_event(proposal, "ROLLED_BACK", {"path": normalized, "backup": proposal["backup_path"]})
    return {"proposal_id": proposal_id, "status": "ROLLED_BACK", "path": normalized, "restored_sha256": backup_hash}


@app.get("/api/ai/changes")
def ai_change_list():
    rows = []
    for p in sorted(AGENT_CHANGE_ROOT.glob("CHG_*.json"), reverse=True)[:100]:
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
            rows.append({k: obj.get(k) for k in ("proposal_id", "path", "rationale", "status", "created_at", "applied_at", "verification", "approval_required")})
        except Exception:
            continue
    return {"changes": rows, "count": len(rows), "policy": {"human_approval_before_apply": True, "frozen_v35_and_research_outputs_protected": True, "arbitrary_shell": False}}

# --- End controlled code-change workflow ---



def _agent_tool_specs():
    """Provider-native function tools. Every tool is read-only and explicitly allowlisted."""
    specs = []
    descriptions = {
        "project_context": "Read the current project context and evidence inventory.",
        "research_snapshot": "Read the current intraday research snapshot.",
        "prospective_matrix": "Read the available prospective-day matrix.",
        "experiments": "Read registered experiments.",
        "baselines": "Read frozen V3.5 and candidate baseline state.",
        "governance": "Read agent permissions and frozen-reference policy.",
        "evaluation_comparison": "Read existing evaluation comparisons, optionally for one ISO date.",
    }
    for name, description in descriptions.items():
        params = {"type":"object", "properties":{}, "additionalProperties":False}
        if name == "evaluation_comparison":
            params["properties"] = {"day":{"type":"string", "description":"Optional YYYY-MM-DD date filter"}}
        specs.append({"type":"function", "function":{"name":name, "description":description, "parameters":params}})
    specs.append({"type":"function", "function":{
        "name":"read_project_file",
        "description":"Read a small text source/config/document file inside this V7 project to inspect implementation. Paths must be project-relative; secrets, environment files, dependencies, research outputs and market data are blocked.",
        "parameters":{"type":"object", "properties":{"path":{"type":"string","description":"Project-relative file path, for example backend/app/main.py"}}, "required":["path"], "additionalProperties":False}
    }})
    specs.append({"type":"function", "function":{
        "name":"propose_code_change",
        "description":"Prepare a reviewable code-change proposal. This does not edit files; the user must inspect the diff and explicitly approve it through the approval endpoint.",
        "parameters":{"type":"object", "properties":{
            "path":{"type":"string","description":"Existing project-relative source file"},
            "rationale":{"type":"string","description":"Why the change is needed"},
            "proposed_content":{"type":"string","description":"Complete proposed file content"}},
            "required":["path","rationale","proposed_content"],"additionalProperties":False}
    }})
    return specs


def _dispatch_agent_tool(name: str, args: dict):
    """Dispatch one model-requested tool without exposing arbitrary Python or shell execution."""
    if name in AI_READ_ONLY_TOOLS:
        result = ai_run_read_only_tool(name, args)
        return result.get("result", result)
    if name == "propose_code_change":
        result = ai_change_propose(args)
        return {"proposal_id": result.get("proposal_id"), "path": result.get("path"), "status": result.get("status"), "diff": result.get("diff"), "approval_required": True, "approval_endpoint": f"/api/ai/changes/{result.get('proposal_id')}/approve"}
    if name != "read_project_file":
        raise ValueError("Tool is not allowlisted")
    raw = str(args.get("path") or "").replace("\\", "/").strip()
    if not raw or raw.startswith("/") or re.match(r"^[A-Za-z]:", raw) or ".." in raw.split("/"):
        raise ValueError("Only safe project-relative paths are allowed")
    parts = [x for x in raw.split("/") if x and x != "."]
    blocked = {".env", ".venv", "venv", "node_modules", ".git", "outputs", "data", "raw", "candidate_hypotheses", "ledger"}
    if any(x.lower() in blocked or x.lower().startswith(".env") for x in parts):
        raise ValueError("This path is excluded from AI file inspection")
    if Path(parts[-1]).suffix.lower() not in {".py", ".ts", ".html", ".scss", ".css", ".json", ".md", ".txt", ".yml", ".yaml", ".toml"}:
        raise ValueError("File extension is not allowed for inspection")
    root = Path(__file__).resolve().parents[2]
    target = root.joinpath(*parts).resolve()
    if root.resolve() not in target.parents or not target.is_file():
        raise ValueError("File does not exist inside the V7 project")
    if target.stat().st_size > 120_000:
        raise ValueError("File is too large for inline inspection; inspect a narrower file")
    return {"path":raw, "content":target.read_text(encoding="utf-8", errors="replace")}


def _openai_agent_tool_attempt(model: str, prompt: str, history=None):
    """Bounded provider-native tool loop for evidence gathering; no arbitrary code execution."""
    from openai import OpenAI
    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    messages = [{"role":"system", "content":(
        "You are the V7 project engineering and research assistant. Use tools when project-specific facts or source inspection are needed. "
        "Never claim a tool ran unless its result is present. Do not claim profitability without evidence. V3.5 is immutable. "
        "Project inspection tools are read-only. You may prepare a code-change proposal with propose_code_change, but this never applies it. The user must inspect the diff and explicitly approve through the approval endpoint. Never execute shell commands, freeze candidates, or place orders. "
        "Return concise but complete answers, distinguish facts from hypotheses, and cite tool/file paths in prose.")},
        {"role":"user", "content":prompt}]
    # The current prompt already includes recent chat history; avoid injecting untrusted historical tool calls.
    total_calls = 0
    for _round in range(5):
        response = client.chat.completions.create(
            model=model, messages=messages, tools=_agent_tool_specs(), tool_choice="auto", temperature=0.2)
        msg = response.choices[0].message
        if not msg.tool_calls:
            content = (msg.content or "").strip()
            if not content:
                raise RuntimeError("AI provider returned an empty response")
            return content
        messages.append({"role":"assistant", "content":msg.content, "tool_calls":[
            {"id":call.id,"type":"function","function":{"name":call.function.name,"arguments":call.function.arguments}}
            for call in msg.tool_calls]})
        for call in msg.tool_calls:
            total_calls += 1
            if total_calls > 12:
                messages.append({"role":"tool", "tool_call_id":call.id, "content":json.dumps({"ok":False,"error":"Tool-call budget reached; answer from evidence collected so far."})})
                continue
            try:
                args = json.loads(call.function.arguments or "{}")
                result = _dispatch_agent_tool(call.function.name, args)
                payload = {"ok":True,"result":result}
            except Exception as exc:
                payload = {"ok":False,"error":f"{type(exc).__name__}: {exc}"}
            messages.append({"role":"tool", "tool_call_id":call.id, "content":json.dumps(payload,default=str)[:25000]})
    messages.append({"role":"user", "content":"Now provide the best evidence-grounded answer using results gathered so far. Do not request more tools."})
    response = client.chat.completions.create(model=model, messages=messages, temperature=0.2)
    answer = (response.choices[0].message.content or "").strip()
    if not answer:
        raise RuntimeError("AI provider returned an empty response after tool execution")
    return answer


def call_ai(question, history, targeted_context=None):
    st=ai_status()
    if not st["configured"]:
        return local_project_answer(question), "LOCAL_PROJECT_ASSISTANT", "no-api-key"
    prompt=_build_chat_prompt(question, history, targeted_context)
    attempts=[]
    # Primary provider/model, followed by configured same-provider fallback models.
    candidates=[(st["provider"],st["model"])]+[(st["provider"],m) for m in st.get("fallback_models",[]) if m!=st["model"]]
    # If the primary provider is unavailable, transparently try the other configured provider.
    if st.get("provider")=="gemini" and st.get("has_openai_key"):
        candidates.append(("openai", os.getenv("OPENAI_MODEL") or "gpt-5.6-luna"))
    elif st.get("provider")=="openai" and st.get("has_gemini_key"):
        candidates.append(("gemini", os.getenv("GEMINI_MODEL") or "gemini-3.8-flash"))
    seen=set()
    for provider,model in candidates:
        if not provider or not model or (provider,model) in seen:
            continue
        seen.add((provider,model))
        for attempt in range(1,4):
            try:
                if provider == "openai":
                    text=_openai_agent_tool_attempt(model,prompt,history)
                else:
                    text=_provider_attempt(provider,model,prompt)
                return text, provider, model
            except Exception as e:
                attempts.append(f"{provider}/{model} attempt {attempt}: {type(e).__name__}: {e}")
                if attempt<3:
                    time.sleep(1.5*attempt)
    # Never expose provider internals in the normal chat answer. The evidence-backed local answer remains authoritative.
    fallback=local_project_answer(question)
    return fallback, "LOCAL_PROJECT_ASSISTANT", "fallback"


@app.post("/api/parallel/review/{baseline_id}")
def review_baseline(baseline_id: str):
    detail=parallel_detail(baseline_id)
    b=detail["baseline"]
    ev=detail.get("evaluations",{})
    # Give the AI the choice to deepen the review; deterministic review is always available.
    review={"baseline_id":baseline_id,"current_status":b.get("status","UNKNOWN"),"recommendation":"KEEP_OBSERVING","checks":[],"changes_to_consider":[]}
    if baseline_id=="V3.5":
        review["checks"]=["Frozen rule remains unchanged","Prospective evidence maturity","Dated evaluation evidence","Costs/slippage","Regime robustness","Benchmark comparison"]
        review["recommendation"]="KEEP_FROZEN_AND_OBSERVE"
    else:
        if not detail.get("chart_series"):
            review["checks"].append("No dated strategy-performance series is currently linked")
            review["changes_to_consider"].append("Do not change the rule yet; first obtain explicit dated evaluation evidence")
        review["checks"] += ["Compare directly with V3.5 on the same days","Check concentration by stock and day","Check costs/slippage","Check regime robustness","Check unseen/prospective evidence"]
        review["changes_to_consider"] += ["Consider removing a feature only if it adds no incremental information","Consider adding a feature only after a predeclared hypothesis and separate validation","Never tune thresholds from the target day's outcome"]
    return review

@app.get("/api/ai/baselines/duplicate-audit")
def ai_baseline_duplicate_audit_route():
    """Read-only exact rule-spec duplicate audit for frozen and parallel baselines."""
    try:
        return baseline_duplicate_audit()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Baseline duplicate audit failed: {type(exc).__name__}: {exc}")


@app.get("/api/ai/status")
def ai_status_route(): return ai_status()

@app.get("/api/project/context")
def project_context_route():
    ctx=project_context()
    return {"generated_at":ctx["generated_at"],"project":ctx["project"],"frozen_baseline":ctx["current_state"]["frozen_baseline"],"snapshot":ctx["current_state"]["snapshot"],"experiment_counts":ctx["current_state"]["experiment_registry_counts"],"source_count":len(ctx["artifacts"]),"sources":ctx["artifacts"][-80:]}

# ---------------- RESEARCH-AWARE + AGENTIC CHAT ----------------
def _latest_completed_day():
    """Latest date eligible for signal evaluation, not merely a date with 10 files."""
    rows=raw_matrix()
    for d in rows:
        if d.get("signal_window_eligible") and d.get("stock_days")==len(UNIVERSE):
            return d.get("date")
    return None

def _chat_research_context(question: str):
    """Targeted evidence retrieval for Level-2 chat. Avoids dumping raw candles into every prompt."""
    q=question.lower()
    ctx={"project":project_context(),"retrieval":{}}
    day=None
    for d in sorted({x.get("date") for x in raw_matrix() if x.get("date")}, reverse=True):
        if d in q:
            day=d; break
    day=day or _latest_completed_day()
    asks_latest_day = any(x in q for x in ("latest day", "latest trading day", "latest completed", "today", "latest completed trading day"))
    if asks_latest_day and day:
        ctx["retrieval"]["latest_day"] = daily_baseline_report(day)
    if "baseline" in q or "candidate" in q or "compare" in q or "strongest" in q or "weak" in q:
        ctx["retrieval"]["baseline_comparison"] = daily_baseline_report(day) if asks_latest_day and day else parameterized_comparison()
    if "stock" in q or any(t.lower().replace("-eq","") in q for t in UNIVERSE):
        ticker=next((t for t in UNIVERSE if t.lower() in q or t.lower().replace("-eq","") in q),None)
        if ticker and day:
            try: ctx["retrieval"]["stock_detail"] = stock_detail(day,ticker)
            except Exception as e: ctx["retrieval"]["stock_detail_error"] = str(e)
    if "v3.5" in q or "frozen" in q:
        ctx["retrieval"]["frozen_baseline"] = FROZEN_BASELINE
    return ctx

def _is_prospective_baseline_progress_request(question: str) -> bool:
    """Detect requests to compare prospective sessions with the frozen control and candidate baselines."""
    q = str(question or "").lower()
    asks_progress = any(term in q for term in ("investigate", "progress", "compare", "comparison", "evaluate", "how are", "whether", "against"))
    mentions_prospective = any(term in q for term in ("prospective", "out-of-sample", "oos", "new days", "complete days"))
    mentions_controls = any(term in q for term in ("v3.5", "frozen baseline", "frozen candidate", "candidate baselines", "baselines"))
    return asks_progress and mentions_prospective and mentions_controls


def _format_progress_pct(value):
    if value is None:
        return "n/a"
    try:
        return f"{float(value) * 100:.3f}%"
    except (TypeError, ValueError):
        return "n/a"


def _prospective_baseline_progress(question: str):
    """Run only the requested evaluation/comparison; skip candidate discovery and all LLM calls."""
    task_id = f"TASK-{datetime.now().strftime('%Y%m%d_%H%M%S')}-{uuid.uuid4().hex[:5].upper()}"
    started = now()
    errors = []
    evaluation_rows = []
    comparison = {"baselines": []}
    try:
        evaluation_rows = run_parameterized_evaluation(persist=False)
    except Exception as exc:
        errors.append(f"Evaluation failed: {type(exc).__name__}: {exc}")
    if not errors:
        try:
            comparison = parameterized_comparison(rows_override=evaluation_rows)
        except Exception as exc:
            errors.append(f"Comparison failed: {type(exc).__name__}: {exc}")

    dates = sorted({str(r.get("date")) for r in evaluation_rows if r.get("date")})
    baseline_rows = comparison.get("baselines", []) if isinstance(comparison, dict) else []
    v35 = next((r for r in baseline_rows if str(r.get("baseline_id")) == "V3.5"), None)
    v35_avg = v35.get("average_signal_return") if v35 else None
    lines = ["## Prospective evidence comparison", ""]
    if errors:
        lines += ["**Status: FAILED — no successful comparison is claimed.**", ""]
        lines.extend(f"- {e}" for e in errors)
        lines += ["", "No candidate was created or frozen. Correct the reported evaluator/data issue and retry."]
        status = "FAILED"
    else:
        lines += [f"- Evaluation rows returned: {len(evaluation_rows)}", f"- Dates present in evaluator output: {', '.join(dates) if dates else 'none'}", f"- Baselines in comparison registry: {len(baseline_rows)}", f"- Frozen control found: {'yes' if v35 else 'no'}", ""]
        lines += ["| Baseline | Days evaluated | Signals | Win rate | Avg net return / signal | Difference vs V3.5 |", "|---|---:|---:|---:|---:|---:|"]
        for row in baseline_rows:
            bid = str(row.get("baseline_id") or "UNKNOWN").replace("|", "\\|")
            days = row.get("days_evaluated", 0)
            signals = row.get("signals", 0)
            win = _format_progress_pct(row.get("win_rate"))
            avg = _format_progress_pct(row.get("average_signal_return"))
            diff = "control" if bid == "V3.5" else _format_progress_pct(row.get("difference_vs_v35"))
            lines.append(f"| {bid} | {days} | {signals} | {win} | {avg} | {diff} |")
        lines += ["", "### V3.5 day-by-day evidence"]
        daily = (v35 or {}).get("daily", [])
        if daily:
            lines += ["| Date | Status | Signals | Win rate | Avg net return / signal |", "|---|---|---:|---:|---:|"]
            for dayrow in sorted(daily, key=lambda x: str(x.get("date") or "")):
                m = dayrow.get("metrics") or {}
                lines.append(f"| {dayrow.get('date','unknown')} | {dayrow.get('status','unknown')} | {m.get('signal_count', 0)} | {_format_progress_pct(m.get('win_rate'))} | {_format_progress_pct(m.get('average_net_return', m.get('average_return')))} |")
        else:
            lines.append("No day-level V3.5 evaluation artifacts were returned.")
        lines += ["", "### Interpretation and limits", "- This is a comparison of evaluator signal-sample statistics, not portfolio performance; portfolio return is not calculated.", "- A positive average or a high win rate over only a few sessions does not establish a repeatable edge.", "- Treat missing/pending baselines as not evaluated, not as underperforming.", "- This request did not generate candidates, alter frozen rules, or call the AI provider."]
        if not v35 or not dates or not baseline_rows:
            status = "PARTIAL_SUCCESS"
            lines += ["", "**Evidence is incomplete:** the required V3.5/date/baseline evidence was not fully available in the evaluator output."]
        else:
            status = "SUCCEEDED"
    task = {
        "task_id": task_id, "status": status, "question": question, "started_at": started, "finished_at": now(),
        "steps": [
            {"step": "EVALUATE", "status": "FAILED" if errors else "SUCCEEDED", "detail": errors[0] if errors else f"Evaluated {len(evaluation_rows)} baseline/day rows."},
            {"step": "COMPARE", "status": "FAILED" if errors else "SUCCEEDED", "detail": f"Compared {len(baseline_rows)} baseline records."},
            {"step": "DISCOVER", "status": "SKIPPED", "detail": "Skipped: user requested evidence comparison, not new candidate generation."},
        ],
        "errors": errors, "evaluation": {"evaluated_rows": len(evaluation_rows), "completed_days": dates},
        "comparison": comparison, "candidates": [], "freeze_policy": "HUMAN_APPROVAL_REQUIRED",
        "evidence_manifest": {"evaluation_rows": len(evaluation_rows), "completed_days": dates, "comparison_baseline_count": len(baseline_rows), "candidate_count": 0},
        "verification": {"status": status, "checks": [{"name": "frozen_v35_present", "passed": bool(v35)}, {"name": "comparison_returned", "passed": bool(baseline_rows)}, {"name": "candidate_discovery_skipped", "passed": True}], "limitations": ["Signal statistics are not portfolio returns", "A small number of prospective sessions cannot establish a repeatable edge"]},
    }
    try:
        _persist_agent_task_checkpoint(task)
        _append_agent_task_event(task_id, "TASK_FINISHED", {"status": status, "comparison_baselines": len(baseline_rows), "errors": len(errors)})
    except Exception:
        # Failure to persist the report must not replace the evidence answer with a generic message.
        pass
    return {"answer": "\n".join(lines), "provider": "LOCAL_PROJECT_ASSISTANT", "model": "deterministic-evidence-comparison", "mode": "PROSPECTIVE_BASELINE_PROGRESS", "task": task, "retrieval": {"comparison": comparison}, "context_generated_at": project_context().get("generated_at")}


def _is_agentic_request(question: str):
    q=question.lower()
    triggers=(
        "run research", "research this", "investigate", "find what to improve",
        "find better", "look for what is missing", "discover", "generate hypotheses",
        "research cycle", "test what", "what should we test next", "analyze failures"
    )
    return any(x in q for x in triggers)

def _append_agent_task_event(task_id: str, event: str, details: dict | None = None):
    """Append one task lifecycle event without changing existing research artifacts."""
    event_path = V5_LEDGER / "agent_task_events.jsonl"
    event_path.parent.mkdir(parents=True, exist_ok=True)
    row = {"at": now(), "task_id": task_id, "event": event, "details": details or {}}
    with event_path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(row, default=str) + "\n")


def _persist_agent_task_checkpoint(task: dict):
    """Atomically persist an in-progress or completed task checkpoint."""
    path = V5_LEDGER / f"agentic_chat_{task['task_id']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(task, indent=2, default=str), encoding="utf-8")
    temp.replace(path)
    _append_agent_task_event(task["task_id"], "CHECKPOINT", {
        "status": task.get("status"),
        "steps": [{"step": s.get("step"), "status": s.get("status")} for s in task.get("steps", [])],
        "errors": len(task.get("errors", []))
    })


def _agentic_research_task(question: str, parent_task_id: str | None = None, context_scope: str = "intraday"):
    """Bounded Level-3 research task with durable parent linkage and checkpoint reuse."""
    task_id=f"TASK-{datetime.now().strftime('%Y%m%d_%H%M%S')}-{uuid.uuid4().hex[:5].upper()}"
    parent_task=_load_agent_task(parent_task_id) if parent_task_id else None
    steps=[]; errors=[]; candidates=[]; eval_result=None; comparison={"baselines":[]}
    started=now()
    progress = {
        "task_id": task_id, "parent_task_id": parent_task_id,
        "context_scope": context_scope if context_scope in ("intraday", "delivery", "cross-lab") else "intraday",
        "status": "RUNNING", "question": question, "started_at": started, "finished_at": None,
        "plan": [
            {"id": "inspect_and_evaluate", "title": "Evaluate current eligible evidence", "status": "RUNNING"},
            {"id": "compare_controls", "title": "Compare eligible baselines against frozen V3.5", "status": "PENDING"},
            {"id": "discover_candidates", "title": "Discover separate candidate hypotheses", "status": "PENDING"},
            {"id": "verify_and_report", "title": "Verify outputs and report limitations", "status": "PENDING"},
        ],
        "steps": steps, "checkpoints": [{"at": started, "name": "TASK_STARTED", "parent_task_id": parent_task_id}],
        "errors": errors, "evaluation": None, "comparison": {"baselines": []}, "candidates": [],
        "evidence_manifest": {}, "verification": {"status": "IN_PROGRESS", "checks": [], "limitations": ["Task is in progress; final verification has not run."]},
        "freeze_policy": "HUMAN_APPROVAL_REQUIRED", "recommendations": []
    }
    _persist_agent_task_checkpoint(progress)
    def save_progress(step_name):
        progress.update({"status": "RUNNING", "steps": list(steps), "errors": list(errors),
                         "evaluation": eval_result, "comparison": comparison, "candidates": list(candidates),
                         "current_step": step_name, "updated_at": now()})
        _persist_agent_task_checkpoint(progress)
    previous_steps={x.get("step"):x for x in (parent_task or {}).get("steps",[])}
    previous_success=lambda name: previous_steps.get(name,{}).get("status") in ("SUCCEEDED","SKIPPED_REUSED")
    if previous_success("EVALUATE"):
        eval_result=(parent_task or {}).get("evaluation")
        steps.append({"step":"EVALUATE","status":"SKIPPED_REUSED","detail":"Reused the parent task's completed evaluation checkpoint; no duplicate evaluation was run."})
    else:
        try:
            rows=run_parameterized_evaluation()
            eval_result={"evaluated_rows":len(rows),"completed_days":sorted({r.get('date') for r in rows if r.get('date')})}
            steps.append({"step":"EVALUATE","status":"SUCCEEDED","detail":f"Evaluated V3.5 and eligible frozen candidates across {len(eval_result['completed_days'])} completed day(s)."})
        except Exception as e:
            errors.append(f"Evaluation: {type(e).__name__}: {e}")
            steps.append({"step":"EVALUATE","status":"FAILED","detail":errors[-1]})
    save_progress("COMPARE")
    if previous_success("COMPARE"):
        comparison=(parent_task or {}).get("comparison") or {"baselines":[]}
        steps.append({"step":"COMPARE","status":"SKIPPED_REUSED","detail":"Reused the parent task's comparison checkpoint; no duplicate comparison was run."})
    else:
        try:
            comparison=parameterized_comparison()
            steps.append({"step":"COMPARE","status":"SUCCEEDED","detail":f"Compared {len(comparison.get('baselines',[]))} baseline(s) against V3.5."})
        except Exception as e:
            comparison={"baselines":[]}; errors.append(f"Comparison: {type(e).__name__}: {e}")
            steps.append({"step":"COMPARE","status":"FAILED","detail":errors[-1]})
    save_progress("DISCOVER")
    if previous_success("DISCOVER"):
        candidates=(parent_task or {}).get("candidates",[])
        steps.append({"step":"DISCOVER","status":"SKIPPED_REUSED","detail":f"Reused the parent task's {len(candidates)} saved candidate(s); no duplicate candidates were generated."})
    else:
        try:
            focus="investigate weaknesses and discover new combinations requested by the user: "+question
            try:
                generated=ai_generate_parallel_candidates(focus)
                source="AI"
            except Exception as ai_err:
                generated=generate_parallel_candidates()
                source="DETERMINISTIC_FALLBACK"
                errors.append(f"AI candidate generation unavailable; deterministic bounded fallback used: {type(ai_err).__name__}: {ai_err}")
            for c in generated[:30]:
                c={**c,"candidate_id":c.get("candidate_id") or f"HYP-{datetime.now().strftime('%Y%m%d_%H%M%S')}-{uuid.uuid4().hex[:5].upper()}","created_at":now(),"source":c.get("source") or source,"status":"PROPOSED"}
                (CANDIDATE_ROOT/f"{c['candidate_id']}.json").write_text(json.dumps(c,indent=2),encoding="utf-8")
                candidates.append(c)
            steps.append({"step":"DISCOVER","status":"SUCCEEDED","detail":f"Created {len(candidates)} new research candidate(s). No candidate was frozen."})
        except Exception as e:
            errors.append(f"Candidate discovery: {type(e).__name__}: {e}")
            steps.append({"step":"DISCOVER","status":"FAILED","detail":errors[-1]})
    save_progress("VERIFY")
    # The agent can recommend and prepare work, but freezing remains an explicit human action.
    status="SUCCEEDED" if not errors else ("PARTIAL_SUCCESS" if any(x["status"]=="SUCCEEDED" for x in steps) else "FAILED")
    recommendations=[]
    if candidates:
        recommendations.append({"type":"REVIEW_CANDIDATES","message":f"Review the {len(candidates)} generated candidates and freeze only the exact rules you approve.","actions":["Open AI Research","Click a candidate to inspect why it was suggested and its executable rule","Use Freeze & observe only after approval"]})
    if eval_result and eval_result.get("completed_days"):
        recommendations.append({"type":"VALIDATION","message":"Keep V3.5 as the immutable control and judge candidates on the same completed days plus future prospective sessions.","actions":["Compare signal count, win rate, net return and costs","Check concentration and regime robustness","Do not promote from one or two days"]})
    task={
        "task_id":task_id,"parent_task_id":parent_task_id,"context_scope":context_scope if context_scope in ("intraday","delivery","cross-lab") else "intraday",
        "status":status,"question":question,"started_at":started,"finished_at":now(),
        "plan":[
            {"id":"inspect_and_evaluate","title":"Evaluate current eligible evidence","status":next((x["status"] for x in steps if x["step"]=="EVALUATE"),"UNKNOWN")},
            {"id":"compare_controls","title":"Compare eligible baselines against frozen V3.5","status":next((x["status"] for x in steps if x["step"]=="COMPARE"),"UNKNOWN")},
            {"id":"discover_candidates","title":"Discover separate candidate hypotheses","status":next((x["status"] for x in steps if x["step"]=="DISCOVER"),"UNKNOWN")},
            {"id":"verify_and_report","title":"Verify outputs and report limitations","status":"SUCCEEDED" if status in ("SUCCEEDED","PARTIAL_SUCCESS") else "FAILED"},
        ],
        "steps":steps,"checkpoints":[{"at":started,"name":"TASK_STARTED","parent_task_id":parent_task_id},{"at":now(),"name":"TASK_FINISHED","status":status}],
        "errors":errors,"evaluation":eval_result,"comparison":comparison,"candidates":candidates,
        "evidence_manifest":{"evaluation_rows":(eval_result or {}).get("evaluated_rows",0),"completed_days":(eval_result or {}).get("completed_days",[]),"comparison_baseline_count":len(comparison.get("baselines",[])),"candidate_count":len(candidates),"sources":["current evaluator artifacts","current baseline registry","candidate generator"]},
        "verification":{"status":"CHECKED_WITH_LIMITATIONS" if status in ("SUCCEEDED","PARTIAL_SUCCESS") else "FAILED",
            "checks":[
                {"name":"task_identity_present","passed":bool(task_id)},
                {"name":"frozen_v35_reference_present","passed":bool(FROZEN_BASELINE.get("frozen") and FROZEN_BASELINE.get("experiment_id")=="V3.5")},
                {"name":"human_approval_policy","passed":True},
                {"name":"evaluation_has_evidence","passed":bool(eval_result and eval_result.get("evaluated_rows",0)>0)},
                {"name":"comparison_has_baselines","passed":bool(comparison.get("baselines"))},
                {"name":"candidate_generation_did_not_freeze","passed":all(c.get("status")=="PROPOSED" for c in candidates)}
            ],
            "limitations":["Historical evaluation does not prove profitability","No live orders are placed","A partial status means one or more provider/evaluator steps failed or fell back."]},
        "freeze_policy":"HUMAN_APPROVAL_REQUIRED","recommendations":recommendations
    }
    task["checkpoints"] = (task.get("checkpoints") or []) + [{"at": now(), "name": "TASK_FINISHED", "status": status}]
    task["current_step"] = None
    task["updated_at"] = now()
    try:
        outcome = "VERIFIED_SUCCESS" if status == "SUCCEEDED" else ("VERIFIED_PARTIAL" if status == "PARTIAL_SUCCESS" else "VERIFIED_FAILURE")
        lesson = (f"Agent research task finished with status {status}. Reuse only the successful step checkpoints and evidence manifest; review failed steps and limitations before continuing." if status != "SUCCEEDED" else "Agent research task completed successfully. Reuse its recorded evidence manifest and checkpoints for continuation, but refresh time-sensitive evidence before making a new decision.")
        _record_experience(context=f"Agent research task: {question[:350]}", lesson=lesson, outcome=outcome, source="agent_task", evidence_ref=task_id, tags=[context_scope, status, "research-task"])
    except (ValueError, OSError):
        # Experience memory must never cause a completed research task to fail.
        pass
    _persist_agent_task_checkpoint(task)
    _append_agent_task_event(task_id, "TASK_FINISHED", {"status": status, "candidate_count": len(candidates)})
    return task


def _load_agent_task(task_id: str):
    # Restrict lookup to the known task-file pattern; never accept an arbitrary path.
    if not re.fullmatch(r"TASK-[A-Za-z0-9_-]{8,80}", str(task_id or "")):
        raise HTTPException(400, "Invalid task ID.")
    path=V5_LEDGER/f"agentic_chat_{task_id}.json"
    if not path.is_file():
        raise HTTPException(404, "Research task not found in the persistent task ledger.")
    try:
        task=json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise HTTPException(500, f"Could not read task ledger record: {type(exc).__name__}")
    if task.get("task_id") != task_id:
        raise HTTPException(409, "Task ledger identity does not match the requested ID.")
    return task

@app.get("/api/ai/tasks")
def ai_tasks(limit: int = 50, status: str | None = None):
    """List durable agent task records; newest first. No research is executed by this endpoint."""
    limit=max(1,min(int(limit),200))
    rows=[]
    for path in V5_LEDGER.glob("agentic_chat_TASK-*.json"):
        try:
            item=json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(item,dict) or not item.get("task_id"): continue
            if status and str(item.get("status","")).upper()!=status.upper(): continue
            rows.append(item)
        except Exception:
            continue
    rows.sort(key=lambda x:str(x.get("started_at", "")), reverse=True)
    return {"tasks":rows[:limit],"count":len(rows),"ledger":"persistent_json","research_executed":False}

@app.get("/api/ai/tasks/{task_id}")
def ai_task_detail(task_id: str):
    return _load_agent_task(task_id)

@app.get("/api/ai/tasks/{task_id}/events")
def ai_task_events(task_id: str, limit: int = 100):
    task = _load_agent_task(task_id)
    limit = max(1, min(int(limit), 500))
    event_path = V5_LEDGER / "agent_task_events.jsonl"
    events = []
    if event_path.is_file():
        for line in event_path.read_text(encoding="utf-8").splitlines()[-10000:]:
            try:
                row = json.loads(line)
                if row.get("task_id") == task_id:
                    events.append(row)
            except Exception:
                continue
    # Older tasks predate the append-only event ledger; expose their embedded checkpoints.
    if not events:
        events = [{"at": x.get("at"), "task_id": task_id, "event": x.get("name", "CHECKPOINT"), "details": x}
                  for x in task.get("checkpoints", [])]
    return {"task_id": task_id, "events": events[-limit:], "count": min(len(events), limit)}

@app.get("/api/ai/governance")
def ai_governance():
    """Expose the current frozen-reference policy and explicit action boundaries to the UI."""
    return {
        "status":"ACTIVE","frozen_references":[{"id":"V3.5","lab":"intraday","status":"FROZEN","mutable_by_agent":False,"approval_required_for_change":True,"hypothesis":FROZEN_BASELINE.get("hypothesis"),"source":FROZEN_BASELINE.get("source")}],
        "principles":PROJECT_PRINCIPLES,
        "agent_permissions":{"read_project_evidence":True,"run_bounded_evaluation":True,"compare_existing_baselines":True,"propose_candidates":True,"freeze_candidate_without_approval":False,"rewrite_frozen_reference":False,"place_live_orders":False,"modify_source_code_without_approval":False},
        "task_ledger":{"path":"research_workspace/ledger","durable":True,"task_detail_endpoint":"/api/ai/tasks/{task_id}"},
        "note":"This endpoint reports configured policy; it is not a security sandbox. Production write operations still require enforcement at each tool boundary."
    }

@app.get("/api/ai/context")
def ai_context(question: str = ""):
    return {"question":question,"context":_chat_research_context(question) if question else project_context()}

@app.post("/api/ai/agent")
def ai_agent(payload: dict):
    """Dedicated Level-3 endpoint. Runs the bounded research workflow directly; never routes through /api/ai/chat."""
    question=str(payload.get("message","")).strip()
    if not question:
        raise HTTPException(400,"Please enter a research task.")
    if _is_prospective_baseline_progress_request(question):
        return _prospective_baseline_progress(question)
    task=_agentic_research_task(question, payload.get("parent_task_id"), str(payload.get("context_scope","intraday")))
    context=_chat_research_context(question)
    explanation_prompt=f"""Explain this completed agentic research task to the user in plain English.\n\nTASK:\n{json.dumps(task,default=str)[:45000]}\n\nTARGETED EVIDENCE:\n{json.dumps(context,default=str)[:45000]}\n\nRules: V3.5 is immutable. Do not call candidates profitable or proven. Clearly separate executed work, discovered findings, unvalidated hypotheses, and required human approval. If the provider is unavailable, return a deterministic evidence-grounded summary instead of an API error.\nUSER QUESTION: {question}"""
    try:
        answer,provider,model=call_ai(explanation_prompt,payload.get("history",[]),context)
    except Exception as e:
        answer=(f"Agentic research task {task['task_id']} finished with status {task['status']}. "
                f"Evaluated {task.get('evaluation',{}).get('evaluated_rows',0)} baseline/day rows and created {len(task.get('candidates',[]))} candidate(s). "
                "No candidate was frozen; human approval is required.")
        provider,model="LOCAL_PROJECT_ASSISTANT","fallback"
    return {"answer":answer,"provider":provider,"model":model,"mode":"AGENTIC_RESEARCH","task":task,"retrieval":context.get("retrieval",{}),"context_generated_at":project_context()["generated_at"]}

def _is_daily_baseline_status_request(question: str) -> bool:
    """Recognize requests for a dated, cross-baseline status comparison."""
    q = str(question or "").lower()
    baseline_scope = any(x in q for x in ("baseline", "baselines", "candidate", "candidates", "every strategy", "all strategies"))
    daily_scope = any(x in q for x in ("latest", "completed trading day", "latest trading day", "latest day", "today", "specific day"))
    status_scope = any(x in q for x in ("compare", "comparison", "status", "states", "positive", "negative", "no-signal", "no signal", "pending"))
    return baseline_scope and daily_scope and status_scope


def _format_daily_baseline_report(report: dict) -> str:
    """Readable text fallback for clients that do not render structured chat cards."""
    day = report.get("day") or "unknown date"
    rows = report.get("baselines") or []
    counts = {key: 0 for key in ("POSITIVE", "NEGATIVE", "NO_SIGNAL", "PENDING", "FLAT", "FAILED", "NOT_STARTED", "STALE", "UNKNOWN")}
    for row in rows:
        status = row.get("status", "UNKNOWN")
        counts[status] = counts.get(status, 0) + 1
    lines = [
        f"# Daily baseline comparison — {day}",
        f"**Baselines:** {len(rows)} including official frozen V3.5.",
        "States use dated evaluator evidence, not registry lifecycle labels.",
        "",
        f"**Positive:** {counts['POSITIVE']} · **Negative:** {counts['NEGATIVE']} · **No-signal:** {counts['NO_SIGNAL']} · **Pending:** {counts['PENDING']} · **Flat:** {counts['FLAT']} · **Failed:** {counts['FAILED']} · **Stale (re-evaluate):** {counts['STALE']} · **Not started:** {counts['NOT_STARTED']}",
        "",
        "## Baselines",
    ]
    for row in rows:
        status = row.get("status", "UNKNOWN")
        name = row.get("name") or row.get("baseline_id") or "Unknown baseline"
        bid = row.get("baseline_id") or "unknown ID"
        lines.append(f"### {name} (`{bid}`)")
        lines.append(f"- **State:** {row.get('label', status)}")
        if status in ("POSITIVE", "NEGATIVE", "FLAT", "NO_SIGNAL"):
            if row.get("signals") is not None: lines.append(f"- **Non-overlapping signals:** {row['signals']}")
            if row.get("average_net_return") is not None: lines.append(f"- **Average net return per signal:** {float(row['average_net_return']):+.5%}")
            if row.get("sum_net_signal_returns") is not None: lines.append(f"- **Sum of net signal returns (not portfolio return):** {float(row['sum_net_signal_returns']):+.5%}")
            if row.get("cost") is not None: lines.append(f"- **Configured costs total:** {float(row['cost']):.5f}")
            if row.get("win_rate") is not None: lines.append(f"- **Win rate after cost:** {float(row['win_rate']):.1%}")
            if row.get("same_signal_set_as_v35") is True and bid != "V3.5": lines.append("- **Selection check:** Exactly the same signal set as V3.5; no incremental selection change observed.")
            elif row.get("same_signal_set_as_v35") is False and bid != "V3.5": lines.append(f"- **Selection check:** {row.get('signals_overlapping_v35', 0)} selected signals overlap V3.5's {row.get('v35_signal_set_size', 0)} signals.")
        elif status == "STALE":
            lines.append("- **Evidence:** Existing artifact uses the previous overlapping-signal method. Re-run evaluation before comparing this baseline.")
        elif status == "PENDING":
            lines.append("- **Evidence:** No complete evaluation from the current evaluator version; not counted as no-signal.")
        elif row.get("error"):
            lines.append(f"- **Error:** {row['error']}")
        lines.append("")
    contract = report.get("evaluation_contract", {})
    lines += [
        "## How to read these numbers",
        f"- Forward horizon: {contract.get('forward_minutes')} minutes; round-trip cost: {contract.get('round_trip_cost')} per signal.",
        "- Average net return per signal determines Positive/Negative/Flat status.",
        "- Sum of signal returns is not compounded account performance. Portfolio return is not calculated because position sizing and capital allocation are not defined.",
        "- Same-ticker signals that overlap an existing five-minute observation are skipped. Different tickers remain separate signal samples.",
        "- Research/paper evidence only; not a live-trading recommendation.",
    ]
    return "\n".join(lines)


@app.get("/api/build-info")
def build_info():
    return {"build_id":"V7-P1-PROSPECTIVE-COMPARISON-FASTPATH-20261013","api_version":app.version,"feature":"prospective baseline comparisons use deterministic evaluator-only fast path; skip candidate generation and provider calls; non-overlapping per-ticker evaluator"}


@app.post("/api/ai/chat")
def ai_chat(payload: dict):
    question=str(payload.get("message","")).strip()
    if not question: raise HTTPException(400,"Please enter a question.")
    mode=str(payload.get("mode","research-aware")).lower()
    if _is_prospective_baseline_progress_request(question):
        return _prospective_baseline_progress(question)
    # Strongest-baseline questions are evidence retrieval, not generative research.
    # Answer from the latest existing evaluator day even when AI credentials/provider fail.
    if mode not in ("agentic", "research", "auto") and _is_strongest_baseline_request(question) and not _is_agentic_request(question):
        answer, report = _strongest_baseline_evidence_answer()
        return {"answer":answer,"provider":"LOCAL_PROJECT_ASSISTANT","model":"baseline-evidence","mode":"STRONGEST_BASELINE_EVIDENCE","presentation":{"type":"text"},"retrieval":{"strongest_baseline_report":report},"context_generated_at":project_context()["generated_at"]}
    # A dated status comparison is a deterministic evidence retrieval task, not an
    # open-ended AI/agentic research task. Do not run evaluations implicitly here.
    if mode not in ("agentic", "research", "auto") and _is_daily_baseline_status_request(question) and not _is_agentic_request(question):
        day = None
        for candidate_day in sorted({x.get("date") for x in raw_matrix() if x.get("date")}, reverse=True):
            if candidate_day and candidate_day in question:
                day = candidate_day
                break
        day = day or _latest_completed_day()
        if not day:
            answer = ("No completed, signal-window-eligible trading day is currently available for a cross-baseline comparison. "
                      "I have not treated incomplete collection days as completed or run a new evaluation.")
            return {"answer":answer,"provider":"LOCAL_PROJECT_ASSISTANT","model":"daily-evidence","mode":"DAILY_BASELINE_COMPARISON","presentation":{"type":"text"},"retrieval":{"daily_baseline_report":{"day":None,"baselines":[],"status":"NO_ELIGIBLE_DAY"}},"context_generated_at":project_context()["generated_at"]}
        report = daily_baseline_report(day)
        answer = _format_daily_baseline_report(report)
        return {"answer":answer,"provider":"LOCAL_PROJECT_ASSISTANT","model":"daily-evidence","mode":"DAILY_BASELINE_COMPARISON","presentation":{"type":"daily-baseline-comparison","report":report},"retrieval":{"daily_baseline_report":report},"context_generated_at":project_context()["generated_at"]}
    if mode in ("agentic","research","auto") or _is_agentic_request(question):
        # Backward compatibility for older clients. New UI uses /api/ai/agent directly.
        task=_agentic_research_task(question)
        context=_chat_research_context(question)
        explanation_prompt=f"""Explain this completed agentic research task to the user in plain English.\n\nTASK:\n{json.dumps(task,default=str)[:45000]}\n\nTARGETED EVIDENCE:\n{json.dumps(context,default=str)[:45000]}\n\nRules: V3.5 is immutable. Do not call candidates profitable or proven. Clearly separate what was executed, what was discovered, what remains unvalidated, and what the user must approve.\nUSER QUESTION: {question}"""
        try:
            answer,provider,model=call_ai(explanation_prompt,[],context)
        except Exception:
            answer=(f"Agentic research task {task['task_id']} finished with status {task['status']}. "
                    f"Evaluated {task.get('evaluation',{}).get('evaluated_rows',0)} baseline/day rows and created {len(task.get('candidates',[]))} candidate(s). "
                    "No candidate was frozen; human approval is required.")
            provider,model="LOCAL_PROJECT_ASSISTANT","fallback"
        return {"answer":answer,"provider":provider,"model":model,"mode":"AGENTIC_RESEARCH","task":task,"context_generated_at":project_context()["generated_at"]}
    context=_chat_research_context(question)
    enriched_history=payload.get("history",[])
    answer,provider,model=call_ai(question,enriched_history,context)
    return {"answer":answer,"provider":provider,"model":model,"mode":"RESEARCH_AWARE","retrieval":context.get("retrieval",{}),"context_generated_at":project_context()["generated_at"]}

# ================= DELIVERY / SWING LAB (V7 unified UI) =================
DELIVERY_ROOT = Path(os.getenv("DELIVERY_SWING_ROOT", r"C:\Users\HP USER\Desktop\ai-investment-lab-recovery"))
DELIVERY_PYTHON = os.getenv("DELIVERY_SWING_PYTHON", r"C:\Users\HP USER\ai-investment-lab\.venv\Scripts\python.exe")
DELIVERY_OUTPUT_ROOT = DELIVERY_ROOT / "outputs"
D_V136_MANIFEST = DELIVERY_OUTPUT_ROOT / "v136_market_data_incremental" / "v136_update_manifest.csv"
D_V135_ROOT = DELIVERY_OUTPUT_ROOT / "v135_prospective_tracker"
D_V135_MATURITY = D_V135_ROOT / "v135_maturity_tracker.csv"
D_V135_GATE = D_V135_ROOT / "v135_gate_focus.csv"
D_V135_MANIFEST = D_V135_ROOT / "v135_manifest.csv"
D_RUN = {"status":"IDLE","started_at":None,"finished_at":None,"stage":None,"exit_code":None,"output":"","error":"","repair_attempts":0,"steps":[]}
D_LOCK = threading.Lock()
D_MAX_REPAIR_ATTEMPTS = 3


def _delivery_file_rows(path: Path):
    return csv_rows(path) if path.exists() else []


def _delivery_maturity():
    rows = _delivery_file_rows(D_V135_MATURITY)
    out=[]
    for r in rows:
        try:
            sessions=int(float(r.get("available_market_sessions") or 0))
        except Exception: sessions=0
        try: required=int(float(r.get("required_sessions") or 0))
        except Exception: required=0
        out.append({
            "decision_date":r.get("decision_date"), "market":r.get("market"),
            "horizon_days":required, "available_market_sessions":sessions,
            "required_sessions":required, "market_session_status":r.get("market_session_status"),
            "status":r.get("outcome_status") or r.get("market_session_status") or "UNKNOWN",
            "baseline_selected_count":r.get("baseline_selected_count"),
            "balanced_selected_count":r.get("balanced_selected_count"),
            "baseline_min_ticker_sessions":r.get("baseline_min_ticker_sessions"),
            "balanced_min_ticker_sessions":r.get("balanced_min_ticker_sessions"),
            "outcome_eligibility":r.get("outcome_eligibility"),
            "market_data_latest":r.get("market_data_latest"),
            "market_window_end":r.get("market_window_end"),
            "selection_changed":r.get("selection_changed"),
            "gate_allowed":r.get("gate_allowed"),
        })
    return out


def _delivery_manifest_summary():
    rows=_delivery_file_rows(D_V136_MANIFEST)
    latest_by_market={}
    added=0; errors=0
    for r in rows:
        try: added += int(float(r.get("new_rows") or 0))
        except Exception: pass
        if str(r.get("status","")).startswith("error:") or str(r.get("status")) in {"invalid_schema","error"}: errors += 1
        m=r.get("market") or "UNKNOWN"
        latest=str(r.get("latest_after") or "")
        if latest and latest_by_market.get(m,"") < latest: latest_by_market[m]=latest
    return {"files_processed":len(rows),"rows_added":added,"errors":errors,"latest_by_market":latest_by_market,"path":str(D_V136_MANIFEST)}


def _delivery_validation_summary():
    manifest=_delivery_file_rows(D_V135_MANIFEST)
    gate=_delivery_file_rows(D_V135_GATE)
    maturity=_delivery_maturity()
    return {
        "maturity_rows":len(maturity),
        "gate_focus_rows":len(gate),
        "mature_outcomes":sum(1 for r in maturity if str(r.get("status")) in {"MATURE","MATURED"}),
        "manifest": manifest[0] if manifest else {},
        "validation_rules":[
            "Six frozen September 15 decisions retained",
            "Three frozen selection-changing decisions retained",
            "Market-session maturity separated from ticker coverage",
            "No forward outcome calculated",
            "No retuning / no extrapolation",
        ],
    }


def _delivery_snapshot():
    maturity=_delivery_maturity()
    v136=_delivery_manifest_summary()
    v135=_delivery_validation_summary()
    latest=max([x.get("market_data_latest") for x in maturity if x.get("market_data_latest")] or [None])
    return {
        "lab":"DELIVERY_SWING",
        "root":str(DELIVERY_ROOT),
        "python":DELIVERY_PYTHON,
        "root_exists":DELIVERY_ROOT.exists(),
        "python_exists":Path(DELIVERY_PYTHON).exists(),
        "outputs_exist":DELIVERY_OUTPUT_ROOT.exists(),
        "run":dict(D_RUN),
        "market_data":{"status":"AVAILABLE" if D_V136_MANIFEST.exists() else "NOT_RUN","latest":latest,"summary":v136},
        "prospective":{"status":"AVAILABLE" if D_V135_MATURITY.exists() else "NOT_RUN","maturity":maturity,"validation":v135},
        "maturity":maturity,
        "frozen_reference":{"id":"V1.32","decision_date":"2026-09-15","cutoff":"2026-07-24","source":"v132_exact_sep15_decision"},
    }


def _delivery_safe_repair_hint(output: str):
    low=(output or "").lower()
    if "modulenotfounderror" in low or "importerror" in low:
        return "DEPENDENCY_RETRY"
    if "missing data directory" in low or "missing approved universe" in low:
        return "DATA_PATH_CHECK"
    if "connection" in low or "timeout" in low or "timed out" in low or "temporarily unavailable" in low:
        return "TRANSIENT_RETRY"
    if "permission" in low or "access is denied" in low:
        return "PERMISSION_CHECK"
    return "RETRY_ONLY"


def _delivery_preflight():
    checks = {
        "lab_root": DELIVERY_ROOT.exists(),
        "python": Path(DELIVERY_PYTHON).exists(),
        "v136_run": (DELIVERY_ROOT / "v136_market_data_incremental" / "run_v136.py").exists(),
        "v136_validate": (DELIVERY_ROOT / "v136_market_data_incremental" / "validate_v136.py").exists(),
        "v135_run": (DELIVERY_ROOT / "v135_prospective_tracker" / "run_v135.py").exists(),
        "v135_validate": (DELIVERY_ROOT / "v135_prospective_tracker" / "validate_v135.py").exists(),
    }
    return checks


def _delivery_run_command(label, script, attempt):
    # Execute the exact same Python-script workflow the user runs manually.
    # Use absolute script paths so the API does not depend on Windows cwd/path
    # resolution. Do not use shell=True: paths contain spaces.
    script_path = DELIVERY_ROOT / Path(script)
    python_path = Path(DELIVERY_PYTHON)
    if not python_path.exists():
        return {"name":label,"script":str(script_path),"attempt":attempt,"exit_code":-2,"status":"FAIL",
                "output":f"Python executable not found: {python_path}"}
    if not script_path.exists():
        return {"name":label,"script":str(script_path),"attempt":attempt,"exit_code":-2,"status":"FAIL",
                "output":f"Script not found: {script_path}"}
    env=os.environ.copy()
    env["PYTHONUTF8"]="1"
    env["PYTHONIOENCODING"]="utf-8"
    try:
        proc=subprocess.run(
            [str(python_path), str(script_path)],
            cwd=str(DELIVERY_ROOT),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3600,
            shell=False,
        )
        output=(proc.stdout or "") + (("\n[STDERR]\n" + proc.stderr) if proc.stderr else "")
        return {"name":label,"script":str(script_path),"attempt":attempt,"exit_code":proc.returncode,
                "status":"PASS" if proc.returncode==0 else "FAIL","output":output[-30000:]}
    except subprocess.TimeoutExpired as e:
        out=(e.stdout or "") if isinstance(e.stdout,str) else ""
        err=(e.stderr or "") if isinstance(e.stderr,str) else ""
        return {"name":label,"script":str(script_path),"attempt":attempt,"exit_code":-1,"status":"FAIL",
                "output":f"TIMEOUT after 3600 seconds\n{out}\n{err}"[-30000:]}
    except Exception as e:
        return {"name":label,"script":str(script_path),"attempt":attempt,"exit_code":-1,"status":"FAIL",
                "output":f"API process execution error: {type(e).__name__}: {e}"}


def _delivery_reports_ok(stage):
    if stage == "V1.36 Market Data":
        return D_V136_MANIFEST.exists(), [str(D_V136_MANIFEST)]
    if stage == "V1.36 Validation":
        return D_V136_MANIFEST.exists(), [str(D_V136_MANIFEST)]
    if stage == "V1.35 Prospective Tracker":
        paths=[D_V135_MATURITY,D_V135_GATE,D_V135_MANIFEST]
        return all(p.exists() for p in paths), [str(p) for p in paths]
    if stage == "V1.35 Validation":
        paths=[D_V135_MATURITY,D_V135_GATE,D_V135_MANIFEST]
        return all(p.exists() for p in paths), [str(p) for p in paths]
    return True, []

def _delivery_repair(stage, failure_output, attempt):
    action=_delivery_safe_repair_hint(failure_output)
    # The safe automatic repair policy is intentionally conservative: repair the
    # execution environment or retry; never alter research rules/validation logic.
    if action=="DEPENDENCY_RETRY":
        req=DELIVERY_ROOT / "requirements.txt"
        if req.exists() and Path(DELIVERY_PYTHON).exists():
            p=subprocess.run([DELIVERY_PYTHON,"-m","pip","install","-r",str(req)],cwd=str(DELIVERY_ROOT),capture_output=True,text=True,encoding="utf-8",errors="replace")
            return {"action":"INSTALL_REQUIREMENTS","status":"PASS" if p.returncode==0 else "FAIL","output":((p.stdout or "")+"\n"+(p.stderr or ""))[-10000:]}
    if action in {"TRANSIENT_RETRY","RETRY_ONLY","DATA_PATH_CHECK"}:
        return {"action":action,"status":"RETRY","output":"Safe retry selected; no research rule or validation criterion was changed."}
    if action=="PERMISSION_CHECK":
        return {"action":action,"status":"RETRY","output":"Permission-related failure detected; retrying without changing research files."}
    return {"action":"NO_AUTOMATIC_REPAIR","status":"STOP","output":"Failure is not safely repairable by the autonomous execution policy."}


def _delivery_worker():
    with D_LOCK:
        D_RUN.update({"status":"RUNNING","started_at":now(),"finished_at":None,"stage":"PREFLIGHT","exit_code":None,"output":"","error":"","repair_attempts":0,"steps":[]})
    steps=[]; combined=[]
    try:
        pre=_delivery_preflight()
        if not all(pre.values()):
            missing=[k for k,v in pre.items() if not v]
            raise RuntimeError("Delivery/Swing preflight failed. Missing: " + ", ".join(missing))
        steps.append({"name":"Delivery/Swing preflight","status":"PASS","checks":pre,"attempt":0})
        for stage,script in [("V1.36 Market Data",r"v136_market_data_incremental\run_v136.py"),("V1.36 Validation",r"v136_market_data_incremental\validate_v136.py")]:
            passed=False
            for attempt in range(1,D_MAX_REPAIR_ATTEMPTS+1):
                with D_LOCK: D_RUN["stage"]=stage; D_RUN["repair_attempts"]=attempt-1
                result=_delivery_run_command(stage,script,attempt); steps.append(result); combined.append(result["output"])
                if result["exit_code"]==0:
                    reports_ok, report_paths = _delivery_reports_ok(stage)
                    result["reports_ok"] = reports_ok
                    result["report_paths"] = report_paths
                    if not reports_ok:
                        result["status"]="FAIL"
                        result["output"] += "\n[REPORT CHECK FAILED] Expected report files were not found: " + ", ".join(report_paths)
                    else:
                        passed=True; break
                if attempt < D_MAX_REPAIR_ATTEMPTS:
                    repair=_delivery_repair(stage,result["output"],attempt); steps.append({"name":stage+" repair","status":repair["status"],"action":repair["action"],"output":repair["output"]}); combined.append(repair["output"])
                    if repair["status"]=="STOP": break
            if not passed:
                raise RuntimeError(f"{stage} failed after {D_MAX_REPAIR_ATTEMPTS} attempts")

        for stage,script in [("V1.35 Prospective Tracker","v135_prospective_tracker\\run_v135.py"),("V1.35 Validation","v135_prospective_tracker\\validate_v135.py")]:
            passed=False
            for attempt in range(1,D_MAX_REPAIR_ATTEMPTS+1):
                with D_LOCK: D_RUN["stage"]=stage; D_RUN["repair_attempts"]=attempt-1
                result=_delivery_run_command(stage,script,attempt); steps.append(result); combined.append(result["output"])
                if result["exit_code"]==0:
                    reports_ok, report_paths = _delivery_reports_ok(stage)
                    result["reports_ok"] = reports_ok
                    result["report_paths"] = report_paths
                    if not reports_ok:
                        result["status"]="FAIL"
                        result["output"] += "\n[REPORT CHECK FAILED] Expected report files were not found: " + ", ".join(report_paths)
                    else:
                        passed=True; break
                if attempt < D_MAX_REPAIR_ATTEMPTS:
                    repair=_delivery_repair(stage,result["output"],attempt); steps.append({"name":stage+" repair","status":repair["status"],"action":repair["action"],"output":repair["output"]}); combined.append(repair["output"])
                    if repair["status"]=="STOP": break
            if not passed:
                raise RuntimeError(f"{stage} failed after {D_MAX_REPAIR_ATTEMPTS} attempts")
        with D_LOCK:
            D_RUN.update({"status":"SUCCEEDED","stage":"COMPLETE","finished_at":now(),"exit_code":0,"output":"\n\n".join(combined)[-30000:],"steps":steps})
    except Exception as e:
        with D_LOCK:
            D_RUN.update({"status":"FAILED","finished_at":now(),"exit_code":1,"error":str(e),"output":"\n\n".join(combined)[-30000:],"steps":steps})


@app.get("/api/delivery/health")
def delivery_health():
    pre=_delivery_preflight()
    return {"status":"ok","lab":"DELIVERY_SWING","root":str(DELIVERY_ROOT),"root_exists":DELIVERY_ROOT.exists(),"python":DELIVERY_PYTHON,"python_exists":Path(DELIVERY_PYTHON).exists(),"preflight":pre,"preflight_ok":all(pre.values()),"run_status":D_RUN["status"]}

@app.get("/api/delivery/snapshot")
def delivery_snapshot():
    return _delivery_snapshot()

@app.get("/api/delivery/run")
def delivery_run_status():
    return dict(D_RUN)

@app.post("/api/delivery/run")
def delivery_run_now():
    if not DELIVERY_ROOT.exists(): raise HTTPException(503,f"Delivery/Swing lab root does not exist: {DELIVERY_ROOT}")
    if not Path(DELIVERY_PYTHON).exists(): raise HTTPException(503,f"Delivery/Swing Python does not exist: {DELIVERY_PYTHON}")
    with D_LOCK:
        if D_RUN["status"]=="RUNNING": return {"status":"ALREADY_RUNNING"}
    threading.Thread(target=_delivery_worker,daemon=True).start()
    return {"status":"STARTED","lab":"DELIVERY_SWING"}

@app.get("/api/delivery/maturity")
def delivery_maturity():
    return {"rows":_delivery_maturity(),"validation":_delivery_validation_summary(),"source":str(D_V135_MATURITY)}

@app.get("/api/delivery/market-data")
def delivery_market_data():
    return _delivery_manifest_summary()

# Generic API diagnostics used by the UI so API failures are visible rather than
# looking like a blank page/network problem.
@app.get("/api/system/diagnostics")
def system_diagnostics():
    return {
        "api":"UP","version":app.version,"intraday_lab_exists":LAB_ROOT.exists(),
        "delivery_lab_exists":DELIVERY_ROOT.exists(),"delivery_python_exists":Path(DELIVERY_PYTHON).exists(),
        "delivery_outputs_exists":DELIVERY_OUTPUT_ROOT.exists(),"frontend_expected":"http://localhost:4200",
        "timestamp":now(),
    }


# V7_COST_HORIZON_SENSITIVITY_ENDPOINT
@app.get("/api/evaluation/sensitivity")
def evaluation_sensitivity(start_date: str = None, end_date: str = None, max_days: int = 60):
    # Read-only sensitivity analysis; V3.5 definition and stored artifacts remain untouched.
    from collections import defaultdict
    from datetime import date as _date

    try:
        start = _date.fromisoformat(start_date) if start_date else None
        end = _date.fromisoformat(end_date) if end_date else None
    except ValueError:
        raise HTTPException(422, "Dates must use YYYY-MM-DD format.")
    if start and end and start > end:
        raise HTTPException(422, "start_date must be on or before end_date.")
    if max_days < 1 or max_days > 120:
        raise HTTPException(422, "max_days must be between 1 and 120.")

    eligible = []
    for row in raw_matrix():
        day = row.get("date")
        if not day or not row.get("signal_window_eligible"):
            continue
        try:
            d = _date.fromisoformat(day)
        except ValueError:
            continue
        if start and d < start:
            continue
        if end and d > end:
            continue
        eligible.append(day)
    eligible = sorted(set(eligible))
    if len(eligible) > max_days:
        eligible = eligible[-max_days:]
    if not eligible:
        return {"status": "NO_ELIGIBLE_DATES", "days_included": [],
                "message": "No signal-window-eligible dates matched the requested range.",
                "v3_5_modified": False}

    horizons = [1, 3, 5, 10, 15]
    costs = [0.0005, 0.0010, 0.0015, 0.0020]
    combos, time_rows, errors = [], [], []

    for horizon in horizons:
        for cost in costs:
            signals, daily = [], []
            for day in eligible:
                try:
                    result = _evaluate_baseline_day(FROZEN_BASELINE, day,
                        horizon_override=horizon, cost_override=cost)
                    sigs = result.get("signals", [])
                    signals.extend(sigs)
                    m = result.get("metrics", {})
                    daily.append({"date": day, "signals": m.get("signal_count", 0),
                        "average_net_return": m.get("average_net_return"),
                        "net_win_rate": m.get("win_rate")})
                except Exception as exc:
                    errors.append({"date": day, "horizon_minutes": horizon,
                        "round_trip_cost": cost, "error": f"{type(exc).__name__}: {exc}"})

            n = len(signals)
            gross = [float(s.get("gross_return", 0.0)) for s in signals]
            net = [x - cost for x in gross]
            wins = sum(x > 0 for x in net)
            combos.append({"horizon_minutes": horizon, "round_trip_cost": cost,
                "round_trip_cost_percent": cost * 100, "days_evaluated": len(daily),
                "signals": n, "net_wins": wins, "net_losses_or_flat": n - wins,
                "net_win_rate": wins / n if n else None,
                "average_gross_return": sum(gross) / n if n else None,
                "average_net_return": sum(net) / n if n else None,
                "sum_gross_signal_returns": sum(gross), "sum_net_signal_returns": sum(net),
                "return_aggregation": "SUM_OF_NON_OVERLAPPING_PER_TICKER_SIGNAL_RETURNS_NOT_PORTFOLIO_RETURN",
                "daily_results": daily})

            buckets = defaultdict(list)
            for s in signals:
                stamp = str(s.get("timestamp", ""))
                import re as _re
                match = _re.search(r"(?:T|\s)(\d{2}):(\d{2})", stamp)
                if not match:
                    continue
                mins = int(match.group(1)) * 60 + int(match.group(2))
                b = (mins // 15) * 15
                label = f"{b//60:02d}:{b%60:02d}-{(b+15)//60:02d}:{(b+15)%60:02d}"
                buckets[label].append(float(s.get("gross_return", 0.0)) - cost)
            for label, vals in sorted(buckets.items()):
                time_rows.append({"horizon_minutes": horizon, "round_trip_cost": cost,
                    "time_bucket": label, "signals": len(vals),
                    "net_wins": sum(x > 0 for x in vals),
                    "net_win_rate": sum(x > 0 for x in vals) / len(vals) if vals else None,
                    "average_net_return": sum(vals) / len(vals) if vals else None,
                    "sum_net_signal_returns": sum(vals)})

    combos.sort(key=lambda r: (r["average_net_return"] is not None,
        r["average_net_return"] if r["average_net_return"] is not None else -1e9), reverse=True)
    return {"status": "SUCCEEDED" if not errors else "SUCCEEDED_WITH_ERRORS",
        "mode": "READ_ONLY_RAW_CANDLE_SENSITIVITY", "baseline_id": "V3.5",
        "v3_5_modified": False, "engine": EVALUATION_ENGINE_ID,
        "days_included": eligible, "days_count": len(eligible),
        "horizons_minutes": horizons, "round_trip_cost_scenarios": costs,
        "cost_horizon_summary": combos, "time_of_day_summary": time_rows,
        "errors": errors[:50],
        "caveats": [
            "Signal-return sums are not portfolio returns; sizing and capital allocation are undefined.",
            "No explicit slippage or market-impact model is included.",
            "Choosing the best setting on the same dates creates selection bias; validate on later untouched dates.",
            "V3.5 remains frozen; this endpoint writes no evaluation artifacts."
        ]}


# --- Level 3: evidence-based improvement experiments (never auto-trades or rewrites code) ---
LEARNING_EXPERIMENTS_PATH = V5_LEDGER / "agent_learning_experiments.jsonl"
LEARNING_POLICY_PATH = V5_LEDGER / "agent_learning_policy.json"
_LEARNING_LOCK = threading.Lock()

def _read_learning_experiments():
    rows = []
    try:
        if LEARNING_EXPERIMENTS_PATH.is_file():
            for line in LEARNING_EXPERIMENTS_PATH.read_text(encoding="utf-8").splitlines()[-1000:]:
                try:
                    item = json.loads(line)
                    if isinstance(item, dict) and item.get("experiment_id"):
                        rows.append(item)
                except (ValueError, TypeError):
                    continue
    except OSError:
        pass
    return rows

def _write_learning_experiment(record):
    V5_LEDGER.mkdir(parents=True, exist_ok=True)
    with _LEARNING_LOCK:
        with LEARNING_EXPERIMENTS_PATH.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

def _learning_rate(rows, key):
    return sum(float(row[key]) for row in rows) / len(rows) if rows else 0.0

@app.get("/api/ai/learning")
def ai_learning_status():
    rows = _read_learning_experiments()
    policy = {"active_approach": "baseline", "promoted_experiment_id": None}
    try:
        if LEARNING_POLICY_PATH.is_file():
            stored = json.loads(LEARNING_POLICY_PATH.read_text(encoding="utf-8"))
            if isinstance(stored, dict): policy.update(stored)
    except (OSError, ValueError):
        pass
    return {"level": 3, "experiments": list(reversed(rows[-30:])), "count": len(rows), "policy": policy,
            "promotion_requires_human_approval": True,
            "scope": "Agent workflow/prompt approach only; does not modify model weights, trading rules, frozen V3.5, or live orders."}

@app.post("/api/ai/learning/experiments")
def ai_learning_create(payload: dict):
    """Compare baseline/candidate on paired binary outcomes with a time-ordered holdout.
    Cases are supplied with evidence references; results remain operator-submitted until audited.
    """
    name = str(payload.get("candidate_name", "")).strip()[:120]
    cases = payload.get("cases")
    if not name or not isinstance(cases, list) or len(cases) < 10:
        raise HTTPException(400, "candidate_name and at least 10 paired evaluation cases are required")
    clean = []
    for i, case in enumerate(cases):
        if not isinstance(case, dict) or not case.get("evidence_ref"):
            raise HTTPException(400, f"case {i + 1} must include evidence_ref")
        if type(case.get("baseline_success")) is not bool or type(case.get("candidate_success")) is not bool:
            raise HTTPException(400, f"case {i + 1} must have boolean baseline_success and candidate_success")
        clean.append({"baseline_success": case["baseline_success"], "candidate_success": case["candidate_success"],
                      "evidence_ref": str(case["evidence_ref"])[:160]})
    # Preserve case order: the final 30% is a holdout that must not be used to tune the candidate.
    split = max(7, int(len(clean) * 0.7))
    if len(clean) - split < 3:
        split = len(clean) - 3
    train, holdout = clean[:split], clean[split:]
    train_delta = _learning_rate(train, "candidate_success") - _learning_rate(train, "baseline_success")
    holdout_delta = _learning_rate(holdout, "candidate_success") - _learning_rate(holdout, "baseline_success")
    meets_gate = train_delta >= 0 and holdout_delta >= 0.10 and sum(c["candidate_success"] for c in holdout) > sum(c["baseline_success"] for c in holdout)
    record = {"experiment_id": "LEX-" + uuid.uuid4().hex[:12].upper(), "created_at": now(), "candidate_name": name,
              "status": "ELIGIBLE_FOR_REVIEW" if meets_gate else "NOT_PROMOTABLE", "sample_count": len(clean),
              "train_count": len(train), "holdout_count": len(holdout), "train_baseline_rate": round(_learning_rate(train, "baseline_success"), 4),
              "train_candidate_rate": round(_learning_rate(train, "candidate_success"), 4),
              "holdout_baseline_rate": round(_learning_rate(holdout, "baseline_success"), 4),
              "holdout_candidate_rate": round(_learning_rate(holdout, "candidate_success"), 4),
              "train_delta": round(train_delta, 4), "holdout_delta": round(holdout_delta, 4),
              "cases": clean, "promotion_requires_human_approval": True,
              "evidence_quality": "OPERATOR_SUBMITTED_NEEDS_AUDIT",
              "decision_note": "Eligibility is a screening result, not proof of causality. Audit evidence and repeat on a fresh holdout before promotion."}
    _write_learning_experiment(record)
    return {"created": True, "experiment": record}

@app.post("/api/ai/learning/experiments/{experiment_id}/promote")
def ai_learning_promote(experiment_id: str, payload: dict):
    if payload.get("approved") is not True or payload.get("confirmation") != f"PROMOTE {experiment_id}":
        raise HTTPException(400, f"Explicit approval required: confirmation must equal PROMOTE {experiment_id}")
    rows = _read_learning_experiments()
    experiment = next((x for x in rows if x.get("experiment_id") == experiment_id), None)
    if not experiment:
        raise HTTPException(404, "Learning experiment not found")
    if experiment.get("status") != "ELIGIBLE_FOR_REVIEW":
        raise HTTPException(409, "Experiment did not pass the train/holdout screening gate")
    # Promotion changes only the named workflow approach metadata, never source code or trading rules.
    policy = {"active_approach": experiment["candidate_name"], "promoted_experiment_id": experiment_id,
              "promoted_at": now(), "approval": "OPERATOR_APPROVED", "evidence_quality": experiment.get("evidence_quality")}
    V5_LEDGER.mkdir(parents=True, exist_ok=True)
    LEARNING_POLICY_PATH.write_text(json.dumps(policy, indent=2), encoding="utf-8")
    return {"promoted": True, "policy": policy,
            "warning": "Promotion records the preferred workflow approach only; evidence is operator-submitted and should be audited. No model weights or trading rules were changed."}


# --- V7 project-wide knowledge index (read-only; skips secrets and generated data) ---
_KNOWLEDGE_INDEX_PATH = V5_LEDGER / "project_knowledge_index.json"
_KNOWLEDGE_EXTENSIONS = {".py", ".ts", ".html", ".css", ".scss", ".json", ".md", ".txt", ".yml", ".yaml", ".toml", ".ini", ".bat", ".ps1", ".sh", ".csv"}
_KNOWLEDGE_SKIP_PARTS = {".git", ".venv", "venv", "node_modules", "__pycache__", "dist", ".angular", "raw", "market_data", "candles", "cache"}
_KNOWLEDGE_SECRET_NAMES = {".env", "credentials.json", "secrets.json", "id_rsa", "id_ed25519"}
_KNOWLEDGE_MAX_FILE_BYTES = 1_000_000

def _knowledge_roots():
    roots = []
    for name, value in [
        ("intraday_lab", LAB_ROOT), ("quant_agent", AGENT_ROOT),
        ("research_workspace", V5_ROOT), ("candidate_hypotheses", CANDIDATE_ROOT),
        ("parallel_baselines", PARALLEL_ROOT),
    ]:
        try:
            p = Path(value).expanduser()
            if p.exists() and p.is_dir() and all(p.resolve() != x[1].resolve() for x in roots):
                roots.append((name, p))
        except Exception:
            continue
    # Also index the shipped UI/backend source without crawling dependencies.
    roots.append(("v7_source", Path(__file__).resolve().parents[2]))
    return roots

def _knowledge_should_skip(path: Path, root: Path):
    try:
        rel = path.relative_to(root)
    except ValueError:
        return True
    if any(part.lower() in _KNOWLEDGE_SKIP_PARTS for part in rel.parts):
        return True
    if path.name.lower() in _KNOWLEDGE_SECRET_NAMES or path.suffix.lower() in {".pem", ".key", ".p12", ".pfx", ".sqlite", ".db", ".parquet", ".feather", ".pkl", ".pickle", ".pyc"}:
        return True
    if path.name.lower().startswith(".env"):
        return True
    return False

def _build_project_knowledge_index(max_files: int = 12000):
    entries, seen, scanned = [], set(), 0
    for root_name, root in _knowledge_roots():
        try:
            for path in root.rglob("*"):
                if scanned >= max_files:
                    break
                if not path.is_file() or _knowledge_should_skip(path, root):
                    continue
                if path.suffix.lower() not in _KNOWLEDGE_EXTENSIONS:
                    continue
                try:
                    resolved = path.resolve()
                    if resolved in seen or path.stat().st_size > _KNOWLEDGE_MAX_FILE_BYTES:
                        continue
                    seen.add(resolved); scanned += 1
                    rel = str(path.relative_to(root)).replace("\\", "/")
                    stat = path.stat()
                    raw = path.read_bytes()
                    text_value = raw.decode("utf-8", errors="replace")
                    import hashlib as _hashlib
                    entries.append({
                        "root": root_name, "path": str(path), "relative_path": rel,
                        "size_bytes": stat.st_size, "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat(),
                        "sha256": _hashlib.sha256(raw).hexdigest(),
                        "preview": " ".join(text_value.split())[:700],
                    })
                except (OSError, ValueError):
                    continue
            if scanned >= max_files:
                break
        except (OSError, PermissionError):
            continue
    payload = {"schema_version": 1, "built_at": datetime.now().isoformat(), "files_indexed": len(entries), "entries": entries}
    _KNOWLEDGE_INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = _KNOWLEDGE_INDEX_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(_KNOWLEDGE_INDEX_PATH)
    return {"files_indexed": len(entries), "built_at": payload["built_at"], "index_path": str(_KNOWLEDGE_INDEX_PATH), "max_files": max_files}

def _read_project_knowledge_index():
    try:
        return json.loads(_KNOWLEDGE_INDEX_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": 1, "built_at": None, "files_indexed": 0, "entries": []}

@app.get("/api/project/knowledge/status")
def project_knowledge_status():
    idx = _read_project_knowledge_index()
    return {"indexed": bool(idx.get("built_at")), "built_at": idx.get("built_at"), "files_indexed": idx.get("files_indexed", 0), "index_path": str(_KNOWLEDGE_INDEX_PATH), "safety": "Read-only index; secrets, virtual environments, dependency trees, caches, and raw market data are excluded."}

@app.post("/api/project/knowledge/index")
def project_knowledge_index():
    try:
        return {"ok": True, **_build_project_knowledge_index()}
    except Exception as exc:
        raise HTTPException(500, f"Project knowledge indexing failed: {type(exc).__name__}: {exc}")

@app.get("/api/project/knowledge/search")
def project_knowledge_search(q: str, limit: int = 10):
    query = str(q or "").strip().lower()
    if not query:
        raise HTTPException(400, "Provide a non-empty q search query.")
    idx = _read_project_knowledge_index()
    if not idx.get("built_at"):
        raise HTTPException(409, "Project knowledge has not been indexed yet. Call POST /api/project/knowledge/index first.")
    terms = [t for t in re.findall(r"[a-zA-Z0-9_./-]+", query) if len(t) > 1]
    results = []
    for entry in idx.get("entries", []):
        haystack = (entry.get("relative_path", "") + " " + entry.get("preview", "")).lower()
        score = sum(haystack.count(term) for term in terms)
        if score:
            results.append({"path": entry["path"], "relative_path": entry["relative_path"], "root": entry["root"], "modified_at": entry["modified_at"], "sha256": entry["sha256"], "score": score, "preview": entry["preview"]})
    results.sort(key=lambda x: (-x["score"], x["relative_path"]))
    return {"query": query, "index_built_at": idx.get("built_at"), "count": min(max(int(limit), 1), 50, len(results)), "results": results[:min(max(int(limit), 1), 50)]}

# --- Model-independent LangGraph orchestration entry point ---
@app.post("/api/ai/orchestration/plan")
def ai_orchestration_plan(payload: dict):
    """Create a durable, inspectable plan; this endpoint does not execute mutations."""
    message = str(payload.get("message", "")).strip()
    if not message:
        raise HTTPException(400, "message is required")
    context_scope = str(payload.get("context_scope", "intraday"))[:80]
    state = {"message": message, "context_scope": context_scope, "plan": [], "approval_required": True}
    engine = "deterministic_fallback"
    try:
        from app.langgraph_orchestrator import build_plan
        state = build_plan(state)
        engine = "langgraph"
    except ImportError:
        lower = message.lower()
        state["plan"] = [
            {"step": "inspect_project_evidence", "description": "Retrieve relevant project files, configs, results and prior decisions.", "mutating": False},
            {"step": "design_research_or_test", "description": "Create a bounded plan with explicit assumptions and success criteria.", "mutating": False},
            {"step": "run_authorized_checks", "description": "Run only existing, allowlisted research tools and tests.", "mutating": False},
            {"step": "verify_and_report", "description": "Check outputs, diffs, API status and protected-file integrity.", "mutating": False},
        ]
        if any(x in lower for x in ("edit", "change file", "freeze", "delete", "promote", "overwrite")):
            state["plan"].append({"step": "request_explicit_approval", "description": "Pause before any file mutation or baseline freeze.", "mutating": True})
    return {"ok": True, "engine": engine, "context_scope": context_scope, "plan": state["plan"], "approval_required": True, "executed": False, "note": "Planning only: no file changes, research execution, or baseline promotion occurred."}


@app.post("/api/ai/web-research")
def ai_web_research(payload: dict):
    """Use OpenAI web search for sourced research; never treats web claims as measured project results."""
    question = str(payload.get("question", "")).strip()
    if not question:
        raise HTTPException(400, "question is required")
    if not os.getenv("OPENAI_API_KEY"):
        raise HTTPException(503, "Web research requires OPENAI_API_KEY. Configure it in the backend environment; do not paste the key into chat.")
    model = os.getenv("OPENAI_RESEARCH_MODEL") or (os.getenv("AI_MODEL") if os.getenv("AI_PROVIDER", "auto").lower() == "openai" else None) or "gpt-5"
    try:
        from openai import OpenAI
        client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
        response = client.responses.create(
            model=model,
            tools=[{"type": "web_search_preview"}],
            input=(
                "Research the question using web search. Cite source URLs in the answer. "
                "Separate external claims from any project-measured evidence; you do not have authority "
                "to claim that a trading strategy is profitable from web sources. State uncertainty and publication dates.\\n\\n"
                f"Question: {question}"
            ),
        )
        answer = getattr(response, "output_text", "") or ""
        citations = []
        for item in getattr(response, "output", []) or []:
            for content in getattr(item, "content", []) or []:
                for annotation in getattr(content, "annotations", []) or []:
                    if getattr(annotation, "type", "") in ("url_citation", "url_citation_preview"):
                        citations.append({
                            "title": getattr(annotation, "title", "") or "",
                            "url": getattr(annotation, "url", "") or "",
                        })
        unique = []
        seen_urls = set()
        for citation in citations:
            if citation["url"] and citation["url"] not in seen_urls:
                unique.append(citation); seen_urls.add(citation["url"])
        return {"ok": True, "provider": "openai", "model": model, "question": question, "answer": answer, "citations": unique, "evidence_type": "external_web_research", "project_measurement_note": "External web sources are not evidence of this project's measured trading performance."}
    except Exception as exc:
        raise HTTPException(502, f"Web research failed ({type(exc).__name__}). Check provider configuration and model access.")
