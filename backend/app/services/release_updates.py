"""Read the host's release status and submit a confirmed update request."""

import asyncio
import json
import re
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from app.core.errors import InvalidOperation

STATUS = Path("/etc/mirana/update.json")
INBOX = Path("/var/lib/mirana/update-requests")
_TAG = re.compile(r"v(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})\.(?:0|[1-9][0-9]{0,5})")
_REVISION = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True, slots=True)
class Status:
    current: str
    tag: str
    revision: str
    phase: str
    telegram: bool

    @property
    def available(self) -> bool:
        return bool(self.tag) and self.phase == "ready"


def _status() -> Status | None:
    try:
        raw = json.loads(STATUS.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    current, tag, revision, phase = (
        raw.get(key) for key in ("current", "tag", "revision", "phase")
    )
    if not isinstance(current, str) or not _TAG.fullmatch(f"v{current}"):
        return None
    if not isinstance(tag, str) or not isinstance(revision, str):
        return None
    if tag and (not _TAG.fullmatch(tag) or not _REVISION.fullmatch(revision)):
        return None
    if not isinstance(phase, str) or phase not in {"unchecked", "ready", "running", "failed"}:
        return None
    if phase == "ready" and (INBOX / "request").is_file():
        phase = "queued"
    return Status(current, tag, revision, phase, raw.get("telegram") is True)


async def status() -> Status | None:
    return await asyncio.to_thread(_status)


def _request(tag: str, revision: str) -> None:
    current = _status()
    if (
        current is None
        or not current.telegram
        or not current.available
        or (tag, revision) != (current.tag, current.revision)
    ):
        raise InvalidOperation("The selected release is no longer available for Telegram updates.")
    staged = None
    try:
        with NamedTemporaryFile(mode="wb", dir=INBOX, delete=False) as output:
            staged = Path(output.name)
            output.write(f"{tag} {revision}\n".encode("ascii"))
        (INBOX / "request").hardlink_to(staged)
    except OSError:
        raise InvalidOperation("The server did not accept the update request.") from None
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)


async def request(tag: str, revision: str) -> None:
    await asyncio.to_thread(_request, tag, revision)
