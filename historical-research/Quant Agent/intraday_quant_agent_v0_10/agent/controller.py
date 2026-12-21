import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from .models import ControllerRun, StepResult


class AutonomousResearchController:
    """V0.10 bounded orchestration layer around proven V0.9/V35 components."""

    def __init__(self, controller_root: Path, workspace: Path, v09_root: Path, timeout=900):
        self.root = Path(controller_root).resolve()
        self.workspace = Path(workspace).resolve()
        self.v09_root = Path(v09_root).resolve()
        self.timeout = timeout
        self.results_dir = self.root / "results"
        self.memory_dir = self.root / "memory"
        self.results_dir.mkdir(parents=True, exist_ok=True)
        self.memory_dir.mkdir(parents=True, exist_ok=True)

    def _now(self):
        return datetime.now(timezone.utc)

    def _run_step(self, name, args):
        started = self._now()
        cmd = [sys.executable, "-m", "agent.cli"] + args

        try:
            p = subprocess.run(
                cmd,
                cwd=str(self.v09_root),
                capture_output=True,
                text=True,
                timeout=self.timeout,
                shell=False,
            )
            rc = p.returncode
            status = "SUCCEEDED" if rc == 0 else "FAILED"
        except subprocess.TimeoutExpired as exc:
            rc = -1
            status = "TIMEOUT"
            stdout = exc.stdout or ""
            stderr = (exc.stderr or "") + "\nController timeout."
            return StepResult(name, cmd, rc, status, stdout, stderr,
                              started.isoformat(), self._now().isoformat())

        return StepResult(
            name=name,
            command=cmd,
            returncode=rc,
            status=status,
            stdout=p.stdout,
            stderr=p.stderr,
            started_utc=started.isoformat(),
            ended_utc=self._now().isoformat(),
        )

    @staticmethod
    def _extract(pattern, text, default=None):
        m = re.search(pattern, text, re.MULTILINE)
        return m.group(1).strip() if m else default

    def _state_from_steps(self, steps):
        combined = "\n".join(s.stdout for s in steps)
        maturity = self._extract(r"Maturity gate\s*:\s*(.+)", combined)
        mode = self._extract(r"Mode\s*:\s*(.+)", combined)
        allowed = self._extract(r"Hypothesis allowed\s*:\s*(.+)", combined)

        if allowed is not None:
            allowed_bool = allowed.lower() == "true"
        else:
            allowed_bool = None

        if any(s.status != "SUCCEEDED" for s in steps):
            decision = "RESEARCH_STEP_FAILED"
        elif maturity == "EARLY_OBSERVATION":
            decision = "CONTINUE_PROSPECTIVE_COLLECTION"
        elif allowed_bool is False:
            decision = "CONTINUE_GATED_RESEARCH"
        else:
            decision = "REVIEW_EVIDENCE_BEFORE_PROMOTION"

        return maturity, mode, allowed_bool, decision

    def run_once(self):
        started = self._now()
        run_id = "controller_" + started.strftime("%Y%m%dT%H%M%SZ")
        steps = []

        # Proven V0.8.4 date-linkage layer.
        steps.append(self._run_step(
            "link_v35",
            ["link-v35", "--source-root", str(self.workspace)]
        ))

        # Proven V0.8.3 reconciliation layer.
        steps.append(self._run_step(
            "reconcile_v35",
            ["reconcile-v35", "--source-root", str(self.workspace)]
        ))

        # Proven V0.9 Gemini reasoning layer.
        steps.append(self._run_step("gemini_v35", ["gemini-v35"]))

        maturity, mode, allowed, decision = self._state_from_steps(steps)

        record = ControllerRun(
            run_id=run_id,
            started_utc=started.isoformat(),
            ended_utc=self._now().isoformat(),
            workspace=str(self.workspace),
            v09_root=str(self.v09_root),
            maturity_gate=maturity,
            mode=mode,
            hypothesis_allowed=allowed,
            decision=decision,
            steps=steps,
        )

        out = self.results_dir / f"{run_id}.json"
        out.write_text(json.dumps(record.to_dict(), indent=2), encoding="utf-8")

        # Append compact controller memory.
        ledger = self.memory_dir / "controller_runs.jsonl"
        with ledger.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record.to_dict(), separators=(",", ":")) + "\n")

        print("=" * 72)
        print("AUTONOMOUS RESEARCH CONTROLLER V0.10")
        print("=" * 72)
        print(f"Run ID             : {run_id}")
        print(f"Workspace          : {self.workspace}")
        print(f"V0.9 root          : {self.v09_root}")
        for s in steps:
            print(f"{s.name:20}: {s.status}")
        print(f"Maturity gate      : {maturity or 'UNKNOWN'}")
        print(f"Mode               : {mode or 'UNKNOWN'}")
        print(f"Hypothesis allowed : {allowed}")
        print(f"Decision            : {decision}")
        print(f"Controller record  : {out}")
        print("=" * 72)

        return record
