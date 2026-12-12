"""Local presenter animation using the already installed Windows engine."""
import os
import subprocess
import sys
import wave
from pathlib import Path
from PIL import Image, ImageOps, ImageDraw, ImageFont

def render(root, portrait, audio, out, day):
    base = root / "app/runtime/presenter/animation"
    python = base / ".venv/Scripts/python.exe"
    bench = base / "scripts/bench.py"
    if not python.is_file() or not bench.is_file():
        raise RuntimeError("Animation environment is not installed")
    with wave.open(str(audio), "rb") as wav:
        seconds = wav.getnframes() / wav.getframerate()
    if not 0 < seconds <= 30:
        raise RuntimeError("First animation test supports up to 30 seconds of speech")
    im = Image.open(portrait).convert("RGB")
    # Fit the entire studio into the square model input without stretching.
    fitted = ImageOps.contain(im, (512, 512))
    w, h = (max(2, n // 2 * 2) for n in fitted.size)
    fitted = fitted.resize((w, h))
    x, y = (512-w)//2, (512-h)//2
    square = Image.new("RGB", (512, 512), "#171221")
    square.paste(fitted, (x, y))
    square.save(out / "animation_input.png")
    ffmpeg = root / "app/runtime/ffmpeg/ffmpeg.exe"
    env = dict(os.environ)
    env["PATH"] = str(ffmpeg.parent) + os.pathsep + env.get("PATH", "")
    env["AVATAR_KEEP_GPU_HOT"] = "0"
    env["AVATAR_STEPS"] = "2"
    env["AVATAR_COMPILE"] = "0"
    raw = out / "animated.mp4"
    with (out / "animation.log").open("wb") as log:
        result = subprocess.run([str(python), str(bench), "--image", str(out / "animation_input.png"), "--audio", str(audio), "--seconds", str(seconds), "--no-crop", "--out", str(raw)], cwd=str(base), env=env, stdout=log, stderr=subprocess.STDOUT, timeout=1800)
    if result.returncode or not raw.is_file():
        raise RuntimeError((out / "animation.log").read_bytes()[-8000:].decode("utf-8", errors="replace"))
    # Date overlay stays sharp independently of the diffusion model.
    overlay = Image.new("RGBA", (1920,1080))
    draw = ImageDraw.Draw(overlay)
    font = ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", 42)
    draw.rounded_rectangle((1450,35,1880,110), radius=18, fill=(36,22,63,230))
    draw.text((1665,72), day.strftime("%d.%m.%Y"), font=font, anchor="mm", fill="#ffdf91")
    overlay.save(out / "date.png")
    # Preserve aspect ratio; no portrait crop of the studio.
    vf = f"[0:v]crop={w}:{h}:{x}:{y},scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,setsar=1[v];[v][2:v]overlay=0:0"
    temp = out / "final.tmp.mp4"
    with (out / "montage.log").open("wb") as log:
        subprocess.run([str(ffmpeg), "-y", "-i", str(raw), "-i", str(audio), "-i", str(out / "date.png"), "-filter_complex", vf, "-map", "1:a:0", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-t", str(seconds), "-movflags", "+faststart", str(temp)], check=True, stdout=log, stderr=subprocess.STDOUT, timeout=600)
    temp.replace(out / "final.mp4")
