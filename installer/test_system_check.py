import subprocess
import unittest
from unittest.mock import patch

from installer.system_check import check_nvidia, parse_nvidia_gpus


class NvidiaPreflightTests(unittest.TestCase):
    def test_multiple_devices(self):
        output = "NVIDIA A, 4096\nNVIDIA GeForce RTX 4060 Laptop GPU, 8188\n"
        with patch("installer.system_check.subprocess.run",
                   return_value=subprocess.CompletedProcess([], 0, output, "")):
            report = check_nvidia()
        self.assertTrue(report["ok"])
        self.assertEqual(report["vram_mb"], 8188)
        self.assertEqual(len(report["devices"]), 2)

    def test_invalid_rows(self):
        self.assertEqual(parse_nvidia_gpus("bad\nGPU, N/A\nGPU, 0\n"), [])

    def test_missing_driver(self):
        with patch("installer.system_check.subprocess.run", side_effect=FileNotFoundError):
            self.assertFalse(check_nvidia()["ok"])

    def test_timeout(self):
        with patch("installer.system_check.subprocess.run",
                   side_effect=subprocess.TimeoutExpired("nvidia-smi", 5)):
            self.assertFalse(check_nvidia()["ok"])


if __name__ == "__main__":
    unittest.main()
