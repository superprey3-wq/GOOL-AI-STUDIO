import io
import unittest
from unittest.mock import patch
from installer.wait_backend import wait_backend


class WaitBackendTests(unittest.TestCase):
    @patch("installer.wait_backend.urlopen")
    def test_ready(self, open_url):
        open_url.return_value = io.BytesIO(b'{"name":"AI Video Studio Backend","status":"running"}')
        self.assertTrue(wait_backend())

    def test_timeout(self):
        self.assertFalse(wait_backend(0))

    @patch("installer.wait_backend.time.sleep")
    @patch("installer.wait_backend.time.monotonic", side_effect=[0, 0, 91])
    @patch("installer.wait_backend.urlopen", side_effect=OSError)
    def test_unreachable(self, open_url, clock, sleep):
        self.assertFalse(wait_backend())
