"""Headless Top 5 YouTube Shorts builder and uploader for @elinaranks.

Designed for unattended execution (e.g., GitHub Actions cron 3x/day) as well as local runs.
"""
import argparse
import array
import datetime
import json
import math
import os
import random
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

BASE = Path(os.environ.get("SHORTS_MCP_DIR") or Path(__file__).resolve().parent)
sys.path.insert(0, str(BASE))

import shorts_mcp  # noqa: E402
import youtube_upload  # noqa: E402

HISTORY_PATH = BASE / "posted_history.json"
CLIPS_DIR = BASE / "clips"
CLIPS_DIR.mkdir(parents=True, exist_ok=True)

TOPICS = [
    {
        "name": "Funny Dogs",
        "slug": "dog",
        "header": "Dog Moments",
        "category_id": "15",
        "keywords": ("dog", "dogs", "puppy", "puppies", "pup", "husky", "pug", "corgi", "bulldog", "retriever"),
        "dm_queries": ("funny dog fail", "funny dogs", "silly puppy"),
        "queries": (
            "https://www.youtube.com/results?search_query=funny+dog+fail+moment&sp=EgQQARgB",
            "https://www.youtube.com/results?search_query=funny+dogs+moments+shorts&sp=EgIYAQ%3D%3D",
            "ytsearch15:funny dog fail short clip",
        ),
        "labels": [
            "Treat Betrayal", "Zoomies Crash", "Couch Wipeout", "Door Fail", "Zero Chill",
            "Drama Queen", "Caught Red Pawed", "Gravity Check", "Pool Belly Flop", "Side Eye King",
        ],
    },
    {
        "name": "Funny Cats",
        "slug": "cat",
        "header": "Cat Moments",
        "category_id": "15",
        "keywords": ("cat", "cats", "kitten", "kittens", "kitty", "tabby", "meow"),
        "dm_queries": ("funny cat fail", "funny cats", "silly cat"),
        "queries": (
            "https://www.youtube.com/results?search_query=funny+cat+fail+moment&sp=EgQQARgB",
            "https://www.youtube.com/results?search_query=silly+cat+moment&sp=EgQQARgB",
            "ytsearch15:funny cat jump fail clip",
        ),
        "labels": [
            "Zero Braincells", "Box Trap Fail", "Jump Miscalculation", "Instant Regret", "Pure Chaos",
            "Gravity Denied", "Startled Launch", "Sneak Attack", "Drama Overload", "Cat Logic",
        ],
    },
    {
        "name": "Funny Goats",
        "slug": "goat",
        "header": "Goat Moments",
        "category_id": "15",
        "keywords": ("goat", "goats", "kid goat", "billy goat"),
        "dm_queries": ("funny goat", "screaming goat", "funny goats"),
        "queries": (
            "https://www.youtube.com/results?search_query=funny+goat+screaming+fail&sp=EgQQARgB",
            "https://www.youtube.com/results?search_query=funny+goats+jumping+moments&sp=EgIYAQ%3D%3D",
            "ytsearch15:funny screaming goat clip",
        ),
        "labels": [
            "Parkour Goat", "Scream Solo", "Fence Launch", "Headbutt Surprise", "Roof Climber",
            "Zero Fear", "Chaos Mode", "Jump Scare", "Bounce Back", "Farm Menace",
        ],
    },
    {
        "name": "Funny Babies",
        "slug": "baby",
        "header": "Baby Moments",
        "category_id": "23",
        "keywords": ("baby", "babies", "toddler", "toddlers", "laughing baby"),
        "dm_queries": ("funny baby laughing", "funny babies", "cute baby fail"),
        "queries": (
            "https://www.youtube.com/results?search_query=funny+baby+laughing+moment&sp=EgQQARgB",
            "https://www.youtube.com/results?search_query=funny+babies+moments+try+not+to+laugh&sp=EgIYAQ%3D%3D",
            "ytsearch15:funny baby reaction short clip",
        ),
        "labels": [
            "Lemon Face", "Pure Giggles", "Sleepy Drop", "First Taste", "Plot Twist",
            "Tiny Boss", "Sudden Freeze", "Snack Heist", "Wobbly Walk", "Comedy Gold",
        ],
    },
    {
        "name": "Funny Animals",
        "slug": "animal",
        "header": "Animal Moments",
        "category_id": "15",
        "keywords": ("animal", "animals", "pet", "pets", "duck", "monkey", "raccoon", "bear", "bird", "cow", "horse", "panda", "squirrel"),
        "dm_queries": ("funny animals fail", "funny animals", "funny pets"),
        "queries": (
            "https://www.youtube.com/results?search_query=funny+animals+fail+moment&sp=EgQQARgB",
            "https://www.youtube.com/results?search_query=funny+wildlife+moments+shorts&sp=EgIYAQ%3D%3D",
            "ytsearch15:funny animal reaction clip",
        ),
        "labels": [
            "Wild Chaos", "Nature Comedy", "Snack Thief", "Unexpected Guest", "Zero Manners",
            "Wait For It", "Instant Karma", "Total Panic", "Smooth Escape", "Peak Comedy",
        ],
    },
]

BLOCKED_TITLE_TERMS = (
    "ranking", "top 5", "top 10", "#core", "minecraft", "roblox",
    "trailer", "movie", "song", "asmr", "cartoon", "animation", "gaming",
)


def load_history() -> list[dict]:
    if not HISTORY_PATH.is_file():
        HISTORY_PATH.write_text("[]\n", encoding="utf-8")
        return []
    return json.loads(HISTORY_PATH.read_text(encoding="utf-8-sig"))


def choose_next_topic(history: list[dict], requested: str | None = None) -> dict:
    if requested:
        for t in TOPICS:
            if t["name"].lower() == requested.strip().lower() or t["slug"].lower() == requested.strip().lower():
                return t
        raise ValueError(f"Unknown topic: {requested}")
    if not history:
        return TOPICS[0]
    last_name = (history[-1].get("topic") or "").strip().lower()
    for idx, t in enumerate(TOPICS):
        if t["name"].lower() == last_name:
            return TOPICS[(idx + 1) % len(TOPICS)]
    return TOPICS[0]


def ytdlp_base_cmd(cookies_file: Path | None) -> list[str]:
    cmd = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-warnings"]
    if cookies_file and cookies_file.is_file():
        cmd += ["--cookies", str(cookies_file)]
    return cmd


def search_dailymotion_candidates(topic: dict, used_ids: set[str]) -> list[dict]:
    """Query Dailymotion's public API for short, vertical-first funny clips."""
    seen = set(used_ids)
    matched, fallback = [], []

    for q in topic.get("dm_queries", ()):
        for page in (1, 2):
            api_url = (
                "https://api.dailymotion.com/videos"
                f"?search={urllib.parse.quote(q)}"
                f"&shorter_than=2&longer_than=0.12&flags=no_live&limit=25&page={page}"
                "&fields=id,title,duration,url,aspect_ratio"
            )
            try:
                req = urllib.request.Request(
                    api_url,
                    headers={"User-Agent": "Mozilla/5.0 (compatible; ElinaRanksBot/1.0)"},
                )
                with urllib.request.urlopen(req, timeout=15) as resp:
                    items = json.loads(resp.read().decode("utf-8")).get("list") or []
            except Exception as exc:
                print(f"[dm search err] q={q!r} page={page}: {exc}", flush=True)
                continue

            for e in items:
                vid = e.get("id")
                if not vid or vid in seen:
                    continue
                title = (e.get("title") or "").strip()
                tl = title.lower()
                if not title or any(b in tl for b in BLOCKED_TITLE_TERMS):
                    continue
                dur = e.get("duration") or 0
                if dur < 7 or dur > 120:
                    continue
                aspect = e.get("aspect_ratio") or 1.0
                seen.add(vid)
                item = {
                    "id": vid,
                    "title": title,
                    "duration": dur,
                    "is_vertical": aspect < 0.9,
                    "url": e.get("url") or f"https://www.dailymotion.com/video/{vid}",
                    "source": "dailymotion",
                }
                if any(kw in tl for kw in topic["keywords"]):
                    matched.append(item)
                else:
                    fallback.append(item)

    matched.sort(key=lambda x: (not x["is_vertical"], x["duration"] > 60, x["duration"]))
    fallback.sort(key=lambda x: (not x["is_vertical"], x["duration"] > 60, x["duration"]))
    return matched + fallback


def search_candidates(topic: dict, used_ids: set[str], cookies_file: Path | None) -> list[dict]:
    dm_items = search_dailymotion_candidates(topic, used_ids)
    if len(dm_items) >= 20:
        return dm_items
    seen = set(used_ids) | {x["id"] for x in dm_items}
    matched, fallback = [], []
    base = ytdlp_base_cmd(cookies_file)

    for query in topic["queries"]:
        try:
            proc = subprocess.run(
                [*base, "--flat-playlist", "--playlist-end", "15", "-J", query],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                continue
            entries = json.loads(proc.stdout).get("entries") or []
        except Exception:
            continue

        for e in entries:
            if not e:
                continue
            vid = e.get("id")
            if not vid or vid in seen:
                continue
            title = (e.get("title") or "").strip()
            tl = title.lower()
            if not title or any(b in tl for b in BLOCKED_TITLE_TERMS):
                continue
            dur = e.get("duration")
            if dur is not None and (dur < 7 or dur > 210):
                continue
            seen.add(vid)
            item = {
                "id": vid,
                "title": title,
                "duration": dur or 30,
                "is_vertical": False,
                "url": e.get("url") or f"https://www.youtube.com/watch?v={vid}",
                "source": "youtube",
            }
            if any(kw in tl for kw in topic["keywords"]):
                matched.append(item)
            else:
                fallback.append(item)

    matched.sort(key=lambda x: (x["duration"] > 90, x["duration"]))
    fallback.sort(key=lambda x: (x["duration"] > 90, x["duration"]))
    return dm_items + matched + fallback


def probe_stream_info(path: Path) -> dict | None:
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries",
             "format=duration:stream=codec_type,width,height", "-of", "json", str(path)],
            text=True, timeout=30,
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


def find_peak_window(path: Path, duration: float, clip_len: float = 5.2) -> tuple[float, float]:
    """Select a 5.2s window centered around the strongest audio payoff burst."""
    if duration <= clip_len + 0.3:
        return 0.0, min(duration, clip_len)

    try:
        raw = subprocess.check_output(
            ["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "8000",
             "-t", f"{min(duration, 60.0):.2f}", "-f", "s16le", "-"],
            timeout=30,
        )
        samples = array.array("h")
        samples.frombytes(raw)
        bucket = 4000  # 0.5 seconds at 8kHz
        rms = []
        for i in range(0, len(samples) - bucket, bucket):
            chunk = samples[i:i + bucket]
            rms.append(math.sqrt(sum(x * x for x in chunk) / len(chunk)))
        # Skip intro/outro edges to avoid fade-ins or end cards.
        start_b = min(len(rms) - 1, 3)  # ~1.5s
        end_b = max(start_b + 1, len(rms) - 2)
        best_b = max(range(start_b, end_b), key=lambda idx: rms[idx])
        peak_t = best_b * 0.5 + 0.25
        start_t = max(0.3, min(duration - clip_len, peak_t - clip_len * 0.65))
        return round(start_t, 2), clip_len
    except Exception:
        start_t = max(0.0, min(duration - clip_len, duration * 0.35))
        return round(start_t, 2), clip_len


def download_and_cut_five(
    candidates: list[dict],
    slug: str,
    tmp_dir: Path,
    cookies_file: Path | None,
) -> list[dict]:
    base = ytdlp_base_cmd(cookies_file)
    chosen = []
    rank = 5

    yt_blocked = False
    for cand in candidates[:35]:
        if len(chosen) == 5:
            break
        if cand.get("source") == "youtube" and yt_blocked:
            continue
        src_tpl = str(tmp_dir / f"{cand['id']}.%(ext)s")
        proc = subprocess.run(
            [
                *base, "--no-playlist",
                "-f", "bv*[height<=1080]+ba/b",
                "-S", "res:1080,vcodec:h264,acodec:aac",
                "--merge-output-format", "mp4",
                "-o", src_tpl, "--", cand["url"],
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        )
        src_file = next(
            (p for p in tmp_dir.glob(f"{cand['id']}.*") if p.suffix.lower() in (".mp4", ".mkv", ".webm", ".mov")),
            None,
        )
        if proc.returncode != 0 or not src_file or not src_file.is_file():
            err_tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-2:]
            msg = " | ".join(err_tail)
            print(f"[skip {cand['id']}] yt-dlp rc={proc.returncode}: {msg}", flush=True)
            if "not a bot" in msg.lower():
                yt_blocked = True
            continue

        info = probe_stream_info(src_file)
        if not info or info["duration"] < 7.0 or info["width"] < 360 or info["height"] < 360:
            print(f"[skip {cand['id']}] probe rejected: {info}", flush=True)
            src_file.unlink(missing_ok=True)
            continue

        ss, dur = find_peak_window(src_file, info["duration"], clip_len=5.2)
        clip_name = f"{slug}_rank{rank}.mp4"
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
        if not has_audio or not (4.5 <= cut_dur <= 6.5):
            print(f"[skip {cand['id']}] invalid cut dur={cut_dur} audio={has_audio}", flush=True)
            clip_path.unlink(missing_ok=True)
            continue

        chosen.append({
            "rank": rank,
            "clip_name": clip_name,
            "source_id": cand["id"],
            "source_title": cand["title"],
            "cut_duration": round(cut_dur, 2),
        })
        rank -= 1

    if len(chosen) < 5:
        raise RuntimeError(f"Only found {len(chosen)} valid clips; need 5 distinct clips.")
    return chosen


def main() -> None:
    parser = argparse.ArgumentParser(description="Build and upload a Top 5 YouTube Short automatically.")
    parser.add_argument("--topic", default=None, help="Force a topic instead of rotating.")
    parser.add_argument("--privacy", default="public", choices=["public", "private", "unlisted"])
    parser.add_argument("--dry-run", action="store_true", help="Build the Short without uploading or updating history.")
    parser.add_argument("--keep-output", action="store_true", help="Keep rendered MP4 in output/ after uploading.")
    args = parser.parse_args()

    history = load_history()
    used_ids = {vid for entry in history for vid in entry.get("source_video_ids", [])}
    topic = choose_next_topic(history, args.topic)

    cookies_file = BASE / "youtube_cookies.txt"
    cookies_arg = cookies_file if cookies_file.is_file() else None
    print(f"Topic={topic['name']} used_ids={len(used_ids)} cookies_loaded={bool(cookies_arg)}", flush=True)

    run_id = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    with tempfile.TemporaryDirectory(dir=CLIPS_DIR, prefix=f"tmp_{topic['slug']}_") as tmp:
        candidates = search_candidates(topic, used_ids, cookies_arg)
        print(f"Found {len(candidates)} candidate(s) for {topic['name']}", flush=True)
        if len(candidates) < 5:
            raise RuntimeError(f"Not enough unused candidates found for {topic['name']} ({len(candidates)}).")

        chosen = download_and_cut_five(candidates, topic["slug"], Path(tmp), cookies_arg)

    labels = random.sample(topic["labels"], 5)
    clip_names = [c["clip_name"] for c in chosen]
    output_stem = f"funny_{topic['slug']}_{run_id}"
    out_path = Path(
        shorts_mcp.build_top5_short(
            clips=clip_names,
            hook_title=f"Ranking Funniest\n{topic['header']}",
            output_filename=output_stem,
            rank_labels=labels,
            watermark="ELINARANKS",
            with_audio=True,
        )
    )

    meta = shorts_mcp.generate_metadata(topic["header"], labels)
    tags = [t.lstrip("#") for t in meta["hashtags"]] + [topic["name"].lower(), "ranking", "elinaranks"]

    if args.dry_run:
        print(json.dumps({
            "dry_run": True,
            "topic": topic["name"],
            "output_file": str(out_path),
            "meta": meta,
            "labels": labels,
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
        "timestamp": datetime.datetime.now(ist).isoformat(timespec="seconds"),
        "source_video_ids": [c["source_id"] for c in chosen],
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
