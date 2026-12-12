"""Local virtual presenter assets and optional Qwen3-TTS voice cloning."""
import argparse
from pathlib import Path
import json
ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets" / "presenter"
MODES = ("horoscope", "birthday", "advertisement", "holiday", "custom")
PROFILE = {"name": "Сергей", "show": "Звёзды с Сергеем",
           "tone": "Добрый житейский юмор без оскорблений",
           "outro": "Звёзды подсказывают, а счастье создаём сами. Обнял, до завтра!",
           "modes": MODES}

def status():
    return {**PROFILE, "portrait_ready": (ASSETS / "portrait.png").is_file(),
            "voice_ready": (ASSETS / "voice.wav").is_file() and (ASSETS / "voice.txt").is_file()}

def prepare_speech(text):
    """Apply optional local pronunciation overrides without changing the script."""
    import re
    dictionary = ASSETS / "pronunciation.json"
    if dictionary.is_file():
        entries = json.loads(dictionary.read_text(encoding="utf-8-sig"))
        if not isinstance(entries, dict):
            raise ValueError("pronunciation.json must contain a word-to-pronunciation object")
        for word, spoken in sorted(entries.items(), key=lambda item: -len(item[0])):
            if word and isinstance(spoken, str):
                text = re.sub(r"(?<!\w)" + re.escape(word) + r"(?!\w)", lambda _: spoken, text, flags=re.IGNORECASE)
    return text

def speak(text, output):
    if not text.strip():
        raise ValueError("Empty script")
    if not status()["voice_ready"]:
        raise ValueError("Provide local voice.wav and exact transcript voice.txt")
    import torch
    import soundfile as sf
    from qwen_tts import Qwen3TTSModel
    model = Qwen3TTSModel.from_pretrained(
        str(ROOT / "app/runtime/presenter/models/qwen"),
        device_map="cuda:0" if torch.cuda.is_available() else "cpu",
        dtype=torch.bfloat16 if torch.cuda.is_available() and torch.cuda.is_bf16_supported() else torch.float32,
        attn_implementation="sdpa")
    audio, sample_rate = sf.read(str(ASSETS / "voice.wav"), dtype="float32")
    if audio.ndim == 2:
        audio = audio.mean(axis=1)
    wavs, sr = model.generate_voice_clone(
        text=prepare_speech(text), language="Russian", ref_audio=(audio, sample_rate),
        ref_text=(ASSETS / "voice.txt").read_text(encoding="utf-8").strip())
    output = Path(output)
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output), wavs[0], sr)

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--script", type=Path)
    p.add_argument("--output", type=Path)
    a = p.parse_args()
    if a.script and a.output:
        speak(a.script.read_text(encoding="utf-8"), a.output)
    elif a.script or a.output:
        p.error("Both --script and --output are required")
    else:
        print(json.dumps(status(), ensure_ascii=False))
