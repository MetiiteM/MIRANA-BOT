import asyncio
import hashlib
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.errors import ReceiptError
from app.payments.base import ReceiptImage
from app.payments.verification.image import metadata_signals

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
_MAX_PIXELS = 12_000_000
_FORMATS = ("JPEG", "PNG", "WEBP")


def _sanitize(data: bytes) -> ReceiptImage:
    if not data or len(data) > MAX_UPLOAD_BYTES:
        raise ReceiptError("The receipt must be an image no larger than 5 MiB.")
    try:
        with Image.open(BytesIO(data), formats=list(_FORMATS)) as image:
            if (
                image.width * image.height > _MAX_PIXELS
                or image.width + image.height > 10_000
                or getattr(image, "n_frames", 1) != 1
            ):
                raise ReceiptError("The receipt has unsupported image dimensions or frames.")
            signals = metadata_signals(image)
            corrected = ImageOps.exif_transpose(image)
            corrected.thumbnail((3000, 3000))
            with corrected.convert("RGB") as rgb, BytesIO() as output:
                rgb.info.clear()
                rgb.save(output, format="JPEG", quality=88, optimize=True)
                content = output.getvalue()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError, UnidentifiedImageError):
        raise ReceiptError("The receipt is not a supported image.") from None
    if len(content) > MAX_UPLOAD_BYTES:
        raise ReceiptError("The normalized receipt exceeds the image size limit.")
    return ReceiptImage(hashlib.sha256(content).hexdigest(), content, signals)


async def sanitize(data: bytes) -> ReceiptImage:
    return await asyncio.to_thread(_sanitize, data)
