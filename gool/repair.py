"""Replace selected video intervals with corrected clips, preserving original audio."""
import argparse
import json
import math
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def binary(name):
    bundled = ROOT / "app/runtime/ffmpeg" / (name + ".exe")
    return str(bundled) if bundled.is_file() else shutil.which(name) or name

def run(args):
    subprocess.run(args, check=True, capture_output=True, text=True)

def probe(path):
    result = subprocess.check_output([binary("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)])
    return json.loads(result)

def replace(source, output, patches):
    source, output = Path(source).resolve(), Path(output).resolve()
    if output.exists() or source == output:
        raise ValueError("Output must be a new file")
    info = probe(source)
    stream = next(s for s in info["streams"] if s["codec_type"] == "video")
    duration = float(info["format"]["duration"])
    width, height = stream["width"], stream["height"]
    fps = stream["avg_frame_rate"]
    if fps == "0/0":
        fps = stream["r_frame_rate"]
    numerator, denominator = map(int, fps.split("/"))
    rate = numerator / denominator
    if not math.isfinite(rate) or rate <= 0:
        raise ValueError("Invalid source frame rate")
    intervals = []
    cursor = 0.0
    for patch in sorted(patches, key=lambda p: p["start"]):
        start, end = float(patch["start"]), float(patch["end"])
        clip = Path(patch["clip"]).resolve()
        if not (math.isfinite(start) and math.isfinite(end) and cursor <= start < end <= duration):
            raise ValueError("Invalid or overlapping replacement interval")
        if not clip.is_file() or clip == output:
            raise ValueError("Replacement clip missing or invalid")
        start, end = round(start * rate) / rate, min(duration, round(end * rate) / rate)
        if not cursor <= start < end:
            raise ValueError("Replacement must span at least one frame without overlap")
        if start > cursor:
            intervals.append((source, cursor, start-cursor))
        intervals.append((clip, 0, end-start))
        cursor = end
    if not patches:
        raise ValueError("Select at least one replacement")
    if cursor < duration:
        intervals.append((source, cursor, duration-cursor))
    output.parent.mkdir(parents=True, exist_ok=True)
    ff = binary("ffmpeg")
    with tempfile.TemporaryDirectory(prefix="gool_repair_", dir=output.parent) as tmp:
        tmp = Path(tmp)
        segments = []
        for i, (path, start, length) in enumerate(intervals):
            seg = tmp / f"{i:04d}.mp4"
            vf = f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps},tpad=stop_mode=clone:stop_duration={length}"
            run([ff, "-v", "error", "-y", "-ss", str(start), "-i", str(path), "-t", str(length), "-map", "0:v:0", "-an", "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", str(seg)])
            segments.append(seg)
        manifest = tmp / "segments.txt"
        manifest.write_text("".join(f"file '{p.name}'\n" for p in segments), encoding="utf-8")
        joined = tmp / "joined.mp4"
        run([ff, "-v", "error", "-y", "-f", "concat", "-safe", "1", "-i", str(manifest), "-i", str(source), "-map", "0:v:0", "-map", "1:a?", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", str(duration), "-movflags", "+faststart", str(joined)])
        # Exclusive publication: never overwrite the source or a prior result.
        with output.open("xb") as dest, joined.open("rb") as src:
            try:
                shutil.copyfileobj(src, dest)
            except Exception:
                dest.close()
                output.unlink(missing_ok=True)
                raise
    return output

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source")
    parser.add_argument("output")
    parser.add_argument("patches", help="JSON file containing start/end seconds and corrected clip paths")
    args = parser.parse_args()
    print(replace(args.source, args.output, json.loads(Path(args.patches).read_text(encoding="utf-8"))))
