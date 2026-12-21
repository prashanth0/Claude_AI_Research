import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

@dataclass
class Diagnosis:
    category: str
    message: str
    symbol: Optional[str] = None
    file_path: Optional[str] = None
    line_number: Optional[int] = None

class DeterministicDebugger:
    """V0.2 safe first debugger.

    It diagnoses a small, explicit class of Python failures. It does not
    invent broad research changes.
    """

    NAME_ERROR = re.compile(
        r"NameError:\s*name ['\"](?P<name>[^'\"]+)['\"] is not defined"
    )
    FILE_LINE = re.compile(
        r'File "([^"]+)", line (\d+)'
    )

    def diagnose(self, stderr: str, stdout: str = "") -> Diagnosis:
        text = stderr or stdout or ""

        match = self.NAME_ERROR.search(text)
        if match:
            symbol = match.group("name")
            location = self.FILE_LINE.search(text)
            file_path = None
            line_number = None
            if location:
                file_path = location.group(1)
                line_number = int(location.group(2))
            return Diagnosis(
                category="UNDEFINED_NAME",
                message=f"Python reports that `{symbol}` is not defined.",
                symbol=symbol,
                file_path=file_path,
                line_number=line_number,
            )

        if "SyntaxError:" in text:
            return Diagnosis(
                category="SYNTAX_ERROR",
                message="Python reported a syntax error. V0.2 does not auto-rewrite syntax yet."
            )

        if "ModuleNotFoundError:" in text or "ImportError:" in text:
            return Diagnosis(
                category="IMPORT_ERROR",
                message="A Python import/dependency error occurred. V0.2 does not install packages automatically."
            )

        return Diagnosis(
            category="UNKNOWN",
            message="No supported deterministic repair pattern was found."
        )
