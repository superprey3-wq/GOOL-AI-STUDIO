import json
import struct
import tempfile
import unittest
from pathlib import Path
from gool import reference_library as R


class ReferenceTest(unittest.TestCase):
    def test_install_reuse_and_conflict(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "gool").mkdir()
            (root / "gool/canon.json").write_text(json.dumps({"characters": {"kane": {}}}))
            source = root / "input.png"
            # Header fixture only: tests identity, not image decoding.
            source.write_bytes(R.PNG + struct.pack(">I", 13) + b"IHDR" +
                               struct.pack(">II", 512, 512) + b"\x00" * 9)
            digest = R.install("kane", source, root)
            dest = root / "render/refs/kane.png"
            self.assertTrue(R.stage_approved("kane", dest, root))
            self.assertEqual(R.fingerprint(dest), digest)
            self.assertEqual(R.install("kane", source, root), digest)
            self.assertFalse(R.stage_approved("ellis", dest, root))
            source.write_bytes(source.read_bytes() + b"x")
            with self.assertRaises(FileExistsError):
                R.install("kane", source, root)
            dest.write_bytes(source.read_bytes())
            with self.assertRaises(ValueError):
                R.stage_approved("kane", dest, root)
            with self.assertRaises(ValueError):
                R.reference_path("../bad", root)
            with self.assertRaises(ValueError):
                R.install("unknown", source, root)
