"""Regression check against the upstream pinned workflow, no weights or GPU."""
import json
from pathlib import Path
import tempfile
import unittest

from .ltx_baseline import silent_workflow, load_workflow, validate_manifest, LOADERS
from .prepare_ltx_test import prepare, validate_runtime
from .setup_ltx import FILES

class BaselineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.dumps(load_workflow())

    def setUp(self):
        self.workflow = json.loads(self.raw)
        self.group, self.graph = silent_workflow(self.workflow)

    def test_all_five_real_model_dependencies(self):
        validate_manifest(self.group, self.graph, FILES)
        old_manifest = [(repo, name) for repo, name in FILES if "audio-vae" not in name]
        with self.assertRaisesRegex(RuntimeError, "Missing:.*audio-vae"):
            validate_manifest(self.group, self.graph, old_manifest)
        self.assertNotIn("TextGenerateLTX2Prompt", {node["type"] for node in self.graph["nodes"]})
        self.assertNotIn("LTXVAudioVAEDecode", {node["type"] for node in self.graph["nodes"]})

    def test_prepare_preserves_portrait_and_voice(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            assets = root / "assets/presenter"
            assets.mkdir(parents=True)
            (assets / "portrait.png").write_bytes(b"synthetic portrait")
            (assets / "voice.wav").write_bytes(b"synthetic voice")
            comfy = root / "ComfyUI"
            comfy.mkdir()
            result = json.loads(prepare(self.workflow, self.group, comfy, root).read_text(encoding="utf-8"))
            self.assertEqual(next(n for n in result["nodes"] if n["type"] == "LoadImage")["widgets_values"][0],
                             "gool_ltx_presenter.png")
            self.assertEqual((comfy / "input/gool_ltx_presenter.png").read_bytes(), b"synthetic portrait")
            self.assertEqual((assets / "portrait.png").read_bytes(), b"synthetic portrait")
            self.assertEqual((assets / "voice.wav").read_bytes(), b"synthetic voice")

    def test_runtime_missing_node_or_model_stops_before_import(self):
        info = {node["type"]: {} for node in self.graph["nodes"]}
        info.update(SaveVideo={}, LoadImage={}, ResolutionSelector={})
        for loader, directory in LOADERS.items():
            field = next(i["name"] for n in self.graph["nodes"] if n["type"] == loader for i in n["inputs"])
            names = [name.split("/", 1)[1] for _, name in FILES if name.startswith(directory + "/")]
            info[loader] = {"input": {"required": {field: ["COMBO", {"options": names}]}}}
        validate_runtime(info, self.graph, require_models=True)
        info["VAELoader"]["input"]["required"]["vae_name"][1]["options"].remove("ltx-2.5-audio-vae-bf16.safetensors")
        validate_runtime(info, self.graph, require_models=False)
        with self.assertRaisesRegex(RuntimeError, "audio-vae"):
            validate_runtime(info, self.graph, require_models=True)
        del info["LTXVEmptyLatentAudio"]
        with self.assertRaisesRegex(RuntimeError, "LTXVEmptyLatentAudio"):
            validate_runtime(info, self.graph, require_models=False)
