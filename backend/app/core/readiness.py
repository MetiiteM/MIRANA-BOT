import os
from asyncio import to_thread
from pathlib import Path


def ready_path() -> Path | None:
    value = os.environ.get("MIRANA_READY_FILE")
    return Path(value) if value else None


async def mark_ready() -> None:
    if (target := ready_path()) is not None:
        await to_thread(target.touch)


async def waiting_for_release() -> bool:
    marker = os.environ.get("MIRANA_PAUSE_FILE")
    return bool(marker and await to_thread(Path(marker).is_file))
