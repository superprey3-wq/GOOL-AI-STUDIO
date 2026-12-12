"""Presenter scene animation using the existing Wan cartoon pipeline."""
import json
import os
import subprocess
import sys
import wave
import math
from PIL import Image, ImageOps

def render(root, portrait, audio, out, day):
    with wave.open(str(audio), "rb") as wav:
        seconds = wav.getnframes() / wav.getframerate()
    if not 0 < seconds <= 30:
        raise RuntimeError("First scene animation test supports up to 30 seconds")
    count = math.ceil(seconds / 4)
    actions = [
        "The human cartoon host speaks naturally, raises one hand in a welcoming gesture, smiles, owl turns its head. Fireplace flames flicker, candlelight dances, snow falls outside.",
        "The host turns toward the snowy owl and gestures toward it, owl blinks and tilts its head, host looks back toward camera. Magical particles drift, fireplace flickers.",
        "The host gestures toward the magical calendar, then smiles toward camera, owl briefly opens its wings, warm fireplace flickers and snow falls.",
    ]
    scenes = [{"prompt": actions[i % len(actions)], "continue": i > 0} for i in range(count)]
    story = {"characters": {}, "consistency": "schnell", "aspect_ratio": "16:9", "style": "High quality stylized 3D animated cartoon, preserve exact human host face, brown hair, reddish beard, blue eyes, winter wizard robe, snowy owl and original magical Christmas studio. Natural coherent body motion, stable camera, no extra limbs, no new characters.", "scenes": scenes}
    for folder in ("audio", "keyframes", "clips", "smooth"):
        (out / folder).mkdir(exist_ok=True)
    (out / "story.json").write_text(json.dumps(story, ensure_ascii=False), encoding="utf-8")
    (out / "audio/durations.json").write_text(json.dumps([seconds/count]*count))
    Image.open(portrait).convert("RGB").save(out / "keyframes/01.png")
    ffmpeg = root / "app/runtime/ffmpeg/ffmpeg.exe"
    env = dict(os.environ)
    env["PATH"] = str(ffmpeg.parent) + os.pathsep + env.get("PATH", "")
    with (out / "animation.log").open("wb") as log:
        result = subprocess.run([sys.executable, str(root / "scripts/render_story.py"), str(out / "story.json"), "--out", str(out), "--stage", "clips"], cwd=str(root), env=env, stdout=log, stderr=subprocess.STDOUT, timeout=7200)
    if result.returncode:
        raise RuntimeError((out / "animation.log").read_bytes()[-8000:].decode("utf-8", errors="replace"))
    # Normalize each shot to its allotted duration before joining.
    segments = []
    with (out / "montage.log").open("wb") as log:
        for i in range(1, count+1):
            segment = out / f"segment_{i:02d}.mp4"
            subprocess.run([str(ffmpeg), "-y", "-i", str(out / "clips" / f"{i:02d}.mp4"), "-vf", "scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=24,tpad=stop_mode=clone:stop_duration=4", "-t", str(seconds/count), "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(segment)], check=True, stdout=log, stderr=subprocess.STDOUT, timeout=300)
            segments.append(segment)
        manifest = out / "concat.txt"
        manifest.write_text("".join("file '"+p.name+"'\n" for p in segments), encoding="utf-8")
        temp = out / "final.tmp.mp4"
        subprocess.run([str(ffmpeg), "-y", "-f", "concat", "-safe", "0", "-i", str(manifest), "-i", str(audio), "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-shortest", "-movflags", "+faststart", str(temp)], check=True, stdout=log, stderr=subprocess.STDOUT, timeout=300)
        temp.replace(out / "final.mp4")
