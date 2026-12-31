"""shorts_editor: MCP server that builds viral Top 5-8 YouTube Shorts (1080x1920, 60fps)."""
from __future__ import annotations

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
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

import sfx_engine  # noqa: E402
import voice_and_captions  # noqa: E402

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
ENCODE_VIDEO = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p"]
ENCODE = [*ENCODE_VIDEO, "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
YTDLP = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-warnings"]

# Rank badge colors: #1=Neon Green, #2=Gold, #3=Red-Orange, #4..#8=White
RANK_NUM_COLORS = {
    1: "#22FF22",
    2: "#FFD400",
    3: "#FF3B1D",
    4: "#FFFFFF",
    5: "#FFFFFF",
    6: "#FFFFFF",
    7: "#FFFFFF",
    8: "#FFFFFF",
}

# Dynamic FFmpeg xfade transitions cycled across clips
TRANSITION_CYCLE = (
    "slideleft",
    "radial",
    "zoomin",
    "smoothup",
    "slideright",
    "hlwind",
    "wipeleft",
)
XFADE_DURATION = 0.28

mcp = FastMCP("shorts_editor")


def run(cmd: list[str], what: str, timeout: int = 600, cwd: str | None = None) -> str:
    """Run a command; raise a short, readable ToolError if it fails."""
    try:
        p = subprocess.run(
            cmd,
            cwd=cwd,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
    except FileNotFoundError:
        raise ToolError(f"{what} failed: '{cmd[0]}' was not found on PATH.")
    except subprocess.TimeoutExpired:
        raise ToolError(f"{what} timed out after {timeout} seconds.")
    if p.returncode != 0:
        tail = "\n".join((p.stderr or p.stdout).strip().splitlines()[-10:])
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
    out = run(
        [*YTDLP, "--flat-playlist", "-J", f"ytsearch{n}:{query}"],
        "YouTube search",
        timeout=120,
    )
    return [
        {
            "title": e.get("title"),
            "url": e.get("url") or f"https://www.youtube.com/watch?v={e.get('id')}",
            "duration_sec": e.get("duration"),
            "channel": e.get("channel") or e.get("uploader"),
        }
        for e in json.loads(out).get("entries", [])
        if e
    ]


@mcp.tool()
def download_clip(url: str, start_sec: float, end_sec: float, output_name: str) -> str:
    """Download a 4-15 second segment of a video into the clips folder."""
    if not url.startswith(("https://", "http://")):
        raise ToolError("URL must start with http:// or https://")
    if start_sec < 0 or not 4 <= end_sec - start_sec <= 15:
        raise ToolError("Segment must start at 0 or later and last 4 to 15 seconds.")
    name = safe_name(output_name)
    target = CLIPS / f"{name}.mp4"
    with tempfile.TemporaryDirectory(dir=CLIPS) as tmp:
        run(
            [
                *YTDLP,
                "--no-playlist",
                "-f", "bv*[height<=1080]+ba/b",
                "-S", "res:1080,vcodec:h264,acodec:aac",
                "--download-sections", f"*{start_sec}-{end_sec}",
                "--force-keyframes-at-cuts",
                "--downloader-args",
                "ffmpeg_o:-c:v libx264 -preset veryfast -crf 20 -c:a aac",
                "--merge-output-format", "mp4",
                "--remux-video", "mp4",
                "-o", str(Path(tmp) / "clip.%(ext)s"),
                "--", url,
            ],
            "Download",
            timeout=600,
        )
        result = Path(tmp) / "clip.mp4"
        if not result.exists() or result.stat().st_size == 0:
            raise ToolError("Download produced no video. Check the URL and timestamps.")
        probe(result)
        os.replace(result, target)
    return str(target)


def probe(path: Path) -> tuple[float, bool]:
    """Return (duration, has_audio) for a video file."""
    out = run(
        [
            "ffprobe", "-v", "error", "-show_entries",
            "format=duration:stream=codec_type", "-of", "json", str(path),
        ],
        f"Reading {path.name}",
        timeout=60,
    )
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


def drawtext_filter(
    file: str,
    size: int,
    color: str,
    x: str,
    y: str | int,
    borderw: int = 6,
    alpha: str | None = None,
    fontfile: str = "font.ttf",
    enable: str | None = None,
    box: bool = False,
    boxcolor: str = "black@0.65",
    boxborderw: int = 14,
) -> str:
    parts = [
        f"drawtext=fontfile={fontfile}:textfile={file}:expansion=none",
        f"fontsize={size}",
        f"fontcolor={color}",
        f"borderw={borderw}:bordercolor=black",
        "shadowx=3:shadowy=3:shadowcolor=black@0.75",
        f"x={x}:y={y}",
    ]
    if box:
        parts.append(f"box=1:boxcolor={boxcolor}:boxborderw={boxborderw}")
    if alpha:
        parts.append(f"alpha='{alpha}'")
    if enable:
        parts.append(f"enable='{enable}'")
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


def _pick_fonts() -> tuple[str, str]:
    font = next((f for f in FONTS if f and os.path.isfile(f)), None)
    if not font:
        raise ToolError("No usable font found. Set SHORTS_FONT to a .ttf file.")
    label_font = next(
        (
            f
            for f in (
                os.environ.get("SHORTS_LABEL_FONT", ""),
                r"C:\Windows\Fonts\arialbd.ttf",
                r"C:\Windows\Fonts\segoeuib.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
                font,
            )
            if f and os.path.isfile(f)
        ),
        font,
    )
    return font, label_font


def _render_clip_part(
    idx: int,
    src: Path,
    post_title: str | None,
    label_font_path: str,
    tmp: Path,
    with_captions: bool = True,
) -> float:
    """Render a 1080x1696 60fps clip with kinetic zoom, animated post title, and speech captions."""
    duration, has_audio = probe(src)
    zoom_graph = (
        f"[0:v:0]fps=60,"
        f"scale=w='trunc(1080*(1+0.07*t/{duration:.3f})/2)*2':"
        f"h='trunc(1696*(1+0.07*t/{duration:.3f})/2)*2':"
        f"force_original_aspect_ratio=increase:eval=frame,"
        f"crop=1080:1696,setsar=1,format=yuv420p"
    )

    filters = [zoom_graph]
    if with_captions and has_audio:
        cap_font = "Arial" if os.name == "nt" else "Liberation Sans"
        ass_path = voice_and_captions.generate_ass_captions_for_clip(
            src, tmp / f"subs{idx}.ass", font_name=cap_font
        )
        if ass_path is not None:
            filters.append(f"ass=subs{idx}.ass")
    clean_post = " ".join((post_title or "").split()).strip()
    if clean_post:
        if len(clean_post) > 36:
            clean_post = clean_post[:33].rsplit(" ", 1)[0].rstrip(" ,.-") + "..."
        p_size = 44
        while p_size > 28 and _measure_text_width(clean_post, label_font_path, p_size) > 920:
            p_size -= 2
        post_file = f"post{idx}.txt"
        (tmp / post_file).write_bytes(clean_post.encode("utf-8"))

        hold_end = max(1.6, min(3.1, duration - 0.35))
        fade_st = max(0.8, hold_end - 0.30)
        # Smooth slide-up + fade-in/out post title banner near top of clip (above rank 1.)
        y_expr = "'if(lt(t,0.22),84-30*(t/0.22),54)'"
        alpha_expr = f"if(lt(t,0.18),t/0.18,if(lt(t,{fade_st:.3f}),1,max(0,1-(t-{fade_st:.3f})/0.30)))"
        filters.append(
            drawtext_filter(
                post_file,
                p_size,
                "#FFFFFF",
                "(w-text_w)/2",
                y_expr,
                borderw=4,
                alpha=alpha_expr,
                fontfile="lfont.ttf",
                enable=f"between(t,0,{hold_end:.3f})",
                box=True,
                boxcolor="black@0.68",
                boxborderw=14,
            )
        )

    v_graph = ",".join(filters) + "[v]"
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src)]
    if has_audio:
        audio_in = "0:a:0"
        audio_filter = "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,aformat=channel_layouts=stereo,apad"
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        audio_in = "1:a:0"
        audio_filter = "aresample=48000,aformat=channel_layouts=stereo"

    cmd += [
        "-filter_complex", v_graph,
        "-map", "[v]",
        "-map", audio_in,
        "-af", audio_filter,
        "-t", f"{duration:.3f}",
        *ENCODE,
        f"part{idx}.mp4",
    ]
    run(cmd, f"Rendering clip #{idx + 1} ({src.name})", cwd=str(tmp))
    return duration


def _join_with_transitions(
    part_durations: list[float],
    clip_moods: list[str],
    transitions: bool,
    tmp: Path,
) -> tuple[Path, list[float], float]:
    """Join N parts via FFmpeg xfade + acrossfade (or clean concat); return (path, starts, total_dur)."""
    n = len(part_durations)
    if not transitions or n < 2:
        (tmp / "list.txt").write_text(
            "".join(f"file 'part{i}.mp4'\n" for i in range(n)),
            encoding="utf-8",
        )
        joined = tmp / "joined.mp4"
        run(
            [
                "ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
                "-i", "list.txt", "-c", "copy", "-movflags", "+faststart", str(joined),
            ],
            "Concatenating clips",
            cwd=str(tmp),
        )
        starts = []
        t = 0.0
        for d in part_durations:
            starts.append(t)
            t += d
        return joined, starts, t

    xf = XFADE_DURATION
    cmd = ["ffmpeg", "-y", "-v", "error"]
    for i in range(n):
        cmd += ["-i", f"part{i}.mp4"]

    v_chains = []
    a_chains = []
    cur_v = "[0:v]"
    cur_a = "[0:a]"
    cur_len = part_durations[0]
    starts = [0.0]

    for i in range(1, n):
        offset = max(0.2, cur_len - xf)
        starts.append(offset)
        mood = (clip_moods[i] if i < len(clip_moods) else "funny").lower()
        if mood in ("rage", "shock"):
            trans = ("zoomin", "radial", "slideleft")[i % 3]
        elif mood == "sad":
            trans = ("smoothup", "fadeblack", "radial")[i % 3]
        else:
            trans = TRANSITION_CYCLE[(i - 1) % len(TRANSITION_CYCLE)]

        out_v = f"[vx{i}]" if i < n - 1 else "[vout]"
        out_a = f"[ax{i}]" if i < n - 1 else "[aout]"
        v_chains.append(f"{cur_v}[{i}:v]xfade=transition={trans}:duration={xf:.3f}:offset={offset:.3f}{out_v}")
        a_chains.append(f"{cur_a}[{i}:a]acrossfade=d={xf:.3f}:c1=tri:c2=tri{out_a}")
        cur_v = out_v
        cur_a = out_a
        cur_len = offset + part_durations[i]

    joined = tmp / "joined.mp4"
    run(
        [
            *cmd,
            "-filter_complex", ";".join(v_chains + a_chains),
            "-map", "[vout]",
            "-map", "[aout]",
            *ENCODE,
            str(joined),
        ],
        "Joining clips with xfade transitions",
        cwd=str(tmp),
    )
    actual_dur, _ = probe(joined)
    return joined, starts, actual_dur


def _apply_master_overlays(
    joined: Path,
    starts: list[float],
    total_dur: float,
    hook_title: str,
    labels_by_rank: dict[int, str],
    watermark: str,
    font_path: str,
    tmp: Path,
) -> Path:
    """Pad to 1080x1920, render header, progress bar, watermark, and progressive rank list."""
    n = len(starts)
    header_lines = split_header_lines(hook_title)
    if not 1 <= len(header_lines) <= 2:
        raise ToolError("Hook title must fit in 1-2 lines.")

    overlays: list[str] = []

    # 1. Top Header (0..224px)
    line1_words = header_lines[0].split()
    h1_size = 66
    if len(line1_words) >= 2:
        left_w = " ".join(line1_words[:-1])
        right_w = line1_words[-1]
        while h1_size > 44:
            w1 = _measure_text_width(left_w, font_path, h1_size)
            w_sp = _measure_text_width(" ", font_path, h1_size)
            w2 = _measure_text_width(right_w, font_path, h1_size)
            if w1 + w_sp + w2 <= 880:
                break
            h1_size -= 4
        w1 = _measure_text_width(left_w, font_path, h1_size)
        w_sp = _measure_text_width(" ", font_path, h1_size)
        w2 = _measure_text_width(right_w, font_path, h1_size)
        (tmp / "h1a.txt").write_text(left_w, encoding="utf-8")
        (tmp / "h1b.txt").write_text(right_w, encoding="utf-8")
        start_x = int((1080 - (w1 + w_sp + w2)) / 2)
        split_x = int(start_x + w1 + w_sp)
        overlays.append(drawtext_filter("h1a.txt", h1_size, "#FFFFFF", str(start_x), 36, borderw=4))
        overlays.append(drawtext_filter("h1b.txt", h1_size, "#FF2E2E", str(split_x), 36, borderw=4))
    else:
        while h1_size > 44 and _measure_text_width(header_lines[0], font_path, h1_size) > 880:
            h1_size -= 4
        (tmp / "h1.txt").write_text(header_lines[0], encoding="utf-8")
        overlays.append(drawtext_filter("h1.txt", h1_size, "#FFFFFF", "(w-text_w)/2", 36, borderw=4))

    if len(header_lines) >= 2:
        h2_size = 68
        while h2_size > 42 and _measure_text_width(header_lines[1], font_path, h2_size) > 900:
            h2_size -= 4
        (tmp / "h2.txt").write_text(header_lines[1], encoding="utf-8")
        overlays.append(drawtext_filter("h2.txt", h2_size, "#00E5FF", "(w-text_w)/2", 118, borderw=4))

    # Subtle retention progress track under top header
    overlays.append("drawbox=x=0:y=218:w=1080:h=6:color=#1C1C1C@0.9:t=fill")

    # 2. Channel watermark
    if watermark.strip():
        (tmp / "wm.txt").write_text(watermark.strip(), encoding="utf-8")
        overlays.append(
            drawtext_filter(
                "wm.txt", 30, "white@0.52", "(w-text_w)/2", 1455,
                borderw=3, fontfile="lfont.ttf",
            )
        )

    # 3. Progressive Left-Side Ranking List (1..N)
    # Spacing scales cleanly for 5, 6, 7, or 8 items above YouTube Shorts bottom UI
    layout = {
        5: (430, 190, 64, 50),
        6: (415, 162, 60, 46),
        7: (400, 140, 56, 44),
        8: (385, 124, 52, 40),
    }
    y_start, y_step, num_sz, lbl_sz = layout[n]

    for r in range(1, n + 1):
        (tmp / f"num{r}.txt").write_text(f"{r}.", encoding="utf-8")
        (tmp / f"lbl{r}.txt").write_text(labels_by_rank[r], encoding="utf-8")

        y_pos = y_start + (r - 1) * y_step
        overlays.append(
            drawtext_filter(f"num{r}.txt", num_sz, RANK_NUM_COLORS.get(r, "#FFFFFF"), "30", y_pos, borderw=7)
        )

        clip_idx = n - r
        t0 = starts[clip_idx]
        t1 = starts[clip_idx + 1] if clip_idx + 1 < n else total_dur + 1.0
        dt_expr = f"(t-{t0:.3f})"
        x_slide = f"'if(lt({dt_expr},0.16),104-32*(1-{dt_expr}/0.16),104)'"
        alpha_in = f"min(1,{dt_expr}/0.12)"
        active_color = "#22FF22" if r == 1 else "#FFD400"

        # Active phase: slide in + bright Gold/Green highlight
        overlays.append(
            drawtext_filter(
                f"lbl{r}.txt",
                lbl_sz,
                active_color,
                x_slide,
                y_pos + 6,
                borderw=6,
                alpha=alpha_in,
                fontfile="lfont.ttf",
                enable=f"between(t,{t0:.3f},{t1:.3f})",
            )
        )
        # Revealed phase (after this clip finishes): stays visible in clean White
        if clip_idx + 1 < n:
            overlays.append(
                drawtext_filter(
                    f"lbl{r}.txt",
                    lbl_sz,
                    "#FFFFFF",
                    "104",
                    y_pos + 6,
                    borderw=6,
                    fontfile="lfont.ttf",
                    enable=f"gte(t,{t1:.3f})",
                )
            )

    overlay_chain = ",".join(overlays)
    # Use a sweeping cyan progress bar overlay via color source
    graph = (
        f"[0:v]pad=1080:1920:0:224:black,{overlay_chain}[base];"
        f"color=c=#00E5FF:s=1080x6:d={total_dur:.3f}[bar];"
        f"[base][bar]overlay=x='-1080+(1080*t/{total_dur:.3f})':y=218:shortest=1[v]"
    )

    visual_master = tmp / "visual_master.mp4"
    run(
        [
            "ffmpeg", "-y", "-v", "error", "-i", str(joined),
            "-filter_complex", graph,
            "-map", "[v]", "-map", "0:a",
            *ENCODE_VIDEO, "-c:a", "copy",
            "-movflags", "+faststart",
            str(visual_master),
        ],
        "Applying master header, progress bar, and ranking overlays",
        cwd=str(tmp),
    )
    return visual_master


def mix_engagement_audio(
    video: Path,
    starts: list[float],
    total_dur: float,
    target: Path,
    clip_moods: list[str] | None = None,
    commentary_cues: list[tuple[float, Path]] | None = None,
    music_path: Path | None = None,
    music_vol: float = 0.06,
    sfx_vol: float = 0.72,
) -> None:
    """Mix upbeat comedy groove, transition whooshes, mood-matched SFX, and commentary VO."""
    bank = sfx_engine.ensure_sfx_bank()
    groove = music_path if (music_path and music_path.is_file()) else bank["bg_comedy_groove"]

    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(video), "-stream_loop", "-1", "-i", str(groove)]
    filter_parts = [
        f"[1:a]atrim=0:{total_dur:.3f},aresample=48000,aformat=channel_layouts=stereo,volume={music_vol}[groove_raw]",
        "[0:a]asplit=2[main_raw][sc_ref]",
        "[groove_raw][sc_ref]sidechaincompress=threshold=0.05:ratio=4:attack=25:release=250[groove]",
    ]
    in_idx = 2

    # Optional neural voiceover commentary cues: combine them and gently duck main clip audio under speech
    vo_labels = []
    if commentary_cues:
        for c_i, (c_ts, c_wav) in enumerate(commentary_cues):
            if c_wav.is_file():
                cmd += ["-i", str(c_wav)]
                ms = max(0, int(c_ts * 1000))
                filter_parts.append(
                    f"[{in_idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume=1.05,adelay={ms}:all=1[vo{c_i}]"
                )
                vo_labels.append(f"[vo{c_i}]")
                in_idx += 1

    if vo_labels:
        filter_parts.append(
            "".join(vo_labels) + f"amix=inputs={len(vo_labels)}:duration=longest:normalize=0,asplit=2[vo_mix][vo_sc]"
        )
        filter_parts.append(
            "[main_raw][vo_sc]sidechaincompress=threshold=0.04:ratio=3.5:attack=15:release=180[main_a]"
        )
        mix_labels = ["[main_a]", "[vo_mix]", "[groove]"]
    else:
        filter_parts.append("[main_raw]acopy[main_a]")
        mix_labels = ["[main_a]", "[groove]"]

    n = len(starts)
    moods = clip_moods or ["funny"] * n

    # Intro pop right at t=0.03s when #N appears
    cmd += ["-i", str(bank["pop_comedy"])]
    filter_parts.append(
        f"[{in_idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume=0.45,adelay=30:all=1[intro_pop]"
    )
    mix_labels.append("[intro_pop]")
    in_idx += 1

    for idx in range(1, n):
        rank = n - idx
        mood = moods[idx] if idx < len(moods) else "funny"
        trans_stem, reveal_stem = sfx_engine.select_sfx_for_clip(mood, rank)

        t_trans = starts[idx]
        # Place transition whoosh/riser right across the xfade transition
        lead = 0.45 if trans_stem == "finale_riser" else 0.14
        trans_ms = max(0, int((t_trans - lead) * 1000))
        cmd += ["-i", str(bank[trans_stem])]
        filter_parts.append(
            f"[{in_idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={sfx_vol},adelay={trans_ms}:all=1[tr{idx}]"
        )
        mix_labels.append(f"[tr{idx}]")
        in_idx += 1

        # Place mood-matched comedy/impact cue right as the new rank title snaps in
        reveal_ms = max(0, int((t_trans + 0.12) * 1000))
        cmd += ["-i", str(bank[reveal_stem])]
        rev_vol = 0.68 if reveal_stem in ("boom_vine", "boing_funny", "scratch_record") else 0.50
        filter_parts.append(
            f"[{in_idx}:a]aresample=48000,aformat=channel_layouts=stereo,volume={rev_vol},adelay={reveal_ms}:all=1[rv{idx}]"
        )
        mix_labels.append(f"[rv{idx}]")
        in_idx += 1

    filter_parts.append(
        "".join(mix_labels)
        + f"amix=inputs={len(mix_labels)}:duration=longest:normalize=0,alimiter=limit=0.95,atrim=0:{total_dur:.3f}[a]"
    )
    cmd += [
        "-filter_complex", ";".join(filter_parts),
        "-map", "0:v", "-map", "[a]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        str(target),
    ]
    run(cmd, "Mixing comedy groove and mood-matched SFX")


@mcp.tool()
def build_top5_short(
    clips: list[str],
    hook_title: str,
    output_filename: str,
    rank_labels: list[str] | None = None,
    watermark: str = "ELINARANKS",
    with_audio: bool = True,
    post_titles: list[str] | None = None,
    clip_moods: list[str] | None = None,
    transitions: bool = True,
    with_captions: bool = True,
    with_commentary: bool = True,
) -> str:
    """Build a 60fps @elinaranks viral Top 5-8 YouTube Short (1080x1920).

    Features:
    - Top black bar (0..224px) with 2-line colored header + retention progress bar
    - Full-screen vertical video (1080x1696) with kinetic zoom & FFmpeg xfade transitions
    - Animated word-by-word Whisper speech captions + animated in-clip post titles
    - Progressive left-side 1.-N. ranking list with active-rank Gold/Green highlight
    - Neural commentary voiceover + content-matched comedy SFX + auto-ducked groove
    """
    n = len(clips)
    if not 5 <= n <= 8:
        raise ToolError(f"Between 5 and 8 clips are required, got {n}.")
    sources = [find_clip(c) for c in clips]
    font_path, label_font_path = _pick_fonts()

    if rank_labels is not None and len(rank_labels) != n:
        raise ToolError(f"rank_labels must have {n} entries (#{n} down to #1), got {len(rank_labels)}.")
    labels_by_rank = {
        n - idx: (rank_labels[idx].strip() if rank_labels else f"Moment #{n - idx}")
        for idx in range(n)
    }
    moods = list(clip_moods) if clip_moods and len(clip_moods) == n else ["funny"] * n
    posts = list(post_titles) if post_titles and len(post_titles) == n else [None] * n

    target = OUTPUT / f"{safe_name(output_filename)}.mp4"

    with tempfile.TemporaryDirectory(dir=OUTPUT) as tmp_name:
        tmp = Path(tmp_name)
        shutil.copyfile(font_path, tmp / "font.ttf")
        shutil.copyfile(label_font_path, tmp / "lfont.ttf")

        part_durations = [
            _render_clip_part(idx, src, posts[idx], label_font_path, tmp, with_captions=with_captions)
            for idx, src in enumerate(sources)
        ]

        joined, starts, total_dur = _join_with_transitions(part_durations, moods, transitions, tmp)
        visual_master = _apply_master_overlays(
            joined=joined,
            starts=starts,
            total_dur=total_dur,
            hook_title=hook_title,
            labels_by_rank=labels_by_rank,
            watermark=watermark,
            font_path=font_path,
            tmp=tmp,
        )

        if with_audio:
            final = tmp / "final_audio.mp4"
            custom_music = BASE / "music.mp3"
            header_lines = split_header_lines(hook_title)
            topic_phrase = header_lines[-1] if header_lines else hook_title
            vo_cues = (
                voice_and_captions.build_short_commentary_cues(topic_phrase, starts, tmp)
                if with_commentary
                else []
            )
            mix_engagement_audio(
                visual_master,
                starts=starts,
                total_dur=total_dur,
                target=final,
                clip_moods=moods,
                commentary_cues=vo_cues,
                music_path=custom_music if custom_music.is_file() else None,
            )
            os.replace(final, target)
        else:
            os.replace(visual_master, target)
    return str(target)


@mcp.tool()
def build_ranked_short(
    clips: list[str],
    hook_title: str,
    output_filename: str,
    rank_labels: list[str] | None = None,
    post_titles: list[str] | None = None,
    clip_moods: list[str] | None = None,
    watermark: str = "ELINARANKS",
    with_audio: bool = True,
    transitions: bool = True,
    with_captions: bool = True,
    with_commentary: bool = True,
) -> str:
    """Build a 5-8 clip viral ranked YouTube Short with transitions, captions, VO, and SFX."""
    return build_top5_short(
        clips=clips,
        hook_title=hook_title,
        output_filename=output_filename,
        rank_labels=rank_labels,
        watermark=watermark,
        with_audio=with_audio,
        post_titles=post_titles,
        clip_moods=clip_moods,
        transitions=transitions,
        with_captions=with_captions,
        with_commentary=with_commentary,
    )


@mcp.tool()
def upload_short_to_youtube(
    video_filename: str,
    title: str,
    description: str,
    tags: list[str] | None = None,
    category_id: str = "24",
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
def generate_metadata(
    topic: str,
    clip_titles: list[str],
    hashtags: list[str] | None = None,
    attributions: list[str] | None = None,
) -> dict:
    """Return Tier-1 SEO Shorts title, description, comment-bait CTA, hashtags, and CC credits."""
    clean_topic = " ".join(topic.split()) or "Streamer Moments"
    title = f"Ranking The Funniest {clean_topic}"
    if len(title) > 100:
        title = title[:97].rstrip() + "..."

    base_tags = hashtags or ["#shorts", "#viral", "#funny", "#comedy", "#usa", "#uk", "#canada", "#germany"]
    dedup_tags = list(dict.fromkeys(t if t.startswith("#") else f"#{t}" for t in base_tags))[:12]

    highlights = "\n".join(f"• {t}" for t in clip_titles[:8] if t)
    credit_block = ""
    if attributions:
        credit_block = "\n\nLicenses & Attributions:\n" + "\n".join(f"- {a}" for a in attributions)

    description = (
        f"{title}\n\n"
        "Which moment was #1? Drop your pick in the comments!\n"
        "Edited from scratch with custom ranking, transitions, and sound design for non-stop laughs.\n\n"
        f"Highlights:\n{highlights}"
        f"{credit_block}\n\n"
        f"{' '.join(dedup_tags)}"
    )
    return {"title": title, "description": description, "hashtags": dedup_tags}


if __name__ == "__main__":
    mcp.run()
