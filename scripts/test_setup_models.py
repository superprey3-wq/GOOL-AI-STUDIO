import io
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts import setup_models as M


class Response(io.BytesIO):
    def __init__(self, data, status=200, headers=None):
        super().__init__(data)
        self.status = status
        self.headers = headers or {}


class DownloadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest = Path(tmp.name) / "model.bin"
        self.part = self.dest.with_suffix(".bin.part")
        self.url = "https://huggingface.co/test/model"

    @patch("scripts.setup_models.urllib.request.urlopen")
    def test_incomplete(self, fetch):
        fetch.return_value = Response(b"ab")
        with self.assertRaises(OSError):
            M.download(self.url, self.dest, 4, attempts=1)
        self.assertFalse(self.dest.exists())
        self.assertEqual(self.part.read_bytes(), b"ab")

    @patch("scripts.setup_models.urllib.request.urlopen")
    def test_resume(self, fetch):
        self.part.write_bytes(b"ab")
        fetch.return_value = Response(b"cd", 206, {"Content-Range": "bytes 2-3/4"})
        M.download(self.url, self.dest, 4, attempts=1)
        self.assertEqual(self.dest.read_bytes(), b"abcd")

    @patch("scripts.setup_models.urllib.request.urlopen")
    def test_bad_range(self, fetch):
        self.part.write_bytes(b"ab")
        fetch.return_value = Response(b"cd", 206, {"Content-Range": "bytes 0-1/4"})
        with self.assertRaises(OSError):
            M.download(self.url, self.dest, 4, attempts=1)
        self.assertFalse(self.dest.exists())

    @patch("scripts.setup_models.urllib.request.urlopen")
    def test_checksum(self, fetch):
        self.dest.write_bytes(b"xxxx")
        fetch.return_value = Response(b"abcd")
        M.download(self.url, self.dest, 4, attempts=1,
                   digest=hashlib.sha256(b"abcd").hexdigest())
        self.assertEqual(self.dest.read_bytes(), b"abcd")
