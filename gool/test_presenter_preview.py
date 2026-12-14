from array import array
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
import wave

from PIL import Image

from gool import presenter_preview as preview

def test_graph():
    # Allow testing with the successful local API export without checking in private data.
    original = os.environ.get("GOOL_TEST_LTX_API")
    if original:
        return json.loads(Path(original).read_text(encoding="utf-8-sig"))
    graph = {key: {"class_type": kind, "inputs": {field: "original"}}
             for key, (kind, field) in preview.FIELDS.items()}
    graph["406"]["inputs"].update({
        f"input_{i}": [k, 0] for i, k in enumerate(graph) if k != "406"
    })
    graph["unused"] = {"class_type": "unused", "inputs": {}}
    return graph

def png(color):
    data = BytesIO()
    Image.new("RGB", (96, 64), color).save(data, format="PNG")
    return data.getvalue()

def wav(path):
    silence = [0] * 4800
    signal = [1000, -1000] * 2880
    samples = array("h", silence + signal + silence)
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        w.writeframes(samples.tobytes())

class PreviewTests(unittest.TestCase):
    def test_graph_uses_two_distinct_images_actions_and_audio(self):
        template = preview.graph_template(test_graph())
        self.assertNotIn("unused", template)
        a = preview.shot_graph(template, 7, "a.png", "a.wav", 2, "video/a")
        b = preview.shot_graph(template, 8, "b.png", "b.wav", 2, "video/b")
        self.assertEqual(a["395"]["inputs"]["image"], "a.png")
        self.assertEqual(b["395"]["inputs"]["image"], "b.png")
        self.assertEqual(b["398:421"]["inputs"]["audio"], "b.wav")
        self.assertIn("two visible steps", a["398:376"]["inputs"]["value"])
        self.assertIn("picks up a jar", b["398:376"]["inputs"]["value"])
        self.assertNotEqual(template["395"]["inputs"]["image"], "a.png")
        silent = test_graph()
        silent["398:421"]["class_type"] = "NotLoadAudio"
        with self.assertRaises(ValueError):
            preview.graph_template(silent)

    def test_rejects_duplicate_and_invalid_images(self):
        self.assertEqual(len(preview.prepare_images(png("blue"), png("red"))), 2)
        with self.assertRaises(ValueError):
            preview.prepare_images(png("red"), png("red"))
        with self.assertRaises(ValueError):
            preview.prepare_images(b"not a PNG", png("red"))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg and ffprobe")
    def test_http_to_video_with_stubbed_queue_and_real_mux(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from app.backend.routes import gool_studio as studio
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "LTX-presenter-api.json").write_text(json.dumps(test_graph()), encoding="utf-8")
            original = root / "outputs/newyear_episode_01"
            (original / "audio").mkdir(parents=True)
            episode = original / "newyear_episode_01.mp4"
            episode.write_bytes(b"untouched")
            audios = [original / "audio" / name for name in ("07_sergey.wav", "08_valera.wav")]
            for audio in audios:
                wav(audio)
            originals = [p.read_bytes() for p in audios]
            comfy = root / "app/runtime/comfyui"
            (comfy / "input").mkdir(parents=True)
            (comfy / "output").mkdir()
            exe = shutil.which("ffmpeg")
            prompts = {}
            def fake(path, data=None):
                if path in ("/system_stats", "/queue"):
                    return {}
                if path == "/prompt":
                    pid = str(len(prompts) + 1)
                    g = data["prompt"]
                    prompts[pid] = g
                    ref = g["395"]["inputs"]["image"]
                    audio = g["398:421"]["inputs"]["audio"]
                    with wave.open(str(comfy / "input" / audio), "rb") as f:
                        self.assertEqual(f.getnframes(), 24000)
                    preview.ff(exe, "-loop", 1, "-framerate", 24, "-i", comfy / "input" / ref,
                               "-t", 1, "-c:v", "libx264", "-pix_fmt", "yuv420p",
                               comfy / "output" / f"{pid}.mp4")
                    return {"prompt_id": pid}
                pid = path.split("/")[-1]
                return {pid: {"status": {"status_str": "success"},
                              "outputs": {"406": {"videos": [{"filename": f"{pid}.mp4"}]}}}}
            def renderer(*args):
                return render(*args, request_fn=fake)
            render = preview.render
            app = FastAPI()
            app.include_router(studio.router)
            files = {"first": ("a.png", png("red"), "image/png"),
                     "second": ("b.png", png("blue"), "image/png")}
            with (patch.object(studio, "ROOT", root),
                  patch.object(studio, "job", {"status": "idle", "log": [], "id": None}),
                  patch.object(preview, "render", renderer), TestClient(app) as client):
                headers = {"x-gool-studio": "presenter-preview"}
                self.assertEqual(client.post("/gool/presenter/preview", files=files,
                                            headers={**headers, "Origin": "https://example.com"}).status_code, 403)
                response = client.post("/gool/presenter/preview", files=files, headers=headers)
                self.assertEqual(response.status_code, 200, response.text)
                data = response.json()
                deadline = time.monotonic() + 15
                while data["status"] == "running" and time.monotonic() < deadline:
                    time.sleep(.05)
                    data = client.get("/gool/status").json()
                self.assertEqual(data["status"], "done", data.get("log"))
                self.assertEqual(client.get("/gool/video").status_code, 200)
                final = root / "outputs" / ("gool_" + data["id"]) / "final.mp4"
                probe = json.loads(subprocess.check_output(
                    ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(final)]
                ))
                self.assertEqual({s["codec_type"] for s in probe["streams"]}, {"video", "audio"})
                self.assertLess(float(probe["format"]["duration"]), .95)
                self.assertEqual(len(prompts), 2)
                self.assertNotEqual(prompts["1"]["395"]["inputs"]["image"],
                                    prompts["2"]["395"]["inputs"]["image"])
                self.assertEqual(list((comfy / "input").iterdir()), [])
                self.assertEqual([p.read_bytes() for p in audios], originals)
                self.assertEqual(episode.read_bytes(), b"untouched")
