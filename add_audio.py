"""Add soft background music and transition whooshes to a finished Short.
Usage: py add_audio.py SHORT.mp4 [music.mp3]"""
import subprocess
import sys
from pathlib import Path

CLIPS = Path(__file__).parent / "clips"
MUSIC_VOL, WHOOSH_VOL = 0.10, 0.65


def probe(path: Path, *args: str) -> str:
    return subprocess.check_output(
        ["ffprobe", "-v", "error", *args, "-of", "csv=p=0", str(path)],
        text=True,
    ).strip()


def duration(path: Path) -> float:
    return float(probe(path, "-show_entries", "format=duration"))


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("Usage: py add_audio.py SHORT.mp4 [music.mp3]")

    video = Path(sys.argv[1])
    total = duration(video)
    out = video.with_name(video.stem + "_audio.mp4")

    cuts, t = [], 0.0
    for rank in (5, 4, 3, 2):  # a cut follows each of these clips
        t += duration(CLIPS / f"dog_rank{rank}.mp4")
        cuts.append(t)

    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(video)]
    if len(sys.argv) > 2:
        cmd += ["-stream_loop", "-1", "-i", sys.argv[2]]
    else:
        # Soft, playful marimba-like C-major arpeggio (C4-E4-G4-E4) without phase clicks.
        notes = "+".join(
            f"sin(2*PI*mod(t,1/3)*{f})*eq(mod(floor(t*3),4),{i})"
            for i, f in enumerate((261.63, 329.63, 392.00, 329.63))
        )
        expr = f"({notes})*exp(-6*mod(t,1/3))*(1-exp(-120*mod(t,1/3)))"
        cmd += ["-f", "lavfi", "-i", f"aevalsrc='{expr}':s=48000:d={total}"]

    f = [
        f"[1:a]atrim=0:{total},aresample=48000,aformat=channel_layouts=stereo,volume={MUSIC_VOL}[music]"
    ]
    labels = ["[music]"]
    if probe(video, "-select_streams", "a", "-show_entries", "stream=index"):
        labels.append("[0:a]")
    for n, cut in enumerate(cuts):
        ms = max(0, int((cut - 0.2) * 1000))
        f.append(
            f"anoisesrc=color=pink:d=0.4:a=0.8:r=48000,highpass=f=450,lowpass=f=4500,"
            f"afade=t=in:d=0.2,afade=t=out:st=0.2:d=0.2,"
            f"aformat=channel_layouts=stereo,volume={WHOOSH_VOL},adelay={ms}:all=1[w{n}]"
        )
        labels.append(f"[w{n}]")

    f.append(
        "".join(labels)
        + f"amix=inputs={len(labels)}:duration=longest:normalize=0,alimiter=limit=0.95,atrim=0:{total}[a]"
    )

    cmd += [
        "-filter_complex", ";".join(f),
        "-map", "0:v", "-map", "[a]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        str(out),
    ]
    subprocess.run(cmd, check=True)
    print("Saved", out)


if __name__ == "__main__":
    main()
