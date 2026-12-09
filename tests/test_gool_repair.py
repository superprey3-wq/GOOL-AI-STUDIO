import hashlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from gool.repair import replace, probe

@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class RepairTests(unittest.TestCase):
    def test_replace_preserves_source_and_audio(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            source, clip, output = [root / n for n in ("source.mp4","clip.mp4","output.mp4")]
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=blue:s=160x96:r=24:d=4","-f","lavfi","-i","sine=frequency=440:duration=4","-c:v","libx264","-c:a","aac","-shortest",str(source)],check=True)
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=red:s=160x96:r=24:d=1","-c:v","libx264",str(clip)],check=True)
            before = hashlib.sha256(source.read_bytes()).digest()
            replace(source,output,[{"start":1,"end":2,"clip":str(clip)}])
            self.assertEqual(before,hashlib.sha256(source.read_bytes()).digest())
            info = probe(output)
            self.assertAlmostEqual(float(info["format"]["duration"]),4,delta=.1)
            self.assertTrue(any(s["codec_type"]=="audio" for s in info["streams"]))
            with self.assertRaises(ValueError):
                replace(source,output,[{"start":1,"end":2,"clip":str(clip)}])

if __name__ == "__main__":
    unittest.main()
