"""Draft episodes locally with Ollama; only explicit approval updates continuity."""
import json
import math
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MEMORY = ROOT / "outputs" / "series_memory"
CANON = {"archive13": "archive13_s01e01_p1.json", "relationships": "relationships_s01e01.json"}

def read_memory(series):
    path = MEMORY / (series + ".json")
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []

def draft(series, seconds, idea=""):
    if series not in CANON or not 15 <= seconds <= 600:
        raise ValueError("Invalid series or duration")
    canon = json.loads((ROOT / "gool/episodes" / CANON[series]).read_text(encoding="utf-8"))
    memory = read_memory(series)
    other = {key: [{"title": x["title"], "summary": x.get("summary","")} for x in read_memory(key)] for key in CANON if key != series}
    count = math.ceil(seconds / 4)
    prompt = f"""Write a new episode of this Russian animated series.
Canonical episode and JSON schema: {json.dumps(canon, ensure_ascii=False)}
Approved previous episodes: {json.dumps([{"id": x["id"], "title": x["title"], "summary": x.get("summary","")} for x in memory], ensure_ascii=False)}
Other series continuity: {json.dumps(other, ensure_ascii=False)}
User direction: {idea}
Target duration excluding intro: {seconds} seconds. Plan approximately {count} shots,
each 2-5 seconds, total spoken Russian words at most {int(seconds*1.7)}.
Do not stretch a short script with silence. Preserve established characters and unresolved mysteries.
Return JSON only with title, scenes (same schema as canonical episode, English visual prompt,
Russian dialogue, canonical cast and speaker IDs), and continuity_summary in Russian.
Each scene must contain cast, prompt, lines. Do not invent new audio asset IDs."""
    payload = json.dumps({"model":"gemma3:4b","prompt":prompt,"format":"json","stream":False,
                          "options":{"num_ctx":8192,"num_predict":min(12000,max(2048,count*180))}}).encode()
    req = urllib.request.Request("http://127.0.0.1:11434/api/generate", data=payload,
                                 headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(req, timeout=900) as response:
        result = json.loads(json.load(response)["response"])
    if not isinstance(result.get("scenes"), list) or not result["scenes"]:
        raise ValueError("Model did not return scenes")
    allowed = {c for sc in canon["scenes"] for c in sc.get("cast", [])}
    for sc in result["scenes"]:
        if not isinstance(sc.get("prompt"), str) or not isinstance(sc.get("lines"), list):
            raise ValueError("Invalid scene")
        if not isinstance(sc.get("cast"), list) or not set(sc["cast"]) <= allowed:
            raise ValueError("Unknown character")
        for line in sc["lines"]:
            if "asset" in line or line.get("speaker") not in allowed | {"narrator","radio"} or not isinstance(line.get("text"),str):
                raise ValueError("Invalid dialogue")
    if not isinstance(result.get("title"), str) or not result["title"].strip():
        raise ValueError("Missing episode title")
    if not isinstance(result.get("continuity_summary"), str) or not result["continuity_summary"].strip():
        raise ValueError("Missing continuity summary")
    if not max(1, math.ceil(seconds/6)) <= len(result["scenes"]) <= math.ceil(seconds/2):
        raise ValueError("Scene count incompatible with requested duration; regenerate script")
    from gool.compile_episode import compile_episode, read_json
    result.update(id=series+"_"+uuid.uuid4().hex, series=series, target_seconds=seconds)
    compile_episode(read_json(ROOT / "gool/canon.json"), result)
    return result

def approve(story):
    series = story["series"]
    if series not in CANON:
        raise ValueError("Unknown series")
    MEMORY.mkdir(parents=True, exist_ok=True)
    path = MEMORY / (series + ".json")
    history = read_memory(series)
    if any(item["id"] == story["id"] for item in history):
        return
    history.append({"id":story["id"],"title":story["title"],"summary":story.get("continuity_summary",""),"scenes":story["scenes"]})
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(history, ensure_ascii=False, indent=2),encoding="utf-8")
    tmp.replace(path)
