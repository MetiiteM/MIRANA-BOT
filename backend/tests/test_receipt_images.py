from io import BytesIO

import pytest
from PIL import Image, PngImagePlugin

from app.core.errors import ReceiptError
from app.payments.receipts import MAX_UPLOAD_BYTES, sanitize

pytestmark = pytest.mark.asyncio


def png(comment: str) -> bytes:
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Comment", comment)
    with BytesIO() as output, Image.new("RGB", (240, 120), "white") as image:
        image.save(output, format="PNG", pnginfo=metadata)
        return output.getvalue()


async def test_receipt_is_reencoded_deterministically_without_metadata() -> None:
    one, two = png("first synthetic metadata"), png("second synthetic metadata")
    assert one != two
    normalized = await sanitize(one)
    assert normalized == await sanitize(two)
    with Image.open(BytesIO(normalized.data)) as jpg:
        assert jpg.format == "JPEG" and jpg.size == (240, 120)
        assert "Comment" not in jpg.info and not jpg.getexif()


async def test_receipt_rejects_non_image_oversized_and_truncated_inputs() -> None:
    for data in (b"not an image", b"0" * (MAX_UPLOAD_BYTES + 1), png("fixture")[:40]):
        with pytest.raises(ReceiptError):
            await sanitize(data)
