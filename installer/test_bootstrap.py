import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from installer import bootstrap


class TorchReadinessTests(unittest.TestCase):
    @patch("installer.bootstrap.subprocess.run")
    def test_cuda_probe(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, "2.5\n1.0", "")
        self.assertTrue(bootstrap.probe_pytorch(Path("python"), True)[0])
        self.assertIn("device='cuda'", run.call_args.args[0][2])

    @patch("installer.bootstrap.subprocess.run")
    def test_timeout(self, run):
        run.side_effect = subprocess.TimeoutExpired("python", 90)
        self.assertFalse(bootstrap.probe_pytorch(Path("python"), True)[0])

    @patch("installer.bootstrap.run_cmd", return_value=True)
    @patch("installer.bootstrap.probe_pytorch", side_effect=[(False, "missing"), (False, "CUDA unavailable")])
    def test_install_not_ready(self, probe, run):
        self.assertFalse(bootstrap.install_pytorch({"has_gpu": True}))
        self.assertEqual(probe.call_count, 2)

    @patch("installer.bootstrap.run_cmd")
    @patch("installer.bootstrap.probe_pytorch", return_value=(True, "ready"))
    def test_ready_skips_install(self, probe, run):
        self.assertTrue(bootstrap.install_pytorch({"has_gpu": True}))
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
