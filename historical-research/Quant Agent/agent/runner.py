
from pathlib import Path
from datetime import datetime, timezone
import subprocess
import time
import shutil
import uuid

from .models import ExperimentManifest, RunResult

def utc_now():
    return datetime.now(timezone.utc).isoformat()

class ExperimentRunner:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.workspace_root = self.root / "workspace"
        self.results_root = self.root / "results"
        self.workspace_root.mkdir(exist_ok=True)
        self.results_root.mkdir(exist_ok=True)

    def run(self, manifest: ExperimentManifest):
        run_id = f"{manifest.experiment_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
        run_dir = self.results_root / run_id
        run_dir.mkdir(parents=True)

        started = utc_now()
        t0 = time.monotonic()

        stdout_path = run_dir / "stdout.log"
        stderr_path = run_dir / "stderr.log"

        # Expected outputs are checked relative to the agent root.
        expected = [(self.root / p).resolve() for p in manifest.expected_outputs]

        # Prevent experiments from escaping the configured project root.
        for p in [self.root / manifest.entrypoint, *expected]:
            p = p.resolve()
            try:
                p.relative_to(self.root)
            except ValueError:
                raise ValueError(f"Path escapes agent root: {p}")

        status = "FAILED"
        return_code = None
        timed_out = False

        try:
            with stdout_path.open("w", encoding="utf-8", errors="replace") as out, \
                 stderr_path.open("w", encoding="utf-8", errors="replace") as err:

                proc = subprocess.run(
                    manifest.command,
                    cwd=self.root,
                    stdout=out,
                    stderr=err,
                    text=True,
                    timeout=manifest.timeout_seconds,
                    shell=False
                )
                return_code = proc.returncode
                if return_code == 0:
                    status = "COMPLETED"
        except subprocess.TimeoutExpired:
            timed_out = True
            status = "TIMEOUT"
        except Exception as exc:
            stderr_path.write_text(
                f"Agent execution exception: {type(exc).__name__}: {exc}\n",
                encoding="utf-8"
            )
            status = "AGENT_ERROR"

        finished = utc_now()
        duration = time.monotonic() - t0

        existing = [str(p.relative_to(self.root)) for p in expected if p.exists()]
        missing = [str(p.relative_to(self.root)) for p in expected if not p.exists()]

        if status == "COMPLETED" and missing:
            status = "OUTPUT_VALIDATION_FAILED"

        result = RunResult(
            experiment_id=manifest.experiment_id,
            run_id=run_id,
            status=status,
            return_code=return_code,
            timed_out=timed_out,
            started_at=started,
            finished_at=finished,
            duration_seconds=round(duration, 3),
            stdout_file=str(stdout_path.relative_to(self.root)),
            stderr_file=str(stderr_path.relative_to(self.root)),
            missing_outputs=missing,
            existing_outputs=existing,
            workspace=str(self.root.relative_to(self.root)),
        )

        (run_dir / "run_result.json").write_text(
            __import__("json").dumps(result.to_dict(), indent=2),
            encoding="utf-8"
        )

        return result
