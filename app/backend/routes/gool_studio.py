"""Local GOOL episode runner. One job at a time in this backend process."""
import json
import os
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from fastapi import APIRouter, HTTPException, Body, File, Request, UploadFile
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

def run_episode(episode, ident, review=False, resume=False, aspect="9:16", intro=True, resolution=1080, fps=24, script_path=None):
    out = ROOT / "outputs" / ("gool_" + ident)
    env = os.environ.copy()
    env["PATH"] = str(ROOT / "app/runtime/ffmpeg") + os.pathsep + env.get("PATH", "")
    env["PYTHONUTF8"] = "1"
    env["PYTHONUNBUFFERED"] = "1"
    try:
        for index, stage in enumerate(STAGES):
            if resume and index < 3:
                continue
            with lock:
                job.update(stage=stage, stage_at=time.monotonic(), progress=round(index * 100 / len(STAGES)))
            if stage == "audio":
                cmd = [sys.executable, "-m", "gool.render_dialogue", str(script_path or (ROOT / "gool/episodes" / EPISODES[episode])), "--out", str(out)]
            else:
                cmd = [sys.executable, str(ROOT / "scripts/render_story.py"), str(out / "story.json"), "--out", str(out), "--stage", stage]
            with subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace") as proc:
                for line in proc.stdout:
                    with lock:
                        job["log"] = (job["log"] + [line.rstrip()])[-100:]
                if proc.wait():
                    raise RuntimeError(f"Stage {stage} failed: exit {proc.returncode}")
            if stage == "audio":
                story_path = out / "story.json"
                story = json.loads(story_path.read_text(encoding="utf-8"))
                if script_path:
                    (out / "approved_episode.json").write_text(Path(script_path).read_text(encoding="utf-8"), encoding="utf-8")
                story["aspect_ratio"] = aspect
                story["output_resolution"] = resolution
                story["output_fps"] = fps
                if script_path:
                    requested = json.loads(Path(script_path).read_text(encoding="utf-8")).get("target_seconds")
                    durations = json.loads((out / "audio/durations.json").read_text(encoding="utf-8"))
                    actual = sum(durations) + .35 * len(durations)
                    with lock:
                        job["log"].append(f"Target: {requested}s; estimated actual episode: {actual:.1f}s (without intro)")
                        job["target_seconds"] = requested
                        job["estimated_video_seconds"] = round(actual, 1)
                    if requested and abs(actual-requested) > max(3, requested*.15):
                        revised = json.loads(Path(script_path).read_text(encoding="utf-8"))
                        with lock:
                            drafts[revised["id"]] = revised
                            job.update(status="script_ready", script=revised, finished_at=time.monotonic())
                            job["log"].append("Хронометраж не совпадает. Исправьте сценарий или создайте новый; GPU не запускался.")
                        return
                story["gool_intro"] = intro and episode == "archive13"
                story_path.write_text(json.dumps(story, ensure_ascii=False, indent=2), encoding="utf-8")
            if review and stage == "keyframes":
                with lock:
                    job.update(status="review", progress=round(300 / len(STAGES)))
                return
        if not (out / "final.mp4").is_file():
            raise RuntimeError("Final MP4 missing")
        story = json.loads((out / "story.json").read_text(encoding="utf-8"))
        if story.get("gool_intro"):
            subprocess.run([sys.executable, "-c", "from pathlib import Path; from gool.series_intro import prepend_archive_intro; import sys; prepend_archive_intro(Path(sys.argv[1]))", str(out / "final.mp4")], cwd=ROOT, env=env, check=True)
        approved_path = out / "approved_episode.json"
        if approved_path.is_file():
            from gool.story_writer import approve
            approve(json.loads(approved_path.read_text(encoding="utf-8")))
        with lock:
            job.update(status="done", progress=100, finished_at=time.monotonic())
    except Exception as exc:
        with lock:
            job.update(status="error", finished_at=time.monotonic())
            job["log"].append(str(exc))

@router.post("/start/{episode}")
def start(episode: str, review: bool = False, aspect: str = "9:16", intro: bool = True, resolution: int = 1080, fps: int = 24):
    if resolution not in (480, 720, 1080) or fps not in (24, 30, 48, 60):
        raise HTTPException(400, "Unsupported output settings")
    if aspect not in ("9:16", "16:9", "1:1"):
        raise HTTPException(400, "Unsupported aspect ratio")
    if episode not in EPISODES:
        raise HTTPException(404, "Unknown episode")
    with lock:
        if job["status"] in ("running", "review"):
            raise HTTPException(409, "Render already running")
        ident = uuid.uuid4().hex
        for key in ("repair_source", "script", "target_seconds", "estimated_video_seconds"):
            job.pop(key, None)
        job.update(status="running", stage="audio", progress=0, log=[], id=ident, episode=episode, started_at=time.monotonic(), stage_at=time.monotonic(), finished_at=None)
    threading.Thread(target=run_episode, args=(episode, ident, review, False, aspect, intro, resolution, fps), daemon=True).start()
    return status()


@router.get("/characters")
def characters():
    canon = json.loads((ROOT / "gool/canon.json").read_text(encoding="utf-8"))
    return [{"key": k, "name": c["name"], "series": c["series"], "description": c["description"],
             "approved": (ROOT / "assets/characters" / k / "approved.png").is_file(),
             "candidate": (ROOT / "assets/characters" / k / "candidate.png").is_file()}
            for k, c in canon["characters"].items()]

def character_info(key):
    canon = json.loads((ROOT / "gool/canon.json").read_text(encoding="utf-8"))
    if key not in canon["characters"]:
        raise HTTPException(404, "Unknown character")
    return canon, canon["characters"][key], ROOT / "assets/characters" / key

@router.get("/characters/{key}/image")
def character_image(key: str, approved: bool = False):
    _, _, folder = character_info(key)
    path = folder / ("approved.png" if approved else "candidate.png")
    if not path.is_file():
        raise HTTPException(404, "Image unavailable")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-store"})

@router.post("/characters/{key}/generate")
def generate_character(key: str, payload: dict = Body(default={})):
    canon, ch, folder = character_info(key)
    description = str(payload.get("description", ch["description"])).strip()
    if not description or len(description) > 4000:
        raise HTTPException(400, "Invalid character description")
    with lock:
        if job["status"] in ("running", "review"):
            raise HTTPException(409, "Render already running")
        if (folder / "approved.png").exists():
            raise HTTPException(409, "Character already approved")
        job.update(status="running", stage="refs", progress=0, log=[], id=None,
                   started_at=time.monotonic(), stage_at=time.monotonic(), finished_at=None)
    def worker():
        tmp = folder / "candidate_tmp.png"
        try:
            from scripts.render_story import comfy
            from app.backend.pipeline.image_client import ImageClient
            from PIL import Image
            import secrets
            folder.mkdir(parents=True, exist_ok=True)
            comfy()
            prompt = ("Single full body character, exactly one anthropomorphic animal, standing facing camera, "
                      "plain studio background, expressive face, no text, " + description + ", " +
                      canon["series"][ch["series"]]["style"])
            ImageClient("schnell").generate(prompt, tmp, 768, 1344, seed=secrets.randbelow(2**31))
            with Image.open(tmp) as im:
                im.verify()
            tmp.replace(folder / "candidate.png")
            (folder / "candidate_description.txt").write_text(description, encoding="utf-8")
            with lock:
                job.update(status="idle", progress=100, finished_at=time.monotonic())
                job["log"].append(ch["name"] + ": образ готов к утверждению")
        except Exception as exc:
            with lock:
                job.update(status="error", finished_at=time.monotonic())
                job["log"].append(str(exc))
        finally:
            tmp.unlink(missing_ok=True)
    threading.Thread(target=worker, daemon=True).start()
    return status()

@router.post("/characters/{key}/unapprove")
def unapprove_character(key: str):
    _, _, folder = character_info(key)
    with lock:
        if job["status"] in ("running", "review"):
            raise HTTPException(409, "Render already running")
        source = folder / "approved.png"
        if not source.is_file():
            raise HTTPException(404, "Approved image unavailable")
        history = folder / "history"
        history.mkdir(exist_ok=True)
        import shutil
        shutil.copyfile(source, folder / "candidate.png")
        source.replace(history / (uuid.uuid4().hex + ".png"))
    return status()

@router.post("/characters/{key}/approve")
def approve_character(key: str):
    _, _, folder = character_info(key)
    with lock:
        if job["status"] in ("running", "review"):
            raise HTTPException(409, "Render already running")
        try:
            install(key, folder / "candidate.png")
        except (OSError, ValueError) as exc:
            raise HTTPException(400, str(exc))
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

@router.get("/frames")
def frames():
    with lock:
        if job["status"] != "review":
            raise HTTPException(409, "Storyboard not ready")
        out = ROOT / "outputs" / ("gool_" + job["id"])
        story = json.loads((out / "story.json").read_text(encoding="utf-8"))
        from hashlib import sha256
        journal = out / "frame_review.json"
        reviews = json.loads(journal.read_text(encoding="utf-8")) if journal.exists() else {}
        result = []
        for i, sc in enumerate(story["scenes"], 1):
            image = out / "keyframes" / f"{i:02d}.png"
            digest = sha256(image.read_bytes()).hexdigest() if image.is_file() else None
            result.append({"number": i, "prompt": sc.get("keyframe") or sc.get("prompt", ""),
                           "digest": digest, "review": reviews.get(str(i), {}).get(digest or "", None),
                           "director": {k: sc.get(k, "") for k in ("camera", "lighting", "wardrobe", "location_id")},
                           "locations": story.get("locations", {})})
        return result

@router.post("/frames/{number}/verdict")
def frame_verdict(number: int, payload: dict = Body(...)):
    from hashlib import sha256
    reasons = payload.get("reasons", [])
    verdict = payload.get("verdict")
    allowed = {"identity", "anatomy", "outfit", "location", "pose", "other"}
    if verdict not in ("approved", "wrong") or not isinstance(reasons, list) or any(not isinstance(x, str) or x not in allowed for x in reasons):
        raise HTTPException(400, "Invalid verdict")
    if verdict == "wrong" and not reasons:
        raise HTTPException(400, "Select a reason")
    with lock:
        if job["status"] != "review" or number < 1:
            raise HTTPException(409, "Storyboard not ready")
        out = ROOT / "outputs" / ("gool_" + job["id"])
        image = out / "keyframes" / f"{number:02d}.png"
        if not image.is_file():
            raise HTTPException(404, "Frame unavailable")
        digest = sha256(image.read_bytes()).hexdigest()
        if payload.get("digest") != digest:
            raise HTTPException(409, "Frame changed; reload review")
        path = out / "frame_review.json"
        reviews = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        entry = {"verdict": verdict, "reasons": sorted(set(reasons)) if verdict == "wrong" else [], "at": time.time()}
        reviews.setdefault(str(number), {})[digest] = entry
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(reviews, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
        return entry

@router.post("/frames/{number}/director")
def frame_director(number: int, payload: dict = Body(...)):
    fields = ("camera", "lighting", "wardrobe", "location_id")
    if any(not isinstance(payload.get(k, ""), str) or len(payload.get(k, "")) > 1000 for k in fields):
        raise HTTPException(400, "Invalid director notes")
    description = payload.get("location_description", "")
    if not isinstance(description, str) or len(description) > 2000:
        raise HTTPException(400, "Invalid location description")
    with lock:
        if job["status"] != "review":
            raise HTTPException(409, "Storyboard not ready")
        out = ROOT / "outputs" / ("gool_" + job["id"])
        path = out / "story.json"
        story = json.loads(path.read_text(encoding="utf-8"))
        if not 1 <= number <= len(story["scenes"]):
            raise HTTPException(404, "Scene unavailable")
        scene = story["scenes"][number-1]
        location = payload.get("location_id", "").strip()
        locations = story.setdefault("locations", {})
        if location and description.strip():
            locations[location] = description.strip()
        if location and location not in locations:
            raise HTTPException(400, "Provide location description")
        for key in fields:
            scene[key] = payload.get(key, "").strip()
        # Notes affect the next render, not the existing image.
        tmp = path.with_suffix(".director.tmp")
        tmp.write_text(json.dumps(story, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
        # Shared locations may affect any scene; invalidate motion cache.
        for folder in ("clips", "smooth"):
            for clip in (out / folder).glob("*.mp4"):
                clip.unlink()
        return {"saved": True}

@router.get("/frames/{number}")
def frame(number: int):
    with lock:
        if job["status"] != "review" or number < 1:
            raise HTTPException(404, "Frame unavailable")
        path = ROOT / "outputs" / ("gool_" + job["id"]) / "keyframes" / f"{number:02d}.png"
        if not path.is_file():
            raise HTTPException(404, "Frame unavailable")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-store"})

@router.post("/resume")
def resume(intro: bool | None = None):
    with lock:
        if job["status"] != "review":
            raise HTTPException(409, "Storyboard not ready")
        episode, ident = job["episode"], job["id"]
        from hashlib import sha256
        out = ROOT / "outputs" / ("gool_" + ident)
        story = json.loads((out / "story.json").read_text(encoding="utf-8"))
        journal = out / "frame_review.json"
        reviews = json.loads(journal.read_text(encoding="utf-8")) if journal.exists() else {}
        blocked = []
        for i in range(1, len(story["scenes"]) + 1):
            image = out / "keyframes" / f"{i:02d}.png"
            if not image.is_file():
                blocked.append(i)
                continue
            digest = sha256(image.read_bytes()).hexdigest()
            if reviews.get(str(i), {}).get(digest, {}).get("verdict") == "wrong":
                blocked.append(i)
        if blocked:
            raise HTTPException(409, "Исправьте отсутствующие или бракованные кадры: " + ", ".join(map(str, blocked)))
        if intro is not None:
            path = ROOT / "outputs" / ("gool_" + ident) / "story.json"
            story = json.loads(path.read_text(encoding="utf-8"))
            story["gool_intro"] = bool(intro and (episode == "archive13" or (episode is None and story.get("gool_intro"))))
            path.write_text(json.dumps(story, ensure_ascii=False, indent=2), encoding="utf-8")
        job.update(status="running")
    threading.Thread(target=run_episode, args=(episode, ident, False, True), daemon=True).start()
    return status()

@router.post("/frames/{number}/repair")
def repair_frame(number: int, payload: dict = Body(...)):
    prompt = str(payload.get("prompt", "")).strip()
    region = payload.get("region")
    character = payload.get("character")
    if not prompt or len(prompt)>4000 or (character is not None and not isinstance(character, str)):
        raise HTTPException(400,"Invalid repair settings")
    if not isinstance(region,list) or len(region)!=4 or not all(isinstance(v,(int,float)) and 0<=v<=1 for v in region) or region[2]-region[0]<0.03 or region[3]-region[1]<0.03:
        raise HTTPException(400,"Select a valid rectangle")
    with lock:
        if job["status"]!="review":
            raise HTTPException(409,"Storyboard not ready")
        out=ROOT/"outputs"/("gool_"+job["id"])
        path=out/"story.json"
        story=json.loads(path.read_text(encoding="utf-8"))
        frame=out/"keyframes"/f"{number:02d}.png"
        if not 1<=number<=len(story["scenes"]) or not frame.is_file():
            raise HTTPException(404,"Frame unavailable")
        if character is not None:
            from gool.reference_library import reference_path
            if character not in story.get("characters", {}) or not reference_path(character).is_file():
                raise HTTPException(400, "Approved reference unavailable for this character")
        job.update(status="running",stage="keyframes",stage_at=time.monotonic(),frame_error=None)
        job["log"].append(f"Локальное исправление сцены {number}")
    def worker():
        tmp=frame.with_name(frame.stem+"_repair_tmp.png")
        try:
            from scripts.render_story import comfy
            comfy()
            cmd=[sys.executable,str(ROOT/"scripts/repair_frame.py"),str(frame),str(tmp),"--prompt",prompt,"--region",*map(str,region)]
            if character: cmd+=["--character",character]
            result=subprocess.run(cmd,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",errors="replace",timeout=1900)
            with lock: job["log"].extend(result.stdout.splitlines()[-30:])
            if result.returncode or not tmp.is_file() or tmp.read_bytes()==frame.read_bytes():
                raise RuntimeError("Исправление не создало новый кадр")
            from PIL import Image
            with Image.open(tmp) as im: im.verify()
            backup=out/"repair_history"/f"{number:02d}_{uuid.uuid4().hex}.png"
            backup.parent.mkdir(exist_ok=True)
            backup.write_bytes(frame.read_bytes())
            story["scenes"][number-1]["gool_force_keyframe"]=True
            path.write_text(json.dumps(story,ensure_ascii=False,indent=2),encoding="utf-8")
            tmp.replace(frame)
            for j in range(number,len(story["scenes"])+1):
                if j!=number and not story["scenes"][j-1].get("continue",story.get("continue_from_previous",False)): break
                for folder in ("clips","smooth"):
                    (out/folder/f"{j:02d}.mp4").unlink(missing_ok=True)
            with lock: job["log"].append(f"Сцена {number}: исправление сохранено")
        except Exception as exc:
            with lock:
                job["frame_error"]=str(exc)
                job["log"].append(str(exc))
        finally:
            tmp.unlink(missing_ok=True)
            with lock: job.update(status="review")
    threading.Thread(target=worker,daemon=True).start()
    return status()

@router.post("/frames/{number}/regenerate")
def regenerate(number: int, prompt: str | None = Body(default=None, embed=True)):
    with lock:
        if job["status"] != "review":
            raise HTTPException(409, "Storyboard not ready")
        out = ROOT / "outputs" / ("gool_" + job["id"])
        story_path = out / "story.json"
        story = json.loads(story_path.read_text(encoding="utf-8"))
        if not 1 <= number <= len(story["scenes"]):
            raise HTTPException(404, "Unknown scene")
        original_story = story_path.read_text(encoding="utf-8")
        frame_path = out / "keyframes" / f"{number:02d}.png"
        original_frame = frame_path.read_bytes() if frame_path.is_file() else None
        sc = story["scenes"][number - 1]
        if prompt is not None:
            if not prompt.strip() or len(prompt) > 4000:
                raise HTTPException(400, "Invalid scene description")
            sc["keyframe"] = prompt.strip()
        sc["gool_force_keyframe"] = True
        sc["keyframe_seed"] = int(sc.get("keyframe_seed", 2000 + number)) + 1
        story_path.write_text(json.dumps(story, ensure_ascii=False, indent=2), encoding="utf-8")
        job.update(status="running", stage="keyframes", stage_at=time.monotonic(), frame_error=None)
        job["log"].append(f"Перегенерация сцены {number}: начало")
    def worker():
        try:
            env = os.environ.copy()
            env["PYTHONUTF8"] = "1"
            env["PATH"] = str(ROOT / "app/runtime/ffmpeg") + os.pathsep + env.get("PATH", "")
            result = subprocess.run([sys.executable, str(ROOT / "scripts/render_story.py"), str(story_path), "--out", str(out), "--stage", "keyframes", "--only", str(number)], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
            with lock:
                job["log"].extend(result.stdout.splitlines()[-50:])
            if result.returncode or not frame_path.is_file() or frame_path.read_bytes() == original_frame:
                raise RuntimeError(f"Сцена {number}: новый кадр не создан (код {result.returncode})")
            with lock:
                job["log"].append(f"Сцена {number}: новый кадр сохранён")
        except Exception as exc:
            with lock:
                story_path.write_text(original_story, encoding="utf-8")
                if original_frame is not None:
                    frame_path.write_bytes(original_frame)
                job["frame_error"] = str(exc)
                job["log"].append(str(exc))
        finally:
            with lock:
                job.update(status="review")
    threading.Thread(target=worker, daemon=True).start()
    return status()

@router.get("/projects")
def projects():
    result = []
    for out in (ROOT / "outputs").glob("gool_*"):
        if not out.is_dir() or not (out / "final.mp4").is_file():
            continue
        ident = out.name.removeprefix("gool_")
        if len(ident) != 32 or any(c not in "0123456789abcdef" for c in ident):
            continue
        result.append({"id": ident, "editable": (out / "story.json").is_file(), "modified": (out / "final.mp4").stat().st_mtime})
    return sorted(result, key=lambda p: p["modified"], reverse=True)

@router.get("/projects/{ident}/video")
def project_video(ident: str):
    if len(ident) != 32 or any(c not in "0123456789abcdef" for c in ident):
        raise HTTPException(404, "Unknown project")
    path = ROOT / "outputs" / ("gool_" + ident) / "final.mp4"
    if not path.is_file():
        raise HTTPException(404, "Video unavailable")
    return FileResponse(path, media_type="video/mp4")

@router.post("/projects/{ident}/edit")
def edit_project(ident: str):
    import shutil
    if len(ident) != 32 or any(c not in "0123456789abcdef" for c in ident):
        raise HTTPException(404, "Unknown project")
    source = ROOT / "outputs" / ("gool_" + ident)
    if not (source / "story.json").is_file() or not (source / "final.mp4").is_file():
        raise HTTPException(404, "Project unavailable")
    with lock:
        if job["status"] in ("running", "review"):
            raise HTTPException(409, "Another project is active")
        new_id = uuid.uuid4().hex
        job.update(status="running", stage="keyframes", progress=0, log=[], id=new_id,
                   episode=None, repair_source=ident, started_at=time.monotonic(), stage_at=time.monotonic(), finished_at=None)
    def worker():
        try:
            target = ROOT / "outputs" / ("gool_" + new_id)
            shutil.copytree(source, target, ignore=shutil.ignore_patterns("final.mp4", "segments", "picture.mp4", "approved_episode.json"))
            with lock:
                job.update(status="review", progress=round(300 / len(STAGES)))
        except Exception as exc:
            with lock:
                job.update(status="error", finished_at=time.monotonic())
                job["log"].append(str(exc))
    threading.Thread(target=worker, daemon=True).start()
    return status()

@router.post("/discard-review")
def discard_review():
    with lock:
        if job["status"] != "review":
            raise HTTPException(409, "No review active")
        job.update(status="idle", stage="", progress=0, id=None, finished_at=time.monotonic())
    return status()

@router.put("/frames/{number}/image")
async def replace_frame_image(number: int, data: bytes = Body(media_type="application/octet-stream")):
    import io
    from PIL import Image
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(413, "Image too large")
    with lock:
        if job["status"] != "review":
            raise HTTPException(409, "Storyboard not ready")
        out = ROOT / "outputs" / ("gool_" + job["id"])
        story = json.loads((out / "story.json").read_text(encoding="utf-8"))
        if not 1 <= number <= len(story["scenes"]):
            raise HTTPException(404, "Unknown scene")
        dest = out / "keyframes" / f"{number:02d}.png"
        tmp = dest.with_suffix(".replacement.png")
        try:
            with Image.open(io.BytesIO(data)) as img:
                if img.width * img.height > 24000000:
                    raise ValueError("Image dimensions too large")
                img.convert("RGB").save(tmp, format="PNG")
            tmp.replace(dest)
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            tmp.unlink(missing_ok=True)
            raise HTTPException(400, str(exc))
        for j in range(number, len(story["scenes"]) + 1):
            if j != number and not story["scenes"][j-1].get("continue", story.get("continue_from_previous", False)):
                break
            for folder in ("clips", "smooth"):
                (out / folder / f"{j:02d}.mp4").unlink(missing_ok=True)
    return {"ok": True}

@router.post("/projects/{ident}/repair")
def repair_project(ident: str, start: float, end: float, data: bytes = Body(media_type="application/octet-stream")):
    from gool.repair import replace
    if len(ident) != 32 or any(c not in "0123456789abcdef" for c in ident):
        raise HTTPException(404, "Unknown project")
    source = ROOT / "outputs" / ("gool_" + ident) / "final.mp4"
    if not source.is_file():
        raise HTTPException(404, "Video unavailable")
    if not data or len(data) > 200 * 1024 * 1024:
        raise HTTPException(400, "Invalid replacement size")
    with lock:
        if job["status"] in ("running", "review"):
            raise HTTPException(409, "Another project is active")
        new_id = uuid.uuid4().hex
        job.update(status="running", stage="edit", progress=0, log=[], id=new_id, repair_source=ident,
                   started_at=time.monotonic(), stage_at=time.monotonic(), finished_at=None)
    def worker():
        import tempfile
        try:
            target = ROOT / "outputs" / ("gool_" + new_id)
            target.mkdir(parents=True, exist_ok=False)
            with tempfile.TemporaryDirectory(dir=target) as tmp:
                clip = Path(tmp) / "replacement.mp4"
                clip.write_bytes(data)
                replace(source, target / "final.mp4", [{"start": start, "end": end, "clip": str(clip)}])
            with lock:
                job.update(status="done", progress=100, finished_at=time.monotonic())
        except Exception as exc:
            with lock:
                job.update(status="error", finished_at=time.monotonic())
                job["log"].append(str(exc))
    threading.Thread(target=worker, daemon=True).start()
    return status()

@router.post("/projects/import")
def import_video(data: bytes = Body(media_type="application/octet-stream")):
    from gool.repair import probe
    import shutil
    if not data or len(data) > 200 * 1024 * 1024:
        raise HTTPException(400, "MP4 must be between 1 byte and 200 MB")
    ident = uuid.uuid4().hex
    target = ROOT / "outputs" / ("gool_" + ident)
    target.mkdir(parents=True, exist_ok=False)
    try:
        path = target / "final.mp4"
        path.write_bytes(data)
        info = probe(path)
        if not any(s.get("codec_type") == "video" for s in info["streams"]):
            raise ValueError("No video stream")
        if "mp4" not in info["format"]["format_name"].split(","):
            raise ValueError("Expected MP4 container")
    except Exception as exc:
        shutil.rmtree(target, ignore_errors=True)
        raise HTTPException(400, str(exc))
    return {"id": ident}

drafts = {}
@router.post("/scripts/draft")
def draft_script(series: str, seconds: int, idea: str = Body(default="", embed=True)):
    from gool.story_writer import draft
    with lock:
        if job["status"] in ("running", "review"):
            raise HTTPException(409, "Another project is active")
        for key in ("script", "repair_source", "target_seconds", "estimated_video_seconds"):
            job.pop(key, None)
        job.update(status="running", stage="script", progress=0, log=[], id=None,
                   started_at=time.monotonic(), stage_at=time.monotonic(), finished_at=None)
    def worker():
        try:
            result = draft(series, seconds, idea)
            with lock:
                drafts[result["id"]] = result
                job.update(status="script_ready", script=result, finished_at=time.monotonic())
        except Exception as exc:
            with lock:
                job.update(status="error", finished_at=time.monotonic())
                job["log"].append(str(exc))
    threading.Thread(target=worker, daemon=True).start()
    return status()

@router.post("/scripts/{ident}/render")
def render_script(ident: str, review: bool = True, aspect: str = "9:16",
                  intro: bool = True, resolution: int = 1080, fps: int = 24):
    from gool.story_writer import approve
    if aspect not in ("9:16","16:9","1:1") or resolution not in (480,720,1080) or fps not in (24,30,48,60):
        raise HTTPException(400, "Invalid output settings")
    with lock:
        if job["status"] in ("running","review"):
            raise HTTPException(409, "Another project is active")
        if job["status"] != "script_ready" or job.get("script", {}).get("id") != ident:
            raise HTTPException(409, "Select the current draft before rendering")
        story = drafts.get(ident)
        if story is None:
            raise HTTPException(404, "Draft unavailable")
        folder = ROOT / "outputs" / "approved_scripts"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (ident + ".json")
        path.write_text(json.dumps(story, ensure_ascii=False, indent=2), encoding="utf-8")
        new_id = uuid.uuid4().hex
        job.pop("script", None)
        job.pop("repair_source", None)
        job.pop("target_seconds", None)
        job.pop("estimated_video_seconds", None)
        job.update(status="running", stage="audio", progress=0, log=[], id=new_id,
                   episode=story["series"], started_at=time.monotonic(), stage_at=time.monotonic(), finished_at=None)
    threading.Thread(target=run_episode,args=(story["series"],new_id,review,False,aspect,intro,resolution,fps,path),daemon=True).start()
    return status()

@router.post("/retry-render")
def retry_render():
    with lock:
        if job["status"] != "error" or not job.get("id"):
            raise HTTPException(409, "No failed render to resume")
        ident = job["id"]
        out = ROOT / "outputs" / ("gool_" + ident)
        if not (out / "story.json").is_file() or not (out / "audio/durations.json").is_file():
            raise HTTPException(409, "Audio preparation incomplete; start a new render")
        if job.get("stage") not in ("clips", "smooth", "music", "edit"):
            raise HTTPException(409, "Only animation or montage failures can be resumed")
        episode = job.get("episode")
        job.update(status="running", finished_at=None, stage_at=time.monotonic())
    threading.Thread(target=run_episode, args=(episode, ident, False, True), daemon=True).start()
    return status()

@router.put("/scripts/{ident}")
def edit_script(ident: str, revised: dict = Body(...)):
    from gool.compile_episode import compile_episode, read_json
    with lock:
        if job["status"] != "script_ready" or ident not in drafts or job.get("script", {}).get("id") != ident:
            raise HTTPException(409, "Draft not ready")
        original = drafts[ident]
        candidate = {**original, **{k: revised[k] for k in ("title","scenes","continuity_summary") if k in revised}}
        try:
            compile_episode(read_json(ROOT / "gool/canon.json"), candidate)
            if not candidate.get("continuity_summary", "").strip():
                raise ValueError("Continuity summary required")
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise HTTPException(400, str(exc))
        drafts[ident] = candidate
        job["script"] = candidate
    return status()


@router.get("/presenter")
def presenter_status():
    from gool.host import status as host_status, ASSETS
    data = host_status()
    data["transcript"] = (ASSETS / "voice.txt").read_text(encoding="utf-8") if data["voice_ready"] else ""
    return data

@router.post("/presenter/portrait")
async def presenter_portrait(request: __import__("fastapi").Request):
    from gool.host import ASSETS
    from PIL import Image
    from io import BytesIO
    data = await request.body()
    if len(data) > 20 * 1024 * 1024:
        raise HTTPException(413, "Portrait too large")
    try:
        with Image.open(BytesIO(data)) as im:
            if im.width * im.height > 24000000:
                raise ValueError("Image too large")
            portrait = im.convert("RGB")
    except (OSError, ValueError):
        raise HTTPException(400, "Invalid portrait")
    with lock:
        ASSETS.mkdir(parents=True, exist_ok=True)
        tmp = ASSETS / "portrait.tmp"
        portrait.save(tmp, format="PNG")
        tmp.replace(ASSETS / "portrait.png")
    return {"saved": True}

@router.get("/presenter/portrait")
def presenter_image():
    from gool.host import ASSETS
    path = ASSETS / "portrait.png"
    if not path.is_file():
        raise HTTPException(404, "Portrait not installed")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.post("/presenter/voice")
async def presenter_voice(request: __import__("fastapi").Request, transcript: str):
    from gool.host import ASSETS
    if not transcript.strip() or len(transcript) > 12000:
        raise HTTPException(400, "Provide the exact recording transcript")
    data = await request.body()
    if not data or len(data) > 30 * 1024 * 1024:
        raise HTTPException(400, "Invalid audio size")
    with lock:
        if job["status"] == "running":
            raise HTTPException(409, "Studio is busy")
        ASSETS.mkdir(parents=True, exist_ok=True)
        source = ASSETS / "voice_upload.tmp"
        target = ASSETS / "voice_pending.wav"
        try:
            source.write_bytes(data)
            ffmpeg = ROOT / "app/runtime/ffmpeg/ffmpeg.exe"
            subprocess.run([str(ffmpeg) if ffmpeg.exists() else "ffmpeg", "-y", "-i", str(source),
                            "-t", "120", "-vn", "-ac", "1", "-ar", "24000", str(target)],
                           check=True, capture_output=True, timeout=60)
            import wave
            with wave.open(str(target), "rb") as audio:
                if audio.getnframes() / audio.getframerate() < 3:
                    raise ValueError("Recording too short")
            target.replace(ASSETS / "voice.wav")
            (ASSETS / "voice.txt").write_text(transcript.strip(), encoding="utf-8")
        except (OSError, ValueError, subprocess.SubprocessError):
            raise HTTPException(400, "Cannot decode recording or recording too short")
        finally:
            source.unlink(missing_ok=True)
            target.unlink(missing_ok=True)
    return {"saved": True}

@router.get("/presenter/voice")
def presenter_voice_preview():
    from gool.host import ASSETS
    path = ASSETS / "voice.wav"
    if not path.is_file():
        raise HTTPException(404, "Voice not installed")
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "no-store"})


@router.post("/presenter/render")
def presenter_render(payload: dict = Body(...)):
    from gool.host import ASSETS, status as host_status
    from datetime import date
    if not host_status()["voice_ready"]:
        raise HTTPException(400, "Save voice first")
    audio_only = payload.get("audio_only") is True
    script = str(payload.get("text", "")).strip()
    try:
        day = date.fromisoformat(payload.get("date", ""))
    except (ValueError, TypeError):
        raise HTTPException(400, "Invalid date")
    if not script or len(script) > 5000 or (not audio_only and not (ASSETS / "portrait.png").is_file()):
        raise HTTPException(400, "Import portrait and enter script")
    with lock:
        if job["status"] in ("running", "review"):
            raise HTTPException(409, "Studio busy")
        ident = uuid.uuid4().hex
        job.update(status="running", stage="audio", progress=5, id=ident, log=["Загрузка модели и синтез речи"], repair_source=None, presenter_audio_only=audio_only)
    def worker():
        try:
            out = ROOT / "outputs" / ("gool_" + ident)
            out.mkdir(parents=True, exist_ok=False)
            (out / "script.txt").write_text(script, encoding="utf-8")
            audio = out / "voice.wav"
            voice_python = ROOT / "app/runtime/presenter/venv/Scripts/python.exe"
            if not voice_python.is_file():
                raise RuntimeError("Presenter voice environment is missing")
            with (out / "voice.log").open("wb") as diagnostic:
                result = subprocess.run([str(voice_python), "-m", "gool.host", "--script", str(out / "script.txt"), "--output", str(audio)], cwd=str(ROOT), stdout=diagnostic, stderr=subprocess.STDOUT, timeout=1800)
            if result.returncode:
                raise RuntimeError((out / "voice.log").read_bytes()[-8000:].decode("utf-8", errors="replace"))
            if audio_only:
                job.update(status="done", progress=100, stage="audio", log=["Озвучка готова"])
                return
            job.update(stage="edit", progress=60, log=["Озвучка готова. Анимация ведущего и сборка студии"])
            from gool.presenter_animation import render
            render(ROOT, ASSETS / "portrait.png", audio, out, day)
            job.update(status="done", progress=100, stage="edit")
        except Exception as exc:
            job.update(status="error", log=[str(exc)])
    threading.Thread(target=worker, daemon=True).start()
    return dict(job)

@router.get("/presenter/generated-audio/{ident}")
def presenter_generated_audio(ident: str):
    if len(ident) != 32 or any(ch not in "0123456789abcdef" for ch in ident):
        raise HTTPException(400, "Invalid job id")
    path = ROOT / "outputs" / ("gool_" + ident) / "voice.wav"
    if not path.is_file():
        raise HTTPException(404, "Audio not ready")
    return FileResponse(path, media_type="audio/wav")


@router.post("/presenter/preview")
def presenter_preview(request: Request, first: UploadFile = File(...), second: UploadFile = File(...)):
    """Run a separate two-shot preview, never overwriting the first episode."""
    from gool import presenter_preview as preview
    origin = request.headers.get("origin")
    if origin not in (None, "null", "http://localhost:5173", "http://127.0.0.1:5173") or request.headers.get("x-gool-studio") != "presenter-preview":
        raise HTTPException(403, "Use the local Studio interface")
    with lock:
        if job["status"] in ("running", "review"):
            raise HTTPException(409, "Студия уже занята.")
    try:
        config = preview.local_sources(ROOT)
        pictures = preview.prepare_images(first.file.read(preview.MAX_IMAGE + 1), second.file.read(preview.MAX_IMAGE + 1))
    except (OSError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc

    with lock:
        if job["status"] in ("running", "review"):
            raise HTTPException(409, "Студия уже занята.")
        ident = uuid.uuid4().hex
        now = time.monotonic()
        job.clear()
        job.update(status="running", stage="presenter_preview", progress=5, id=ident,
                   log=["Пробный фрагмент: сцены 7 и 8"], started_at=now, stage_at=now, finished_at=None)
    def emit(message):
        with lock:
            job["log"].append(message)
            if message.startswith("Готова сцена"):
                job["progress"] += 40
    def worker():
        try:
            preview.render(config, pictures, ROOT / "outputs" / ("gool_" + ident), emit)
        except Exception as exc:
            with lock:
                job.update(status="error", finished_at=time.monotonic())
                job["log"].append(str(exc))
        else:
            with lock:
                job.update(status="done", progress=100, finished_at=time.monotonic())
                job["log"].append("Пробный фрагмент готов. Первый выпуск не изменён.")
    threading.Thread(target=worker, daemon=True).start()
    return status()
