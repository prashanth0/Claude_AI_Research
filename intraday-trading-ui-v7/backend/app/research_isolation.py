"""Disposable, credential-free profiles for offline capability checks only."""
import json
import os
from pathlib import Path
import tempfile
from contextlib import contextmanager

FEATURES = dict.fromkeys((
    "shell_tool", "unified_exec", "view_image", "multi_agent", "multi_agent_v2",
    "apps", "plugins", "hooks", "browser_use", "computer_use", "image_generation",
    "code_mode", "skill_mcp_dependency_install",
), False)
FEATURES["skip_host_skill_discovery"] = True

CODEX = """approval_policy = "never"
sandbox_mode = "read-only"
web_search = "disabled"
check_for_update_on_startup = false
project_doc_max_bytes = 0
model_provider = "offline"
[model_providers.offline]
name = "Offline check"
base_url = "http://127.0.0.1:1/v1"
wire_api = "responses"
[analytics]
enabled = false
[features]
""" + "".join(f"{k} = {str(v).lower()}\n" for k, v in FEATURES.items())

COPILOT_FLAGS = ("--disable-builtin-mcps", "--disable-client-telemetry", "--no-ask-user",
                 "--no-auto-update", "--no-bash-env", "--no-custom-instructions",
                 "--no-experimental", "--sync-session=off", "--available-tools")


@contextmanager
def disposable():
    with tempfile.TemporaryDirectory(prefix="v7_research_") as root:
        base = Path(root)
        home, cwd = base / "home", base / "empty"
        home.mkdir()
        cwd.mkdir()
        env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
        env.update({key: str(home) for key in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA",
                                               "CODEX_HOME", "COPILOT_HOME", "TEMP", "TMP")})
        env.update(HTTPS_PROXY="http://127.0.0.1:1", HTTP_PROXY="http://127.0.0.1:1",
                   COPILOT_AUTO_UPDATE="false")
        (home / "config.toml").write_text(CODEX, encoding="ascii")
        yield cwd, env


def probe_params(method, cwd):
    """No pass-through arguments, provider calls, execution RPCs or account access."""
    params = {
        "initialize": {"clientInfo": {"name": "v7_isolation", "version": "0.4.3"}},
        "initialized": {},
        "config/read": {"includeLayers": False, "cwd": str(cwd)},
        "mcpServerStatus/list": {},
        "skills/list": {"cwds": [str(cwd)]},
    }
    if method not in params:
        raise PermissionError("Not an offline capability check")
    return params[method]


@contextmanager
def one_process(pid):
    """Apply a Windows active-process limit before any protocol input."""
    import ctypes as c
    from ctypes import wintypes as w
    class Limits(c.Structure):
        _fields_ = [("process_time", c.c_longlong), ("job_time", c.c_longlong),
                    ("flags", w.DWORD), ("min", c.c_size_t), ("max", c.c_size_t),
                    ("active", w.DWORD), ("affinity", c.c_size_t), ("priority", w.DWORD),
                    ("scheduling", w.DWORD)]
    dll = c.WinDLL("kernel32", use_last_error=True)
    dll.CreateJobObjectW.restype = dll.OpenProcess.restype = w.HANDLE
    job = w.HANDLE(dll.CreateJobObjectW(None, None))
    process = w.HANDLE(dll.OpenProcess(0x101, False, pid))
    try:
        limits = Limits(flags=8, active=1)
        if not (job and process and dll.SetInformationJobObject(job, 2, c.byref(limits), c.sizeof(limits))
                and dll.AssignProcessToJobObject(job, process)):
            raise c.WinError(c.get_last_error())
        yield
    finally:
        if process:
            dll.CloseHandle(process)
        if job:
            dll.CloseHandle(job)


def disable_profile_skills(cwd, env, paths):
    """After first discovery, write only inside this disposable offline home."""
    home = Path(env["CODEX_HOME"]).resolve()
    if (home != cwd.parent.resolve() / "home" or not cwd.parent.name.startswith("v7_research_")
            or not all(p.resolve().is_relative_to(home) for p in paths)):
        raise PermissionError("Unrelated skills or profile")
    target = home / "config.toml"
    if target.is_symlink() or target.stat().st_nlink != 1 or target.read_text(encoding="ascii") != CODEX:
        raise PermissionError("Profile changed")
    with target.open("a", encoding="ascii") as config:
        for path in paths:
            config.write("\n[[skills.config]]\npath = " + json.dumps(str(path)) + "\nenabled = false\n")
