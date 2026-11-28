from __future__ import annotations

from io import BytesIO
from typing import TYPE_CHECKING

from PIL import Image

from app.payments.verification.ocr import OcrError

if TYPE_CHECKING:
    import numpy as np

_EDITORS = ("adobe photoshop", "photoshop", "gimp", "canva", "snapseed", "paint.net", "picsart")


def metadata_signals(image: Image.Image) -> tuple[str, ...]:
    signals = []
    try:
        software = " ".join(
            item.casefold()
            for item in (image.info.get("Software"), image.getexif().get(305))
            if isinstance(item, str)
        )
        if any(tool in software for tool in _EDITORS):
            signals.append("editing_software")
    except (OSError, TypeError, ValueError):
        signals.append("metadata_unreadable")
    if max(image.size) > min(image.size) * 5:
        signals.append("unusual_aspect")
    return tuple(signals)


def inspect(image: bytes) -> tuple[str, tuple[str, ...]]:
    """Measure appearance and a recompression heuristic on the private image."""
    import cv2
    import numpy as np

    gray = cv2.imdecode(np.frombuffer(image, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    if gray is None:
        raise OcrError("The private receipt image could not be decoded.")
    sample = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    dct = cv2.dct(sample)[:8, :8].reshape(-1)
    median = np.median(dct[1:])
    bits = np.packbits(dct > median)
    # Omit the brightness coefficient.
    bits[0] &= 0x7F
    signals = []
    if float(np.std(sample)) < 9:
        signals.append("low_visual_detail")
    if _uneven_compression(gray.astype(np.uint8, copy=False)):
        signals.append("compression_variation")
    return bits.tobytes().hex(), tuple(signals)


def _uneven_compression(gray: np.ndarray[tuple[int, ...], np.dtype[np.uint8]]) -> bool:
    import cv2
    import numpy as np

    small = cv2.resize(gray, (320, 320), interpolation=cv2.INTER_AREA)
    with BytesIO() as output, Image.fromarray(small) as source:
        source.save(output, format="JPEG", quality=88)
        output.seek(0)
        with Image.open(output) as decoded:
            errors = np.abs(small.astype(np.int16) - np.asarray(decoded, dtype=np.int16))
    tiles = errors.reshape(10, 32, 10, 32).mean(axis=(1, 3))
    active = tiles[tiles > 1.5]
    return bool(active.size > 8 and np.max(active) >= 12 and np.max(active) > np.median(active) * 4)
