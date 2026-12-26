"""Headless Top 5 YouTube Shorts builder and uploader for @elinaranks.

Discovers top-viewed funny ranking Shorts from the last 1-3 weeks on YouTube,
adopts the highest-performing unused trending topic, sources clean HD clips,
cuts peak payoff moments, renders a 60fps Top 5 Short, and uploads via YouTube API v3.
"""
import argparse
import array
import datetime
import json
import math
import os
import random
import re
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
        "name": "Animal Bath Moments",
        "slug": "animal_bath",
        "header": "Animal Bath Moments",
        "category_id": "15",
        "match_terms": ("bath", "shower", "tub", "wash", "grooming"),
        "keywords": ("bath", "shower", "wash", "water", "tub", "dog", "cat", "pet", "animal"),
        "dm_queries": ("funny pet bath", "dog bath fail", "cat bath funny", "funny animal bath"),
        "queries": ("ytsearch15:funny pet bath fail short",),
        "labels": [
            "Bubble Escape", "Soap Betrayal", "Splash Zone", "Zero Trust", "Drama Queen",
            "Instant Regret", "Towel Dash", "Sudden Regret", "Pure Panic", "Bath Time Chaos",
        ],
    },
    {
        "name": "Toddler Moments",
        "slug": "toddler",
        "header": "Toddler Moments",
        "category_id": "23",
        "match_terms": ("toddler", "arguing", "kid talking", "kids"),
        "keywords": ("toddler", "kid", "child", "baby", "arguing", "funny"),
        "dm_queries": ("funny toddler fail", "funny toddler arguing", "hilarious toddler"),
        "queries": ("ytsearch15:funny toddler arguing reaction short",),
        "labels": [
            "Tiny Lawyer", "Zero Patience", "Boss Mode", "Sudden Attitude", "Pure Sass",
            "Plot Twist", "Caught Lying", "Snack Negotiator", "Mini Drama", "Unbothered",
        ],
    },
    {
        "name": "Funny Cats",
        "slug": "cat",
        "header": "Cat Moments",
        "category_id": "15",
        "match_terms": ("cat", "cats", "kitten", "kittens"),
        "keywords": ("cat", "cats", "kitten", "kittens", "kitty", "tabby", "meow"),
        "dm_queries": ("funny cat fail", "funny cats", "silly cat", "startled cat"),
        "queries": ("ytsearch15:funny cat fail moment short",),
        "labels": [
            "Zero Braincells", "Box Trap Fail", "Jump Miscalculation", "Instant Regret", "Pure Chaos",
            "Gravity Denied", "Startled Launch", "Sneak Attack", "Drama Overload", "Cat Logic",
        ],
    },
    {
        "name": "Funny Dogs",
        "slug": "dog",
        "header": "Dog Moments",
        "category_id": "15",
        "match_terms": ("dog", "dogs", "puppy", "puppies"),
        "keywords": ("dog", "dogs", "puppy", "puppies", "pup", "husky", "pug", "corgi", "bulldog", "retriever"),
        "dm_queries": ("funny dog fail", "funny dogs", "silly puppy", "golden retriever fail"),
        "queries": ("ytsearch15:funny dog fail short clip",),
        "labels": [
            "Treat Betrayal", "Zoomies Crash", "Couch Wipeout", "Door Fail", "Zero Chill",
            "Drama Queen", "Caught Red Pawed", "Gravity Check", "Pool Belly Flop", "Side Eye King",
        ],
    },
    {
        "name": "Funny Babies",
        "slug": "baby",
        "header": "Baby Moments",
        "category_id": "23",
        "match_terms": ("baby", "babies", "twin babies", "infant"),
        "keywords": ("baby", "babies", "twin", "infant", "laughing", "giggle"),
        "dm_queries": ("funny baby laughing", "funny babies", "cute baby fail"),
        "queries": ("ytsearch15:funny baby reaction short clip",),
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
        "match_terms": ("animal", "animals", "wildlife", "pet", "pets"),
        "keywords": ("animal", "animals", "pet", "pets", "duck", "monkey", "raccoon", "bear", "bird", "cow", "panda"),
        "dm_queries": ("funny animals fail", "funny animals", "funny pets", "funny wildlife"),
        "queries": ("ytsearch15:funny animal reaction clip",),
        "labels": [
            "Wild Chaos", "Nature Comedy", "Snack Thief", "Unexpected Guest", "Zero Manners",
            "Wait For It", "Instant Karma", "Total Panic", "Smooth Escape", "Peak Comedy",
        ],
    },
    {
        "name": "Funny Football Moments",
        "slug": "football",
        "header": "Football Moments",
        "category_id": "17",
        "match_terms": ("football", "soccer", "goal", "goalkeeper"),
        "keywords": ("football", "soccer", "goal", "kick", "keeper", "fail"),
        "dm_queries": ("funny football fail", "funny soccer moments", "hilarious football fail"),
        "queries": ("ytsearch15:funny football fails short",),
        "labels": [
            "Open Net Miss", "Keeper Blunder", "Celebration Fail", "Own Goal Chaos", "Referee Dodge",
            "Slide Tackle Fail", "Crossbar Curse", "Wrong Direction", "Pure Embarrassment", "Wait For It",
        ],
    },
    {
        "name": "Funny Gym Fails",
        "slug": "gym",
        "header": "Gym Fails",
        "category_id": "23",
        "match_terms": ("gym", "workout", "fitness", "treadmill"),
        "keywords": ("gym", "workout", "treadmill", "fitness", "weight", "fail"),
        "dm_queries": ("funny gym fail", "treadmill fail", "workout fail funny"),
        "queries": ("ytsearch15:funny gym fail short",),
        "labels": [
            "Treadmill Launch", "Ego Lift Fail", "Balance Lost", "Spotter Needed", "Gravity Wins",
            "Form Check Fail", "Bench Collapse", "Zero Grip", "Instant Regret", "Gym Chaos",
        ],
    },
    {
        "name": "Funny Goats",
        "slug": "goat",
        "header": "Goat Moments",
        "category_id": "15",
        "match_terms": ("goat", "goats"),
        "keywords": ("goat", "goats", "kid goat", "billy goat"),
        "dm_queries": ("funny goat", "screaming goat", "funny goats"),
        "queries": ("ytsearch15:funny screaming goat clip",),
        "labels": [
            "Parkour Goat", "Scream Solo", "Fence Launch", "Headbutt Surprise", "Roof Climber",
            "Zero Fear", "Chaos Mode", "Jump Scare", "Bounce Back", "Farm Menace",
        ],
    },
    {
        "name": "Funny Holiday Fails",
        "slug": "holiday",
        "header": "Holiday Fails",
        "category_id": "23",
        "match_terms": ("christmas", "holiday", "santa", "snow", "winter"),
        "keywords": ("christmas", "holiday", "santa", "tree", "snow", "ice", "fail"),
        "dm_queries": ("funny christmas fail", "christmas tree cat fail", "funny winter fail"),
        "queries": ("ytsearch15:funny christmas fails short",),
        "labels": [
            "Tree Takedown", "Santa Panic", "Ice Slip Fail", "Gift Ambush", "Roof Slide",
            "Ornament Heist", "Snow Wipeout", "Holiday Chaos", "Festive Regret", "Grinch Mode",
        ],
    },
    {
        "name": "Funny Prank Moments",
        "slug": "prank",
        "header": "Prank Moments",
        "category_id": "23",
        "match_terms": ("prank", "scare", "jumpscare", "trick"),
        "keywords": ("prank", "scare", "trick", "funny", "reaction"),
        "dm_queries": ("funny harmless prank", "funny scare prank", "funny family prank"),
        "queries": ("ytsearch15:funny family prank short",),
        "labels": [
            "Instant Panic", "Zero Warning", "Trust Broken", "Jump Scare", "Pure Shock",
            "Trap Sprung", "Revenge Plot", "Delayed Reaction", "Caught Off Guard", "Total Chaos",
        ],
    },
]

TRENDING_SEARCH_FEEDS = (
    # Last 1 week, Shorts (<4 min), sorted by view count (higher recency weight)
    ("1_week_shorts", 1.35, "https://www.youtube.com/results?search_query=ranking+funniest+moments&sp=CAMSBggDEAEYAQ%3D%3D"),
    ("1_week_funny", 1.25, "https://www.youtube.com/results?search_query=funny+moments+shorts&sp=CAMSBggDEAEYAQ%3D%3D"),
    # Last 1-3 weeks (This month), Shorts (<4 min), sorted by view count
    ("3_weeks_shorts", 1.00, "https://www.youtube.com/results?search_query=ranking+funniest+moments&sp=CAMSBggEEAEYAQ%3D%3D"),
    ("1_week_comp", 1.10, "https://www.youtube.com/results?search_query=ranking+funniest+moments+shorts&sp=CAMSBAgDEAE%3D"),
)

TRENDING_NOISE_TERMS = (
    "gta", "roblox", "minecraft", "gilla", "vr", "bigg boss", "autistic",
    "michael", "micheal", "jackson", "super heroes", "podcast", "streamer",
    "trailer", "movie", "song", "asmr", "cartoon", "animation", "gaming",
    "#core", "anime", "fortnite", "valorant", "celebrity", "kpop", "bts",
)

BLOCKED_CLIP_TERMS = (
    "ranking", "top 5", "top 10", "#core", "minecraft", "roblox", "gta",
    "trailer", "movie", "song", "asmr", "cartoon", "animation", "gaming",
    "twitch", "streaming", "meme", "status", "whatsapp", "green screen",
    "sticker", "edit", "lyrics", "podcast",
)


def load_history() -> list[dict]:
    if not HISTORY_PATH.is_file():
        HISTORY_PATH.write_text("[]\n", encoding="utf-8")
        return []
    return json.loads(HISTORY_PATH.read_text(encoding="utf-8-sig"))


def ytdlp_base_cmd(cookies_file: Path | None) -> list[str]:
    cmd = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-warnings"]
    if cookies_file and cookies_file.is_file():
        cmd += ["--cookies", str(cookies_file)]
    return cmd


def _build_dynamic_topic(phrase: str) -> dict:
    clean = re.sub(r"[^A-Za-z0-9 ]+", " ", phrase).strip()
    words = [
        w.capitalize()
        for w in clean.split()
        if w.lower() not in ("funny", "funniest", "best", "craziest", "viral", "the", "ever", "all")
    ][:2]
    short_title = " ".join(words) or "Viral"
    header = f"{short_title} Moments" if "moment" not in short_title.lower() else short_title
    slug = re.sub(r"[^a-z0-9]+", "_", short_title.lower()).strip("_") or "viral"
    kw = tuple(w.lower() for w in words if len(w) >= 3) + ("funny", "fail")
    return {
        "name": f"Funny {header}",
        "slug": slug,
        "header": header,
        "category_id": "23",
        "match_terms": kw,
        "keywords": kw,
        "dm_queries": (f"funny {short_title.lower()}", f"{short_title.lower()} fail", f"{short_title.lower()} moments"),
        "queries": (f"ytsearch15:funny {short_title.lower()} short",),
        "labels": [
            "Wait For It", "Instant Regret", "Pure Chaos", "Plot Twist", "Zero Chill",
            "Total Panic", "Unexpected Turn", "Peak Comedy", "Caught Off Guard", "Golden Moment",
        ],
    }


def _match_topic_from_title(title: str) -> dict | None:
    tl = title.lower()
    if any(noise in tl for noise in TRENDING_NOISE_TERMS):
        return None
    for topic in TOPICS:
        if any(re.search(rf"\b{re.escape(term)}\b", tl) for term in topic["match_terms"]):
            return topic
    m = re.search(
        r"(?:ranking(?:\s+the)?|best|funniest)\s+(?:funniest|best|craziest)?\s*([A-Za-z][A-Za-z ]{2,22}?)\s+moments?\b",
        title,
        flags=re.I,
    )
    if m:
        phrase = m.group(1).strip()
        if phrase.lower() not in ("the", "all", "ever", "world", "internet", "funny", "funniest"):
            return _build_dynamic_topic(phrase)
    return None


def discover_trending_topics(
    history: list[dict],
    cookies_file: Path | None,
    requested: str | None = None,
) -> list[tuple[dict, dict | None]]:
    """Return trending topics from recent (<=1-3 weeks) top-viewed YouTube Shorts, ordered by score."""
    if requested:
        for t in TOPICS:
            if t["name"].lower() == requested.strip().lower() or t["slug"].lower() == requested.strip().lower():
                return [(t, None)]
        return [(_build_dynamic_topic(requested), None)]

    recent_names = {(e.get("topic") or "").strip().lower() for e in history[-4:]}
    recent_headers = {(e.get("header") or "").strip().lower() for e in history[-4:]}
    base = ytdlp_base_cmd(cookies_file)
    candidates = []

    for window_label, recency_weight, feed_url in TRENDING_SEARCH_FEEDS:
        try:
            proc = subprocess.run(
                [*base, "--flat-playlist", "--playlist-end", "12", "-J", feed_url],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45,
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                continue
            entries = json.loads(proc.stdout).get("entries") or []
        except Exception:
            continue

        for e in entries:
            if not e:
                continue
            title = (e.get("title") or "").strip()
            views = e.get("view_count") or 0
            if not title or views < 5000:
                continue
            topic = _match_topic_from_title(title)
            if not topic:
                continue
            if topic["name"].lower() in recent_names or topic["header"].lower() in recent_headers:
                continue
            candidates.append({
                "score": views * recency_weight,
                "topic": topic,
                "ref": {
                    "title": title,
                    "url": e.get("url") or f"https://www.youtube.com/watch?v={e.get('id')}",
                    "view_count": views,
                    "window": window_label,
                },
            })

    ordered: list[tuple[dict, dict | None]] = []
    seen_topics: set[str] = set()
    candidates.sort(key=lambda c: c["score"], reverse=True)
    for c in candidates:
        key = c["topic"]["header"].lower()
        if key not in seen_topics:
            seen_topics.add(key)
            ordered.append((c["topic"], c["ref"]))

    for topic in TOPICS:
        if topic["name"].lower() not in recent_names and topic["header"].lower() not in seen_topics:
            seen_topics.add(topic["header"].lower())
            ordered.append((topic, None))
    return ordered or [(TOPICS[0], None)]


def search_dailymotion_candidates(topic: dict, used_ids: set[str]) -> list[dict]:
    """Query Dailymotion's public API for short, vertical-first funny clips."""
    seen = set(used_ids)
    matched, fallback = [], []

    for q in topic.get("dm_queries", ()):
        for page in (1, 2):
            api_url = (
                "https://api.dailymotion.com/videos"
                f"?search={urllib.parse.quote(q)}"
                f"&shorter_than=2&longer_than=0.14&flags=no_live&limit=25&page={page}"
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
                if not title or any(b in tl for b in BLOCKED_CLIP_TERMS):
                    continue
                dur = e.get("duration") or 0
                if dur < 8 or dur > 120:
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
            if not title or any(b in tl for b in BLOCKED_CLIP_TERMS):
                continue
            dur = e.get("duration")
            if dur is not None and (dur < 8 or dur > 210):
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
        bucket = 4000
        rms = []
        for i in range(0, len(samples) - bucket, bucket):
            chunk = samples[i:i + bucket]
            rms.append(math.sqrt(sum(x * x for x in chunk) / len(chunk)))
        start_b = min(len(rms) - 1, 3)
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

    for cand in candidates[:100]:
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
        if not info or info["duration"] < 7.0 or min(info["width"], info["height"]) < 360 or max(info["width"], info["height"]) < 640:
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
    parser = argparse.ArgumentParser(description="Build and upload a trending Top 5 YouTube Short.")
    parser.add_argument("--topic", default=None, help="Force a topic instead of discovering trending Shorts.")
    parser.add_argument("--privacy", default="public", choices=["public", "private", "unlisted"])
    parser.add_argument("--dry-run", action="store_true", help="Build the Short without uploading or updating history.")
    parser.add_argument("--keep-output", action="store_true", help="Keep rendered MP4 in output/ after uploading.")
    args = parser.parse_args()

    history = load_history()
    used_ids = {vid for entry in history for vid in entry.get("source_video_ids", [])}

    cookies_file = BASE / "youtube_cookies.txt"
    cookies_arg = cookies_file if cookies_file.is_file() else None

    topic_queue = discover_trending_topics(history, cookies_arg, args.topic)
    run_id = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")

    topic = trending_ref = chosen = None
    for cand_topic, cand_ref in topic_queue[:4]:
        print(f"Topic={cand_topic['name']} header={cand_topic['header']!r} used_ids={len(used_ids)} ref={cand_ref}", flush=True)
        with tempfile.TemporaryDirectory(dir=CLIPS_DIR, prefix=f"tmp_{cand_topic['slug']}_") as tmp:
            candidates = search_candidates(cand_topic, used_ids, cookies_arg)
            print(f"Found {len(candidates)} candidate(s) for {cand_topic['name']}", flush=True)
            if len(candidates) < 5:
                continue
            try:
                chosen = download_and_cut_five(candidates, cand_topic["slug"], Path(tmp), cookies_arg)
                topic, trending_ref = cand_topic, cand_ref
                break
            except RuntimeError as exc:
                print(f"[topic fallback] {cand_topic['name']} failed ({exc}); trying next trending topic.", flush=True)

    if not chosen or not topic:
        raise RuntimeError("Could not gather 5 valid clips from any trending topic.")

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
    tags = [t.lstrip("#") for t in meta["hashtags"]] + [topic["name"].lower(), topic["header"].lower(), "ranking", "elinaranks"]

    if args.dry_run:
        print(json.dumps({
            "dry_run": True,
            "topic": topic["name"],
            "header": topic["header"],
            "trending_reference": trending_ref,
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
        "header": topic["header"],
        "trending_reference": trending_ref,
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
