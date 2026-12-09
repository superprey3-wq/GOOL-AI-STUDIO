"""Validate GOOL episode data and export an upstream-compatible visual preview.

No model downloads, GPU calls, or network access. The preview uses a single
English placeholder narrator because the upstream renderer does not yet support
Russian dialogue or shared audio assets. Never publish preview audio.
"""
import argparse
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
ID = re.compile(r"^[a-z0-9_-]+$")
TOKEN = re.compile(r"\{([a-z0-9_-]+)\}")


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def compile_episode(canon, episode):
    eid = episode["id"]
    if not ID.fullmatch(eid):
        raise ValueError("Invalid episode ID")
    series = canon["series"][episode["series"]]
    all_chars = canon["characters"]
    assets = canon["shared_assets"]
    characters, scenes, audio = {}, [], []
    if not episode["scenes"]:
        raise ValueError("Episode must contain at least one scene")
    for number, scene in enumerate(episode["scenes"], 1):
        cast = scene["cast"]
        if len(set(cast)) != len(cast):
            raise ValueError(f"Scene {number}: duplicate cast")
        prompt = scene["prompt"]
        if not prompt.strip() or not set(TOKEN.findall(prompt)).issubset(cast):
            raise ValueError(f"Scene {number}: invalid prompt or undeclared cast")
        for key in cast:
            char = all_chars[key]
            characters[key] = {"description": char["description"], "seed": char["seed"]}
        lines = []
        for line in scene["lines"]:
            if "asset" in line:
                if set(line) != {"asset"}:
                    raise ValueError(f"Scene {number}: ambiguous audio asset")
                asset = assets[line["asset"]]
                lines.append({"asset": line["asset"], "file": asset["file"]})
            else:
                speaker = line["speaker"]
                if speaker != "narrator" and speaker not in cast:
                    raise ValueError(f"Scene {number}: speaker not in cast")
                voice = "narrator" if speaker == "narrator" else all_chars[speaker]["voice"]
                lines.append({"speaker": speaker, "voice": voice, "text": line["text"]})
        # The upstream engine times pictures against narration. Placeholder
        # English narration is only for a smoke test, not the finished episode.
        scenes.append({"narration": "This is a visual preview, not the final dialogue.",
                       "prompt": prompt, "cast": cast, "keyframe_seed": 3000 + number})
        audio.append({"scene": number, "lines": lines, "end": scene.get("end")})
    story = {"title": episode["title"] + " (visual preview)", "aspect_ratio": "9:16",
             "voice": "bm_george", "style": series["style"], "consistency": "schnell",
             "characters": characters, "music": series["music"], "music_seed": series["music_seed"],
             "smooth": False, "upscale": False, "scenes": scenes}
    manifest = {"episode": eid, "language": "ru", "status": "dialogue_not_rendered",
                "scenes": audio}
    return story, manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("episode", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "outputs" / "gool_preview")
    parser.add_argument("--check", action="store_true", help="Validate without writing files")
    args = parser.parse_args()
    episode = read_json(args.episode)
    story, manifest = compile_episode(read_json(ROOT / "gool" / "canon.json"), episode)
    if not args.check:
        args.out.mkdir(parents=True, exist_ok=True)
        for suffix, data in [("preview", story), ("audio", manifest)]:
            path = args.out / (episode["id"] + "_" + suffix + ".json")
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"OK: {episode['id']}, {len(story['scenes'])} scenes, {len(story['characters'])} characters")
    if not args.check:
        print("Visual preview only. Russian dialogue and shared WAV still require integration.")


if __name__ == "__main__":
    main()
