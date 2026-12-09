import subprocess
import unittest
from unittest.mock import patch

from app.backend.services.hardware_monitor import (
    parse_gpu_memory, query_gpu, get_free_vram_mb,
)


class HardwareMonitorTests(unittest.TestCase):
    def test_multiple_gpus(self):
        output = "GPU A, 4096, 3000\nRTX 4060 Laptop GPU, 8188, 5100\n"
        with patch("app.backend.services.hardware_monitor.subprocess.run",
                   return_value=subprocess.CompletedProcess([], 0, output, "")):
            self.assertEqual(query_gpu(), ("RTX 4060 Laptop GPU", 8188, 5100))
            self.assertEqual(get_free_vram_mb(), 5100)

    def test_invalid_readings(self):
        self.assertEqual(parse_gpu_memory("GPU, N/A, 0\nGPU, 8, 9\nGPU, 8, -1\n"), [])

    def test_full_gpu(self):
        self.assertEqual(parse_gpu_memory("GPU, 8192, 0"), [("GPU", 8192, 0)])

    def test_missing_driver(self):
        with patch("app.backend.services.hardware_monitor.subprocess.run",
                   side_effect=FileNotFoundError):
            self.assertIsNone(query_gpu())


if __name__ == "__main__":
    unittest.main()
