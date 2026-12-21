"""Single-use synthetic citation verification contexts; never persisted."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from threading import Lock
import time
import uuid

from .offline_research import ResearchBrief, ResearchRequest


TTL_SECONDS = 300
_lock = Lock()
_entry: "_EphemeralBrief | None" = None


class EphemeralError(RuntimeError):
    pass


def _digest(brief: ResearchBrief) -> str:
    raw = json.dumps(
        brief.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class _EphemeralBrief:
    task_id: str
    request_json: str
    brief_json: str
    brief_sha256: str
    synthetic: bool
    expires_at: float


def register(request: ResearchRequest, brief: ResearchBrief) -> tuple[str, str]:
    global _entry
    if not request.include_synthetic or brief.include_synthetic is not True:
        raise EphemeralError("Ephemeral citation verification is synthetic-only.")
    task_id = str(uuid.uuid4())
    entry = _EphemeralBrief(
        task_id=task_id,
        request_json=request.model_dump_json(),
        brief_json=brief.model_dump_json(),
        brief_sha256=_digest(brief),
        synthetic=True,
        expires_at=time.monotonic() + TTL_SECONDS,
    )
    with _lock:
        _entry = entry
    return task_id, entry.brief_sha256


def peek(task_id: str) -> bool:
    with _lock:
        return bool(
            _entry
            and _entry.task_id == task_id
            and _entry.expires_at > time.monotonic()
        )


def discard(task_id: str | None = None) -> None:
    global _entry
    with _lock:
        if task_id is None or (_entry and _entry.task_id == task_id):
            _entry = None


def consume(task_id: str) -> tuple[ResearchRequest, ResearchBrief]:
    global _entry
    if not isinstance(task_id, str) or len(task_id) != 36:
        raise EphemeralError("Invalid ephemeral task identifier.")
    with _lock:
        entry = _entry
        _entry = None
        if (
            not entry
            or entry.task_id != task_id
            or entry.expires_at <= time.monotonic()
        ):
            raise EphemeralError("Ephemeral brief unavailable or expired.")
        if not entry.synthetic:
            raise EphemeralError("Unexpected evidence mode.")
    request = ResearchRequest.model_validate_json(entry.request_json)
    brief = ResearchBrief.model_validate_json(entry.brief_json)
    if _digest(brief) != entry.brief_sha256:
        raise EphemeralError("Ephemeral brief integrity failure.")
    return request, brief
