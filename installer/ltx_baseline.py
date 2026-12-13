"""Shared setup and graph preflight for the opt-in silent LTX baseline."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
FLAGS = ("--enable-manager", "--enable-dynamic-vram", "--bf16-vae")
REVISION = "ab9b61ef01af3c5f43d8b530ded87a66337c5afe"
URL = (
    "https://raw.githubusercontent.com/reventadirecta/LTX-2.5-I2V-8GB-VRAM/"
    f"{REVISION}/workflows/LTX_2.5_I2V_8GB_VRAM_BASELINE.json"
)
DIGEST = "74509a8675275143bd3fb0f5dd4f663ca2ce9fedfd98e01fbeccfb18a757d1f1"
LOADERS = {
    "UNETLoader": "diffusion_models",
    "CLIPLoader": "text_encoders",
    "VAELoader": "vae",
    "LatentUpscaleModelLoader": "latent_upscale_models",
}

def comfy_root():
    override = os.environ.get("GOOL_LTX_COMFYUI")
    if override:
        candidates = [Path(override).expanduser().resolve()]
    else:
        candidates = [ROOT / "app/runtime/comfyui", ROOT / "ComfyUI", Path.home() / "ComfyUI"]
    for path in candidates:
        if (path / "main.py").is_file():
            return path
    raise RuntimeError("Existing ComfyUI not found. Set GOOL_LTX_COMFYUI to its folder.")

def check_flags(comfy):
    result = subprocess.run(
        [sys.executable, str(comfy / "main.py"), "--help"], cwd=comfy,
        capture_output=True, text=True, errors="replace", timeout=60, check=True,
    )
    missing = [flag for flag in FLAGS if flag not in result.stdout]
    if missing:
        raise RuntimeError("Existing ComfyUI is not compatible (upstream used 0.34.3); missing " + ", ".join(missing))

def load_workflow():
    with urlopen(URL, timeout=30) as response:
        raw = response.read(1024 * 1024)
    if sha256(raw).hexdigest() != DIGEST:
        raise RuntimeError("The pinned LTX workflow did not match its expected SHA-256.")
    return json.loads(raw)

def silent_workflow(workflow):
    """Remove disconnected audio decode and bypass the optional enhancer completely.

    A false switch may skip execution but still validate both branches.
    Keep the audio VAE loader: both video samplers still need an audio latent.
    """
    group = next(n for n in workflow["nodes"] if n["id"] == 398)
    graph = next(g for g in workflow["definitions"]["subgraphs"] if g["id"] == group["type"])
    nodes = {n["id"]: n for n in graph["nodes"]}
    links = {e["id"]: e for e in graph["links"]}
    assert group["widgets_values_named"]["value_1"] is False
    assert group["inputs"][-1]["name"] == graph["inputs"][-1]["name"] == "clip_name_1"
    assert graph["inputs"][-1]["linkIds"] == [782]
    assert links[721]["origin_id"] == 382 and links[721]["target_id"] == 364
    assert links[720]["origin_id"] == 376 and links[720]["target_id"] == 382
    links[721]["origin_id"] = 376
    nodes[376]["outputs"][0]["links"].append(721)
    removed = {358, 380, 381, 382, 393}
    graph["nodes"] = [n for n in graph["nodes"] if n["id"] not in removed]
    graph["links"] = [e for e in graph["links"] if e["origin_id"] not in removed and e["target_id"] not in removed]
    kept = {e["id"] for e in graph["links"]}
    for node in graph["nodes"]:
        for out in node.get("outputs", []):
            if out.get("links") is not None:
                out["links"] = [i for i in out["links"] if i in kept]
    graph["inputs"].pop()
    group["inputs"].pop()
    group["widgets_values"].pop()
    group["widgets_values_named"].pop("clip_name_1")
    group["properties"].get("ue_properties", {}).get("widget_ue_connectable", {}).pop("clip_name_1", None)
    # The upstream live-action negative prompt explicitly discourages cartoons.
    negative = "black frames, severe flicker, distorted anatomy, extra limbs, duplicate subjects, text, watermarks"
    nodes[373]["widgets_values"][0] = negative
    nodes[373]["widgets_values_named"]["text"] = negative
    return group, graph

def selected_weights(group, graph):
    """Trace saved video inputs back to model loader selections."""
    nodes = {n["id"]: n for n in graph["nodes"]}
    links = {e["id"]: e for e in graph["links"]}
    entry = graph["inputNode"]["id"]
    pending = [links[i]["origin_id"] for o in graph["outputs"] for i in o["linkIds"]]
    seen, selected = set(), set()
    while pending:
        node_id = pending.pop()
        if node_id == entry or node_id in seen:
            continue
        seen.add(node_id)
        node = nodes[node_id]
        location = LOADERS.get(node["type"])
        if location:
            link = links[node["inputs"][0]["link"]]
            if link["origin_id"] != entry:
                raise RuntimeError(f"Unmapped model selector: {node_id}")
            widget = graph["inputs"][link["origin_slot"]]["name"]
            value = group["widgets_values_named"][widget]
            if value != group["widgets_values"][link["origin_slot"] - 1]:
                raise RuntimeError(f"Inconsistent widget selection: {widget}")
            selected.add(f"{location}/{value}")
        pending.extend(links[i["link"]]["origin_id"] for i in node.get("inputs", []) if i.get("link") is not None)
    return selected

def validate_manifest(group, graph, files):
    selected = selected_weights(group, graph)
    paths = {name for _, name in files}
    if selected != paths:
        raise RuntimeError(f"LTX manifest mismatch. Missing: {sorted(selected - paths)}; extra: {sorted(paths - selected)}")
