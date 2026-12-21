from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .models import StepResult, ControllerResult

EXPECTED_STOCKS = {
    "RELIANCE-EQ", "HDFCBANK-EQ", "TCS-EQ", "INFY-EQ", "ICICIBANK-EQ",
    "SBIN-EQ", "LT-EQ", "ITC-EQ", "MARUTI-EQ", "AXISBANK-EQ",
}


def utc_now():
    return datetime.now(timezone.utc)


def run_process(name, command, cwd, timeout):
    started = time.time()
    try:
        p = subprocess.run(
            command,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=timeout,
            shell=False,
        )
        status = "SUCCEEDED" if p.returncode == 0 else "FAILED"
        return StepResult(
            name=name, status=status, exit_code=p.returncode,
            stdout=p.stdout, stderr=p.stderr, command=command,
            duration_seconds=round(time.time() - started, 3)
        )
    except subprocess.TimeoutExpired as e:
        return StepResult(
            name=name, status="TIMEOUT", exit_code=-1,
            stdout=e.stdout or "", stderr=e.stderr or "",
            command=command, duration_seconds=round(time.time() - started, 3)
        )
    except Exception as e:
        return StepResult(
            name=name, status="ERROR", exit_code=-1,
            stdout="", stderr=str(e), command=command,
            duration_seconds=round(time.time() - started, 3)
        )


def parse_controller_state(text):
    maturity = "UNKNOWN"
    mode = "UNKNOWN"
    hypothesis = False
    decision = "UNKNOWN"
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("Maturity gate"):
            maturity = s.split(":", 1)[1].strip()
        elif s.startswith("Mode"):
            mode = s.split(":", 1)[1].strip()
        elif s.startswith("Hypothesis allowed"):
            hypothesis = s.split(":", 1)[1].strip().lower() == "true"
        elif s.startswith("Decision"):
            decision = s.split(":", 1)[1].strip()
    return maturity, mode, hypothesis, decision


class AutonomousGuardedController:
    def __init__(self, workspace, v09_root, collector_root,
                 collector_python=None, collector_timeout=900):
        self.workspace = Path(workspace).resolve()
        self.v09_root = Path(v09_root).resolve()
        self.collector_root = Path(collector_root).resolve()
        self.collector_python = (
            Path(collector_python).resolve()
            if collector_python else
            self.collector_root.parent / ".venv" / "Scripts" / "python.exe"
        )
        self.collector_timeout = collector_timeout

    def validate_roots(self):
        if not self.workspace.exists():
            raise FileNotFoundError(f"Workspace not found: {self.workspace}")
        if not self.v09_root.exists():
            raise FileNotFoundError(f"V0.9 root not found: {self.v09_root}")
        if not self.collector_root.exists():
            raise FileNotFoundError(f"Collector root not found: {self.collector_root}")
        if not self.collector_python.exists():
            raise FileNotFoundError(f"Collector Python not found: {self.collector_python}")
        script = self.collector_root / "run_v35_oos_collector.py"
        if not script.exists():
            raise FileNotFoundError(f"V35 collector script not found: {script}")

    def scan_oos(self):
        raw_root = self.collector_root / "data" / "raw" / "oos_v35"
        if not raw_root.exists():
            return raw_root, {}
        by_date = {}
        for stock_dir in raw_root.iterdir():
            if not stock_dir.is_dir():
                continue
            for f in stock_dir.glob("*.csv"):
                if len(f.stem) == 10 and f.stem[4] == "-" and f.stem[7] == "-":
                    by_date.setdefault(f.stem, set()).add(stock_dir.name)
        counts = {d: len(stocks) for d, stocks in sorted(by_date.items())}
        return raw_root, counts

    def completed_session_candidate(self, counts):
        """Return latest date before today that has OOS evidence.

        V35 collector itself determines eligible weekdays/holidays. The guard
        deliberately does not invent an NSE holiday calendar. A date is treated
        as a completed prospective session only when the collector has produced
        evidence for that date and the date is before the current local date.
        """
        today = datetime.now().astimezone().date()
        eligible = []
        for d in counts:
            try:
                dt = datetime.strptime(d, "%Y-%m-%d").date()
            except ValueError:
                continue
            if dt < today:
                eligible.append(dt)
        return max(eligible).isoformat() if eligible else None

    def collector_command(self):
        script = self.collector_root / "run_v35_oos_collector.py"
        return [str(self.collector_python), str(script)]

    def run(self):
        self.validate_roots()
        run_id = "guarded_controller_" + utc_now().strftime("%Y%m%dT%H%M%SZ")
        steps = []
        notes = []

        _, counts_before = self.scan_oos()
        today = datetime.now().astimezone().date()
        today_key = today.isoformat()

        # Treat the current weekday as still running only before the NSE
        # cash-session close. After the session close, today's missing OOS file
        # is a collection opportunity; the collector remains authoritative for
        # holidays/eligible dates.
        now_local = datetime.now().astimezone()
        session_close_minutes = 15 * 60 + 30
        now_minutes = now_local.hour * 60 + now_local.minute

        if (
            today.weekday() < 5
            and today_key not in counts_before
            and now_minutes < session_close_minutes
        ):
            guard_status = "CURRENT_SESSION_NOT_YET_COMPLETE"
            notes.append(
                f"{today_key} is the current local calendar day, the session "
                f"has not reached 15:30 local time, and no OOS file exists yet."
            )
            return self.finish(
                run_id, steps, notes, "WAIT_FOR_COMPLETED_SESSION",
                "OBSERVATION_ONLY", False, "EARLY_OBSERVATION",
                guard_status, counts_before
            )

        collection_due = (
            today.weekday() < 5
            and today_key not in counts_before
            and now_minutes >= session_close_minutes
        )

        if collection_due:
            guard_status = "COMPLETED_SESSION_COLLECTION_DUE"
            notes.append(
                f"{today_key} is past the 15:30 local session close and no OOS "
                "file exists; allow the collector to determine whether today "
                "is an eligible prospective session."
            )

        latest_completed = self.completed_session_candidate(counts_before)

        if latest_completed:
            latest_count = counts_before[latest_completed]
            if latest_count < len(EXPECTED_STOCKS):
                guard_status = "INCOMPLETE_COMPLETED_SESSION"
                notes.append(
                    f"Latest recorded completed prospective date {latest_completed} "
                    f"has {latest_count}/{len(EXPECTED_STOCKS)} stock-days."
                )
            else:
                guard_status = "LATEST_COMPLETED_SESSION_COMPLETE"
                notes.append(
                    f"Latest recorded completed prospective date {latest_completed} "
                    f"is complete at {latest_count}/{len(EXPECTED_STOCKS)} stock-days."
                )
        else:
            guard_status = "NO_COMPLETED_PROSPECTIVE_SESSION"
            notes.append("No completed prospective session is recorded yet.")

        # Run the collector only when a completed-session collection opportunity
        # exists. The collector itself owns its frozen date logic and SKIP_EXISTING.
        if collection_due or guard_status in {
            "INCOMPLETE_COMPLETED_SESSION",
            "NO_COMPLETED_PROSPECTIVE_SESSION",
        }:
            steps.append(run_process(
                "collect_v35",
                self.collector_command(),
                self.collector_root,
                self.collector_timeout,
            ))
            if steps[-1].status != "SUCCEEDED":
                notes.append("Collection failed; evidence pipeline was not advanced.")
                return self.finish(
                    run_id, steps, notes, "COLLECTION_FAILED",
                    "NOT_STARTED", False, "UNKNOWN",
                    "COLLECTION_FAILED", counts_before
                )

        _, counts_after = self.scan_oos()
        latest_after = self.completed_session_candidate(counts_after)

        # If today's calendar date has no evidence, that is not a failure while
        # the session is still running.
        if today_key not in counts_after:
            notes.append(
                f"No OOS file for {today_key}; current session is not treated as incomplete."
            )

        # If a recorded completed date is partial, do not advance evidence.
        if latest_after:
            latest_after_count = counts_after[latest_after]
            if latest_after_count < len(EXPECTED_STOCKS):
                notes.append(
                    f"Completed prospective date {latest_after} remains incomplete: "
                    f"{latest_after_count}/{len(EXPECTED_STOCKS)} stock-days."
                )
                return self.finish(
                    run_id, steps, notes, "INCOMPLETE_PROSPECTIVE_COLLECTION",
                    "OBSERVATION_ONLY", False, "EARLY_OBSERVATION",
                    "INCOMPLETE_COMPLETED_SESSION", counts_after
                )

        # Proven V0.11.4 evidence pipeline.
        for name, args in [
            ("link_v35", ["link-v35", "--source-root", str(self.workspace)]),
            ("reconcile_v35", ["reconcile-v35", "--source-root", str(self.workspace)]),
            ("gemini_v35", ["gemini-v35"]),
        ]:
            step = run_process(
                name, [sys.executable, "-m", "agent.cli"] + args,
                self.v09_root, 900
            )
            steps.append(step)
            if step.status != "SUCCEEDED":
                notes.append(f"{name} failed; controller stopped safely.")
                return self.finish(
                    run_id, steps, notes, "RESEARCH_STEP_FAILED",
                    "UNKNOWN", False, "UNKNOWN",
                    guard_status, counts_after
                )

        maturity, mode, hypothesis, _ = parse_controller_state(steps[-1].stdout)
        if maturity == "EARLY_OBSERVATION":
            decision = "CONTINUE_PROSPECTIVE_COLLECTION"
        elif not hypothesis:
            decision = "CONTINUE_GATED_RESEARCH"
        else:
            decision = "REVIEW_EVIDENCE_BEFORE_PROMOTION"

        notes.append("Frozen V35 baseline remains unchanged.")
        notes.append("No live trading actions are performed.")
        notes.append("OOS raw data remains separate from discovery data.")

        return self.finish(
            run_id, steps, notes, decision, mode, hypothesis, maturity,
            guard_status, counts_after
        )

    def finish(self, run_id, steps, notes, decision, mode, hypothesis,
               maturity, guard_status, counts):
        dates = sorted(counts)
        result = ControllerResult(
            run_id=run_id,
            started_at=run_id.replace("guarded_controller_", ""),
            workspace=str(self.workspace),
            v09_root=str(self.v09_root),
            collector_root=str(self.collector_root),
            maturity_gate=maturity,
            mode=mode,
            hypothesis_allowed=hypothesis,
            decision=decision,
            steps=[s.to_dict() for s in steps],
            notes=notes,
            guard_status=guard_status,
            prospective_dates=dates,
            stock_days_by_date=counts,
        )
        base = Path(__file__).resolve().parents[1]
        (base / "results").mkdir(parents=True, exist_ok=True)
        (base / "memory").mkdir(parents=True, exist_ok=True)
        out = base / "results" / f"{run_id}.json"
        result.save(out)
        with (base / "memory" / "controller_runs.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(result.to_dict()) + "\n")
        with (base / "memory" / "prospective_guard.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({
                "run_id": run_id,
                "guard_status": guard_status,
                "dates": dates,
                "stock_days_by_date": counts,
                "decision": decision,
            }) + "\n")
        return result
