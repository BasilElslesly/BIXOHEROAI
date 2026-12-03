"""Build a vertical or landscape slideshow video from images and narration with FFmpeg."""
from __future__ import annotations

import argparse
import subprocess
import tempfile
from pathlib import Path

EXTS={".jpg",".jpeg",".png",".webp"}

def probe_duration(path: Path)->float:
    raw=subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",str(path)],text=True)
    return max(1.0,float(raw.strip()))

def main()->None:
    p=argparse.ArgumentParser(description="Create an MP4 slideshow with a narration track")
    p.add_argument("images",type=Path,help="Folder containing JPG/PNG/WebP images")
    p.add_argument("audio",type=Path,help="Narration audio file")
    p.add_argument("output",type=Path)
    p.add_argument("--size",default="1080x1920",help="Output dimensions; default is vertical 9:16")
    p.add_argument("--seconds-per-image",type=float,default=0,help="0 = distribute audio duration evenly")
    args=p.parse_args()
    images=sorted(x for x in args.images.iterdir() if x.is_file() and x.suffix.lower() in EXTS)
    if not images: raise SystemExit("No supported images found")
    if not args.audio.is_file(): raise SystemExit("Audio file not found")
    try: width,height=(int(x) for x in args.size.lower().split("x",1))
    except Exception: raise SystemExit("--size must look like 1080x1920")
    duration=args.seconds_per_image if args.seconds_per_image>0 else probe_duration(args.audio)/len(images)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile("w",suffix=".txt",encoding="utf-8",delete=False) as f:
        concat=Path(f.name)
        for image in images:
            safe=str(image.resolve()).replace("'","'\\''")
            f.write(f"file '{safe}'\nduration {duration:.4f}\n")
        safe=str(images[-1].resolve()).replace("'","'\\''")
        f.write(f"file '{safe}'\n")
    try:
        vf=f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},fps=30,format=yuv420p"
        subprocess.run(["ffmpeg","-hide_banner","-y","-f","concat","-safe","0","-i",str(concat),"-i",str(args.audio),"-vf",vf,"-c:v","libx264","-preset","medium","-crf","21","-c:a","aac","-b:a","96k","-shortest","-movflags","+faststart",str(args.output)],check=True)
    finally: concat.unlink(missing_ok=True)
    print(f"VIDEO_CREATED {args.output}")

if __name__=="__main__": main()
