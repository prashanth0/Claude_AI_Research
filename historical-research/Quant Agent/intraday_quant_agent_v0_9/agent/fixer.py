from dataclasses import dataclass
from pathlib import Path
import shutil
from .debugger import Diagnosis

@dataclass
class RepairResult:
    applied: bool
    message: str
    backup_path: str | None = None
    file_path: str | None = None

class SafeFixer:
    """Applies only explicitly supported, narrowly scoped repairs."""

    def __init__(self, root: Path):
        self.root = Path(root).resolve()

    def _safe_path(self, relative_path: str) -> Path:
        p = (self.root / relative_path).resolve()
        if self.root != p and self.root not in p.parents:
            raise ValueError(f"Path escapes agent root: {relative_path}")
        return p

    def repair_undefined_name(self, diagnosis: Diagnosis, repairable_files: list[str]) -> RepairResult:
        if diagnosis.category != "UNDEFINED_NAME":
            return RepairResult(False, "Unsupported diagnosis category.")

        symbol = diagnosis.symbol
        if symbol != "relative_volume":
            return RepairResult(False, f"No V0.2 repair rule exists for `{symbol}`.")

        # The demo repair is intentionally explicit. In later versions this
        # will be replaced by an LLM-generated patch validated in a sandbox.
        target_rel = "workspace/broken_experiment.py"
        if target_rel not in repairable_files:
            return RepairResult(False, f"{target_rel} is not listed as repairable.")

        target = self._safe_path(target_rel)
        if not target.exists():
            return RepairResult(False, f"Repair target does not exist: {target_rel}")

        original = target.read_text(encoding="utf-8")
        if "relative_volume =" in original:
            return RepairResult(False, "Repair is unnecessary; definition already exists.")

        backup = target.with_suffix(target.suffix + ".v02.bak")
        shutil.copy2(target, backup)

        marker = "import csv\n"
        addition = (
            "import csv\n"
            "\n"
            "# V0.2 self-repair: deterministic feature definition.\n"
            "relative_volume = 1.25\n"
        )
        if marker not in original:
            return RepairResult(False, "Expected repair insertion point was not found.")

        repaired = original.replace(marker, addition, 1)
        target.write_text(repaired, encoding="utf-8")

        return RepairResult(
            True,
            "Defined `relative_volume` using the V0.2 deterministic repair rule.",
            str(backup.relative_to(self.root)),
            target_rel,
        )
