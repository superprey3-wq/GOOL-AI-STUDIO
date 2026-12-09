"""Deterministic five-second series intro, no AI models required."""
import json
import subprocess
import tempfile
from pathlib import Path


def prepend_archive_intro(video: Path):
    video = video.resolve()
    info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(video)]))
    stream = next(s for s in info["streams"] if s["codec_type"] == "video")
    w, h, fps = stream["width"], stream["height"], stream["r_frame_rate"]
    # Windows Arial supports Cyrillic. Relative filename avoids drive-colon escaping.
    font = Path("C:/Windows/Fonts/arialbd.ttf")
    if not font.is_file():
        raise RuntimeError("Archive intro requires Windows Arial Bold")
    import shutil
    with tempfile.TemporaryDirectory(dir=video.parent) as temp:
        tmp = Path(temp)
        shutil.copyfile(font, tmp / "title.ttf")
        (tmp / "title.txt").write_text("АРХИВ 13", encoding="utf-8")
        vf = (f"noise=alls=12:allf=t+u,drawtext=fontfile=title.ttf:textfile=title.txt:"
              f"fontsize={round(w * .12)}:fontcolor=white:x=(w-tw)/2:y=(h-th)/2:"
              "enable='between(t,1.6,4.6)*gt(mod(t,0.31),0.035)',fade=t=out:st=4.5:d=0.5")
        audio = ("aevalsrc=0.13*sin(2*PI*(90*t+110*t*t))*sin(2*PI*31*t)"
                 "+0.08*sin(2*PI*47*t)+0.06*(2*random(0)-1):s=48000:d=5")
        subprocess.run(["ffmpeg","-y","-v","error","-f","lavfi","-i",f"color=c=0x080b0c:s={w}x{h}:r={fps}:d=5",
                        "-f","lavfi","-i",audio,"-vf",vf,"-af","afade=t=in:d=0.08,afade=t=out:st=4.5:d=0.5",
                        "-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac","-ac","2","-t","5","intro.mp4"],cwd=tmp,check=True)
        graph = "[0:v]setsar=1[v0];[1:v]setsar=1[v1];[0:a]aresample=48000,aformat=channel_layouts=stereo[a0];[1:a]aresample=48000,aformat=channel_layouts=stereo[a1];[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]"
        subprocess.run(["ffmpeg","-y","-v","error","-i",str(tmp/"intro.mp4"),"-i",str(video),
                        "-filter_complex",graph,"-map","[v]","-map","[a]","-c:v","libx264","-crf","18",
                        "-pix_fmt","yuv420p","-c:a","aac","-b:a","192k","-movflags","+faststart",str(tmp/"joined.mp4")],check=True)
        (tmp/"joined.mp4").replace(video)
