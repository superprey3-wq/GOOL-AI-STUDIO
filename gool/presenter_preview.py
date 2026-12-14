"""Render only two new shots using the user's already working local LTX graph."""
from array import array
from copy import deepcopy
from io import BytesIO
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler, Request
from urllib.parse import quote
import wave

from PIL import Image, ImageOps

from app.backend.pipeline.episode_director import horoscope_shots, render_seconds, speech_bounds

API = "http://127.0.0.1:8189"
OPENER = build_opener(ProxyHandler({}))
FPS = 24
RATE = 24000
SHOTS = (7, 8)
MAX_IMAGE = 12 * 1024 * 1024
FIELDS = {
    "395": ("LoadImage", "image"), "398:376": ("PrimitiveStringMultiline", "value"),
    "398:421": ("LoadAudio", "audio"), "398:423": ("TrimAudioDuration", "duration"),
    "398:362": ("PrimitiveInt", "value"), "406": ("SaveVideo", "filename_prefix"),
}

def graph_template(raw):
    """Prune unused UI branches and refuse a silent/incompatible API graph."""
    keep = set()

    def visit(key):
        if key in keep:
            return
        keep.add(key)
        for link in raw[key]["inputs"].values():
            if isinstance(link, list) and len(link) == 2 and isinstance(link[0], str) and link[0] in raw:
                visit(link[0])
    try:
        visit("406")
        for key, (kind, field) in FIELDS.items():
            if key not in keep or raw[key]["class_type"] != kind or field not in raw[key]["inputs"]:
                raise ValueError(f"В рабочей схеме LTX изменился узел {key}.")
        return {key: raw[key] for key in raw if key in keep}
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("Нужна рабочая звуковая схема LTX в формате API JSON.") from exc

def prepare_images(first, second):
    frames = []
    for data in (first, second):
        if not data or len(data) > MAX_IMAGE:
            raise ValueError("Каждый кадр должен быть JPG или PNG размером не более 12 МБ.")
        try:
            with Image.open(BytesIO(data), formats=("JPEG", "PNG")) as im:
                if im.width * im.height > 12000000:
                    raise ValueError("В кадре не должно быть больше 12 миллионов пикселей.")
                out = BytesIO()
                ImageOps.exif_transpose(im).convert("RGB").save(out, format="PNG")
                frames.append(out.getvalue())
        except (OSError, Image.DecompressionBombError) as exc:
            raise ValueError("Не удалось открыть кадр. Выбери JPG или PNG.") from exc
    if frames[0] == frames[1]:
        raise ValueError("Выбери два разных кадра: общий план Сергея и крупнее Валеру.")
    return frames

def request(path, data=None):
    body = None if data is None else json.dumps(data).encode("utf-8")
    req = Request(API + path, data=body, headers={"Content-Type": "application/json"})
    with OPENER.open(req, timeout=30) as resp:
        return json.load(resp)

def local_sources(root):
    path = root / "LTX-presenter-api.json"
    if not path.is_file():
        raise ValueError("Не найден LTX-presenter-api.json в папке студии. Нужен прежний API-шаблон успешного выпуска.")
    template = graph_template(json.loads(path.read_text(encoding="utf-8-sig")))
    audio = root / "outputs/newyear_episode_01/audio"
    files = []
    for number, speaker in ((7, "sergey"), (8, "valera")):
        matching = [p for p in audio.glob(f"{number:02}*.wav") if speaker in p.stem.lower()]
        if len(matching) != 1:
            raise ValueError(f"Нужна одна готовая реплика {number:02}_{speaker}.wav в папке первого выпуска.")
        files.append(matching[0])
    comfy = root / "app/runtime/comfyui"
    if not (comfy / "input").is_dir():
        raise ValueError("Не найдена папка input рабочей установки ComfyUI.")
    ffdir = root / "app/runtime/ffmpeg"
    ffmpeg = next((str(p) for p in (ffdir / "ffmpeg.exe", ffdir / "bin/ffmpeg.exe") if p.is_file()),
                  shutil.which("ffmpeg"))
    if not ffmpeg:
        raise ValueError("FFmpeg не найден в студии или PATH.")
    return template, files, comfy, ffmpeg

def ff(exe, *args):
    args = [exe, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *map(str, args)]
    result = subprocess.run(args, capture_output=True, timeout=180, check=False)
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", errors="replace").strip() or "FFmpeg не выполнил монтаж.")

def trim_audio(exe, source, trimmed):
    raw = trimmed.with_suffix(".raw.wav")
    ff(exe, "-i", source, "-t", "15.1", "-vn", "-c:a", "pcm_s16le", "-ac", 1, "-ar", RATE, raw)
    try:
        with wave.open(str(raw), "rb") as wav:
            samples = array("h", wav.readframes(wav.getnframes()))
        if sys.byteorder == "big":
            samples.byteswap()
        if not samples or len(samples) > RATE * 15:
            raise ValueError("Для тестового кадра требуется реплика не длиннее 15 секунд.")
        if not any(abs(s) >= 99 for s in samples):
            raise ValueError("В реплике не обнаружена речь. Исходный WAV сохранён без изменений.")
        start, end = speech_bounds([s / 32768 for s in samples], RATE, guard_ms=70)
        picked = samples[start:end]
        if sys.byteorder == "big":
            picked.byteswap()
        with wave.open(str(trimmed), "wb") as wav:
            wav.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            wav.writeframes(picked.tobytes())
        return (end - start) / RATE
    finally:
        raw.unlink(missing_ok=True)

def shot_graph(template, number, image_name, audio_name, seconds, prefix):
    plan = horoscope_shots()[number - 1]
    speaker = "Sergey" if number == 7 else "Valera the panda"
    action = ("Sergey takes two visible steps toward the glowing zodiac display, then points at it."
              if number == 7 else plan.action + ".")
    camera = ("Side-on medium-wide tracking shot, show Sergey's feet and two clearly visible steps."
              if number == 7 else "Medium close-up on Valera with the jar clearly visible. A gentle push-in.")
    graph = deepcopy(template)
    changes = {
        "395": image_name, "398:421": audio_name, "398:423": float(seconds),
        "398:362": seconds, "406": prefix,
        "398:376": (f"Stylized 3D Christmas studio. Camera: {camera} Action: {action} "
                    f"Only {speaker} speaks Russian; match the supplied voice. If the other host is "
                    "visible, keep their mouth closed. Preserve the reference character designs, "
                    "wardrobe and studio lighting. No morphing, no duplicate limbs, no jump cuts within this shot."),
    }
    for key, value in changes.items():
        graph[key]["inputs"][FIELDS[key][1]] = value
    return graph

def get_result(pid, request_fn, emit, pause):
    start = time.monotonic()
    elapsed_last = 0
    while time.monotonic() - start < 3600:
        item = request_fn("/history/" + quote(pid, safe="")).get(pid)
        if item:
            if item.get("status", {}).get("status_str") != "success":
                raise RuntimeError("ComfyUI: " + json.dumps(item.get("status"), ensure_ascii=False)[-3200:])
            for items in item["outputs"].get("406", {}).values():
                for x in items if isinstance(items, list) else ():
                    if isinstance(x, dict) and x.get("filename", "").lower().endswith((".mp4", ".mov", ".webm", ".mkv")):
                        return x
            raise RuntimeError("ComfyUI закончил задачу, но не вернул видео.")
        elapsed = int(time.monotonic() - start)
        if elapsed - elapsed_last >= 30:
            emit(f"Рендер LTX: {elapsed} сек.")
            elapsed_last = elapsed
        pause(2)
    raise TimeoutError("ComfyUI не завершил задачу за час. Запущенную очередь не прерывал.")

def output_file(out_dir, item):
    folder = out_dir.resolve()
    src = (folder / item.get("subfolder", "") / item["filename"]).resolve()
    if not src.is_relative_to(folder) or not src.is_file():
        raise RuntimeError("Видеофайл отсутствует в рабочей папке output ComfyUI.")
    return src

def render(config, pictures, out, emit, *, request_fn=request, pause=time.sleep):
    template, sources, comfy, exe = config
    try:
        request_fn("/system_stats")
        queue = request_fn("/queue")
    except OSError as exc:
        raise RuntimeError("Сервер рабочего LTX не отвечает на 127.0.0.1:8189. Запусти его с настройками первого выпуска.") from exc
    if queue.get("queue_running") or queue.get("queue_pending"):
        raise RuntimeError("В ComfyUI уже идёт рендер. Дождись, пока очередь освободится.")
    out.mkdir(parents=True, exist_ok=False)
    prefix = "gool_preview_" + out.name.removeprefix("gool_")
    listing = []
    for number, source, picture in zip(SHOTS, sources, pictures, strict=True):
        base = f"{prefix}_{number:02}"
        image = comfy / "input" / (base + ".png")
        padded = comfy / "input" / (base + ".wav")
        speech = out / f"{number:02}-trimmed.wav"
        duration = trim_audio(exe, source, speech)
        seconds = render_seconds(duration, tail=0)
        final_length = math.ceil(duration * FPS) / FPS
        image.write_bytes(picture)
        # Pad only as needed by the integer-length graph. The final cut uses the same
        # trimmed speech, without that integer padding or the old fixed 200 ms gap.
        ff(exe, "-i", speech, "-af", "apad", "-t", seconds, "-ar", RATE, "-ac", 1, padded)
        graph = shot_graph(template, number, image.name, padded.name, seconds, f"video/{base}")
        emit(f"Рендер сцены {number}: {duration:.2f} сек. речи.")
        # Do not retry POST /prompt if status is uncertain, to avoid duplicating GPU jobs.
        accepted = request_fn("/prompt", {"prompt": graph, "client_id": prefix})
        pid = accepted["prompt_id"]
        (out / f"{number:02}-job.json").write_text(json.dumps({"prompt_id": pid}), encoding="utf-8")
        item = get_result(pid, request_fn, emit, pause)
        src = output_file(comfy / "output", item)
        clip = out / f"{number:02}.mp4"
        ff(exe, "-i", src, "-i", speech, "-map", "0:v:0", "-map", "1:a:0", "-vf",
           "fps=24,format=yuv420p", "-af", "apad", "-t", f"{final_length:.8f}",
           "-c:v", "libx264", "-preset", "fast", "-crf", 19, "-c:a", "aac",
           "-ar", 48000, "-ac", 2, clip)
        listing.append(f"file '{clip.name}'\n")
        image.unlink()
        padded.unlink()
        emit(f"Готова сцена {number}.")
    (out / "concat.txt").write_text("".join(listing), encoding="utf-8")
    partial = out / "final.partial.mp4"
    ff(exe, "-f", "concat", "-safe", 0, "-i", out / "concat.txt", "-c", "copy", "-movflags", "+faststart", partial)
    partial.replace(out / "final.mp4")
