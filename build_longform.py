"""Weekly 16:9 (1920x1080, 60fps) compilation builder for @elinaranks.

Designed to build 4,000 / 8,000 long-form YouTube Partner Program watch hours and
higher Tier-1 RPM alongside daily Shorts, with blurred ambient fill, chapter titles,
animated Whisper captions, neural commentary voiceover, xfade transitions, and SFX.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(os.environ.get("SHORTS_MCP_DIR") or Path(__file__).resolve().parent)
sys.path.insert(0, str(BASE))

import quality_gate  # noqa: E402
import sfx_engine  # noqa: E402
import shorts_mcp  # noqa: E402
import trends_and_sources as ts  # noqa: E402
import voice_and_captions  # noqa: E402
import youtube_upload  # noqa: E402

CLIPS_DIR = BASE / "clips"
OUTPUT_DIR = BASE / "output"
HISTORY_PATH = BASE / "posted_history.json"


def _fmt_chapter(sec: float) -> str:
    s = max(0, int(sec))
    return f"{s // 60:02d}:{s % 60:02d}"


def _render_16x9_part(
    idx: int,
    src: Path,
    rank: int,
    post_title: str,
    tmp: Path,
    with_captions: bool = True,
) -> float:
    """Render a 1920x1080 60fps 16:9 segment with blurred ambient background & rank badge."""
    dur, has_audio = shorts_mcp.probe(src)
    cap_filter = ""
    if with_captions and has_audio:
        cap_font = "Arial" if os.name == "nt" else "Liberation Sans"
        ass = voice_and_captions.generate_ass_captions_for_clip(
            src, tmp / f"lf_subs{idx}.ass", font_name=cap_font,
            play_res_x=1920, play_res_y=1080, margin_v=90, font_size=54,
        )
        if ass is not None:
            cap_filter = f",ass=lf_subs{idx}.ass"

    badge_txt = f"#{rank}  {post_title}"
    if len(badge_txt) > 42:
        badge_txt = badge_txt[:39].rstrip() + "..."
    (tmp / f"lf_badge{idx}.txt").write_bytes(badge_txt.encode("utf-8"))
    (tmp / "lf_wm.txt").write_bytes(b"ELINARANKS")

    badge_color = shorts_mcp.RANK_NUM_COLORS.get(rank, "#FFFFFF")
    graph = (
        f"[0:v:0]fps=60,split=2[bg][fg];"
        f"[bg]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,gblur=sigma=26,eq=brightness=-0.12[bgb];"
        f"[fg]scale=w=1920:h=1080:force_original_aspect_ratio=decrease[fgs];"
        f"[bgb][fgs]overlay=(W-w)/2:(H-h)/2,setsar=1,format=yuv420p{cap_filter},"
        f"drawtext=fontfile=lfont.ttf:textfile=lf_badge{idx}.txt:expansion=none:"
        f"fontsize=46:fontcolor={badge_color}:borderw=5:bordercolor=black:"
        f"box=1:boxcolor=black@0.65:boxborderw=14:x=56:y=46:enable='between(t,0,{min(3.5, dur):.2f})',"
        f"drawtext=fontfile=lfont.ttf:textfile=lf_wm.txt:expansion=none:"
        f"fontsize=28:fontcolor=white@0.48:borderw=3:bordercolor=black:x=W-w-44:y=46[v]"
    )

    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src)]
    if has_audio:
        audio_in = "0:a:0"
        af = "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,aformat=channel_layouts=stereo,apad"
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        audio_in, af = "1:a:0", "aresample=48000,aformat=channel_layouts=stereo"

    cmd += [
        "-filter_complex", graph, "-map", "[v]", "-map", audio_in, "-af", af,
        "-t", f"{dur:.3f}", *shorts_mcp.ENCODE, f"lf_part{idx}.mp4",
    ]
    shorts_mcp.run(cmd, f"Rendering 16:9 clip #{rank}", cwd=str(tmp))
    return dur


def build_weekly_longform(
    clip_count: int = 16,
    clip_len: float = 12.0,
    privacy: str = "public",
    dry_run: bool = False,
) -> dict:
    history = json.loads(HISTORY_PATH.read_text(encoding="utf-8-sig")) if HISTORY_PATH.is_file() else []
    used_ids = {vid for entry in history for vid in entry.get("source_video_ids", [])}
    cookies_file = BASE / "youtube_cookies.txt"
    cookies_arg = cookies_file if cookies_file.is_file() else None

    topic_queue, trend_report = ts.analyze_tier1_trends(history, cookies_arg)
    selected_topics = [t for t, _ in topic_queue[:3]]
    base = ts.ytdlp_base_cmd(cookies_arg)

    gathered: list[dict] = []
    seen_titles: set[str] = set()
    rank_pool = clip_count

    with tempfile.TemporaryDirectory(dir=CLIPS_DIR, prefix="tmp_longform_") as tmp_dl:
        dl_dir = Path(tmp_dl)
        for topic in selected_topics:
            if len(gathered) >= clip_count:
                break
            cands = ts.search_multi_source_candidates(topic, used_ids, cookies_arg, license_mode="transformative")
            for idx, cand in enumerate(cands[:40]):
                if len(gathered) >= clip_count:
                    break
                norm_t = " ".join((cand.get("title") or "").lower().split())[:48]
                if norm_t in seen_titles or cand["id"] in used_ids:
                    continue
                src_tpl = str(dl_dir / f"{cand['id']}.%(ext)s")
                try:
                    proc = subprocess.run(
                        [
                            *base, "--no-playlist",
                            "-f", "bv*[height<=1080]+ba/b",
                            "-S", "res:1080,vcodec:h264,acodec:aac",
                            "--merge-output-format", "mp4",
                            "-o", src_tpl, "--", cand["url"],
                        ],
                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45,
                    )
                except subprocess.TimeoutExpired:
                    continue
                src_file = next(
                    (p for p in dl_dir.glob(f"{cand['id']}.*") if p.suffix.lower() in (".mp4", ".mkv", ".webm", ".mov")),
                    None,
                )
                if proc.returncode != 0 or not src_file or not src_file.is_file():
                    continue
                try:
                    dur, has_a = shorts_mcp.probe(src_file)
                except Exception:
                    src_file.unlink(missing_ok=True)
                    continue
                if not has_a or dur < 7.0:
                    src_file.unlink(missing_ok=True)
                    continue

                ss, win = ts.find_smart_peak_window(src_file, dur, min_len=8.0, max_len=clip_len)
                clip_name = f"longform_{len(gathered) + 1:02d}.mp4"
                clip_path = CLIPS_DIR / clip_name
                cut = subprocess.run(
                    [
                        "ffmpeg", "-y", "-v", "error", "-ss", str(ss), "-t", str(win), "-i", str(src_file),
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", str(clip_path),
                    ],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                )
                src_file.unlink(missing_ok=True)
                if cut.returncode != 0 or not clip_path.is_file():
                    continue

                cut_dur, _ = shorts_mcp.probe(clip_path)
                qc = quality_gate.inspect_clip_quality(clip_path, cut_dur)
                if not qc.get("ok"):
                    clip_path.unlink(missing_ok=True)
                    continue

                seen_titles.add(norm_t)
                used_ids.add(cand["id"])
                post_title, mood = ts.derive_post_title_and_mood(cand["title"], topic, idx)
                gathered.append({
                    "rank": rank_pool,
                    "clip_path": clip_path,
                    "source_id": cand["id"],
                    "source_url": cand["url"],
                    "source_title": cand["title"],
                    "channel": cand.get("channel") or "Creator",
                    "license_status": cand.get("license_status") or "raw_creator_clip",
                    "post_title": post_title,
                    "mood": mood,
                    "topic_header": topic["header"],
                    "energy_score": qc["energy"],
                })
                rank_pool -= 1

    if len(gathered) < 6:
        raise RuntimeError(f"Only gathered {len(gathered)} valid 16:9 clips; need at least 6.")

    ordered = quality_gate.order_clips_for_retention(gathered)
    font_path, label_font_path = shorts_mcp._pick_fonts()
    run_id = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    out_path = OUTPUT_DIR / f"weekly_compilation_{run_id}.mp4"

    with tempfile.TemporaryDirectory(dir=OUTPUT_DIR) as tmp_name:
        tmp = Path(tmp_name)
        shutil.copyfile(font_path, tmp / "font.ttf")
        shutil.copyfile(label_font_path, tmp / "lfont.ttf")

        part_durs = [
            _render_16x9_part(i, item["clip_path"], item["rank"], item["post_title"], tmp)
            for i, item in enumerate(ordered)
        ]

        # Join sequentially with 0.35s fade/slide transitions via concat + re-encode or xfade
        xf = 0.30
        cmd = ["ffmpeg", "-y", "-v", "error"]
        for i in range(len(part_durs)):
            cmd += ["-i", f"lf_part{i}.mp4"]
        v_ch, a_ch = [], []
        cv, ca, clen = "[0:v]", "[0:a]", part_durs[0]
        starts = [0.0]
        for i in range(1, len(part_durs)):
            off = max(0.3, clen - xf)
            starts.append(off)
            tr = shorts_mcp.TRANSITION_CYCLE[(i - 1) % len(shorts_mcp.TRANSITION_CYCLE)]
            ov = f"[vx{i}]" if i < len(part_durs) - 1 else "[vout]"
            oa = f"[ax{i}]" if i < len(part_durs) - 1 else "[aout]"
            v_ch.append(f"{cv}[{i}:v]xfade=transition={tr}:duration={xf:.3f}:offset={off:.3f}{ov}")
            a_ch.append(f"{ca}[{i}:a]acrossfade=d={xf:.3f}:c1=tri:c2=tri{oa}")
            cv, ca, clen = ov, oa, off + part_durs[i]

        joined = tmp / "lf_joined.mp4"
        shorts_mcp.run(
            [*cmd, "-filter_complex", ";".join(v_ch + a_ch), "-map", "[vout]", "-map", "[aout]",
             *shorts_mcp.ENCODE, str(joined)],
            "Joining 16:9 weekly compilation",
            cwd=str(tmp),
        )
        total_dur, _ = shorts_mcp.probe(joined)
        vo_cues = voice_and_captions.build_short_commentary_cues("Weekly Viral Moments", starts, tmp)
        shorts_mcp.mix_engagement_audio(
            joined, starts=starts, total_dur=total_dur, target=out_path,
            clip_moods=[x["mood"] for x in ordered], commentary_cues=vo_cues,
        )

    chapters = "\n".join(
        f"{_fmt_chapter(starts[i])} #{ordered[i]['rank']} - {ordered[i]['topic_header']}: {ordered[i]['post_title']}"
        for i in range(len(ordered))
    )
    attrs = [
        f"\"{x['source_title']}\" by {x['channel']} ({x['license_status']}) - {x['source_url']}"
        for x in ordered
        if "creative commons" in x["license_status"].lower() or x["license_status"] == "cc_by"
    ]
    credit_txt = ("\n\nLicenses & Attributions:\n" + "\n".join(f"- {a}" for a in attrs)) if attrs else ""
    title = f"Ranking The Funniest Streamer & Viral Moments This Week (Top {len(ordered)})"
    desc = (
        f"{title}\n\n"
        "Which clip deserved #1? Comment below and subscribe to @elinaranks for daily rankings!\n\n"
        f"Chapters:\n{chapters}{credit_txt}\n\n"
        "#funnymoments #ishowspeed #kaicenat #streamers #comedy #usa #uk #canada #germany"
    )

    if dry_run:
        return {"dry_run": True, "output_file": str(out_path), "duration_sec": round(total_dur, 2), "title": title, "chapters": chapters}

    res = youtube_upload.upload_short(
        video_path=out_path, title=title, description=desc,
        tags=["funny moments", "ishowspeed", "kai cenat", "streamers", "ranking", "comedy", "elinaranks"],
        category_id="24", privacy_status=privacy,
    )
    out_path.unlink(missing_ok=True)
    for item in ordered:
        item["clip_path"].unlink(missing_ok=True)
    return res


def main() -> None:
    p = argparse.ArgumentParser(description="Build & upload weekly 16:9 @elinaranks compilation.")
    p.add_argument("--clip-count", type=int, default=16)
    p.add_argument("--clip-len", type=float, default=12.0)
    p.add_argument("--privacy", default="public", choices=["public", "unlisted", "private"])
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    print(json.dumps(build_weekly_longform(args.clip_count, args.clip_len, args.privacy, args.dry_run), indent=2))


if __name__ == "__main__":
    main()
