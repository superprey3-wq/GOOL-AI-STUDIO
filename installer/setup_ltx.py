"""Opt-in LTX baseline setup; does not modify the working ComfyUI environment."""
from pathlib import Path
import shutil
import os

ROOT = Path(__file__).resolve().parents[1]
QUANT = "Winnougan/ltx-2.5-w4a8-convrot-int4-convrot-Winnougan-Blessing"
OFFICIAL = "Lightricks/LTX-2.5"
FILES = [
    (QUANT, "diffusion_models/ltx-2.5-22b-distilled-transformer-w4a8_convrot.safetensors"),
    (QUANT, "text_encoders/gemma4-12b-with-proj-ltx-2.5-w4a8_convrot.safetensors"),
    (OFFICIAL, "vae/ltx-2.5-video-vae-bf16.safetensors"),
    (OFFICIAL, "latent_upscale_models/ltx-2.5-latent-spatial-upscaler-x2-bf16-1.0.safetensors"),
]
def main():
    from huggingface_hub import hf_hub_download, hf_hub_url, get_hf_file_metadata
    comfy = next((p for p in (ROOT / "app/runtime/comfyui", ROOT / "ComfyUI", Path.home() / "ComfyUI") if (p / "main.py").is_file()), None)
    if comfy is None:
        raise RuntimeError("Existing ComfyUI not found")
    dest = comfy / "models"
    pending = []
    for repo, name in FILES:
        meta = get_hf_file_metadata(hf_hub_url(repo, name))
        if meta.size is None or not meta.commit_hash:
            raise RuntimeError("Cannot verify remote file: " + name)
        target = dest / name
        if target.is_file() and target.stat().st_size == meta.size:
            print("Already present:", name, flush=True)
        else:
            pending.append((repo, name, meta.size, meta.commit_hash))
    total = sum(x[2] for x in pending)
    print(f"Download: {total / 1e9:.2f} GB", flush=True)
    if shutil.disk_usage(comfy).free < total + 5 * 1024**3:
        raise RuntimeError("Insufficient disk space (including 5 GiB reserve)")
    if pending and input("Download these files? [y/N] ").strip().lower() != "y":
        return
    for repo, name, size, revision in pending:
        print("Downloading:", name, flush=True)
        path = Path(hf_hub_download(repo, name, revision=revision, local_dir=str(dest)))
        if path.stat().st_size != size:
            raise RuntimeError("Incomplete download: " + name)
    print("LTX baseline weights ready. ComfyUI compatibility and inference still need verification.")
if __name__ == "__main__":
    main()
