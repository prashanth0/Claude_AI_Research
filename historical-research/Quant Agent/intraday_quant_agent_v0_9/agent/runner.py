import subprocess
import time
from pathlib import Path
from .models import ExperimentManifest, RunResult

class ExperimentRunner:
    def __init__(self, root: Path):
        self.root = Path(root).resolve()

    def _safe_path(self, relative_path: str) -> Path:
        candidate = (self.root / relative_path).resolve()
        if self.root != candidate and self.root not in candidate.parents:
            raise ValueError(f"Path escapes agent root: {relative_path}")
        return candidate

    def validate_manifest_paths(self, manifest: ExperimentManifest):
        self._safe_path(manifest.entrypoint)
        for path in manifest.expected_outputs:
            self._safe_path(path)
        for path in manifest.repairable_files:
            self._safe_path(path)

    def run(self, manifest: ExperimentManifest) -> RunResult:
        self.validate_manifest_paths(manifest)
        start = time.monotonic()
        try:
            proc = subprocess.run(
                manifest.command,
                cwd=self.root,
                capture_output=True,
                text=True,
                timeout=manifest.timeout_seconds,
                shell=False,
            )
            timed_out = False
        except subprocess.TimeoutExpired as exc:
            duration = time.monotonic() - start
            stdout = exc.stdout or ""
            stderr = exc.stderr or ""
            return RunResult(
                status="TIMEOUT",
                return_code=None,
                duration_seconds=duration,
                stdout=stdout,
                stderr=stderr,
                expected_outputs_found=[],
                missing_outputs=manifest.expected_outputs,
                timed_out=True,
                error_type="TimeoutExpired",
                error_message="Experiment exceeded timeout.",
            )

        duration = time.monotonic() - start
        found = []
        missing = []
        for output in manifest.expected_outputs:
            if self._safe_path(output).exists():
                found.append(output)
            else:
                missing.append(output)

        if proc.returncode == 0 and not missing:
            status = "COMPLETED"
        elif proc.returncode == 0:
            status = "INVALID_OUTPUT"
        else:
            status = "FAILED"

        return RunResult(
            status=status,
            return_code=proc.returncode,
            duration_seconds=duration,
            stdout=proc.stdout,
            stderr=proc.stderr,
            expected_outputs_found=found,
            missing_outputs=missing,
            error_type="ProcessError" if proc.returncode else None,
            error_message=(proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else None),
        )
