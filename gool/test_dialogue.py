"""CPU-only tests for dialogue wiring; no real TTS or GPU required."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from gool import render_dialogue as D
from app.backend.pipeline import story_edit as E


class FakeTTS:
    def __init__(self):
        self.calls = []

    def speak(self, voice, text):
        self.calls.append((voice, text))
        return b"\x01\x00" * D.RATE


class DialogueTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.canon = D.read_json(D.ROOT / "gool/canon.json")
        self.archive = D.read_json(D.ROOT / "gool/episodes/archive13_s01e01_p1.json")
        self.comedy = D.read_json(D.ROOT / "gool/episodes/relationships_s01e01.json")

    def test_pilots_use_same_audio_and_distinct_cast(self):
        signal = self.root / self.canon["shared_assets"]["signal_001"]["file"]
        D.write_wav(signal, D.silence(1.3))
        synth = FakeTTS()
        outputs = []
        for ep in (self.archive, self.comedy):
            out = self.root / ep["id"]
            story = D.read_json(D.render_audio(self.canon, ep, synth, out, self.root))
            self.assertTrue(story["gool_audio"])
            self.assertEqual(story["title"], ep["title"])
            self.assertEqual(len(story["scenes"]), len(ep["scenes"]))
            durations = D.read_json(out / "audio/durations.json")
            words = D.read_json(out / "audio/words.json")
            for idx, scene in enumerate(ep["scenes"]):
                data = D.wav_bytes(out / "audio" / f"{idx+1:02d}.wav")
                self.assertAlmostEqual(D.seconds(data), durations[idx], places=3)
                for word in words[idx]:
                    self.assertGreaterEqual(word["start"], 0)
                    self.assertLessEqual(word["end"], durations[idx] + .001)
                if scene["lines"] == [{"asset": "signal_001"}]:
                    self.assertEqual(words[idx], [])
                    self.assertEqual(story["scenes"][idx]["narration"], "")
                    outputs.append(data)
            self.assertEqual(story["gool_end_black"], ep is self.archive)
        self.assertEqual(len(outputs), 2)
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(outputs[0], D.wav_bytes(signal))
        self.assertNotIn("radio", [voice for voice, _ in synth.calls])
        self.assertTrue({"kane", "ellis", "max", "leon", "alisa", "oliver", "narrator"}
                        .issubset({voice for voice, _ in synth.calls}))
        self.assertEqual(len(set(D.VOICES.values())), len(D.VOICES))

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg required")
    def test_generate_radio_only_once(self):
        synth = FakeTTS()
        first = D.shared_signal(self.canon, synth, self.root)
        second = D.shared_signal(self.canon, synth, self.root)
        self.assertEqual(first, second)
        self.assertEqual(len(synth.calls), 1)
        self.assertGreater(len(first), 0)

    def test_cyrillic_timing(self):
        self.assertNotEqual(E._norm("Кейн"), E._norm("Элис"))
        text = "Кейн, послушай."
        times = D.word_times(text, .2, 1.)
        words = E.align_words(text, times, 2., 1.2)
        self.assertAlmostEqual(words[0]["start"], 2.2)
        self.assertAlmostEqual(words[-1]["end"], 3.2)
        self.assertIn("КЕЙН", E.build_ass([words], 1080, 1920))

    def test_srt_format(self):
        self.assertEqual(D.srt_timestamp(3661002), "01:01:01,002")
        self.assertEqual(D.build_srt([(0.2, 1.2, "Кейн, послушай.")]),
                         "1\n00:00:00,200 --> 00:00:01,200\nКейн, послушай.\n")

    def test_srt_hides_radio(self):
        signal = self.root / self.canon["shared_assets"]["signal_001"]["file"]
        D.write_wav(signal, D.silence(1.3))
        out = self.root / "subtitles"
        D.render_audio(self.canon, self.comedy, FakeTTS(), out, self.root)
        srt = (out / "audio/dialogue.srt").read_text(encoding="utf-8")
        self.assertIn(" --> ", srt)
        self.assertNotIn(self.canon["shared_assets"]["signal_001"]["text"], srt)

    def test_reject_wrong_wav_format(self):
        import wave
        path = self.root / "wrong.wav"
        with wave.open(str(path), "wb") as w:
            w.setparams((2, 2, D.RATE, 0, "NONE", "not compressed"))
            w.writeframes(b"\x00" * 4)
        with self.assertRaises(ValueError):
            D.wav_bytes(path)


if __name__ == "__main__":
    unittest.main()
