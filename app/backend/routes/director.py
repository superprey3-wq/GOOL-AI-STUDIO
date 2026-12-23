"""Loopback-only director API. Job manifests and references stay on this PC."""
from copy import deepcopy
import json
from pathlib import Path
import re
import threading
import time
import uuid
import wave
from io import BytesIO

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import FileResponse
from PIL import Image
from gool import director as engine
from app.backend.routes import gool_studio as studio

ROOT = engine.ROOT
router = APIRouter(prefix="/director")
ID = re.compile(r"[a-f0-9]{32}")
ORIGINS = {None, "http://localhost:5173", "http://127.0.0.1:5173", "null"}
ACTIVE = {"planning", "rendering", "boarding"}


def local(request):
    if request.headers.get("origin") not in ORIGINS or request.headers.get("x-gool-studio") != "director":
        raise HTTPException(403, "Use the local Studio interface")


def folder(ident):
    if not ID.fullmatch(ident):
        raise HTTPException(400, "Invalid release id")
    return ROOT / "outputs" / ("director_" + ident)


def read(ident):
    path = folder(ident) / "state.json"
    if not path.is_file():
        raise HTTPException(404, "Выпуск не найден")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["status"] in ACTIVE and not (studio.job.get("stage") == "director" and studio.job.get("id") == ident):
        data.update(status="error", error="Работа была прервана. Проверь очередь ComfyUI перед повтором.")
    if data.get("plan") and data["status"] in ("planned", "error"):
        try:
            engine.validate_plan(data["plan"], data["plan"]["target_seconds"])
        except (ValueError, KeyError, TypeError):
            data["invalid_plan"] = True
    quality = folder(ident) / "quality.json"
    if quality.is_file():
        data["quality"] = json.loads(quality.read_text(encoding="utf-8"))
    if data.get("plan") and not data.get("invalid_plan"):
        data["risks"] = [engine.continuity.risks(shot) for shot in data["plan"]["scenes"]]
    return data


def write(data):
    engine.json_write(folder(data["id"]) / "state.json", data)


def latest():
    pointer = engine.assets(ROOT) / "latest.json"
    if not pointer.is_file():
        return None
    return read(json.loads(pointer.read_text(encoding="utf-8"))["id"])


def busy():
    if studio.job["status"] in ("running", "review"):
        raise HTTPException(409, "Студия занята, дождись окончания текущей задачи")
    from app.backend.db import SessionLocal
    from app.backend.models.queue_item import QueueItem
    with SessionLocal() as db:
        if db.query(QueueItem).filter_by(status="running").first():
            raise HTTPException(409, "Другая задача рендерится")


def launch(data, worker):
    """Reserve the existing GOOL job slot under the same lock as older routes."""
    with studio.lock:
        busy()
        saved = deepcopy(studio.job)
        studio.job.clear()
        studio.job.update(status="running", stage="director", id=data["id"],
                          progress=0, log=[], started_at=time.monotonic(), stage_at=time.monotonic())
        try:
            write(data)
            engine.json_write(engine.assets(ROOT) / "latest.json", {"id": data["id"]})
        except Exception:
            studio.job.clear()
            studio.job.update(saved)
            raise
    def run():
        def update(stage, progress, message):
            with studio.lock:
                data.update(stage=stage, progress=progress)
                data["log"] = (data["log"] + [message])[-100:]
                studio.job.update(progress=progress, log=list(data["log"]))
                write(data)
        try:
            worker(update)
        except Exception as exc:
            with studio.lock:
                data.update(status="error", error=str(exc))
                data["log"].append(str(exc))
        finally:
            with studio.lock:
                studio.job.clear()
                studio.job.update(saved)
                write(data)
    threading.Thread(target=run, daemon=True).start()
    return deepcopy(data)


@router.get("/status")
def status(request: Request):
    local(request)
    with studio.lock:
        return {"board_mode": engine.board_mode(ROOT), "registry": engine.registry(ROOT), "ingredients": engine.continuity.model_status(ROOT), "job": latest()}


@router.get("/jobs/{ident}")
def job_status(ident: str, request: Request):
    local(request)
    with studio.lock:
        return read(ident)


@router.post("/reference/{key}")
def reference(key: str, request: Request, data: bytes = Body(media_type="application/octet-stream")):
    local(request)
    with studio.lock:
        busy()
        try:
            engine.save_image(ROOT, key, data)
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise HTTPException(400, str(exc)) from exc
    return engine.registry(ROOT)


@router.post("/valera-voice")
def valera_voice(request: Request, transcript: str, data: bytes = Body(media_type="application/octet-stream")):
    local(request)
    if not data or len(data) > 30 * 1024**2 or not transcript.strip() or len(transcript) > 4000:
        raise HTTPException(400, "Нужен WAV до 30 МБ и точная расшифровка")
    try:
        with wave.open(BytesIO(data), "rb") as wav:
            seconds = wav.getnframes() / wav.getframerate()
            if not 3 <= seconds <= 120 or wav.getnchannels() not in (1, 2):
                raise ValueError("Нужна запись 3–120 секунд")
    except (wave.Error, EOFError, ValueError) as exc:
        raise HTTPException(400, "Нужен корректный PCM WAV 3–120 секунд") from exc
    with studio.lock:
        busy()
        audio, text = engine.voice_paths(ROOT, "valera")
        audio.parent.mkdir(parents=True, exist_ok=True)
        for dest, content in ((audio, data), (text, transcript.strip().encode("utf-8"))):
            tmp = dest.with_suffix(".tmp")
            tmp.write_bytes(content)
            tmp.replace(dest)
    return engine.registry(ROOT)


@router.post("/chat")
def chat(request: Request, payload: dict = Body(...)):
    local(request)
    message, seconds = payload.get("message"), payload.get("seconds", 30)
    if not isinstance(message, str) or not message.strip() or len(message) > 6000 or type(seconds) is not int or not 5 <= seconds <= 60:
        raise HTTPException(400, "Тема до 6000 символов, длина 5–60 секунд")
    previous = None
    if payload.get("previous"):
        with studio.lock:
            previous = read(str(payload["previous"])).get("plan")
    data = {"id": uuid.uuid4().hex, "status": "planning", "stage": "plan", "progress": 0,
            "message": message, "log": [], "plan": None, "error": None,
            "ingredients": payload.get("ingredients") is True, "check_quality": payload.get("quality", True) is True}
    def worker(update):
        update("plan", 2, "Gemma3:4b: составляю раскадровку")
        result = engine.plan(message, seconds, previous)
        with studio.lock:
            data["plan"] = result
            write(data)
        if payload.get("render") is True:
            produce(data, update)
        elif (payload.get("storyboard") is True and engine.board_mode(ROOT)
              and engine.registry(ROOT)["studio_ready"]):
            build_board(data, list(range(1, len(result["scenes"]) + 1)), update)
        else:
            with studio.lock:
                data.update(status="planned", progress=100, stage="plan")
    return launch(data, worker)


@router.post("/ingredients-pilot")
def ingredients_pilot(request: Request, payload: dict = Body(...)):
    """One reproducible shot: no language model or FLUX board generation."""
    local(request)
    speaker = payload.get("speaker", "sergey")
    if speaker not in ("sergey", "valera"):
        raise HTTPException(400, "Выбери Сергея или Валеру")
    mode = payload.get("mode", "anchor")
    if mode not in ("anchor", "guide", "stable", "refine"):
        raise HTTPException(400, "Неизвестный режим теста")
    model = engine.continuity.model_status(ROOT)
    if mode != "stable" and not (model["installed"] and model["references_ready"] and model["sheet_ready"]):
        raise HTTPException(409, "Нужны Ingredients, исходные референсы и полный лист")
    registry = engine.registry(ROOT)
    if not registry["studio_ready"] or not registry["characters"][speaker]["image_ready"]:
        raise HTTPException(409, "Нужны утверждённые кадры студии и выбранного героя")
    if not registry["characters"][speaker]["voice_ready"]:
        raise HTTPException(409, "Сначала добавь голос выбранного героя")
    text = ("Друзья, всем привет! Добро пожаловать на Звёзды с Сергеем!"
            if speaker == "sergey" else "Всем привет! А где мои новогодние мандарины?")
    name = "Sergey" if speaker == "sergey" else "Valera"
    label = {"anchor": "Ingredients + исходный кадр", "guide": "Ingredients · только лист", "stable": "Stable LTX", "refine": "Ingredients + кадр + детализация x2"}[mode]
    shot = {"speaker": speaker, "reference": speaker, "text": text,
            "frame": f"Solo shot of {name} in the approved Christmas astronomy studio. Match the exact original polished stylized 3D cartoon character and framing, not a live-action actor. Only this host is visible.",
            "action": f"{name} smiles, blinks and speaks with subtle natural gestures. Preserve hair, face, outfit, fur and proportions exactly.",
            "camera": "Static camera, no zoom, no cuts"}
    plan = engine.validate_plan({"title": label + " · " + engine.CAST[speaker]["name"], "scenes": [shot]}, 5)
    ident = uuid.uuid4().hex
    data = {"id": ident, "status": "rendering", "stage": "preflight", "progress": 0,
            "message": "Тест постоянства: " + engine.CAST[speaker]["name"] + ". Одна сцена без Gemma и FLUX.",
            "log": [], "plan": plan, "error": None, "ingredients": mode != "stable",
            "check_quality": payload.get("quality", False) is True, "frames": [ident], "pilot": True, "pilot_mode": mode}
    def worker(update):
        update("preflight", 1, "Тест: " + label + ". Без Gemma и FLUX, экспорт в исходном разрешении движка.")
        # The exact approved individual image is the opening anchor for stable
        # and anchor mode. Guide-only keeps it solely for comparison.
        source = engine.assets(ROOT) / (speaker + ".png")
        engine.save_png(folder(ident) / "board-01.png", source.read_bytes())
        engine.render(ROOT, plan, folder(ident), update,
                      frames=[folder(ident) / "board-01.png"],
                      ingredients=mode != "stable", quality=data["check_quality"], pilot_mode=mode)
        data.update(status="done", progress=100, stage="done")
    return launch(data, worker)


@router.post("/jobs/{ident}/repair")
def repair(ident: str, request: Request):
    local(request)
    with studio.lock:
        source = read(ident)
    if not source.get("invalid_plan"):
        raise HTTPException(409, "Не найден план с ошибкой")
    data = {"id": uuid.uuid4().hex, "status": "planning", "stage": "plan", "progress": 0,
            "message": source["message"], "log": [], "plan": None, "error": None}
    def worker(update):
        update("plan", 2, "Проверяю сцены и реплики")
        seconds = source["plan"]["target_seconds"]
        try:
            result = engine.validate_plan(engine.repair_pilot(source["plan"], source["message"]), seconds)
            update("plan", 90, "Применена готовая раскадровка новогоднего пилота")
        except ValueError:
            result = engine.plan(source["message"], seconds)
        with studio.lock:
            data.update(plan=result, status="planned", progress=100)
    return launch(data, worker)


def produce(data, update):
    if data.get("ingredients"):
        model = engine.continuity.model_status(ROOT)
        if not model["installed"] or not model["references_ready"]:
            raise ValueError("Ingredients: добавь адаптер 1,31 ГБ и отдельные референсы обоих героев. Ничего не скачано.")
    count = len(data["plan"]["scenes"])
    fresh = "frames" not in data
    if fresh:
        update("preflight", 2, "Проверяю локальную озвучку и анимацию до генерации кадров")
        engine.preflight(ROOT, data["plan"])
        build_board(data, list(range(1, count + 1)),
                    lambda stage, pct, msg: update(stage, round(pct * .4), msg), finish=False)
    if len(data["frames"]) != count or not all(data["frames"]):
        raise ValueError("Не все сцены нарисованы. Продолжи раскадровку.")
    frames = [folder(fid) / f"board-{i:02}.png" for i, fid in enumerate(data["frames"], 1)]
    data["status"] = "rendering"
    offset = 40 if fresh else 0
    update("preflight", offset, "Все кадры готовы. Проверяю озвучку и анимацию")
    engine.render(ROOT, data["plan"], folder(data["id"]),
                  lambda stage, pct, msg: update(stage, offset + round(pct * (100-offset)/100), msg),
                  frames=frames, quality=data.get("check_quality", True), ingredients=data.get("ingredients", False))
    data.update(status="done", progress=100, stage="done")


def build_board(data, indices, update, redraw=False, finish=True):
    data.setdefault("frames", [None] * len(data["plan"]["scenes"]))
    data["status"] = "boarding"
    update("board", 4, "Готовлю раскадровку")
    def publish(i):
        data["frames"][i - 1] = data["id"]
    engine.storyboard(ROOT, data["plan"], folder(data["id"]), indices, update, publish, redraw)
    if finish:
        data.update(status="planned", progress=100, stage="board")


def board_attempt(ident, index):
    with studio.lock:
        source = read(ident)
    if source["status"] in ACTIVE or not source.get("plan") or source.get("invalid_plan"):
        raise HTTPException(409, "Нужен готовый план")
    count = len(source["plan"]["scenes"])
    if not 0 <= index <= count:
        raise HTTPException(400, "Нет такой сцены")
    source.pop("quality", None)
    return {**source, "id": uuid.uuid4().hex, "status": "boarding", "stage": "board",
            "progress": 0, "error": None, "log": [], "frames": source.get("frames", [None] * count)}


@router.post("/jobs/{ident}/board")
def board(ident: str, request: Request, index: int = 0, redraw: bool = False, missing: bool = False,
          payload: dict | None = Body(default=None)):
    local(request)
    data = board_attempt(ident, index)
    if payload and "frame" in payload:
        if not index:
            raise HTTPException(400, "Выбери одну сцену")
        data["plan"]["scenes"][index - 1]["frame"] = payload["frame"]
        try:
            data["plan"] = engine.validate_plan(data["plan"], data["plan"]["target_seconds"])
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        # A previous image no longer represents this description if generation fails.
        data["frames"][index - 1] = None
    indices = [index] if index else [i for i, frame in enumerate(data["frames"], 1) if not missing or not frame]
    if not indices:
        raise HTTPException(409, "Все кадры уже готовы")
    return launch(data, lambda update: build_board(data, indices, update, redraw))


@router.post("/jobs/{ident}/frames/{index}")
def upload_frame(ident: str, index: int, request: Request, image: bytes = Body(media_type="application/octet-stream")):
    local(request)
    if index < 1:
        raise HTTPException(400, "Нет такой сцены")
    data = board_attempt(ident, index)
    def worker(update):
        engine.save_png(folder(data["id"]) / f"board-{index:02}.png", image)
        data["frames"][index - 1] = data["id"]
        data.update(status="planned", progress=100)
    return launch(data, worker)


@router.get("/jobs/{ident}/frames/{index}")
def frame(ident: str, index: int):
    path = folder(ident) / f"board-{index:02}.png"
    if not 1 <= index <= 16 or not path.is_file():
        raise HTTPException(404, "Кадр отсутствует")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.post("/jobs/{ident}/render")
def render(ident: str, request: Request, payload: dict | None = Body(default=None)):
    local(request)
    with studio.lock:
        source = read(ident)
    if source.get("invalid_plan"):
        raise HTTPException(409, "Исправь план перед рендером")
    if not source.get("plan") or source["status"] in ACTIVE:
        raise HTTPException(409, "Сначала дождись плана")
    if "frames" in source:
        ids = source["frames"]
        if len(ids) != len(source["plan"]["scenes"]) or not all(ids):
            raise HTTPException(409, "Сначала подготовь все кадры раскадровки")
    # Every attempt gets a separate folder; no existing episode is overwritten.
    data = {**source, "id": uuid.uuid4().hex, "status": "rendering", "stage": "preflight",
            "progress": 0, "log": [], "error": None}
    data.pop("quality", None)
    if payload is not None:
        data["ingredients"] = payload.get("ingredients") is True
        data["check_quality"] = payload.get("quality", True) is True
    return launch(data, lambda update: produce(data, update))


@router.post("/jobs/{ident}/retry/{index}")
def retry_clip(ident: str, index: int, request: Request, payload: dict | None = Body(default=None)):
    local(request)
    with studio.lock:
        source = read(ident)
    if source["status"] != "done" or not source.get("plan"):
        raise HTTPException(409, "Нужен завершённый выпуск")
    count = len(source["plan"]["scenes"])
    if not 1 <= index <= count:
        raise HTTPException(400, "Нет такой сцены")
    old = folder(ident)
    frames = [old / f"{i:02}-frame.png" for i in range(1, count+1)]
    required = frames + [old / f"{i:02}{suffix}" for i in range(1, count+1)
                         for suffix in ("-voice.wav", "-speech.wav", ".mp4")]
    if not all(p.is_file() for p in required):
        raise HTTPException(409, "В исходном выпуске не сохранены промежуточные файлы")
    data = {**source, "id": uuid.uuid4().hex, "status": "rendering", "stage": "retry",
            "progress": 0, "log": [], "error": None, "retry_of": ident, "retry_index": index}
    data.pop("quality", None)
    if payload is not None:
        data["ingredients"] = payload.get("ingredients") is True
        data["check_quality"] = payload.get("quality", True) is True
    def worker(update):
        engine.render(ROOT, data["plan"], folder(data["id"]), update, frames=frames,
                      quality=data.get("check_quality", True), ingredients=data.get("ingredients", False),
                      reuse=old, retry_index=index)
        data.update(status="done", progress=100, stage="done")
    return launch(data, worker)


@router.get("/jobs/{ident}/clips/{index}")
def clip(ident: str, index: int):
    path = folder(ident) / f"{index:02}.mp4"
    if not 1 <= index <= 16 or not path.is_file() or read(ident)["status"] != "done":
        raise HTTPException(404, "Сцена отсутствует")
    return FileResponse(path, media_type="video/mp4", headers={"Cache-Control": "no-store"})


@router.get("/jobs/{ident}/video")
def video(ident: str):
    data = read(ident)
    path = folder(ident) / "final.mp4"
    if data["status"] != "done" or not path.is_file():
        raise HTTPException(404, "Видео ещё не готово")
    return FileResponse(path, media_type="video/mp4", headers={"Cache-Control": "no-store"})
