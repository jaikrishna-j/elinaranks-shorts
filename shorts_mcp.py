"""shorts_editor: MCP server that builds viral Top 5 YouTube Shorts (1080x1920, 60fps)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

# mcp 2.x renamed FastMCP to MCPServer; fall back for mcp 1.x.
try:
    from mcp.server.mcpserver import MCPServer as FastMCP
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:
    from mcp.server.fastmcp import FastMCP
    from mcp.server.fastmcp.exceptions import ToolError

BASE = Path(os.environ.get("SHORTS_MCP_DIR") or Path(__file__).resolve().parent)
CLIPS = BASE / "clips"
OUTPUT = BASE / "output"
CLIPS.mkdir(parents=True, exist_ok=True)
OUTPUT.mkdir(parents=True, exist_ok=True)

FONTS = [
    os.environ.get("SHORTS_FONT", ""),
    r"C:\Windows\Fonts\impact.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
]
ENCODE = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
          "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
YTDLP = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-warnings"]

# Exact @ZeekerShorts rank colors: 1=Neon Green, 2=Gold, 3=Red-Orange, 4/5=White
RANK_NUM_COLORS = {
    1: "#22FF22",
    2: "#FFD400",
    3: "#FF3B1D",
    4: "#FFFFFF",
    5: "#FFFFFF",
}

mcp = FastMCP("shorts_editor")


def run(cmd: list[str], what: str, timeout: int = 600, cwd: str | None = None) -> str:
    """Run a command; raise a short, readable ToolError if it fails."""
    try:
        # stdin=DEVNULL keeps child processes away from the MCP stdio pipe.
        p = subprocess.run(cmd, cwd=cwd, timeout=timeout, stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace",
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    except FileNotFoundError:
        raise ToolError(f"{what} failed: '{cmd[0]}' was not found on PATH.")
    except subprocess.TimeoutExpired:
        raise ToolError(f"{what} timed out after {timeout} seconds.")
    if p.returncode != 0:
        tail = "\n".join((p.stderr or p.stdout).strip().splitlines()[-8:])
        raise ToolError(f"{what} failed (exit {p.returncode}):\n{tail}")
    return p.stdout


def safe_name(name: str) -> str:
    stem = re.sub(r"\.mp4$", "", name.strip(), flags=re.I)
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", stem).strip("_")[:60]
    if not stem:
        raise ToolError("File name needs at least one letter or number.")
    return stem


@mcp.tool()
def search_funny_clips(query: str, max_results: int = 5) -> list[dict]:
    """Search YouTube and return title, URL, duration (seconds) and channel."""
    if not query.strip():
        raise ToolError("Query is empty.")
    n = max(1, min(max_results, 20))
    out = run([*YTDLP, "--flat-playlist", "-J", f"ytsearch{n}:{query}"],
              "YouTube search", timeout=120)
    return [{
        "title": e.get("title"),
        "url": e.get("url") or f"https://www.youtube.com/watch?v={e.get('id')}",
        "duration_sec": e.get("duration"),
        "channel": e.get("channel") or e.get("uploader"),
    } for e in json.loads(out).get("entries", []) if e]


@mcp.tool()
def download_clip(url: str, start_sec: float, end_sec: float, output_name: str) -> str:
    """Download a 4-12 second segment of a video into the clips folder."""
    if not url.startswith(("https://", "http://")):
        raise ToolError("URL must start with http:// or https://")
    if start_sec < 0 or not 4 <= end_sec - start_sec <= 12:
        raise ToolError("Segment must start at 0 or later and last 4 to 12 seconds.")
    name = safe_name(output_name)
    target = CLIPS / f"{name}.mp4"
    with tempfile.TemporaryDirectory(dir=CLIPS) as tmp:
        run([*YTDLP, "--no-playlist",
             "-f", "bv*[height<=1080]+ba/b",
             "-S", "res:1080,vcodec:h264,acodec:aac",
             "--download-sections", f"*{start_sec}-{end_sec}",
             "--force-keyframes-at-cuts",
             "--downloader-args",
             "ffmpeg_o:-c:v libx264 -preset veryfast -crf 20 -c:a aac",
             "--merge-output-format", "mp4", "--remux-video", "mp4",
             "-o", str(Path(tmp) / "clip.%(ext)s"), "--", url],
            "Download", timeout=600)
        result = Path(tmp) / "clip.mp4"
        if not result.exists() or result.stat().st_size == 0:
            raise ToolError("Download produced no video. Check the URL and timestamps.")
        probe(result)
        os.replace(result, target)
    return str(target)


def probe(path: Path) -> tuple[float, bool]:
    """Return (duration, has_audio) for a video file."""
    out = run(["ffprobe", "-v", "error", "-show_entries",
               "format=duration:stream=codec_type", "-of", "json", str(path)],
              f"Reading {path.name}", timeout=60)
    info = json.loads(out)
    kinds = {s.get("codec_type") for s in info.get("streams", [])}
    if "video" not in kinds:
        raise ToolError(f"{path.name} has no video stream.")
    return float(info["format"]["duration"]), "audio" in kinds


def find_clip(value: str) -> Path:
    p = Path(value)
    for candidate in (p, CLIPS / value, CLIPS / f"{value}.mp4"):
        if candidate.is_file():
            return candidate.resolve()
    raise ToolError(f"Clip not found: {value}")


def drawtext_filter(file: str, size: int, color: str, x: str, y: int,
                    borderw: int = 6, alpha: str | None = None,
                    fontfile: str = "font.ttf") -> str:
    parts = [
        f"drawtext=fontfile={fontfile}:textfile={file}:expansion=none",
        f"fontsize={size}",
        f"fontcolor={color}",
        f"borderw={borderw}:bordercolor=black",
        "shadowx=3:shadowy=3:shadowcolor=black@0.75",
        f"x={x}:y={y}",
    ]
    if alpha:
        parts.append(f"alpha='{alpha}'")
    return ":".join(parts)


def _measure_text_width(text: str, font_path: str, size: int) -> float:
    """Measure rendered pixel width accurately across Windows and Linux fonts."""
    try:
        from PIL import ImageFont
        return float(ImageFont.truetype(font_path, size).getlength(text))
    except Exception:
        return len(text) * size * 0.56


def split_header_lines(hook_title: str) -> list[str]:
    raw_lines = [ln.strip() for ln in hook_title.strip().splitlines() if ln.strip()]
    if len(raw_lines) >= 2:
        return raw_lines[:2]
    words = hook_title.strip().split()
    if len(words) >= 3:
        mid = (len(words) + 1) // 2
        return [" ".join(words[:mid]), " ".join(words[mid:])]
    return textwrap.wrap(hook_title.strip(), width=20)[:2]


def mix_engagement_audio(video: Path, clip_durations: list[float], target: Path,
                         music_path: Path | None = None,
                         music_vol: float = 0.06, whoosh_vol: float = 0.70,
                         pop_vol: float = 0.35) -> None:
    """Mix upbeat groove, rank-reveal pop cues, and punchy bass-whoosh cuts."""
    total = sum(clip_durations)
    starts, cuts, t = [], [], 0.0
    for idx, d in enumerate(clip_durations):
        starts.append(t)
        t += d
        if idx < len(clip_durations) - 1:
            cuts.append(t)

    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(video)]
    if music_path and music_path.is_file():
        cmd += ["-stream_loop", "-1", "-i", str(music_path)]
    else:
        # Upbeat bouncy comedic marimba/bass pattern at 150 BPM (0.2s/beat).
        notes = "+".join(
            f"sin(2*PI*mod(t,0.2)*{f})*eq(mod(floor(t*5),4),{i})"
            for i, f in enumerate((261.63, 329.63, 392.00, 523.25))
        )
        expr = f"({notes})*exp(-9*mod(t,0.2))*(1-exp(-150*mod(t,0.2)))"
        cmd += ["-f", "lavfi", "-i", f"aevalsrc='{expr}':s=48000:d={total:.3f}"]

    f = [
        f"[1:a]atrim=0:{total:.3f},aresample=48000,aformat=channel_layouts=stereo,volume={music_vol}[music]"
    ]
    labels = ["[music]", "[0:a]"]

    # Crisp rank-reveal pop cue at the start of each clip.
    for n, st in enumerate(starts):
        ms = max(0, int(st * 1000))
        pop_expr = "sin(2*PI*t*(720+900*t/0.09))*exp(-28*t)*(1-exp(-300*t))"
        f.append(
            f"aevalsrc='{pop_expr}':s=48000:d=0.09,"
            f"aformat=channel_layouts=stereo,volume={pop_vol},adelay={ms}:all=1[p{n}]"
        )
        labels.append(f"[p{n}]")

    # Punchy whoosh + sub-bass impact across every clip transition.
    for n, cut in enumerate(cuts):
        ms = max(0, int((cut - 0.14) * 1000))
        f.append(
            f"anoisesrc=color=pink:d=0.28:a=0.9:r=48000,highpass=f=450,lowpass=f=5500,"
            f"afade=t=in:d=0.12,afade=t=out:st=0.12:d=0.16,"
            f"aformat=channel_layouts=stereo,volume={whoosh_vol},adelay={ms}:all=1[w{n}]"
        )
        labels.append(f"[w{n}]")

        thump_ms = max(0, int((cut - 0.04) * 1000))
        thump_expr = "sin(2*PI*t*(95-55*t/0.16))*exp(-18*t)"
        f.append(
            f"aevalsrc='{thump_expr}':s=48000:d=0.16,"
            f"aformat=channel_layouts=stereo,volume=0.45,adelay={thump_ms}:all=1[th{n}]"
        )
        labels.append(f"[th{n}]")

    f.append(
        "".join(labels)
        + f"amix=inputs={len(labels)}:duration=longest:normalize=0,alimiter=limit=0.95,atrim=0:{total:.3f}[a]"
    )
    cmd += [
        "-filter_complex", ";".join(f),
        "-map", "0:v", "-map", "[a]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        str(target),
    ]
    run(cmd, "Mixing @ZeekerShorts-style audio and SFX")


@mcp.tool()
def build_top5_short(
    clips: list[str],
    hook_title: str,
    output_filename: str,
    rank_labels: list[str] | None = None,
    watermark: str = "ELINARANKS",
    with_audio: bool = True,
) -> str:
    """Build a 60fps @ZeekerShorts-style Top 5 Short (1080x1920).

    Features:
    - Top black bar (0..225px) with 2-line colored header (White + Red on Line 1, Cyan on Line 2)
    - Full-screen vertical video (1080x1695) with subtle kinetic zoom & snappy micro-fades
    - Progressive left-side 1.-5. ranking list (Neon Green / Gold / Red-Orange / White)
    - Subtle centered channel watermark + upbeat groove + pop & bass-whoosh SFX
    """
    if len(clips) != 5:
        raise ToolError(f"Exactly 5 clips are required, got {len(clips)}.")
    sources = [find_clip(c) for c in clips]
    font = next((f for f in FONTS if f and os.path.isfile(f)), None)
    if not font:
        raise ToolError("No usable font found. Set SHORTS_FONT to a .ttf file.")
    # Prefer bold sans-serif for rank labels & watermark if primary font is Impact.
    label_font = next(
        (f for f in (
            os.environ.get("SHORTS_LABEL_FONT", ""),
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\segoeuib.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
            font,
        )
         if f and os.path.isfile(f)),
        font,
    )

    header_lines = split_header_lines(hook_title)
    if not 1 <= len(header_lines) <= 2:
        raise ToolError("Hook title must fit in 1-2 lines.")

    if rank_labels is not None and len(rank_labels) != 5:
        raise ToolError(f"rank_labels must have 5 entries (#5 down to #1), got {len(rank_labels)}.")
    labels_by_rank = {
        5 - idx: (rank_labels[idx].strip() if rank_labels else f"Level {idx + 1}")
        for idx in range(5)
    }

    target = OUTPUT / f"{safe_name(output_filename)}.mp4"

    with tempfile.TemporaryDirectory(dir=OUTPUT) as tmp_name:
        tmp = Path(tmp_name)
        shutil.copyfile(font, tmp / "font.ttf")
        shutil.copyfile(label_font, tmp / "lfont.ttf")

        header_filters = []
        # Line 1: split last word in vivid Red (#FF2E2E) if >= 2 words, else White.
        # Auto-size and measure with the active font so words never overlap or clip on Linux/Windows.
        line1_words = header_lines[0].split()
        h1_size = 68
        if len(line1_words) >= 2:
            left_w = " ".join(line1_words[:-1])
            right_w = line1_words[-1]
            while h1_size > 46:
                w1 = _measure_text_width(left_w, font, h1_size)
                w_sp = _measure_text_width(" ", font, h1_size)
                w2 = _measure_text_width(right_w, font, h1_size)
                if w1 + w_sp + w2 <= 860:
                    break
                h1_size -= 4
            w1 = _measure_text_width(left_w, font, h1_size)
            w_sp = _measure_text_width(" ", font, h1_size)
            w2 = _measure_text_width(right_w, font, h1_size)
            (tmp / "h1a.txt").write_text(left_w, encoding="utf-8")
            (tmp / "h1b.txt").write_text(right_w, encoding="utf-8")
            start_x = int((1080 - (w1 + w_sp + w2)) / 2)
            split_x = int(start_x + w1 + w_sp)
            header_filters.append(
                drawtext_filter("h1a.txt", h1_size, "#FFFFFF", str(start_x), 40, borderw=4)
            )
            header_filters.append(
                drawtext_filter("h1b.txt", h1_size, "#FF2E2E", str(split_x), 40, borderw=4)
            )
        else:
            while h1_size > 46 and _measure_text_width(header_lines[0], font, h1_size) > 860:
                h1_size -= 4
            (tmp / "h1.txt").write_text(header_lines[0], encoding="utf-8")
            header_filters.append(
                drawtext_filter("h1.txt", h1_size, "#FFFFFF", "(w-text_w)/2", 40, borderw=4)
            )

        if len(header_lines) >= 2:
            h2_size = 70
            while h2_size > 44 and _measure_text_width(header_lines[1], font, h2_size) > 880:
                h2_size -= 4
            (tmp / "h2.txt").write_text(header_lines[1], encoding="utf-8")
            header_filters.append(
                drawtext_filter("h2.txt", h2_size, "#00E5FF", "(w-text_w)/2", 122, borderw=4)
            )

        if watermark.strip():
            (tmp / "wm.txt").write_text(watermark.strip(), encoding="utf-8")
            header_filters.append(
                drawtext_filter(
                    "wm.txt", 30, "white@0.52", "(w-text_w)/2", 1440,
                    borderw=3, fontfile="lfont.ttf",
                )
            )

        for r in range(1, 6):
            (tmp / f"num{r}.txt").write_text(f"{r}.", encoding="utf-8")
            (tmp / f"lbl{r}.txt").write_text(labels_by_rank[r], encoding="utf-8")

        part_durations = []
        for idx, src in enumerate(sources):
            current_rank = 5 - idx
            duration, has_audio = probe(src)
            part_durations.append(duration)

            overlays = list(header_filters)
            for r in range(1, 6):
                y_pos = 430 + (r - 1) * 190
                overlays.append(
                    drawtext_filter(
                        f"num{r}.txt", 64, RANK_NUM_COLORS[r], "30", y_pos, borderw=7
                    )
                )
                if r >= current_rank:
                    if r == current_rank:
                        x_expr = "'if(lt(t,0.14),104-28*(1-t/0.14),104)'"
                        alpha_expr = "min(1,t/0.10)"
                    else:
                        x_expr = "104"
                        alpha_expr = None
                    overlays.append(
                        drawtext_filter(
                            f"lbl{r}.txt", 50, "#FFFFFF", x_expr, y_pos + 8,
                            borderw=6, alpha=alpha_expr, fontfile="lfont.ttf",
                        )
                    )

            overlay_chain = ",".join(overlays)
            fade_out_st = max(0.0, duration - 0.08)
            # Full-screen vertical fill (1080x1695) with subtle 6% kinetic zoom-in and snappy 80ms micro-fades.
            graph = (
                f"[0:v:0]fps=60,"
                f"scale=w='trunc(1080*(1+0.06*t/{duration:.3f})/2)*2':"
                f"h='trunc(1696*(1+0.06*t/{duration:.3f})/2)*2':"
                f"force_original_aspect_ratio=increase:eval=frame,"
                f"crop=1080:1696,setsar=1,"
                f"fade=t=in:st=0:d=0.08,fade=t=out:st={fade_out_st:.3f}:d=0.08,"
                f"pad=1080:1920:0:224:black,{overlay_chain}[v]"
            )
            cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src)]
            if has_audio:
                audio_in = "0:a:0"
                audio_filter = "loudnorm=I=-13:TP=-1.5:LRA=11,aresample=48000,apad"
            else:
                cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
                audio_in, audio_filter = "1:a:0", "anull"
            cmd += ["-filter_complex", graph, "-map", "[v]", "-map", audio_in,
                    "-af", audio_filter, "-t", f"{duration:.3f}", *ENCODE,
                    f"part{idx}.mp4"]
            run(cmd, f"Rendering #{current_rank} ({src.name})", cwd=tmp_name)

        (tmp / "list.txt").write_text(
            "".join(f"file 'part{i}.mp4'\n" for i in range(5)), encoding="utf-8")
        joined = tmp / "joined.mp4"
        run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
             "-i", "list.txt", "-c", "copy", "-movflags", "+faststart", str(joined)],
            "Joining clips", cwd=tmp_name)

        if with_audio:
            final = tmp / "final_audio.mp4"
            custom_music = BASE / "music.mp3"
            mix_engagement_audio(joined, part_durations, final, music_path=custom_music if custom_music.is_file() else None)
            os.replace(final, target)
        else:
            os.replace(joined, target)
    return str(target)


@mcp.tool()
def upload_short_to_youtube(
    video_filename: str,
    title: str,
    description: str,
    tags: list[str] | None = None,
    category_id: str = "15",
    privacy_status: str = "public",
    publish_at: str | None = None,
) -> dict:
    """Upload a finished Short in C:\\shorts_mcp\\output directly via YouTube Data API v3."""
    from youtube_upload import upload_short

    path = Path(video_filename)
    if not path.is_file():
        path = OUTPUT / video_filename
    if not path.is_file():
        raise ToolError(f"Output video not found: {video_filename}")
    try:
        return upload_short(
            video_path=path,
            title=title,
            description=description,
            tags=tags,
            category_id=category_id,
            privacy_status=privacy_status,
            publish_at=publish_at,
        )
    except Exception as exc:
        raise ToolError(f"YouTube upload failed: {exc}")


@mcp.tool()
def generate_metadata(topic: str, clip_titles: list[str]) -> dict:
    """Return a Shorts title, description and hashtags matching @ZeekerShorts style."""
    topic = " ".join(topic.split()) or "Dog Moments"
    title = f"Ranking The Funniest {topic.title()}"
    if len(title) > 100:
        title = title[:97].rstrip() + "..."
    hashtags = ["#usa", "#viral", "#funny", "#shorts"]
    description = (
        f"{title}\n\n"
        "Welcome! Here you'll find ranked clips edited from scratch with pacing, "
        "sound cues, and visual highlights so there's never any dead air.\n\n"
        f"{' '.join(hashtags)}"
    )
    return {"title": title, "description": description, "hashtags": hashtags}


if __name__ == "__main__":
    mcp.run()
