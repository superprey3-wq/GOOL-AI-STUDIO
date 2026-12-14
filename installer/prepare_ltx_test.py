import argparse
import json
import shutil
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen
import webbrowser

try:
    from .ltx_baseline import ROOT, FLAGS, comfy_root, check_flags, load_workflow, silent_workflow, validate_manifest, LOADERS
    from .setup_ltx import FILES
except ImportError:
    from ltx_baseline import ROOT, FLAGS, comfy_root, check_flags, load_workflow, silent_workflow, validate_manifest, LOADERS
    from setup_ltx import FILES

HOST = "127.0.0.1"
PORT = 8189
BASE = f"http://{HOST}:{PORT}"

def prepare(workflow, group, comfy, root=ROOT):
    portrait = root / "assets/presenter/portrait.png"
    if not portrait.is_file():
        raise RuntimeError("Upload approved presenter portrait in GOOL first")
    (comfy / "input").mkdir(exist_ok=True)
    shutil.copyfile(portrait, comfy / "input/gool_ltx_presenter.png")
    for node in workflow["nodes"]:
        if node["type"] == "LoadImage":
            node["widgets_values"][0] = "gool_ltx_presenter.png"
            node["widgets_values_named"]["image"] = "gool_ltx_presenter.png"
    prompt = ("Preserve the exact stylized cartoon host and snowy owl. The host smiles and raises "
              "one hand naturally, the owl blinks and tilts its head, fireplace flickers, fixed camera. "
              "No morphing, no extra limbs.")
    group["widgets_values"][0] = prompt
    group["widgets_values_named"]["value"] = prompt
    dest = root / "LTX-presenter-test.json"
    dest.write_text(json.dumps(workflow, ensure_ascii=False), encoding="utf-8")
    return dest

def wait_ready(proc):
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"LTX ComfyUI exited with code {proc.returncode}.")
        try:
            with urlopen(f"{BASE}/object_info", timeout=4) as response:
                return json.load(response)
        except (URLError, TimeoutError):
            time.sleep(1)
    raise RuntimeError("LTX ComfyUI did not respond within 120 seconds.")

def validate_runtime(info, graph, require_models):
    excluded = {"MarkdownNote"}  # Frontend-only note.
    required = {n["type"] for n in graph["nodes"] if n["mode"] == 0} - excluded
    required.update(("SaveVideo", "LoadImage", "ResolutionSelector"))
    if missing := required - info.keys():
        raise RuntimeError("ComfyUI node(s) not registered: " + ", ".join(sorted(missing)))
    if not require_models:
        return
    for loader, directory in LOADERS.items():
        fields = info[loader]["input"]["required"]
        choices = fields[{"CLIPLoader": "clip_name", "UNETLoader": "unet_name",
                          "VAELoader": "vae_name", "LatentUpscaleModelLoader": "model_name"}[loader]]
        names = choices[0] if isinstance(choices[0], list) else choices[1].get("options", [])
        for _, name in FILES:
            if name.startswith(directory + "/") and name.split("/", 1)[1] not in names:
                raise RuntimeError(f"ComfyUI cannot see {name} in the {loader} menu.")

def patch_audio_vae(comfy):
    """Apply a narrowly scoped, reversible dtype fix to the installed audio VAE."""
    path = comfy / "comfy/ldm/lightricks/vae/audio_vae.py"
    source = path.read_text(encoding="utf-8")
    old = "latents = self.autoencoder.encode(mel_spec)"
    new = ("latents = self.autoencoder.encode(mel_spec.to("
           "dtype=next(self.autoencoder.encoder.parameters()).dtype))")
    if source.count(new) == 1 and old not in source:
        return
    if source.count(old) != 1 or new in source:
        raise RuntimeError("Audio VAE source differs from the expected version; no patch applied.")
    patched = source.replace(old, new, 1)
    compile(patched, str(path), "exec")
    backup = path.with_suffix(".py.gool-original")
    if backup.exists() and backup.read_text(encoding="utf-8") != source:
        raise RuntimeError("Existing Audio VAE backup differs; no patch applied.")
    if not backup.exists():
        backup.write_text(source, encoding="utf-8")
    temp = path.with_suffix(".py.gool-tmp")
    temp.write_text(patched, encoding="utf-8")
    temp.replace(path)
    print("Audio VAE dtype patch applied; original saved:", backup, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Check runtime without downloading weights or using the portrait.")
    parser.add_argument("--patch-audio", action="store_true", help="Apply the local Audio VAE dtype fix before launching.")
    args = parser.parse_args()
    comfy = comfy_root()
    check_flags(comfy)
    workflow = load_workflow()
    group, graph = silent_workflow(workflow)
    validate_manifest(group, graph, FILES)
    if not args.check:
        for _, name in FILES:
            if not (comfy / "models" / name).is_file():
                raise RuntimeError("Run setup-ltx.bat first: " + name)
    with socket.socket() as sock:
        try:
            sock.bind((HOST, PORT))
        except OSError as exc:
            raise RuntimeError(f"Port {PORT} is already in use. Close the prior LTX test.") from exc
    if args.patch_audio:
        patch_audio_vae(comfy)
    proc = subprocess.Popen([sys.executable, str(comfy / "main.py"), "--listen", HOST,
                             "--port", str(PORT), *FLAGS], cwd=comfy)
    try:
        validate_runtime(wait_ready(proc), graph, require_models=not args.check)
        if args.check:
            print("ComfyUI booted and registered the required nodes. No models were downloaded or run.")
            return
        dest = prepare(workflow, group, comfy)
        print("Import this workflow in ComfyUI and Queue:", dest, flush=True)
        print("Baseline is silent I2V, not audio-driven lip sync.", flush=True)
        webbrowser.open(BASE)
        proc.wait()
    except KeyboardInterrupt:
        pass
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

if __name__ == "__main__":
    main()
