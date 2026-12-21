import os
import sys
import tempfile
from pathlib import Path


_test_directory = tempfile.TemporaryDirectory(prefix="v7-backend-tests-")
_test_root = Path(_test_directory.name)
os.environ["INTRADAY_OFFLINE_MODE"] = "1"
os.environ["INTRADAY_AGENT_ROOT"] = str(_test_root / "agent")
os.environ["INTRADAY_LAB_ROOT"] = str(_test_root / "lab")
os.environ["INTRADAY_PYTHON"] = sys.executable
os.environ["INTRADAY_V35_EVALUATOR_ROOT"] = str(_test_root / "evaluator")
os.environ["INTRADAY_AGENT_CHANGE_ROOT"] = str(_test_root / "agent_changes")
