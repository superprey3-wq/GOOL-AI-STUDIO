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
        self.run_pipeline(True)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg needed")
    def test_direct_ltx_without_kontext(self):
        self.run_pipeline(False)

    def test_approved_board_skips_flux(self):
        self.run_pipeline(True, approved=True)

    def run_pipeline(self, with_flux, approved=False):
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
            for key, color in (("sergey", "green"), ("valera", "blue")):
                d.save_image(root, key, png(color))
            if with_flux:
                for name in d.FLUX_FILES:
                    path = comfy / "models" / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.touch()
            else:
                for shot in episode["scenes"]:
                    self.assertEqual(d.direct_frame(root, shot).name, "studio.png")
                    shot["frame"] = "One host beside the tree"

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
                frames = [d.assets(root) / (key + ".png") for key in ("valera", "sergey")] if approved else None
                d.render(root, episode, out, lambda *x: events.append(x), frames=frames)
            if approved:
                for i, frame in enumerate(frames, 1):
                    self.assertEqual(frame.read_bytes(), (out / f"{i:02}-frame.png").read_bytes())
            self.assertEqual(stages, ["qwen"] + (["flux", "flux"] if with_flux and not approved else []) + ["ltx", "ltx"])
            if not with_flux:
                for i, key in enumerate(("sergey", "valera"), 1):
                    self.assertEqual((out / f"{i:02}-frame.png").read_bytes(),
                                     (d.assets(root) / (key + ".png")).read_bytes())
                    self.assertIn("One host beside the tree", graphs[i-1][1]["398:376"]["inputs"]["value"])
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
                # A stale UI asking for storyboard still gets a usable plan on
                # a clean machine, even without any voice or FLUX models.
                with patch.object(d, "storyboard") as storyboard:
                    response = client.post("/director/chat", headers=headers, json={"message": "Тема", "seconds": 10, "storyboard": True})
                    fallback = wait(response.json()["id"])
                    self.assertEqual(fallback["status"], "planned")
                    self.assertNotIn("frames", fallback)
                    storyboard.assert_not_called()
                def auto_board(root, plan, out, indices, update, publish, redraw):
                    self.assertEqual(indices, [1, 2])
                    for i in indices:
                        (out / f"board-{i:02}.png").write_bytes(png("blue"))
                        publish(i)
                d.save_image(root, "studio", png("green"))
                with (patch.object(d, "board_mode", return_value="Schnell"),
                      patch.object(d, "storyboard", side_effect=auto_board)):
                    response = client.post("/director/chat", headers=headers, json={"message": "Сценарий", "seconds": 10, "storyboard": True})
                    board_only = wait(response.json()["id"])
                    self.assertEqual(board_only["status"], "planned")
                    self.assertEqual(board_only["frames"], [board_only["id"]] * 2)
                # Reach the real missing-LTX-template check on disk, without
                # model traffic or actual weight files.
                for key in ("sergey", "valera"):
                    wav, transcript = d.voice_paths(root, key)
                    wav.parent.mkdir(parents=True, exist_ok=True)
                    wav.write_bytes(b"synthetic ready marker")
                    transcript.write_text("Test", encoding="utf-8")
                comfy = root / "app/runtime/comfyui"
                for path in (comfy / "main.py", *(comfy / "models" / name for _, name in d.FILES)):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.touch()
                with patch.object(d, "storyboard") as storyboard:
                    response = client.post("/director/chat", headers=headers, json={"message": "Сценарий", "seconds": 10, "render": True})
                    missing = wait(response.json()["id"])
                    self.assertEqual(missing["status"], "error")
                    self.assertIn("LTX-presenter-api.json", missing["error"])
                    self.assertIsNotNone(missing["plan"])
                    storyboard.assert_not_called()
                with patch.object(d, "preflight") as preflight:
                    def ordered_board(*args):
                        preflight.assert_called_once()
                        return auto_board(*args)
                    with patch.object(d, "storyboard", side_effect=ordered_board):
                        response = client.post("/director/chat", headers=headers, json={"message": "Сценарий", "seconds": 10, "render": True})
                        auto = wait(response.json()["id"])
                        self.assertEqual(auto["frames"], [auto["id"]] * 2)
                        self.assertTrue(all(f.exists() for f in d.render.call_args.kwargs["frames"]))
                response = client.post("/director/jobs/" + planned["id"] + "/render", headers=headers)
                failed = wait(response.json()["id"])
                self.assertEqual(failed["status"], "error")
                self.assertIn("LTX-presenter-api.json", failed["error"])
                self.assertIn("test model missing", auto["error"])
                self.assertEqual(client.get("/director/jobs/" + failed["id"] + "/video").status_code, 404)
                self.assertEqual(wait(planned["id"])["status"], "planned")

                def upload(ident, index, color):
                    result = client.post("/director/jobs/" + ident + "/frames/" + str(index),
                                         headers={**headers, "Content-Type": "application/octet-stream"},
                                         content=png(color))
                    return wait(result.json()["id"])
                first = upload(planned["id"], 1, "red")
                self.assertEqual(client.post("/director/jobs/" + first["id"] + "/render", headers=headers).status_code, 409)
                second = upload(first["id"], 2, "blue")
                self.assertEqual(second["frames"], [first["id"], second["id"]])
                self.assertEqual(client.get("/director/jobs/" + first["id"] + "/frames/1").status_code, 200)
                def generate(root, plan, out, indices, update, publish, redraw):
                    self.assertEqual(indices, [2])
                    self.assertTrue(redraw)
                    publish(2)
                with patch.object(d, "storyboard", side_effect=generate):
                    result = client.post("/director/jobs/" + second["id"] + "/board?index=2&redraw=true", headers=headers)
                    revised = wait(result.json()["id"])
                    self.assertEqual(revised["frames"], [first["id"], revised["id"]])
                    self.assertEqual(revised["status"], "planned")

    def test_schnell_storyboard(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            comfy = root / "app/runtime/comfyui"
            self.assertIsNone(d.board_mode(root))
            for name in ("diffusion_models/flux1-schnell-Q4_K_S.gguf", *d.FLUX_FILES[1:]):
                path = comfy / "models" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            self.assertEqual(d.board_mode(root), "Schnell")
            shutil.copytree(ROOT / "app/workflows", root / "app/workflows")
            d.save_image(root, "studio", png("red"))
            (comfy / "output").mkdir()
            (comfy / "output/test.png").write_bytes(png("blue"))
            published = []
            with (patch.object(d, "comfy_session", return_value=nullcontext()), patch.object(d, "free"),
                  patch.object(d, "submit", return_value={"filename": "test.png"}) as submit):
                d.storyboard(root, sample(), root, [1, 2], lambda *args: None, published.append, True)
            self.assertEqual(published, [1, 2])
            self.assertTrue((root / "board-02.png").is_file())
            self.assertFalse(list((comfy / "input").iterdir()))
            graph = submit.call_args.args[0]
            self.assertEqual(graph["latent"]["class_type"], "VAEEncode")
            self.assertEqual(graph["sampler"]["inputs"]["denoise"], .88)
            self.assertIn("near the tree", graph["positive"]["inputs"]["text"])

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

    def test_preflight_requires_ltx_but_not_flux(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            comfy = root / "app/runtime/comfyui"
            comfy.mkdir(parents=True)
            (comfy / "main.py").touch()
            d.save_image(root, "studio", png("red"))
            for key in d.CAST:
                audio, text = d.voice_paths(root, key)
                audio.parent.mkdir(parents=True, exist_ok=True)
                wav(audio)
                text.write_text("test")
            episode = d.validate_plan(sample(), 10)
            with self.assertRaisesRegex(RuntimeError, "ltx-2.5"):
                d.preflight(root, episode)
            for _, name in d.FILES:
                path = comfy / "models" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            with self.assertRaisesRegex(RuntimeError, "LTX-presenter-api.json"):
                d.preflight(root, episode)
