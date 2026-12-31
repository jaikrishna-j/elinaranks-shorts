"""Headless Top 5-8 YouTube Shorts builder and uploader for @elinaranks.

Every run:
1. Detects the active Tier-1 peak watch-hour window (US, Canada, UK, Germany, Australia).
2. Runs live trend research across Google Trends RSS (US/CA/GB/DE) and recent viral Shorts.
3. Selects the highest-scoring unused trending topic (streamers, creators, humour, animals).
4. Sources clean raw clips across YouTube CC-BY, Internet Archive, Dailymotion, YouTube Raw,
   and optional social discovery while enforcing YouTube T&C / licensing rules.
5. Cuts smart 6.2-9.2s setup+payoff windows, renders 60fps Shorts with xfade transitions,
   animated in-clip post titles, progressive ranking list, and mood-matched comedy SFX.
6. Uploads via YouTube Data API v3 with Tier-1 SEO metadata and CC-BY attributions.
"""
from __future__ import annotations

import argparse
import datetime
import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path
import os

BASE = Path(os.environ.get("SHORTS_MCP_DIR") or Path(__file__).resolve().parent)
sys.path.insert(0, str(BASE))

import analytics_feedback  # noqa: E402
import quality_gate  # noqa: E402
import shorts_mcp  # noqa: E402
import trends_and_sources as ts  # noqa: E402
import youtube_upload  # noqa: E402

HISTORY_PATH = BASE / "posted_history.json"
CLIPS_DIR = BASE / "clips"
CLIPS_DIR.mkdir(parents=True, exist_ok=True)


def load_history() -> list[dict]:
    if not HISTORY_PATH.is_file():
        HISTORY_PATH.write_text("[]\n", encoding="utf-8")
        return []
    return json.loads(HISTORY_PATH.read_text(encoding="utf-8-sig"))


def probe_stream_info(path: Path) -> dict | None:
    try:
        out = subprocess.check_output(
            [
                "ffprobe", "-v", "error", "-show_entries",
                "format=duration:stream=codec_type,width,height", "-of", "json", str(path),
            ],
            text=True,
            timeout=30,
        )
        info = json.loads(out)
        streams = info.get("streams", [])
        vs = [s for s in streams if s.get("codec_type") == "video"]
        aus = [s for s in streams if s.get("codec_type") == "audio"]
        if not vs or not aus:
            return None
        dur = float(info["format"]["duration"])
        return {"duration": dur, "width": int(vs[0]["width"]), "height": int(vs[0]["height"])}
    except Exception:
        return None


def download_and_cut_clips(
    candidates: list[dict],
    topic: dict,
    clip_count: int,
    tmp_dir: Path,
    cookies_file: Path | None,
    license_mode: str,
) -> list[dict]:
    base = ts.ytdlp_base_cmd(cookies_file)
    chosen: list[dict] = []
    rank = clip_count
    blocked_sources: set[str] = set()
    seen_titles: set[str] = set()
    channel_counts: dict[str, int] = {}

    for idx, cand in enumerate(candidates[:100]):
        if len(chosen) == clip_count:
            break
        src_kind = cand.get("source", "youtube_raw")
        if src_kind in blocked_sources:
            continue
        norm_title = " ".join((cand.get("title") or "").lower().split())[:48]
        ch_key = (cand.get("channel") or "unknown").strip().lower()
        if norm_title and norm_title in seen_titles:
            continue
        if ch_key not in ("dailymotion", "youtube", "creator") and channel_counts.get(ch_key, 0) >= 2:
            continue

        # In strict CC mode, verify YouTube CC-BY metadata before downloading
        verified_channel = cand.get("channel") or "Creator"
        verified_license = cand.get("license_status") or "raw_creator_clip"
        if src_kind == "youtube_cc":
            is_cc, lic_text, ch_name = ts.verify_youtube_cc_license(cand["url"], cookies_file)
            if is_cc:
                verified_license = lic_text or "Creative Commons Attribution"
                if ch_name:
                    verified_channel = ch_name
            elif license_mode == "cc_only":
                print(f"[skip {cand['id']}] failed CC-BY verification", flush=True)
                continue

        src_tpl = str(tmp_dir / f"{cand['id']}.%(ext)s")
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
            print(f"[skip {cand['id']}] download timed out", flush=True)
            if src_kind in ("tiktok", "instagram"):
                blocked_sources.add(src_kind)
            continue

        src_file = next(
            (p for p in tmp_dir.glob(f"{cand['id']}.*") if p.suffix.lower() in (".mp4", ".mkv", ".webm", ".mov")),
            None,
        )
        if proc.returncode != 0 or not src_file or not src_file.is_file():
            err_tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-2:]
            msg = " | ".join(err_tail)
            print(f"[skip {cand['id']}] ({src_kind}) yt-dlp rc={proc.returncode}: {msg}", flush=True)
            if "not a bot" in msg.lower():
                blocked_sources.add("youtube_cc")
                blocked_sources.add("youtube_raw")
            if "timed out" in msg.lower() and src_kind in ("tiktok", "instagram"):
                blocked_sources.add(src_kind)
            continue

        info = probe_stream_info(src_file)
        if (
            not info
            or info["duration"] < 7.0
            or min(info["width"], info["height"]) < 360
            or max(info["width"], info["height"]) < 640
        ):
            print(f"[skip {cand['id']}] probe rejected: {info}", flush=True)
            src_file.unlink(missing_ok=True)
            continue

        ss, dur = ts.find_smart_peak_window(src_file, info["duration"], min_len=6.2, max_len=9.0)
        clip_name = f"{topic['slug']}_rank{rank}.mp4"
        clip_path = CLIPS_DIR / clip_name

        cut_proc = subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error",
                "-ss", str(ss), "-t", str(dur), "-i", str(src_file),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                "-movflags", "+faststart", str(clip_path),
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
        )
        src_file.unlink(missing_ok=True)
        if cut_proc.returncode != 0:
            print(f"[skip {cand['id']}] ffmpeg cut failed: {cut_proc.stderr.strip()}", flush=True)
            continue

        cut_dur, has_audio = shorts_mcp.probe(clip_path)
        if not has_audio or not (5.0 <= cut_dur <= 10.5):
            print(f"[skip {cand['id']}] invalid cut dur={cut_dur} audio={has_audio}", flush=True)
            clip_path.unlink(missing_ok=True)
            continue

        qc = quality_gate.inspect_clip_quality(clip_path, cut_dur)
        if not qc.get("ok"):
            print(f"[skip {cand['id']}] quality gate rejected: {qc.get('reason')}", flush=True)
            clip_path.unlink(missing_ok=True)
            continue

        seen_titles.add(norm_title)
        channel_counts[ch_key] = channel_counts.get(ch_key, 0) + 1
        post_title, mood = ts.derive_post_title_and_mood(cand["title"], topic, idx)
        chosen.append({
            "rank": rank,
            "clip_name": clip_name,
            "source_id": cand["id"],
            "source": src_kind,
            "source_url": cand["url"],
            "source_title": cand["title"],
            "channel": verified_channel,
            "license_status": verified_license,
            "post_title": post_title,
            "mood": mood,
            "energy_score": qc["energy"],
            "cut_duration": round(cut_dur, 2),
        })
        rank -= 1

    if len(chosen) < clip_count:
        raise RuntimeError(f"Only found {len(chosen)} valid clips; need {clip_count} distinct clips.")
    return quality_gate.order_clips_for_retention(chosen)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build and upload a Tier-1 trending YouTube Short.")
    parser.add_argument("--topic", default=None, help="Force a topic instead of live Tier-1 trend discovery.")
    parser.add_argument("--clip-count", type=int, default=6, help="Number of ranked clips (5-8, default 6).")
    parser.add_argument(
        "--license-mode",
        default="transformative",
        choices=["transformative", "cc_only"],
        help="transformative (CC-BY priority + raw transformative edits) or cc_only (strict CC/PD only).",
    )
    parser.add_argument("--include-social", action="store_true", help="Also search TikTok/Instagram/Twitch links.")
    parser.add_argument("--no-transitions", action="store_true", help="Disable xfade clip transitions.")
    parser.add_argument("--no-captions", action="store_true", help="Disable Whisper animated speech captions.")
    parser.add_argument("--no-commentary", action="store_true", help="Disable neural voiceover commentary.")
    parser.add_argument("--privacy", default="public", choices=["public", "private", "unlisted"])
    parser.add_argument("--dry-run", action="store_true", help="Build the Short without uploading or updating history.")
    parser.add_argument("--keep-output", action="store_true", help="Keep rendered MP4 in output/ after uploading.")
    args = parser.parse_args()

    clip_count = max(5, min(8, args.clip_count))
    history = load_history()
    used_ids = {vid for entry in history for vid in entry.get("source_video_ids", [])}

    cookies_file = BASE / "youtube_cookies.txt"
    cookies_arg = cookies_file if cookies_file.is_file() else None

    try:
        fb = analytics_feedback.refresh_feedback()
        print(
            f"Analytics Feedback: tracked={fb.get('total_tracked_videos', 0)} "
            f"median_views={fb.get('channel_median_views', 0)}",
            flush=True,
        )
    except Exception as exc:
        print(f"[analytics skip] {exc}", flush=True)

    topic_queue, trend_report = ts.analyze_tier1_trends(history, cookies_arg, args.topic)
    print(f"Tier-1 Trend Report: {json.dumps(trend_report, indent=2)}", flush=True)

    run_id = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    topic = trending_ref = chosen = None

    for cand_topic, cand_ref in topic_queue[:5]:
        print(
            f"Trying Topic={cand_topic['name']} header={cand_topic['header']!r} "
            f"mode={args.license_mode} clips={clip_count} ref={cand_ref}",
            flush=True,
        )
        with tempfile.TemporaryDirectory(dir=CLIPS_DIR, prefix=f"tmp_{cand_topic['slug']}_") as tmp:
            candidates = ts.search_multi_source_candidates(
                cand_topic,
                used_ids,
                cookies_arg,
                license_mode=args.license_mode,
                include_social=args.include_social,
            )
            print(f"Found {len(candidates)} candidate(s) for {cand_topic['name']}", flush=True)
            if len(candidates) < clip_count:
                continue
            try:
                chosen = download_and_cut_clips(
                    candidates,
                    cand_topic,
                    clip_count,
                    Path(tmp),
                    cookies_arg,
                    license_mode=args.license_mode,
                )
                topic, trending_ref = cand_topic, cand_ref
                break
            except RuntimeError as exc:
                print(f"[topic fallback] {cand_topic['name']} failed ({exc}); trying next topic.", flush=True)

    if not chosen or not topic:
        raise RuntimeError(f"Could not gather {clip_count} valid clips from any trending topic.")

    pool = list(topic["labels"])
    labels = random.sample(pool, min(clip_count, len(pool)))
    while len(labels) < clip_count:
        labels.append(f"Moment #{len(labels) + 1}")

    clip_names = [c["clip_name"] for c in chosen]
    post_titles = [c["post_title"] for c in chosen]
    clip_moods = [c["mood"] for c in chosen]
    output_stem = f"funny_{topic['slug']}_{run_id}"

    out_path = Path(
        shorts_mcp.build_ranked_short(
            clips=clip_names,
            hook_title=f"Ranking Funniest\n{topic['header']}",
            output_filename=output_stem,
            rank_labels=labels,
            post_titles=post_titles,
            clip_moods=clip_moods,
            watermark="ELINARANKS",
            with_audio=True,
            transitions=not args.no_transitions,
            with_captions=not args.no_captions,
            with_commentary=not args.no_commentary,
        )
    )

    tier1_tags = trend_report["tier1_window"]["priority_hashtags"]
    merged_hashtags = list(dict.fromkeys([*topic.get("hashtags", []), *tier1_tags]))
    attributions = [
        f"\"{c['source_title']}\" by {c['channel']} ({c['license_status']}) - {c['source_url']}"
        for c in chosen
        if "creative commons" in c["license_status"].lower() or "public_domain" in c["license_status"].lower() or c["license_status"] == "cc_by"
    ]

    meta = shorts_mcp.generate_metadata(
        topic=topic["header"],
        clip_titles=labels,
        hashtags=merged_hashtags,
        attributions=attributions or None,
    )
    tags = [t.lstrip("#") for t in meta["hashtags"]] + [
        topic["name"].lower(), topic["header"].lower(), "ranking", "elinaranks", "funny moments",
    ]

    if args.dry_run:
        print(json.dumps({
            "dry_run": True,
            "tier1_window": trend_report["tier1_window"],
            "topic": topic["name"],
            "header": topic["header"],
            "clip_count": clip_count,
            "license_mode": args.license_mode,
            "trending_reference": trending_ref,
            "output_file": str(out_path),
            "meta": meta,
            "labels": labels,
            "post_titles": post_titles,
            "clip_moods": clip_moods,
            "chosen": chosen,
        }, indent=2))
        return

    res = youtube_upload.upload_short(
        video_path=out_path,
        title=meta["title"],
        description=meta["description"],
        tags=tags,
        category_id=topic["category_id"],
        privacy_status=args.privacy,
    )

    ist = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
    history.append({
        "video_id": res["video_id"],
        "url": res["url"],
        "title": meta["title"],
        "topic": topic["name"],
        "header": topic["header"],
        "tier1_window": trend_report["tier1_window"]["window"],
        "license_mode": args.license_mode,
        "clip_count": clip_count,
        "trending_reference": trending_ref,
        "timestamp": datetime.datetime.now(ist).isoformat(timespec="seconds"),
        "source_video_ids": [c["source_id"] for c in chosen],
        "sources": [c["source"] for c in chosen],
        "clips": clip_names,
        "output_file": str(out_path),
    })
    HISTORY_PATH.write_text(json.dumps(history, indent=2) + "\n", encoding="utf-8")

    if not args.keep_output:
        out_path.unlink(missing_ok=True)
        for name in clip_names:
            (CLIPS_DIR / name).unlink(missing_ok=True)

    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
