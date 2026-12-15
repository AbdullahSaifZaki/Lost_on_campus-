"""Private Vercel Blob storage. No caller-supplied names, keys or URLs."""

import asyncio
import re
from io import BytesIO
from uuid import UUID, uuid4

from PIL import Image, ImageOps
from vercel import blob

from backend.schemas import PrivatePhoto
from backend.services.reports import AdapterUnavailable

MAX_BYTES = 10 * 1024 * 1024
_MIME = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}


class InvalidImage(Exception):
    pass


def _sanitize(data: bytes, content_type: str | None) -> bytes:
    """Decode a bounded still image and remove metadata and trailing content."""
    try:
        with Image.open(BytesIO(data), formats=list(_MIME)) as source:
            if (
                source.width * source.height > 16_000_000
                or _MIME[source.format] != content_type
                or getattr(source, "is_animated", False)
            ):
                raise InvalidImage
            source.load()
            ImageOps.exif_transpose(source, in_place=True)
            if source.has_transparency_data:
                rgba = source.convert("RGBA")
                image = Image.new("RGB", source.size, "white")
                image.paste(rgba, mask=rgba.getchannel("A"))
            else:
                image = source.convert("RGB")
            image.info.clear()
            output = BytesIO()
            image.save(output, format="JPEG", quality=90)
            if output.tell() > MAX_BYTES:
                raise InvalidImage
            return output.getvalue()
    except (
        OSError,
        ValueError,
        SyntaxError,
        Image.DecompressionBombError,
        OverflowError,
    ):
        raise InvalidImage from None


def _key(actor: UUID, photo_id: UUID) -> str:
    return f"photos/{actor.hex}/{photo_id.hex}.jpg"


async def upload(actor: UUID, data: bytes, content_type: str | None) -> UUID:
    if not 0 < len(data) <= MAX_BYTES:
        raise InvalidImage
    clean = await asyncio.to_thread(_sanitize, data, content_type)
    photo_id = uuid4()
    try:
        async with asyncio.timeout(15):
            await blob.put_blob(
                _key(actor, photo_id),
                clean,
                access="private",
                content_type="image/jpeg",
                allow_overwrite=False,
            )
    except Exception:  # noqa: BLE001 - keep storage errors and private keys internal
        raise AdapterUnavailable from None
    return photo_id


async def resolve(actor: UUID, photo_id: UUID) -> PrivatePhoto:
    key = _key(actor, photo_id)
    try:
        head = await blob.head_blob(key)
    except blob.BlobNotFoundError:
        raise PermissionError from None
    if head.pathname != key or head.content_type != "image/jpeg":
        raise PermissionError
    return PrivatePhoto(blob_key=key, mime_type="image/jpeg", size_bytes=head.size)


async def read(key: str) -> bytes:
    if not re.fullmatch(r"photos/[a-f0-9]{32}/[a-f0-9]{32}\.jpg", key):
        raise AdapterUnavailable
    result = await blob.get_blob(key, access="private")
    if not 0 < len(result.body) <= MAX_BYTES:
        raise AdapterUnavailable
    return result.body
