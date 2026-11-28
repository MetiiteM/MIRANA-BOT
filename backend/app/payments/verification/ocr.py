import asyncio
import re
import shutil
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from app.core.errors import AppError

_PERSIAN_LETTERS = re.compile(r"[آ-ی]")


class OcrError(AppError):
    pass


@dataclass(frozen=True, slots=True)
class Line:
    text: str = field(repr=False)
    confidence: int


class OcrProvider(Protocol):
    async def read(self, image: bytes) -> list[Line]: ...


def _prepare(image: bytes) -> bytes:
    import cv2
    import numpy as np

    try:
        gray = cv2.imdecode(np.frombuffer(image, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        if gray is None:
            raise OcrError("The receipt could not be decoded for OCR.")
        height, width = gray.shape
        scale = min(2.0 if width < 800 else 1.0, 1600 / width, 4200 / height)
        if scale != 1:
            interpolation = cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA
            gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=interpolation)
        dark, bright, *_ = cv2.minMaxLoc(gray)
        if bright - dark < 100:
            gray = cv2.createCLAHE(clipLimit=2, tileGridSize=(8, 8)).apply(gray)
        gray = cv2.copyMakeBorder(gray, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
        ok, png = cv2.imencode(".png", gray)
        if not ok:
            raise OcrError("The receipt could not be normalized for OCR.")
        return png.tobytes()
    except cv2.error:
        raise OcrError("Receipt preprocessing failed.") from None


def parse_tsv(raw: bytes) -> list[Line]:
    groups: dict[tuple[str, ...], list[Line]] = defaultdict(list)
    for row in raw.decode("utf-8", errors="replace").splitlines()[1:]:
        cells = row.split("\t", maxsplit=11)
        if len(cells) != 12 or cells[0] != "5" or not cells[11].strip():
            continue
        try:
            certainty = int(float(cells[10]))
        except (ValueError, OverflowError):
            continue
        if 0 <= certainty <= 100:
            groups[tuple(cells[1:5])].append(Line(cells[11], certainty))
    return [
        Line(" ".join(token.text for token in words), min(token.confidence for token in words))
        for words in groups.values()
    ]


class Tesseract:
    def __init__(self, executable: Path | None = None, *, timeout: float = 12) -> None:
        self.executable = str(executable) if executable else shutil.which("tesseract")
        self.timeout = timeout

    async def read(self, image: bytes) -> list[Line]:
        if not self.executable:
            raise OcrError("Tesseract is unavailable.")
        prepared = await asyncio.to_thread(_prepare, image)
        try:
            async with asyncio.timeout(self.timeout):
                lines = await self._recognize(self.executable, prepared, "fas+eng")
                if any(_PERSIAN_LETTERS.search(line.text) for line in lines):
                    lines.extend(await self._recognize(self.executable, prepared, "fas"))
        except TimeoutError:
            raise OcrError("Tesseract exceeded its time limit.") from None
        return lines

    async def _recognize(self, executable: str, prepared: bytes, languages: str) -> list[Line]:
        try:
            proc = await asyncio.create_subprocess_exec(
                executable,
                "stdin",
                "stdout",
                "-l",
                languages,
                "--psm",
                "6",
                "tsv",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError:
            raise OcrError("Tesseract could not be started.") from None
        io = asyncio.create_task(proc.communicate(prepared))
        try:
            stdout, _ = await asyncio.shield(io)
        except asyncio.CancelledError:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            await io
            raise
        if proc.returncode != 0:
            raise OcrError("Tesseract failed to read the receipt.")
        return parse_tsv(stdout)
