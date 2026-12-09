"""GOOL offline dialogue renderer (Silero CIS base on CPU).

Run from repo root with the engine Python. No model is downloaded by this
module. Only load a trusted, locally installed official model package.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from array import array

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from gool.compile_episode import compile_episode, read_json

RATE = 24000
# Draft casting; actual timbre and accent must be approved by listening.
VOICES = {
    "kane": "ru_alexandr", "ellis": "ru_karina", "max": "ru_igor",
    "leon": "ru_marat", "alisa": "ru_zara", "oliver": "ru_dmitriy",
    "nika": "ru_albina", "narrator": "ru_eduard", "radio": "ru_roman",
}
MODEL_NAME = "v5_cis_base.pt"
MODEL_URL = "https://models.silero.ai/models/tts/ru/v5_cis_base.pt"
MODEL_LICENSE = "https://github.com/snakers4/silero-models/blob/master/LICENSE_CIS"


def wav_bytes(path):
    with wave.open(str(path), "rb") as src:
        if (src.getnchannels(), src.getsampwidth(), src.getframerate()) != (1, 2, RATE):
            raise ValueError(f"{path}: expected mono PCM16 at {RATE} Hz")
        data = src.readframes(src.getnframes())
    if not data:
        raise ValueError(f"{path}: empty WAV")
    return data


def write_wav(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".wav", delete=False) as f:
        tmp = Path(f.name)
    try:
        with wave.open(str(tmp), "wb") as out:
            out.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            out.writeframes(data)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def silence(seconds):
    return b"\x00\x00" * round(RATE * seconds)


def seconds(data):
    return len(data) / (RATE * 2)


def word_times(text, start, duration):
    """Approximate timing within each actual utterance, not ASR alignment."""
    words = text.split()
    weights = [max(1, len(re.sub(r"\W", "", word))) for word in words]
    result = []
    pos = start
    for word, weight in zip(words, weights):
        end = pos + duration * weight / sum(weights)
        result.append({"word": word, "start": round(pos, 4), "end": round(end, 4)})
        pos = end
    return result


class Silero:
    def __init__(self, path, voices):
        import torch
        if not Path(path).is_file():
            raise FileNotFoundError(f"Install the trusted official model first: {MODEL_URL}")
        torch.set_num_threads(min(6, torch.get_num_threads()))
        self.model = torch.package.PackageImporter(str(path)).load_pickle("tts_models", "model")
        self.model.to(torch.device("cpu"))
        missing = set(voices.values()) - set(self.model.speakers)
        if missing:
            raise ValueError(f"Unavailable Silero speakers: {sorted(missing)}")
        self.voices = voices

    def speak(self, voice, text):
        tensor = self.model.apply_tts(text=text, speaker=self.voices[voice], sample_rate=RATE)
        values = tensor.detach().cpu().reshape(-1).tolist()
        samples = array("h", (round(max(-1., min(1., v)) * 32767) for v in values))
        if sys.byteorder != "little":
            samples.byteswap()
        if not samples:
            raise ValueError("TTS returned empty audio")
        return samples.tobytes()


def shared_signal(canon, synth, root=ROOT):
    """One persistent asset for both episodes. Existing valid recording is never replaced."""
    asset = canon["shared_assets"]["signal_001"]
    path = (root / asset["file"]).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("Shared asset path outside project")
    if path.exists():
        return wav_bytes(path)
    raw = synth.speak("radio", asset["text"])
    with tempfile.TemporaryDirectory() as td:
        src, dst = Path(td) / "raw.wav", Path(td) / "radio.wav"
        write_wav(src, raw)
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-v", "error", "-i", str(src),
                        "-af", "highpass=f=350,lowpass=f=3000,acrusher=bits=8:mix=0.35",
                        "-ar", str(RATE), "-ac", "1", "-c:a", "pcm_s16le", str(dst)],
                       check=True)
        data = wav_bytes(dst)
    # Exclusive publication avoids replacing a concurrently generated signal.
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as td:
        tmp = Path(td) / "signal.wav"
        write_wav(tmp, data)
        try:
            import os
            os.link(tmp, path)
        except FileExistsError:
            pass
    return wav_bytes(path)


def srt_timestamp(ms):
    hours, remainder = divmod(ms, 3600000)
    minutes, remainder = divmod(remainder, 60000)
    seconds, millis = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def build_srt(cues):
    blocks = []
    for index, (start, end, text) in enumerate(cues, 1):
        a, b = round(start * 1000), round(end * 1000)
        if b <= a:
            raise ValueError("Invalid subtitle duration")
        clean = " ".join(text.split())
        blocks.append(f"{index}\n{srt_timestamp(a)} --> {srt_timestamp(b)}\n{clean}\n")
    return "\n".join(blocks)


def render_audio(canon, episode, synth, out, root=ROOT):
    story, manifest = compile_episode(canon, episode)
    out = Path(out)
    audio = out / "audio"
    audio.mkdir(parents=True, exist_ok=True)
    durs, all_words, cues = [], [], []
    elapsed_bytes = 0
    for scene, record in zip(story["scenes"], manifest["scenes"]):
        data, words, captions = bytearray(), [], []
        for line in record["lines"]:
            if data:
                data.extend(silence(.18))
            if "asset" in line:
                if line["asset"] != "signal_001":
                    raise ValueError("Unsupported shared asset: " + line["asset"])
                data.extend(shared_signal(canon, synth, root))
                # Hidden clue: deliberately no subtitles for the radio.
            elif line["text"].strip():
                utterance = synth.speak(line["voice"], line["text"])
                words.extend(word_times(line["text"], seconds(data), seconds(utterance)))
                captions.append(line["text"])
                start = (elapsed_bytes + len(data)) / (RATE * 2)
                cues.append((start, start + seconds(utterance), line["text"]))
                data.extend(utterance)
            else:
                data.extend(silence(1.0))
        if len(data) < RATE * 2:
            data.extend(silence(1.0 - seconds(data)))
        if record.get("end") == "cut_to_black_before_recording":
            data.extend(silence(1.0))
        scene["narration"] = " ".join(captions)
        durs.append(round(seconds(data), 3))
        all_words.append(words)
        elapsed_bytes += len(data)
        write_wav(audio / f"{record['scene']:02d}.wav", data)
    # Allocate short visual pauses to reach the requested duration without cutting speech.
    target = episode.get("target_seconds")
    if target:
        missing = target - sum(durs) - .35 * len(durs)
        if missing > 0:
            for i in range(len(durs)):
                remaining = len(durs) - i
                extra = min(missing / remaining, max(0., 4.25 - durs[i]))
                if extra <= 0:
                    continue
                path = audio / f"{i+1:02d}.wav"
                write_wav(path, wav_bytes(path) + silence(extra))
                durs[i] = round(durs[i] + extra, 3)
                missing -= extra
            # Rebuild subtitle offsets after inserting pauses.
            cues = []
            offset = 0.
            for duration, words in zip(durs, all_words):
                if words:
                    cues.append((offset + words[0]["start"], offset + words[-1]["end"],
                                 " ".join(w["word"] for w in words)))
                offset += duration + .35
    (audio / "durations.json").write_text(json.dumps(durs), encoding="utf-8")
    (audio / "words.json").write_text(json.dumps(all_words, ensure_ascii=False), encoding="utf-8")
    (audio / "dialogue.srt").write_text(build_srt(cues), encoding="utf-8")
    story["title"] = episode["title"]
    story["voice"] = "external_ru"
    story["gool_audio"] = True
    story["gool_end_black"] = manifest["scenes"][-1].get("end") == "cut_to_black_before_recording"
    path = out / "story.json"
    path.write_text(json.dumps(story, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("episode", type=Path)
    parser.add_argument("--model", type=Path, default=ROOT / "app/runtime/models" / MODEL_NAME)
    parser.add_argument("--out", type=Path, required=True, help="New output directory")
    parser.add_argument("--render", action="store_true", help="Run upstream video stages after audio")
    args = parser.parse_args()
    if args.out.exists() and any(args.out.iterdir()):
        parser.error("Use a new empty --out directory; existing render is not overwritten.")
    canon = read_json(ROOT / "gool/canon.json")
    episode = read_json(args.episode)
    compile_episode(canon, episode)
    synth = Silero(args.model, VOICES)
    path = render_audio(canon, episode, synth, args.out)
    print(f"Russian dialogue prepared: {path}", flush=True)
    if args.render:
        del synth
        import gc
        gc.collect()
        for stage in ("refs", "keyframes", "clips", "smooth", "music", "edit"):
            subprocess.run([sys.executable, str(ROOT / "scripts/render_story.py"), str(path.resolve()),
                            "--out", str(args.out.resolve()), "--stage", stage], cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
