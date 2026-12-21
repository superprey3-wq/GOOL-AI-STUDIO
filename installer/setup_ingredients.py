"""Explicit opt-in download of the single LTX Ingredients adapter."""
from pathlib import Path
import shutil
from gool.continuity import INGREDIENTS_FILE, INGREDIENTS_REPO


def main():
    from huggingface_hub import hf_hub_download, hf_hub_url, get_hf_file_metadata
    root = Path(__file__).resolve().parents[1]
    comfy = root / "app/runtime/comfyui"
    if not (comfy / "main.py").is_file():
        raise RuntimeError("ComfyUI not installed")
    dest = comfy / "models/loras"
    meta = get_hf_file_metadata(hf_hub_url(INGREDIENTS_REPO, INGREDIENTS_FILE))
    if not meta.size or not meta.commit_hash:
        raise RuntimeError("Cannot verify weights metadata")
    path = dest / INGREDIENTS_FILE
    if path.is_file() and path.stat().st_size == meta.size:
        print("Already installed:", path)
        return
    if shutil.disk_usage(comfy).free < meta.size + 5 * 1024**3:
        raise RuntimeError("Insufficient disk space (5 GiB reserve)")
    print(f"Download one adapter: {meta.size / 1e9:.2f} GB from {INGREDIENTS_REPO}")
    print("Read/accept model license and authenticate to Hugging Face if prompted.")
    if input("Download? [y/N] ").strip().lower() != "y":
        return
    dest.mkdir(parents=True, exist_ok=True)
    file = Path(hf_hub_download(INGREDIENTS_REPO, INGREDIENTS_FILE, revision=meta.commit_hash, local_dir=str(dest)))
    if file.stat().st_size != meta.size:
        raise RuntimeError("Incomplete adapter")
    print("Adapter installed. Compatibility with local W4A8 and CUDA is not yet verified.")


if __name__ == "__main__":
    main()
