"""Private local storage or Vercel Blob. No caller-supplied names, keys or URLs."""

import asyncio
import os
import re
import stat
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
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


def _local_path(key: str) -> Path:
    root = Path(os.environ["PHOTO_ROOT"])
    if not root.is_absolute() or not root.is_dir():
        raise AdapterUnavailable
    path = root / key
    if path.resolve() != path:
        raise AdapterUnavailable
    return path


@contextmanager
def _check_capacity(directory: Path, size: int):
    limit = int(os.getenv("PHOTO_ACTOR_LIMIT_BYTES", "0"))
    if not limit:
        yield
        return
    # Demo roles are shared. Hold the same lock for the check and the write.
    import fcntl

    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        used = sum(max(4096, item.stat().st_size) for item in directory.glob("*.jpg"))
        if used + max(4096, size) > limit:
            raise AdapterUnavailable
        yield
    finally:
        os.close(fd)


def _write_local(key: str, data: bytes) -> None:
    path = _local_path(key)
    for directory in (path.parent.parent, path.parent):
        directory.mkdir(mode=0o700, exist_ok=True)
    with _check_capacity(path.parent, len(data)):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as output:
                output.write(data)
        except OSError:
            path.unlink(missing_ok=True)
            raise


def _local_size(key: str) -> int:
    try:
        info = _local_path(key).stat(follow_symlinks=False)
    except FileNotFoundError:
        raise PermissionError from None
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_BYTES:
        raise AdapterUnavailable
    return info.st_size


def _read_local(key: str) -> bytes:
    size = _local_size(key)
    with _local_path(key).open("rb") as source:
        data = source.read(MAX_BYTES + 1)
    if len(data) != size:
        raise AdapterUnavailable
    return data


async def upload(actor: UUID, data: bytes, content_type: str | None) -> UUID:
    if not 0 < len(data) <= MAX_BYTES:
        raise InvalidImage
    clean = await asyncio.to_thread(_sanitize, data, content_type)
    photo_id = uuid4()
    try:
        if os.getenv("PHOTO_ROOT"):
            await asyncio.to_thread(_write_local, _key(actor, photo_id), clean)
            return photo_id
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
        if os.getenv("PHOTO_ROOT"):
            size = await asyncio.to_thread(_local_size, key)
            return PrivatePhoto(blob_key=key, mime_type="image/jpeg", size_bytes=size)
        head = await blob.head_blob(key)
    except blob.BlobNotFoundError:
        raise PermissionError from None
    if head.pathname != key or head.content_type != "image/jpeg":
        raise PermissionError
    return PrivatePhoto(blob_key=key, mime_type="image/jpeg", size_bytes=head.size)


async def read(key: str) -> bytes:
    if not re.fullmatch(r"photos/[a-f0-9]{32}/[a-f0-9]{32}\.jpg", key):
        raise AdapterUnavailable
    if os.getenv("PHOTO_ROOT"):
        try:
            return await asyncio.to_thread(_read_local, key)
        except OSError:
            raise AdapterUnavailable from None
    result = await blob.get_blob(key, access="private")
    if not 0 < len(result.body) <= MAX_BYTES:
        raise AdapterUnavailable
    return result.body
