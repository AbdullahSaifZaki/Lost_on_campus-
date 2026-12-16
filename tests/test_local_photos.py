import os
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from PIL import Image

from backend.services import photos
from backend.services.reports import AdapterUnavailable


class LocalPhotos(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(
            patch.dict(os.environ, PHOTO_ROOT=str(self.root), PHOTO_ACTOR_LIMIT_BYTES="0")
        )
        self.actor = uuid4()
        buf = BytesIO()
        Image.new("RGB", (16, 16), "red").save(buf, "PNG")
        self.data = buf.getvalue() + b"trailing-data"

    async def test_private_roundtrip_and_account_isolation(self):
        photo = await photos.upload(self.actor, self.data, "image/png")
        metadata = await photos.resolve(self.actor, photo)
        data = await photos.read(metadata.blob_key)
        self.assertEqual(metadata.size_bytes, len(data))
        self.assertEqual(metadata.mime_type, "image/jpeg")
        self.assertEqual(Image.open(BytesIO(data)).format, "JPEG")
        self.assertNotIn(b"trailing-data", data)
        with self.assertRaises(PermissionError):
            await photos.resolve(uuid4(), photo)

    @unittest.skipUnless(os.name == "posix", "Demo quota uses POSIX directory locks")
    async def test_private_mode_and_demo_quota(self):
        os.environ["PHOTO_ACTOR_LIMIT_BYTES"] = "4096"
        photo = await photos.upload(self.actor, self.data, "image/png")
        metadata = await photos.resolve(self.actor, photo)
        data = await photos.read(metadata.blob_key)
        self.assertEqual((self.root / metadata.blob_key).stat().st_mode & 0o777, 0o600)
        with self.assertRaises(AdapterUnavailable):
            await photos.upload(self.actor, self.data, "image/png")
        self.assertEqual(await photos.read(metadata.blob_key), data)

    async def test_invalid_input_and_unsafe_paths(self):
        with self.assertRaises(photos.InvalidImage):
            await photos.upload(self.actor, self.data, "image/jpeg")
        with self.assertRaises(AdapterUnavailable):
            await photos.read("../outside")

    @unittest.skipUnless(os.name == "posix", "Creating Windows symlinks can require elevation")
    async def test_reject_redirected_photo_directory(self):
        target = self.root / "redirect"
        target.mkdir()
        (self.root / "photos").symlink_to(target)
        with self.assertRaises(AdapterUnavailable):
            await photos.upload(self.actor, self.data, "image/png")
