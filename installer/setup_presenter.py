"""Download presenter weights on first launch, without changing existing Torch."""
import os
import sys
import subprocess
from pathlib import Path
import shutil
ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "app/runtime/presenter"
MODELS = BASE / "models"
def main():
    BASE.mkdir(parents=True, exist_ok=True)
    marker = BASE / "weights-v1.ready"
    if marker.exists():
        return
    if shutil.disk_usage(BASE).free < 20 * 1024**3:
        raise RuntimeError("Presenter setup requires 20 GB free disk space")
    os.environ.setdefault("HF_HOME", str(BASE / "hf_cache"))
    from huggingface_hub import snapshot_download
    for repo, name, patterns in [
        ("Qwen/Qwen3-TTS-12Hz-0.6B-Base", "qwen", None),
        ("Soul-AILab/SoulX-FlashHead-1_3B", "flashhead", ["Model_Lite/*", "VAE_LTX/*", "*.json"]),
        ("facebook/wav2vec2-base-960h", "wav2vec", ["*.json", "model.safetensors", "pytorch_model.bin"]),
        ("Systran/faster-whisper-base", "whisper", None),
    ]:
        print("[GOOL] Downloading " + repo, flush=True)
        snapshot_download(repo_id=repo, local_dir=str(MODELS / name), allow_patterns=patterns)
    marker.write_text("Downloaded weights; inference dependencies require separate setup.", encoding="utf-8")
    print("[GOOL] Presenter weights downloaded.", flush=True)
if __name__ == "__main__":
    main()
