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
ACTIVE = {"planning", "rendering"}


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
        return {"registry": engine.registry(ROOT), "job": latest()}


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
            "message": message, "log": [], "plan": None, "error": None}
    def worker(update):
        update("plan", 2, "Gemma3:4b: составляю раскадровку")
        result = engine.plan(message, seconds, previous)
        with studio.lock:
            data["plan"] = result
            write(data)
        if payload.get("render") is True:
            with studio.lock:
                data["status"] = "rendering"
                write(data)
            engine.render(ROOT, result, folder(data["id"]), update)
            with studio.lock:
                data.update(status="done", progress=100, stage="done")
        else:
            with studio.lock:
                data.update(status="planned", progress=100, stage="plan")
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


@router.post("/jobs/{ident}/render")
def render(ident: str, request: Request):
    local(request)
    with studio.lock:
        source = read(ident)
    if source.get("invalid_plan"):
        raise HTTPException(409, "Исправь план перед рендером")
    if not source.get("plan") or source["status"] in ACTIVE:
        raise HTTPException(409, "Сначала дождись плана")
    # Every attempt gets a separate folder; no existing episode is overwritten.
    data = {**source, "id": uuid.uuid4().hex, "status": "rendering", "stage": "preflight",
            "progress": 0, "log": [], "error": None}
    def worker(update):
        engine.render(ROOT, data["plan"], folder(data["id"]), update)
        with studio.lock:
            data.update(status="done", progress=100, stage="done")
    return launch(data, worker)


@router.get("/jobs/{ident}/video")
def video(ident: str):
    data = read(ident)
    path = folder(ident) / "final.mp4"
    if data["status"] != "done" or not path.is_file():
        raise HTTPException(404, "Видео ещё не готово")
    return FileResponse(path, media_type="video/mp4", headers={"Cache-Control": "no-store"})
