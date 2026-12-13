from pathlib import Path
import json
import shutil
import urllib.request
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
COMFY = ROOT / "app/runtime/comfyui"
URL = "https://raw.githubusercontent.com/reventadirecta/LTX-2.5-I2V-8GB-VRAM/main/workflows/LTX_2.5_I2V_8GB_VRAM_BASELINE.json"
def main():
    from setup_ltx import FILES
    for _, name in FILES:
        if not (COMFY / "models" / name).is_file():
            raise RuntimeError("Run setup-ltx.bat first: " + name)
    help_text = subprocess.check_output([sys.executable, str(COMFY / "main.py"), "--help"], cwd=COMFY, text=True, errors="replace")
    for flag in ("--enable-manager", "--enable-dynamic-vram", "--bf16-vae"):
        if flag not in help_text:
            raise RuntimeError("ComfyUI update required; missing " + flag)
    with urllib.request.urlopen(URL, timeout=60) as response:
        workflow = json.load(response)
    portrait = ROOT / "assets/presenter/portrait.png"
    if not portrait.is_file():
        raise RuntimeError("Upload approved presenter portrait in GOOL first")
    (COMFY / "input").mkdir(exist_ok=True)
    shutil.copyfile(portrait, COMFY / "input/gool_ltx_presenter.png")
    for node in workflow["nodes"]:
        if node["type"] == "LoadImage":
            node["widgets_values"][0] = "gool_ltx_presenter.png"
            node.get("widgets_values_named", {})["image"] = "gool_ltx_presenter.png"
        if node["id"] == 398:
            prompt = "Preserve the exact stylized cartoon host and snowy owl. The host smiles and raises one hand naturally, the owl blinks and tilts its head, fireplace flickers, fixed camera. No morphing, no extra limbs."
            node["widgets_values"][0] = prompt
            node.get("widgets_values_named", {})["value"] = prompt
    dest = ROOT / "LTX-presenter-test.json"
    dest.write_text(json.dumps(workflow, ensure_ascii=False), encoding="utf-8")
    print("Import this workflow in ComfyUI and Queue:", dest, flush=True)
    print("Baseline is silent I2V, not audio-driven lip sync.", flush=True)
if __name__ == "__main__":
    main()
