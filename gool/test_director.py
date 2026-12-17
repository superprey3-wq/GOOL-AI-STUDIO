import json
from contextlib import nullcontext
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from gool import director as d
from gool import presenter_preview as p
from gool.test_presenter_preview import test_graph, png, wav

ROOT = Path(__file__).resolve().parents[1]


def sample():
    return {"title": "Праздник", "scenes": [
        {"speaker": speaker, "reference": "studio", "text": "Привет, пора наряжать нашу ёлку!",
         "frame": "Wide shot, both characters near the tree", "action": "Walk toward the tree", "camera": "Tracking shot"}
        for speaker in ("sergey", "valera")]}


class DirectorTests(unittest.TestCase):
    def test_strict_plan_and_model(self):
        calls = []
        def http(port, path, body=None, timeout=30):
            calls.append((port, path, body))
            if path == "/api/tags":
                return {"models": [{"name": "gemma3:4b"}]}
            return {"response": json.dumps(sample())}
        result = d.plan("Новый выпуск", 10, http=http)
        self.assertEqual(len(result["scenes"]), 2)
        self.assertEqual(calls[-1][2]["model"], "gemma3:4b")
        self.assertEqual(calls[-1][2]["keep_alive"], 0)
        self.assertEqual(calls[-1][2]["options"]["num_gpu"], 0)
        bad = sample()
        bad["scenes"][0]["speaker"] = "../other"
        with self.assertRaises(ValueError):
            d.validate_plan(bad, 10)
        with self.assertRaises(RuntimeError):
            d.plan("Тема", 10, http=lambda *a, **k: {"models": []})

    def test_reference_is_local_and_valid(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            d.save_image(root, "studio", png("red"))
            d.save_image(root, "sergey", png("blue"))
            self.assertTrue(d.registry(root)["studio_ready"])
            self.assertTrue(d.registry(root)["characters"]["sergey"]["image_ready"])
            with self.assertRaises(ValueError):
                d.save_image(root, "../escape", png("red"))
            self.assertFalse(d.registry(root)["characters"]["valera"]["voice_ready"])
            with self.assertRaisesRegex(RuntimeError, "голос"):
                d.preflight(root, d.validate_plan(sample(), 10))

    def test_graph_uses_motion_and_voices(self):
        raw = p.graph_template(test_graph())
        shot = sample()["scenes"][1]
        g = d.ltx_graph(raw, shot, "frame.png", "panda.wav", 5, "video/new")
        self.assertEqual(g["398:421"]["inputs"]["audio"], "panda.wav")
        self.assertEqual(g["395"]["inputs"]["image"], "frame.png")
        self.assertIn("Walk toward the tree", g["398:376"]["inputs"]["value"])
        self.assertIn("black-and-white panda", g["398:376"]["inputs"]["value"])
        self.assertNotEqual(g["395"], raw["395"])
        flux = d.flux_graph(ROOT, "ref.png", shot, 100)
        self.assertEqual(flux["ref"]["inputs"]["image"], "ref.png")
        self.assertIn("Wide shot", flux["positive"]["inputs"]["text"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg needed")
    def test_serial_render_with_real_ffmpeg_and_mock_models(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            comfy = root / "comfy"
            (comfy / "input").mkdir(parents=True)
            (comfy / "output").mkdir()
            (root / "app/workflows").mkdir(parents=True)
            shutil.copyfile(ROOT / "app/workflows/flux_kontext_gguf.json", root / "app/workflows/flux_kontext_gguf.json")
            d.save_image(root, "studio", png("red"))
            out = root / "outputs/director_test"
            out.mkdir(parents=True)
            episode = d.validate_plan(sample(), 10)
            exe = shutil.which("ffmpeg")
            stages = []
            graphs = []
            def fake_popen(args, **kw):
                stages.append("qwen")
                for row in json.loads(Path(args[-1]).read_text()):
                    wav(Path(row["output"]))
                return SimpleNamespace(poll=lambda: 0, returncode=0)
            def fake_submit(graph, out, stem, emit, node="406", ext=".mp4"):
                graphs.append((stem, graph))
                stages.append("flux" if ext == ".png" else "ltx")
                target = comfy / "output" / (stem + ext)
                if ext == ".png":
                    target.write_bytes(png("blue"))
                else:
                    # Only the video generator is mocked; speech mux & concat are real.
                    p.ff(exe, "-loop", 1, "-framerate", 24, "-i", comfy / "input" / graph["395"]["inputs"]["image"],
                         "-t", 1, "-c:v", "libx264", "-pix_fmt", "yuv420p", target)
                return {"filename": target.name}
            events = []
            with (patch.object(d, "preflight", return_value=(comfy, p.graph_template(test_graph()), Path("python"), exe)),
                  patch.object(d, "local_http", return_value={}),
                  patch.object(d, "free"), patch.object(d, "comfy_session", return_value=nullcontext()),
                  patch.object(d, "subprocess", SimpleNamespace(Popen=fake_popen, STDOUT=subprocess.STDOUT)),
                  patch.object(d, "submit", side_effect=fake_submit)):
                d.render(root, episode, out, lambda *x: events.append(x))
            self.assertEqual(stages, ["qwen", "flux", "flux", "ltx", "ltx"])
            self.assertTrue((out / "final.mp4").is_file())
            self.assertEqual(list((comfy / "input").iterdir()), [])
            self.assertEqual(events[-1][0], "edit")
            info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(out / "final.mp4")]))
            self.assertEqual({s["codec_type"] for s in info["streams"]}, {"video", "audio"})
            self.assertEqual(info["streams"][0]["width"], d.WIDTH)

    def test_local_api_plan_and_error(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from app.backend.routes import director as route
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            app = FastAPI()
            app.include_router(route.router)
            headers = {"x-gool-studio": "director"}
            with (patch.object(route, "ROOT", root),
                  patch.object(route.studio, "job", {"status": "idle", "log": [], "id": None}),
                  patch.object(route, "busy"),
                  patch.object(d, "plan", return_value=d.validate_plan(sample(), 10)),
                  patch.object(d, "render", side_effect=RuntimeError("test model missing")),
                  TestClient(app) as client):
                self.assertEqual(client.get("/director/status").status_code, 403)
                self.assertEqual(client.get("/director/status", headers={**headers, "Origin": "https://example.com"}).status_code, 403)
                response = client.post("/director/chat", headers=headers, json={"message": "Тема", "seconds": 10})
                self.assertEqual(response.status_code, 200, response.text)
                def wait(ident):
                    for _ in range(100):
                        s = client.get("/director/jobs/" + ident, headers=headers).json()
                        if s["status"] not in route.ACTIVE:
                            return s
                        time.sleep(.02)
                    self.fail("job stuck")
                planned = wait(response.json()["id"])
                self.assertEqual(planned["status"], "planned")
                response = client.post("/director/jobs/" + planned["id"] + "/render", headers=headers)
                failed = wait(response.json()["id"])
                self.assertEqual(failed["status"], "error")
                self.assertIn("test model missing", failed["error"])
                self.assertEqual(client.get("/director/jobs/" + failed["id"] + "/video").status_code, 404)
                self.assertEqual(wait(planned["id"])["status"], "planned")

    def test_screenshot_recovery_without_rewriting_other_plans(self):
        raw = sample()
        raw["title"] = "Russian title"
        message = "Звёзды с Сергеем. Сергей идёт к ёлке. Валера достаёт из коробки мандарин."
        for shot, line in zip(raw["scenes"], ("Всем привет! До Нового года осталось совсем немного!",
                                             "Серёга, а подарки уже можно открывать?")):
            shot.update(text=line, frame="English visual composition, starting pose, full-body when walking",
                        action="English visible character movement", camera="English cinematic camera movement")
        with self.assertRaises(ValueError):
            d.validate_plan(raw, 10)
        fixed = d.validate_plan(d.repair_pilot(raw, message), 10)
        self.assertIn("walks", fixed["scenes"][0]["action"])
        self.assertIn("mandarin", fixed["scenes"][1]["action"])
        self.assertEqual(fixed["scenes"][1]["text"], raw["scenes"][1]["text"])
        self.assertEqual(d.repair_pilot(raw, "Другой выпуск"), raw)
        for key in ("frame", "action", "camera"):
            bad = sample()
            bad["scenes"][0][key] = raw["scenes"][0][key]
            with self.assertRaises(ValueError):
                d.validate_plan(bad, 10)

    def test_retry_schema(self):
        bad = sample()
        bad["scenes"][0]["camera"] = "English cinematic camera movement"
        queue = [bad, sample()]
        def http(port, path, body=None, timeout=30):
            if path == "/api/tags":
                return {"models": [{"name": d.MODEL}]}
            self.assertEqual(body["format"]["type"], "object")
            self.assertNotIn("English cinematic camera movement", body["system"])
            return {"response": json.dumps(queue.pop(0))}
        d.plan("Тема", 10, http=http)
        self.assertFalse(queue)
