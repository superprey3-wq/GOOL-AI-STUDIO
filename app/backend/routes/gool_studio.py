"""Local GOOL episode runner. One job at a time in this backend process."""
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from gool.reference_library import install

ROOT = Path(__file__).resolve().parents[3]
router = APIRouter(prefix="/gool")
EPISODES = {"archive13": "archive13_s01e01_p1.json", "relationships": "relationships_s01e01.json"}
STAGES = ("audio", "refs", "keyframes", "clips", "smooth", "music", "edit")
lock = threading.Lock()
job = {"status": "idle", "stage": "", "progress": 0, "log": [], "id": None}

@router.get("/status")
def status():
    with lock:
        now = job.get("finished_at") or time.monotonic()
        return {**job, "log": list(job["log"]), "elapsed_seconds": int(now - job["started_at"]) if job.get("started_at") is not None else None, "stage_seconds": int(now - job["stage_at"]) if job.get("stage_at") is not None else None}

def run_episode(episode, ident):
    out = ROOT / "outputs" / ("gool_" + ident)
    env = os.environ.copy()
    env["PATH"] = str(ROOT / "app/runtime/ffmpeg") + os.pathsep + env.get("PATH", "")
    env["PYTHONUTF8"] = "1"
    try:
        for index, stage in enumerate(STAGES):
            with lock:
                job.update(stage=stage, stage_at=time.monotonic(), progress=round(index * 100 / len(STAGES)))
            if stage == "audio":
                cmd = [sys.executable, "-m", "gool.render_dialogue", str(ROOT / "gool/episodes" / EPISODES[episode]), "--out", str(out)]
            else:
                cmd = [sys.executable, str(ROOT / "scripts/render_story.py"), str(out / "story.json"), "--out", str(out), "--stage", stage]
            with subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace") as proc:
                for line in proc.stdout:
                    with lock:
                        job["log"] = (job["log"] + [line.rstrip()])[-100:]
                if proc.wait():
                    raise RuntimeError(f"Stage {stage} failed: exit {proc.returncode}")
        if not (out / "final.mp4").is_file():
            raise RuntimeError("Final MP4 missing")
        with lock:
            job.update(status="done", progress=100, finished_at=time.monotonic())
    except Exception as exc:
        with lock:
            job.update(status="error", finished_at=time.monotonic())
            job["log"].append(str(exc))

@router.post("/start/{episode}")
def start(episode: str):
    if episode not in EPISODES:
        raise HTTPException(404, "Unknown episode")
    with lock:
        if job["status"] == "running":
            raise HTTPException(409, "Render already running")
        ident = uuid.uuid4().hex
        job.update(status="running", stage="audio", progress=0, log=[], id=ident, started_at=time.monotonic(), stage_at=time.monotonic(), finished_at=None)
    threading.Thread(target=run_episode, args=(episode, ident), daemon=True).start()
    return status()

@router.post("/approve-test-refs")
def approve():
    with lock:
        if job["status"] == "running":
            raise HTTPException(409, "Render already running")
        try:
            return {key: install(key, ROOT / "outputs/archive13_test01/refs" / (key + ".png")) for key in ("kane", "ellis")}
        except (OSError, ValueError) as exc:
            raise HTTPException(400, str(exc))

@router.get("/video")
def video():
    with lock:
        if job["status"] != "done":
            raise HTTPException(404, "Render not ready")
        path = ROOT / "outputs" / ("gool_" + job["id"]) / "final.mp4"
    return FileResponse(path, media_type="video/mp4")
