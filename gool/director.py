"""Local director: structured Gemma plans, persistent cast and serial GPU stages.

No model installation, cloud requests, or implicit fallback to still images.
"""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from io import BytesIO
import json
import math
import re
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import wave
from urllib.error import URLError
from urllib.request import Request, build_opener, ProxyHandler
from urllib.parse import quote

from PIL import Image, ImageOps
from gool import presenter_preview as preview
from gool import continuity as continuity
from app.backend.pipeline.episode_director import render_seconds
from installer.setup_ltx import FILES

ROOT = Path(__file__).resolve().parents[1]
MODEL = "gemma3:4b"
CAST = {
    "sergey": {"name": "Сергей", "description": "Original stylized 3D adult human host, exact approved reference face, hair, proportions and outfit."},
    "valera": {"name": "Валера", "description": "Small ordinary black-and-white giant panda cub, expressive, playful, never a red panda."},
}
WIDTH, HEIGHT, FPS = 768, 448, 24
OPENER = build_opener(ProxyHandler({}))
FLUX_FILES = ("unet/flux1-kontext-dev-Q4_K_M.gguf", "text_encoders/t5-v1_1-xxl-encoder-Q4_K_M.gguf",
              "text_encoders/clip_l.safetensors", "vae/ae.safetensors")


def json_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def local_http(port, path, data=None, timeout=30):
    body = None if data is None else json.dumps(data).encode("utf-8")
    request = Request(f"http://127.0.0.1:{port}{path}", data=body,
                      headers={"Content-Type": "application/json"})
    with OPENER.open(request, timeout=timeout) as response:
        raw = response.read()
        return json.loads(raw) if raw else {}


def assets(root):
    return root / "assets/director"


def voice_paths(root, key):
    if key not in CAST:
        raise ValueError("Неизвестный персонаж")
    folder = root / "assets/presenter" if key == "sergey" else assets(root)
    stem = "voice" if key == "sergey" else "valera"
    return folder / (stem + ".wav"), folder / (stem + ".txt")


def registry(root):
    folder = assets(root)
    result = {}
    for key, desc in CAST.items():
        wav, transcript = voice_paths(root, key)
        result[key] = {**desc, "image_ready": (folder / (key + ".png")).is_file(),
                       "voice_ready": wav.is_file() and transcript.is_file() and bool(transcript.read_text(encoding="utf-8-sig").strip())}
    return {"characters": result, "studio_ready": (folder / "studio.png").is_file()}


def save_image(root, key, data):
    if key not in (*CAST, "studio", "ingredients") or not data or len(data) > 20 * 1024**2:
        raise ValueError("Некорректный референс")
    save_png(assets(root) / (key + ".png"), data)


def save_png(path, data):
    if not data or len(data) > 20 * 1024**2:
        raise ValueError("Нужна картинка до 20 МБ")
    path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as img:
        if img.width * img.height > 12_000_000:
            raise ValueError("Изображение слишком большое")
        image = ImageOps.exif_transpose(img).convert("RGB")
        tmp = path.with_suffix(".tmp")
        image.save(tmp, format="PNG")
        tmp.replace(path)


def schema():
    fields = {k: {"type": "string"} for k in ("text", "frame", "action", "camera")}
    fields["speaker"] = {"type": "string", "enum": list(CAST)}
    fields["reference"] = {"type": "string", "enum": ["studio", *CAST]}
    scene = {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}
    return {"type": "object", "properties": {"title": {"type": "string"},
            "scenes": {"type": "array", "items": scene, "minItems": 1, "maxItems": 16}},
            "required": ["title", "scenes"], "additionalProperties": False}


def placeholder(value):
    normalized = " ".join(value.casefold().split()).strip(" .")
    return normalized in {"russian title", "title", "exact russian spoken line", "название выпуска",
                          "english visible character movement", "english cinematic camera movement",
                          "frame", "action", "camera", "string", "description"} or normalized.startswith("english visual composition")


def validate_visual(value, field):
    if placeholder(value) or len(re.findall(r"[a-zA-Z]+", value)) < 2:
        raise ValueError(f"Вместо описания {field} получена подсказка или пустая инструкция")


def repair_pilot(raw, message):
    """Recover only the known two-shot pilot, never replace unrelated scenes."""
    shots = raw.get("scenes", []) if isinstance(raw, dict) else []
    if not isinstance(shots, list) or len(shots) != 2 or not all(isinstance(s, dict) for s in shots):
        return raw
    if [s.get("speaker") for s in shots] != ["sergey", "valera"]:
        return raw
    if not all(word in message.lower().replace("ё", "е") for word in ("идет", "елке", "мандарин", "коробк", "звезды с сергеем")):
        return raw
    if [s.get("text") for s in shots] != ["Всем привет! До Нового года осталось совсем немного!",
                                          "Серёга, а подарки уже можно открывать?"]:
        return raw
    fixed = deepcopy(raw)
    if placeholder(str(raw.get("title"))):
        fixed["title"] = "Звёзды с Сергеем"
    directions = [
        ("Full-body Sergey standing two steps from a lit Christmas tree, wrapped gifts on the floor, Valera nearby.",
         "Sergey walks two steps to the tree, turns to the camera and waves as he greets the audience.",
         "Wide tracking shot following Sergey, keeping his feet in view, then settle as he turns."),
        ("Small black-and-white panda Valera kneels beside an open gift box under the same tree, a mandarin inside.",
         "Valera reaches into the gift box, lifts a mandarin with both paws and looks up at Sergey with a mischievous smile.",
         "Medium shot at panda eye level, slow push toward Valera and the mandarin.")]
    for shot, values in zip(fixed["scenes"], directions):
        for field, value in zip(("frame", "action", "camera"), values):
            if placeholder(str(shot.get(field))):
                shot[field] = value
    return fixed


def validate_plan(raw, seconds):
    if not isinstance(raw, dict):
        raise ValueError("Gemma вернула не объект")
    title = raw.get("title")
    shots = raw.get("scenes")
    if not isinstance(title, str) or not title.strip() or len(title) > 120 or placeholder(title):
        raise ValueError("Некорректное название выпуска")
    if not isinstance(shots, list) or not 1 <= len(shots) <= 16:
        raise ValueError("Нужно от 1 до 16 сцен")
    expected = max(1, round(seconds / 5))
    if abs(len(shots) - expected) > max(1, expected // 3):
        raise ValueError(f"Для {seconds} секунд нужно примерно {expected} сцен")
    result = []
    for i, shot in enumerate(shots, 1):
        if not isinstance(shot, dict) or not isinstance(shot.get("speaker"), str) or shot.get("speaker") not in CAST:
            raise ValueError(f"Сцена {i}: неизвестный говорящий")
        reference = shot.get("reference", "studio")
        if reference not in ("studio", shot["speaker"]):
            raise ValueError(f"Сцена {i}: неизвестный референс")
        clean = {"speaker": shot["speaker"], "reference": reference}
        for field, limit in (("text", 160), ("frame", 800), ("action", 500), ("camera", 250)):
            val = shot.get(field)
            if not isinstance(val, str) or not val.strip() or len(val) > limit:
                raise ValueError(f"Сцена {i}: некорректное поле {field}")
            if field != "text":
                validate_visual(val, field)
            elif placeholder(val):
                raise ValueError("Вместо реплики получена подсказка")
            clean[field] = val.strip()
        result.append(clean)
    if seconds >= 10 and {s["speaker"] for s in result} != set(CAST):
        raise ValueError("В выпуске должны говорить Сергей и Валера")
    return {"title": title.strip(), "target_seconds": seconds, "scenes": result}


def plan(message, seconds, previous=None, *, http=local_http):
    if not isinstance(message, str) or not message.strip() or len(message) > 6000:
        raise ValueError("Введи тему или сценарий до 6000 символов")
    if type(seconds) is not int or not 5 <= seconds <= 60:
        raise ValueError("Длительность от 5 до 60 секунд")
    tags = http(11434, "/api/tags")
    if not any(x.get("name", x.get("model")) == MODEL for x in tags.get("models", [])):
        raise RuntimeError(f"Локальная модель {MODEL} не найдена. Скачивание отключено.")
    system = f"""You direct animated films. Write a concrete shot list using the JSON schema.
Use the actual show name in Cyrillic as title. For each scene, text contains ONLY spoken Russian dialogue.
Write frame, action and camera in English. Describe specific objects and initial positions in frame,
who physically moves and how in action, and a distinct framing and camera move in camera.
Turn each script beat into a new standalone first-frame illustration. Explicitly name all visible characters,
their positions, expressions, props, background, and lighting. Repeat location details across connected shots.
Show the starting state before each action. Never say "as before" or rely on earlier prompts.
Never copy field descriptions. Match the user's actions and preserve quoted lines verbatim.
Create about {max(1, round(seconds / 5))} consecutive shots for {seconds} seconds total.
Each spoken line should be 5–12 Russian words, only one speaker per shot; alternate hosts naturally.
Preserve supplied exact dialogue when possible, split long dialogue without rewriting it.
Both recurring characters: {json.dumps(CAST, ensure_ascii=False)}.
Use varied poses, wide shots, walking, interaction with objects and reactions; do not make a series of static talking portraits.
Use reference studio for wide and two-character shots; explicitly say both characters. For solo shots use the speaker id and explicitly name only the visible host. Never introduce extra people, reflections, panels or substitute outfits. Prefer one simple action and a steady camera per shot; keep the studio layout fixed. Keep the same original 3D studio, wardrobe and identity throughout. Respect the user's theme.
Never output paths, shell commands or model names. Output only the specified JSON."""
    prompt = message
    if previous:
        prompt = "Previous plan:\n" + json.dumps(previous, ensure_ascii=False) + "\nUser revision:\n" + message
    error = ""
    for _ in range(2):
        response = http(11434, "/api/generate", {
            "model": MODEL, "system": system, "prompt": prompt + error,
            "stream": False, "format": schema(), "keep_alive": 0,
            "options": {"temperature": 0.35, "num_ctx": 4096, "num_predict": 3500, "num_gpu": 0},
        }, timeout=360)
        try:
            return validate_plan(json.loads(response["response"]), seconds)
        except (ValueError, KeyError, TypeError) as exc:
            error = "\nPrevious response rejected: " + str(exc) + ". Return corrected JSON only."
    raise ValueError("Gemma не смогла составить корректный план: " + error)


def kontext_available(comfy):
    models = comfy / "models"
    return all((models / name).is_file() for name in FLUX_FILES[1:]) and any(
        (models / folder / Path(FLUX_FILES[0]).name).is_file()
        for folder in ("unet", "diffusion_models")
    )


def direct_frame(root, shot):
    if len(continuity.visible_cast(shot)) == 1:
        speaker = assets(root) / (shot["speaker"] + ".png")
        if speaker.is_file():
            return speaker
    return assets(root) / "studio.png"


def preflight(root, episode):
    reg = registry(root)
    if not reg["studio_ready"]:
        raise RuntimeError("Загрузи утверждённый общий кадр студии с Сергеем и Валерой.")
    for key in {s["speaker"] for s in episode["scenes"]}:
        if not reg["characters"][key]["voice_ready"]:
            raise RuntimeError(f"Не задан голос персонажа {CAST[key]['name']}: нужен WAV и точная расшифровка.")
    comfy = root / "app/runtime/comfyui"
    if not (comfy / "main.py").is_file():
        raise RuntimeError("Не найдена локальная установка ComfyUI.")
    missing = [name for _, name in FILES
               if not (comfy / "models" / name).is_file()]
    if missing:
        raise RuntimeError("Отсутствуют локальные веса (ничего не скачано): " + ", ".join(missing))
    graph_path = root / "LTX-presenter-api.json"
    if not graph_path.is_file():
        raise RuntimeError("Не найден LTX-presenter-api.json — локальный API JSON прежней звуковой схемы.")
    template = preview.graph_template(json.loads(graph_path.read_text(encoding="utf-8-sig")))
    # Refuse accidental use of the larger model variants or optional enhancer.
    expected = {Path(name).name for _, name in FILES}
    strings = {v for node in template.values() for v in node["inputs"].values() if isinstance(v, str)}
    if not expected.issubset(strings):
        raise RuntimeError("В звуковой LTX схеме выбраны не все установленные 8GB веса. Исправь локальный API JSON.")
    runtime = root / "app/runtime/presenter"
    voice_python = runtime / "venv/Scripts/python.exe"
    if not voice_python.is_file():
        voice_python = runtime / "venv/bin/python"
    if not voice_python.is_file() or not (runtime / "models/qwen/config.json").is_file():
        raise RuntimeError("Нет готового локального Python/Qwen TTS.")
    ffdir = root / "app/runtime/ffmpeg"
    exe = next((str(p) for p in (ffdir / "ffmpeg.exe", ffdir / "bin/ffmpeg.exe") if p.is_file()), shutil.which("ffmpeg"))
    if not exe:
        raise RuntimeError("FFmpeg не найден.")
    if shutil.disk_usage(root).free < 5 * 1024**3:
        raise RuntimeError("Нужно минимум 5 ГБ свободного места для выпуска.")
    return comfy, template, voice_python, exe


def idle(port):
    queue = local_http(port, "/queue")
    if queue.get("queue_running") or queue.get("queue_pending"):
        raise RuntimeError(f"ComfyUI {port} занят. Дождись завершения чужой очереди.")


def free(port):
    idle(port)
    local_http(port, "/free", {"unload_models": True, "free_memory": True})
    time.sleep(2)


@contextmanager
def comfy_session(comfy, out):
    # The old 8188 service may be open; unload it before starting LTX.
    for port in (8188, 8189):
        try:
            local_http(port, "/system_stats", timeout=3)
        except (OSError, URLError):
            if port == 8189:
                break
        else:
            free(port)
            if port == 8189:
                yield
                return
    from installer.prepare_ltx_test import patch_audio_vae
    # Reuse the repository's guarded reversible audio dtype fix, only for our process.
    patch_audio_vae(comfy)
    with (out / "comfy.log").open("wb") as log:
        proc = subprocess.Popen([sys.executable, str(comfy / "main.py"), "--listen", "127.0.0.1",
                                 "--port", "8189", "--enable-dynamic-vram", "--bf16-vae"],
                                cwd=comfy, stdout=log, stderr=subprocess.STDOUT)
        try:
            for _ in range(120):
                if proc.poll() is not None:
                    raise RuntimeError("ComfyUI не запустился; см. comfy.log в папке выпуска.")
                try:
                    local_http(8189, "/system_stats", timeout=2)
                    break
                except (OSError, URLError):
                    time.sleep(1)
            else:
                raise TimeoutError("ComfyUI не отвечает. См. comfy.log.")
            yield
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def submit(graph, out, stem, emit, *, node="406", ext=".mp4", http=local_http):
    request = lambda path, data=None: http(8189, path, data)
    json_write(out / (stem + "-graph.json"), graph)
    accepted = request("/prompt", {"prompt": graph, "client_id": out.name})
    pid = accepted["prompt_id"]
    json_write(out / (stem + "-job.json"), {"prompt_id": pid})
    start = time.monotonic()
    report = 0
    while time.monotonic() - start < 3600:
        item = request("/history/" + quote(pid, safe="")).get(pid)
        if item:
            if item.get("status", {}).get("status_str") != "success":
                raise RuntimeError("ComfyUI: " + json.dumps(item.get("status"), ensure_ascii=False)[-3200:])
            for items in item.get("outputs", {}).get(node, {}).values():
                for x in items if isinstance(items, list) else ():
                    if isinstance(x, dict) and x.get("filename", "").lower().endswith(ext):
                        return x
            raise RuntimeError("ComfyUI завершил задачу, но не вернул файл " + ext)
        elapsed = int(time.monotonic() - start)
        if elapsed - report >= 20:
            emit(f"{stem}: ожидание ComfyUI {elapsed} сек.")
            report = elapsed
        time.sleep(2)
    raise TimeoutError("ComfyUI не завершил задачу за час. Очередь не была прервана.")


def flux_graph(root, reference, shot, seed):
    graph = json.loads((root / "app/workflows/flux_kontext_gguf.json").read_text(encoding="utf-8"))
    values = {"ref": {"image": reference}, "positive": {"text":
        "Edit the approved reference into a new cinematic shot in the same original 3D animated studio. "
        "Preserve the exact approved visible identity, outfit, set layout and lighting. "
        + continuity.cast_prompt(shot) + " " + shot["frame"] + ". Camera: " + shot["camera"] + ". No text, no duplicate characters."},
        "latent": {"width": 1024, "height": 592}, "sampler": {"seed": seed, "steps": 16},
        "save": {"filename_prefix": "gool_director/" + reference.removesuffix(".png")}}
    for key, fields in values.items():
        graph[key]["inputs"].update(fields)
    return graph


def ltx_graph(template, shot, image, audio, seconds, prefix):
    graph = deepcopy(template)
    speaker = "Sergey" if shot["speaker"] == "sergey" else "Valera the small black-and-white panda"
    values = {"395": image, "398:421": audio, "398:423": float(seconds),
              "398:362": seconds, "406": prefix,
              "398:376": f"Original stylized 3D animation. {CAST[shot['speaker']]['description']} "
                         f"Scene: {shot['frame']}. Camera: {shot['camera']}. Action: {shot['action']}. "
                         f"Only {speaker} speaks Russian; match the supplied audio. " + continuity.cast_prompt(shot) + " "
                         "Any other visible host reacts silently. Keep the approved studio layout, lighting and wardrobe. No morphing, no duplicate limbs, no split screen, no new props."}
    for key, value in values.items():
        graph[key]["inputs"][preview.FIELDS[key][1]] = value
    # Some API exports expose width/height literals directly. Linked selectors
    # are kept intact; do not guess widget ids in a user-approved audio graph.
    for node in graph.values():
        if node["class_type"] == "ResolutionSelector":
            for key, value in (("width", WIDTH), ("height", HEIGHT)):
                if type(node["inputs"].get(key)) is int:
                    node["inputs"][key] = value
    return graph


def board_mode(root):
    comfy = root / "app/runtime/comfyui"
    if kontext_available(comfy):
        return "Kontext"
    models = comfy / "models"
    if all((models / name).is_file() for name in FLUX_FILES[1:]) and any(
        (models / sub / "flux1-schnell-Q4_K_S.gguf").is_file()
        for sub in ("unet", "diffusion_models")
    ):
        return "Schnell"
    return None


def schnell_graph(root, reference, shot, seed, redraw=False):
    graph = json.loads((root / "app/workflows/flux_schnell_gguf.json").read_text(encoding="utf-8"))
    graph["positive"]["inputs"]["text"] = (
        "Single cinematic 3D cartoon frame, warm studio lighting. " + shot["frame"]
        + ". Framing: " + shot["camera"] + ". "
        "Preserve exact face, hair, clothing and proportions in the supplied reference. "
        "Valera, when visible, is a tiny black and white panda cub. Keep the same studio layout. No captions or panels. " + continuity.cast_prompt(shot))
    graph["sampler"]["inputs"]["seed"] = seed
    graph["save"]["inputs"]["filename_prefix"] = f"gool_director/board_{seed}"
    graph["latent"]["inputs"].update(width=WIDTH, height=HEIGHT)
    if reference:
        graph["ref"] = {"class_type": "LoadImage", "inputs": {"image": reference}}
        graph["latent"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["ref", 0], "vae": ["vae", 0]}}
        graph["sampler"]["inputs"]["denoise"] = 0.88 if redraw else 0.78
    return graph


def storyboard(root, episode, out, indices, update, publish, redraw=False):
    mode = board_mode(root)
    if not mode:
        raise RuntimeError("Нет полного комплекта FLUX Schnell или Kontext. Загрузи готовые кадры под сценами. Ничего не скачано.")
    comfy = root / "app/runtime/comfyui"
    (comfy / "input").mkdir(parents=True, exist_ok=True)
    with comfy_session(comfy, out):
        for pos, i in enumerate(indices):
            shot = episode["scenes"][i - 1]
            pct = 5 + round(90 * pos / len(indices))
            update("board", pct, f"FLUX {mode} · сцена {i} · готово {pos}/{len(indices)}")
            source = direct_frame(root, shot)
            staged = comfy / "input" / f"{out.name}_board_{i}.png"
            seed = int.from_bytes(os.urandom(6), "big")
            try:
                if source.is_file():
                    with Image.open(source) as img:
                        ImageOps.fit(img.convert("RGB"), (WIDTH, HEIGHT), method=Image.Resampling.LANCZOS).save(staged)
                if mode == "Kontext":
                    if not staged.exists():
                        raise ValueError(f"Добавь референс для сцены {i} или общий кадр студии.")
                    graph = flux_graph(root, staged.name, shot, seed)
                else:
                    graph = schnell_graph(root, staged.name if staged.exists() else None, shot, seed, redraw)
                item = submit(graph, out, f"board-{i:02}", lambda msg: update("board", pct, msg),
                              node="save", ext=".png")
                src = preview.output_file(comfy / "output", item)
                save_png(out / f"board-{i:02}.png", src.read_bytes())
                publish(i)
                update("board", 5 + round(90 * (pos + 1) / len(indices)), f"Сцена {i} готова")
            finally:
                staged.unlink(missing_ok=True)
        free(8189)


def render(root, episode, out, update, frames=None, *, quality=False, ingredients=False, reuse=None, retry_index=None, pilot_mode=None):
    episode = validate_plan(episode, episode["target_seconds"])
    if pilot_mode is not None:
        if pilot_mode not in ("anchor", "guide", "stable", "refine") or reuse is not None or len(episode["scenes"]) != 1 or frames is None or len(frames) != 1:
            raise ValueError("Тест качества: нужен один утверждённый кадр без пересъёмки.")
        if ingredients != (pilot_mode != "stable"):
            raise ValueError("Тест качества: несовместимый движок.")
    comfy, template, voice_python, exe = preflight(root, episode)
    use_flux = kontext_available(comfy)
    refs_snapshot = out / "references"
    refs_snapshot.mkdir(exist_ok=True)
    ref_source = reuse / "references" if reuse and (reuse / "references").is_dir() else assets(root)
    for key in (*CAST, "studio"):
        src = ref_source / (key + ".png")
        if src.is_file():
            shutil.copyfile(src, refs_snapshot / src.name)
    # A new master may intentionally be applied to a retake of an old release.
    # Preserve the old character and set files; snapshot the chosen master.
    master_src = assets(root) / continuity.MASTER_SHEET
    if not master_src.is_file():
        master_src = ref_source / continuity.MASTER_SHEET
    master = refs_snapshot / continuity.MASTER_SHEET
    if ingredients and master_src.is_file():
        shutil.copyfile(master_src, master)
    if ingredients:
        status = continuity.model_status(root)
        if not status["installed"] or not all((refs_snapshot / (key + ".png")).is_file() for key in CAST):
            raise ValueError("Ingredients: нужен адаптер 1,31 ГБ и отдельные референсы обоих героев. Ничего не скачано.")
        # Validate graph topology before TTS or rendering.
        first = ltx_graph(template, episode["scenes"][0], "frame.png", "voice.wav", 5, "video/test")
        continuity.ingredients_graph(first, episode["scenes"][0], "sheet.png", 5, 0,
                                     master_panels=continuity.master_description(episode["scenes"][0]) if master.is_file() else None,
                                     approved_anchor=pilot_mode in ("anchor", "refine"), refine=pilot_mode == "refine")
    if frames is not None:
        if len(frames) != len(episode["scenes"]) or not all(f.is_file() for f in frames):
            raise ValueError("В раскадровке отсутствуют кадры.")
        for i, frame in enumerate(frames, 1):
            shutil.copyfile(frame, out / f"{i:02}-frame.png")
        update("frames", 6, "Использую принятые кадры раскадровки")
    elif not use_flux:
        update("preflight", 6, "FLUX Kontext не найден. LTX анимирует сохранённые кадры напрямую, без создания новых стартовых поз.")
    shots = episode["scenes"]
    n = len(shots)
    in_dir = comfy / "input"
    in_dir.mkdir(exist_ok=True)
    staging = []
    def stage_file(source, name):
        dest = in_dir / (out.name + "_" + name)
        shutil.copyfile(source, dest)
        staging.append(dest)
        return dest
    def tick(stage, percent, msg):
        update(stage, percent, msg)
    try:
        # Never leave vision and LTX models resident while synthesizing speech.
        for port in (8188, 8189):
            try:
                local_http(port, "/system_stats", timeout=3)
            except OSError:
                continue
            free(port)
        if reuse is not None:
            if not 1 <= retry_index <= n or frames is None:
                raise ValueError("Повтор: нет утверждённых кадров или сцены.")
            durations = []
            for i in range(1, n + 1):
                for suffix in ("-voice.wav", "-speech.wav"):
                    shutil.copyfile(reuse / f"{i:02}{suffix}", out / f"{i:02}{suffix}")
                with wave.open(str(out / f"{i:02}-speech.wav"), "rb") as wav:
                    durations.append(wav.getnframes() / wav.getframerate())
                if i != retry_index:
                    shutil.copyfile(reuse / f"{i:02}.mp4", out / f"{i:02}.mp4")
            tick("audio", 20, "Озвучка и остальные сцены сохранены из предыдущего выпуска")
        else:
            tick("audio", 10, "Qwen TTS: озвучка двух персонажей")
            voice_manifest = []
            for i, shot in enumerate(shots, 1):
                ref, transcript = voice_paths(root, shot["speaker"])
                voice_manifest.append({"text": shot["text"], "reference": str(ref),
                                       "transcript": str(transcript), "output": str(out / f"{i:02}-voice.wav")})
            manifest = out / "voices.json"
            json_write(manifest, voice_manifest)
            env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PYTHONUTF8="1", PYTHONUNBUFFERED="1")
            with (out / "voice.log").open("wb") as log:
                proc = subprocess.Popen([str(voice_python), "-m", "gool.host", "--batch", str(manifest)],
                                        cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT)
                started = time.monotonic()
                try:
                    while proc.poll() is None:
                        try:
                            proc.wait(timeout=15)
                        except subprocess.TimeoutExpired:
                            elapsed = int(time.monotonic() - started)
                            count = len(list(out.glob("*-voice.wav")))
                            tick("audio", 10 + round(9 * min(count, n) / n), f"Qwen: {count}/{n}, ожидание {elapsed} сек.")
                            if elapsed >= 1800:
                                raise TimeoutError("Qwen TTS не завершился за 30 минут.")
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
            if proc.returncode:
                raise RuntimeError("Qwen TTS: " + (out / "voice.log").read_bytes()[-2000:].decode("utf-8", "replace"))
            durations = [preview.trim_audio(exe, out / f"{i:02}-voice.wav", out / f"{i:02}-speech.wav")
                         for i in range(1, n + 1)]
        if any(s > 10 for s in durations):
            raise RuntimeError("Реплика длиннее 10 секунд: разбей её на две сцены и повтори.")
        tick("audio", 20, f"Озвучка готова: {sum(durations):.1f} сек. (цель {episode['target_seconds']} сек.)")
        with comfy_session(comfy, out):
            if frames is not None:
                tick("frames", 44, "Раскадровка готова для LTX")
            elif use_flux:
                ref = stage_file(assets(root) / "studio.png", "studio.png")
                refs = {"studio": ref}
                for key in CAST:
                    path = assets(root) / (key + ".png")
                    if path.is_file():
                        refs[key] = stage_file(path, key + ".png")
                for i, shot in enumerate(shots, 1):
                    pct = 20 + round(25 * (i - 1) / n)
                    tick("flux", pct, f"FLUX Kontext: кадр {i}/{n}")
                    graph = flux_graph(root, refs.get(direct_frame(root, shot).stem, ref).name, shot, 12000 + i)
                    item = submit(graph, out, f"flux-{i:02}", lambda m: tick("flux", pct, m), node="save", ext=".png")
                    shutil.copyfile(preview.output_file(comfy / "output", item), out / f"{i:02}-frame.png")
                free(8189)
            else:
                for i, shot in enumerate(shots, 1):
                    source = direct_frame(root, shot)
                    tick("frames", 20 + round(24 * i / n), f"Кадр {i}/{n} для LTX — {source.name}")
                    shutil.copyfile(source, out / f"{i:02}-frame.png")
            info = local_http(8189, "/object_info", timeout=60) if ingredients else None
            for i, (shot, duration) in enumerate(zip(shots, durations), 1):
                if reuse is not None and i != retry_index:
                    continue
                pct = 45 + round(48 * (i - 1) / n)
                tick("ltx", pct, f"LTX 2.5: сцена {i}/{n}, {duration:.1f} сек.")
                seconds = render_seconds(duration, tail=0)
                if ingredients or pilot_mode:
                    seconds = max(5, seconds)  # Same minimum for both comparison engines.
                final_length = math.ceil(duration * FPS) / FPS
                image = stage_file(out / f"{i:02}-frame.png", f"{i:02}.png")
                speech = out / f"{i:02}-speech.wav"
                padded = in_dir / (out.name + f"_{i:02}.wav")
                staging.append(padded)
                preview.ff(exe, "-i", speech, "-af", "apad", "-t", seconds, "-ar", 24000, "-ac", 1, padded)
                graph = ltx_graph(template, shot, image.name, padded.name, seconds, f"video/{out.name}_{i:02}")
                seed = 12001 if pilot_mode else int.from_bytes(os.urandom(6), "big")
                if ingredients:
                    sheet = out / f"{i:02}-cast.png"
                    panels = continuity.reference_sheet(shot, refs_snapshot, sheet)
                    staged_sheet = stage_file(sheet, f"{i:02}-cast.png")
                    graph = continuity.ingredients_graph(graph, shot, staged_sheet.name, seconds, seed, master_panels=panels,
                                                         approved_anchor=pilot_mode in ("anchor", "refine"), refine=pilot_mode == "refine")
                    continuity.check_nodes(graph, info)
                    if pilot_mode == "refine":
                        tick("ltx", pct, "Ingredients: 8 шагов + латентный x2 + 3 шага уточнения. Цель 1536×896.")
                elif reuse is not None or pilot_mode:
                    for node in graph.values():
                        if node["class_type"] == "RandomNoise" and "noise_seed" in node["inputs"]:
                            node["inputs"]["noise_seed"] = seed
                        elif node["class_type"] in ("KSampler", "KSamplerAdvanced"):
                            for key in ("seed", "noise_seed"):
                                if key in node["inputs"]:
                                    node["inputs"][key] = seed
                item = submit(graph, out, f"ltx-{i:02}", lambda m: tick("ltx", pct, m))
                src = preview.output_file(comfy / "output", item)
                clip = out / f"{i:02}.mp4"
                # Pilot exports the engine's actual resolution; no artificial upscaling
                # or downsampling of the Stable graph's existing refinement.
                vf = f"setsar=1,fps={FPS},format=yuv420p" if pilot_mode else (
                    f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={FPS},format=yuv420p")
                preview.ff(exe, "-i", src, "-i", speech, "-map", "0:v:0", "-map", "1:a:0", "-vf", vf,
                           "-af", "apad", "-t", f"{final_length:.8f}", "-c:v", "libx264", "-preset", "fast",
                           "-crf", 16 if pilot_mode else 19, "-c:a", "aac", "-ar", 48000, "-ac", 2, clip)
            free(8189)
        if quality:
            report = {}
            if reuse and (reuse / "quality.json").is_file():
                report = json.loads((reuse / "quality.json").read_text(encoding="utf-8"))
            for i, (shot, duration) in enumerate(zip(shots, durations), 1):
                if reuse is not None and i != retry_index and str(i) in report:
                    continue
                tick("quality", 94, f"Gemma: проверка внешности и студии · {i}/{n}")
                report[str(i)] = continuity.inspect_clip(exe, out / f"{i:02}.mp4", duration, shot,
                                                          refs_snapshot, (out / f"{i:02}-cast.png" if ingredients and master.is_file() and (out / f"{i:02}-cast.png").is_file() else out / f"{i:02}-frame.png"), local_http, preview.ff)
                json_write(out / "quality.json", report)
                if report[str(i)]["status"] == "unavailable":
                    for j in range(i + 1, n + 1):
                        report.setdefault(str(j), {"status": "unavailable", "reason": "Проверка модели недоступна"})
                    json_write(out / "quality.json", report)
                    break
        tick("edit", 95, "FFmpeg: сборка всех сцен")
        (out / "concat.txt").write_text("".join(f"file '{i:02}.mp4'\n" for i in range(1, n + 1)), encoding="utf-8")
        partial = out / "final.partial.mp4"
        preview.ff(exe, "-f", "concat", "-safe", 0, "-i", out / "concat.txt", "-c", "copy", "-movflags", "+faststart", partial)
        if not partial.stat().st_size:
            raise RuntimeError("FFmpeg создал пустое видео")
        partial.replace(out / "final.mp4")
    finally:
        # On an uncertain queue timeout leave inputs in place for the active job.
        cleanup = False
        try:
            idle(8189)
            cleanup = True
        except URLError as exc:
            # Connection refused after our managed server has exited is safe;
            # other network failures leave staged inputs for inspection.
            cleanup = isinstance(exc.reason, ConnectionRefusedError)
        except (OSError, RuntimeError, ValueError):
            pass
        if cleanup:
            for file in staging:
                file.unlink(missing_ok=True)
