"""Tier-1 Trend Research & Multi-Source Licensed Clip Discovery for @elinaranks.

Capabilities:
1. Live Tier-1 peak watch-hour detection (US, Canada, UK, Germany, Australia).
2. Continuous trend research via Google Trends RSS (US/CA/GB/DE) + YouTube viral Shorts feeds.
3. Rich Tier-1 creator & humour catalog (IShowSpeed funny/sad/rage, Kai Cenat, CaseOh,
   famous streamers/creators, plus viral comedy & animals).
4. Multi-source raw clip discovery:
   - YouTube Creative Commons (CC-BY, sp=EgIwAQ%3D%3D) with license verification & attribution
   - Internet Archive (CC0 / Public Domain / CC-BY)
   - Dailymotion public API (clean unwatermarked raw clips)
   - YouTube raw stream/creator clips (rejecting pre-ranked compilations)
   - Optional TikTok / Instagram / Twitch discovery via yt-dlp with fast circuit breaker
5. Smart setup+payoff windowing (6-9.5s) and per-clip mood/post-title derivation.
"""
from __future__ import annotations

import array
import datetime
import json
import math
import re
import subprocess
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

TIER1_GEOS = ("US", "CA", "GB", "DE", "AU")

TOPICS: list[dict] = [
    {
        "name": "IShowSpeed Funniest & Rage Moments",
        "slug": "ishowspeed_funny",
        "header": "IShowSpeed Moments",
        "category_id": "24",
        "tier1_priority": 2.20,
        "match_terms": ("ishowspeed", "speed", "speedy", "ronaldo"),
        "keywords": ("ishowspeed", "speed", "rage", "funny", "scream", "stream", "react", "ronaldo", "bark"),
        "cc_queries": ("ishowspeed funny moments", "ishowspeed rage clip", "ishowspeed stream funny"),
        "dm_queries": ("ishowspeed funny", "ishowspeed rage", "ishowspeed moments"),
        "yt_queries": ("ytsearch15:ishowspeed funny stream clip", "ytsearch15:ishowspeed rage reaction clip"),
        "social_queries": ("ishowspeed funny clip", "ishowspeed rage clip"),
        "hashtags": ["#ishowspeed", "#speed", "#streamer", "#funnymoments", "#usa", "#uk", "#canada", "#germany", "#shorts", "#viral"],
        "labels": [
            "Zero Chill", "Instant Rage", "Bark Mode", "Pure Chaos", "Bro Lost It",
            "Brain Glitch", "Peak Comedy", "Unfiltered Speed", "Wait For It", "Internet Gold",
        ],
        "post_templates": [
            "POV: Speed loses all control",
            "Wait until the last second",
            "Bro could NOT stay calm",
            "Speed's reaction broke the stream",
            "Nobody expected this turn",
            "Certified IShowSpeed classic",
        ],
        "default_mood": "rage",
    },
    {
        "name": "IShowSpeed Sad To Funny Moments",
        "slug": "ishowspeed_sad_funny",
        "header": "Speed Sad & Funny",
        "category_id": "24",
        "tier1_priority": 2.00,
        "match_terms": ("ishowspeed sad", "speed crying", "speed heartbreak", "speed emotional"),
        "keywords": ("ishowspeed", "speed", "sad", "cry", "crying", "emotional", "funny", "betrayal", "heartbreak"),
        "cc_queries": ("ishowspeed sad funny moment", "ishowspeed crying funny", "ishowspeed emotional clip"),
        "dm_queries": ("ishowspeed sad", "ishowspeed crying funny", "ishowspeed emotional"),
        "yt_queries": ("ytsearch15:ishowspeed sad funny clip", "ytsearch15:ishowspeed crying reaction clip"),
        "social_queries": ("ishowspeed sad funny clip",),
        "hashtags": ["#ishowspeed", "#speed", "#sad", "#funny", "#streamer", "#usa", "#canada", "#uk", "#shorts", "#viral"],
        "labels": [
            "Instant Tears", "Mood Swings", "Betrayal Arc", "Heartbreak Mode", "Emotional Chaos",
            "Sad To Rage", "Plot Twist", "Bro Felt That", "Zero Recovery", "Tragic Comedy",
        ],
        "post_templates": [
            "From heartbreak to pure chaos",
            "Bro went through all 5 stages",
            "When the stream hits too hard",
            "That switch-up was unreal",
            "Nobody was ready for this",
            "Most emotional Speed moment",
        ],
        "default_mood": "sad",
    },
    {
        "name": "Kai Cenat Funniest Moments",
        "slug": "kai_cenat",
        "header": "Kai Cenat Moments",
        "category_id": "24",
        "tier1_priority": 2.10,
        "match_terms": ("kai cenat", "cenat", "amp"),
        "keywords": ("kai", "cenat", "amp", "funny", "laugh", "stream", "mafia", "react"),
        "cc_queries": ("kai cenat funny moments", "kai cenat stream clip"),
        "dm_queries": ("kai cenat funny", "kai cenat stream moments"),
        "yt_queries": ("ytsearch15:kai cenat funny stream clip", "ytsearch15:kai cenat hilarious moment"),
        "social_queries": ("kai cenat funny clip",),
        "hashtags": ["#kaicenat", "#amp", "#streamer", "#funnymoments", "#usa", "#canada", "#uk", "#shorts", "#viral"],
        "labels": [
            "Pure Comedy", "Lost It Live", "Zero Filter", "Studio Chaos", "Instant Panic",
            "W Streamer", "Plot Twist", "Cant Breathe", "Peak Laugh", "Hall Of Fame",
        ],
        "post_templates": [
            "Kai could not hold it together",
            "Live chat went crazy for this",
            "Peak AMP comedy timing",
            "Watch Kai's face right here",
            "This stream moment is undefeated",
            "Certified #1 Kai Cenat clip",
        ],
        "default_mood": "funny",
    },
    {
        "name": "CaseOh Funniest Rage Moments",
        "slug": "caseoh",
        "header": "CaseOh Rage Moments",
        "category_id": "24",
        "tier1_priority": 1.95,
        "match_terms": ("caseoh", "case oh"),
        "keywords": ("caseoh", "rage", "funny", "scream", "roast", "banned", "stream", "chat"),
        "cc_queries": ("caseoh funny moments", "caseoh rage clip"),
        "dm_queries": ("caseoh funny", "caseoh rage", "caseoh chat roast"),
        "yt_queries": ("ytsearch15:caseoh funny rage clip", "ytsearch15:caseoh chat roast funny"),
        "social_queries": ("caseoh funny clip",),
        "hashtags": ["#caseoh", "#streamer", "#rage", "#funnymoments", "#usa", "#canada", "#germany", "#shorts", "#viral"],
        "labels": [
            "Youre Banned", "Instant Rage", "Chat Won", "Desk Slam", "Zero Patience",
            "Roast Backfire", "Pure Fury", "Bro Snapped", "Peak CaseOh", "Earthquake Mode",
        ],
        "post_templates": [
            "Chat pushed him past the limit",
            "Bro got roasted live on stream",
            "Instant ban incoming...",
            "Wait for CaseOh's reaction",
            "Loudest rage of the week",
            "Chat stays undefeated",
        ],
        "default_mood": "rage",
    },
    {
        "name": "Famous Streamers Funniest Moments",
        "slug": "streamers",
        "header": "Streamer Moments",
        "category_id": "24",
        "tier1_priority": 1.90,
        "match_terms": ("streamer", "streamers", "twitch", "xqc", "jynxzi", "sketch", "duke dennis"),
        "keywords": ("streamer", "twitch", "funny", "rage", "fail", "xqc", "jynxzi", "sketch", "speed", "kai"),
        "cc_queries": ("funny streamer moments", "twitch funny fail clip", "streamer reaction funny"),
        "dm_queries": ("funny streamer fail", "twitch funny moments", "ishowspeed kai cenat funny"),
        "yt_queries": ("ytsearch15:funniest streamer clip live", "ytsearch15:twitch streamer funny fail clip"),
        "social_queries": ("funny streamer moment clip",),
        "hashtags": ["#streamers", "#twitch", "#funnymoments", "#comedy", "#usa", "#uk", "#canada", "#germany", "#shorts", "#viral"],
        "labels": [
            "Live Fail", "Zero Filter", "Chat Was Wild", "Instant Regret", "Mic Peak",
            "Caught Live", "Pure Panic", "Plot Twist", "Comedy Gold", "Clip Of The Year",
        ],
        "post_templates": [
            "Happened live in front of 100k",
            "You cant script this timing",
            "Streamer forgot the mic was on",
            "Chat went wild after this",
            "Wait for the instant regret",
            "Funniest live stream clip",
        ],
        "default_mood": "funny",
    },
    {
        "name": "Famous Creators Comedy Moments",
        "slug": "creators",
        "header": "Creator Moments",
        "category_id": "23",
        "tier1_priority": 1.85,
        "match_terms": ("mrbeast", "sidemen", "ksi", "beta squad", "creator", "youtubers"),
        "keywords": ("mrbeast", "sidemen", "ksi", "funny", "challenge", "fail", "laugh", "creator"),
        "cc_queries": ("sidemen funny moment", "ksi funny clip", "youtuber funny fail"),
        "dm_queries": ("ksi funny moments", "sidemen funny", "mrbeast funny moments"),
        "yt_queries": ("ytsearch15:sidemen ksi funny clip", "ytsearch15:famous youtuber funny moment clip"),
        "social_queries": ("sidemen ksi funny clip",),
        "hashtags": ["#creators", "#comedy", "#ksi", "#sidemen", "#usa", "#uk", "#canada", "#germany", "#shorts", "#viral"],
        "labels": [
            "Pure Chaos", "Zero Mercy", "Challenge Fail", "Plot Twist", "Cant Stop Laughing",
            "Instant Karma", "Bro Froze", "Peak Banter", "Unexpected Turn", "Legendary Clip",
        ],
        "post_templates": [
            "The timing on this was unreal",
            "Nobody kept a straight face",
            "Biggest plot twist of the video",
            "Instant regret in 2 seconds",
            "Peak creator comedy right here",
            "This clip lives rent free",
        ],
        "default_mood": "funny",
    },
    {
        "name": "Funniest Prank & Scare Reactions",
        "slug": "prank",
        "header": "Prank Moments",
        "category_id": "23",
        "tier1_priority": 1.12,
        "match_terms": ("prank", "scare", "jumpscare", "trick"),
        "keywords": ("prank", "scare", "trick", "funny", "reaction", "laugh"),
        "cc_queries": ("funny harmless prank", "funny scare reaction"),
        "dm_queries": ("funny harmless prank", "funny scare prank", "funny family prank"),
        "yt_queries": ("ytsearch15:funny harmless prank reaction clip",),
        "social_queries": ("funny prank reaction",),
        "hashtags": ["#prank", "#funny", "#comedy", "#reaction", "#usa", "#canada", "#uk", "#germany", "#shorts", "#viral"],
        "labels": [
            "Instant Panic", "Zero Warning", "Trust Broken", "Jump Scare", "Pure Shock",
            "Trap Sprung", "Revenge Plot", "Delayed Reaction", "Caught Off Guard", "Total Chaos",
        ],
        "post_templates": [
            "Soul left the body instantly",
            "Zero trust left after this",
            "Wait for the delayed reaction",
            "Prank worked way too well",
            "Pure unfiltered panic mode",
            "Best reaction of the day",
        ],
        "default_mood": "shock",
    },
    {
        "name": "Funny Cats",
        "slug": "cat",
        "header": "Cat Moments",
        "category_id": "15",
        "tier1_priority": 1.05,
        "match_terms": ("cat", "cats", "kitten", "kittens"),
        "keywords": ("cat", "cats", "kitten", "kittens", "kitty", "tabby", "meow"),
        "cc_queries": ("funny cat fail", "funny startled cat"),
        "dm_queries": ("funny cat fail", "funny cats", "silly cat", "startled cat"),
        "yt_queries": ("ytsearch15:funny cat fail moment clip",),
        "social_queries": ("funny cat fail",),
        "hashtags": ["#cats", "#funnycats", "#pets", "#funny", "#usa", "#canada", "#uk", "#germany", "#shorts", "#viral"],
        "labels": [
            "Zero Braincells", "Box Trap Fail", "Jump Miscalculation", "Instant Regret", "Pure Chaos",
            "Gravity Denied", "Startled Launch", "Sneak Attack", "Drama Overload", "Cat Logic",
        ],
        "post_templates": [
            "One shared orange braincell",
            "Calculated the jump wrong",
            "Pure chaotic cat energy",
            "Instant regret in mid-air",
            "Wait for the launch",
            "Certified #1 cat logic",
        ],
        "default_mood": "fail",
    },
    {
        "name": "Funny Dogs",
        "slug": "dog",
        "header": "Dog Moments",
        "category_id": "15",
        "tier1_priority": 1.05,
        "match_terms": ("dog", "dogs", "puppy", "puppies"),
        "keywords": ("dog", "dogs", "puppy", "puppies", "pup", "husky", "pug", "corgi", "retriever"),
        "cc_queries": ("funny dog fail", "funny husky tantrum"),
        "dm_queries": ("funny dog fail", "funny dogs", "silly puppy", "golden retriever fail"),
        "yt_queries": ("ytsearch15:funny dog fail clip",),
        "social_queries": ("funny dog fail",),
        "hashtags": ["#dogs", "#funnydogs", "#pets", "#funny", "#usa", "#canada", "#uk", "#germany", "#shorts", "#viral"],
        "labels": [
            "Treat Betrayal", "Zoomies Crash", "Couch Wipeout", "Door Fail", "Zero Chill",
            "Drama Queen", "Caught Red Pawed", "Gravity Check", "Pool Belly Flop", "Side Eye King",
        ],
        "post_templates": [
            "The side eye says everything",
            "Zoomies got out of control",
            "Caught red-pawed immediately",
            "Zero regrets on that face",
            "Wait for the dramatic reaction",
            "Pure wholesome comedy gold",
        ],
        "default_mood": "funny",
    },
    {
        "name": "Funny Gym Fails",
        "slug": "gym",
        "header": "Gym Fails",
        "category_id": "23",
        "tier1_priority": 1.08,
        "match_terms": ("gym", "workout", "fitness", "treadmill"),
        "keywords": ("gym", "workout", "treadmill", "fitness", "weight", "fail"),
        "cc_queries": ("funny gym fail", "treadmill funny fail"),
        "dm_queries": ("funny gym fail", "treadmill fail", "workout fail funny"),
        "yt_queries": ("ytsearch15:funny gym fail clip",),
        "social_queries": ("funny gym fail",),
        "hashtags": ["#gym", "#gymfails", "#fitness", "#funny", "#usa", "#canada", "#uk", "#germany", "#shorts", "#viral"],
        "labels": [
            "Treadmill Launch", "Ego Lift Fail", "Balance Lost", "Spotter Needed", "Gravity Wins",
            "Form Check Fail", "Bench Collapse", "Zero Grip", "Instant Regret", "Gym Chaos",
        ],
        "post_templates": [
            "Gravity stayed undefeated",
            "When ego lifting goes wrong",
            "Bro thought nobody saw that",
            "Treadmill chose violence today",
            "Instant physics lesson",
            "Hall of fame gym fail",
        ],
        "default_mood": "fail",
    },
    {
        "name": "Funny Football Moments",
        "slug": "football",
        "header": "Football Moments",
        "category_id": "17",
        "tier1_priority": 1.10,
        "match_terms": ("football", "soccer", "goal", "goalkeeper"),
        "keywords": ("football", "soccer", "goal", "kick", "keeper", "fail"),
        "cc_queries": ("funny football fail", "funny soccer fail"),
        "dm_queries": ("funny football fail", "funny soccer moments", "hilarious football fail"),
        "yt_queries": ("ytsearch15:funny football fails clip",),
        "social_queries": ("funny football fail",),
        "hashtags": ["#football", "#soccer", "#funny", "#sports", "#uk", "#germany", "#usa", "#canada", "#shorts", "#viral"],
        "labels": [
            "Open Net Miss", "Keeper Blunder", "Celebration Fail", "Own Goal Chaos", "Referee Dodge",
            "Slide Tackle Fail", "Crossbar Curse", "Wrong Direction", "Pure Embarrassment", "Wait For It",
        ],
        "post_templates": [
            "How did he miss from there?!",
            "Celebrated way too early",
            "Keeper is having nightmares",
            "Wait for the instant karma",
            "Pure Sunday League magic",
            "Funniest football clip ever",
        ],
        "default_mood": "fail",
    },
]

# YouTube search feeds sorted by view count for recent (1-3 weeks) Shorts
TRENDING_SEARCH_FEEDS = (
    ("1_week_streamers", 1.45, "https://www.youtube.com/results?search_query=ranking+funniest+streamer+moments&sp=CAMSBggDEAEYAQ%3D%3D"),
    ("1_week_speed", 1.40, "https://www.youtube.com/results?search_query=ishowspeed+funny+moments+shorts&sp=CAMSBggDEAEYAQ%3D%3D"),
    ("1_week_ranking", 1.30, "https://www.youtube.com/results?search_query=ranking+funniest+moments&sp=CAMSBggDEAEYAQ%3D%3D"),
    ("1_week_creators", 1.28, "https://www.youtube.com/results?search_query=kai+cenat+caseoh+funny+moments+shorts&sp=CAMSBggDEAEYAQ%3D%3D"),
    ("3_weeks_ranking", 1.00, "https://www.youtube.com/results?search_query=ranking+funniest+moments&sp=CAMSBggEEAEYAQ%3D%3D"),
)

# Filter out non-target spam / unmonetizable junk, while ALLOWING streamers & creators!
TRENDING_NOISE_TERMS = (
    "bigg boss", "whatsapp", "status", "lyrics", "asmr", "green screen",
    "trailer", "full movie", "sticker", "bollywood", "serial",
    "michael", "micheal", "jackson", "spider", "horror",
)

BLOCKED_CLIP_TERMS = (
    "ranking", "top 5", "top 10", "top 8", "whatsapp", "status",
    "green screen", "sticker", "lyrics", "asmr", "full movie", "trailer",
    "animated", "animation", "cartoon",
    "bachon", "hindi", "urdu", "tamil", "telugu", "pinoy", "tagalog", "ngakak",
)


def ytdlp_base_cmd(cookies_file: Path | None) -> list[str]:
    cmd = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-warnings"]
    if cookies_file and cookies_file.is_file():
        cmd += ["--cookies", str(cookies_file)]
    return cmd


def get_active_tier1_window(now_utc: datetime.datetime | None = None) -> dict:
    """Identify which Tier-1 peak watch-hour markets are active at this UTC hour."""
    now = now_utc or datetime.datetime.now(datetime.timezone.utc)
    h = now.hour
    if 16 <= h <= 21:
        return {
            "window": "EU_DE_UK_PRIME",
            "utc_hour": h,
            "target_markets": ["DE", "GB", "FR", "NL", "US"],
            "description": "Germany/EU (7-10 PM CET) & UK (6-9 PM GMT) evening prime time",
            "priority_hashtags": ["#germany", "#uk", "#usa", "#canada", "#shorts", "#viral"],
        }
    if h >= 22 or h <= 1:
        return {
            "window": "US_CA_EAST_PRIME",
            "utc_hour": h,
            "target_markets": ["US", "CA", "GB"],
            "description": "US East & Canada (5-9 PM EST) prime time",
            "priority_hashtags": ["#usa", "#canada", "#uk", "#germany", "#shorts", "#viral"],
        }
    if 2 <= h <= 6:
        return {
            "window": "US_WEST_AU_PRIME",
            "utc_hour": h,
            "target_markets": ["US", "CA", "AU"],
            "description": "US West (6-10 PM PST) & Australia (12-4 PM AEST) prime time",
            "priority_hashtags": ["#usa", "#canada", "#australia", "#uk", "#shorts", "#viral"],
        }
    return {
        "window": "TIER1_GLOBAL_PREP",
        "utc_hour": h,
        "target_markets": ["US", "CA", "GB", "DE", "AU"],
        "description": "Global Tier-1 English entertainment window",
        "priority_hashtags": ["#usa", "#canada", "#uk", "#germany", "#shorts", "#viral"],
    }


def fetch_google_trends_tier1(geos: tuple[str, ...] = ("US", "CA", "GB", "DE")) -> dict[str, list[str]]:
    """Fetch live Google Trends RSS headlines across Tier-1 countries."""
    trends: dict[str, list[str]] = {}
    for geo in geos:
        url = f"https://trends.google.com/trending/rss?geo={geo}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; ElinaRanksBot/2.0)"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                root = ET.fromstring(resp.read())
                titles = [
                    (it.findtext("title") or "").strip()
                    for it in root.findall(".//item")
                ][:15]
                trends[geo] = [t for t in titles if t]
        except Exception:
            trends[geo] = []
    return trends


def _build_dynamic_topic(phrase: str) -> dict:
    clean = re.sub(r"[^A-Za-z0-9 &]+", " ", phrase).strip()
    skip = {"funny", "funniest", "best", "craziest", "viral", "the", "ever", "all", "ranking"}
    words = [w.capitalize() for w in clean.split() if w.lower() not in skip][:2]
    short_title = " ".join(words) or "Viral"
    header = f"{short_title} Moments" if "moment" not in short_title.lower() else short_title
    slug = re.sub(r"[^a-z0-9]+", "_", short_title.lower()).strip("_") or "viral"
    kw = tuple(w.lower() for w in words if len(w) >= 3) + ("funny", "clip")
    low = short_title.lower()
    return {
        "name": f"Funniest {header}",
        "slug": slug,
        "header": header,
        "category_id": "24",
        "tier1_priority": 1.25,
        "match_terms": kw,
        "keywords": kw,
        "cc_queries": (f"{low} funny moments", f"{low} funny clip"),
        "dm_queries": (f"{low} funny", f"{low} fail", f"{low} moments"),
        "yt_queries": (f"ytsearch15:{low} funny clip", f"ytsearch15:{low} reaction clip"),
        "social_queries": (f"{low} funny clip",),
        "hashtags": [f"#{slug.replace('_', '')}", "#funnymoments", "#usa", "#canada", "#uk", "#germany", "#shorts", "#viral"],
        "labels": [
            "Wait For It", "Instant Regret", "Pure Chaos", "Plot Twist", "Zero Chill",
            "Total Panic", "Unexpected Turn", "Peak Comedy", "Caught Off Guard", "Golden Moment",
        ],
        "post_templates": [
            f"Best {short_title} clip of the week",
            "Wait until the ending...",
            "Nobody kept a straight face",
            "Peak internet comedy right here",
            "The timing was unreal",
            "Certified #1 viral moment",
        ],
        "default_mood": "funny",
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


def analyze_tier1_trends(
    history: list[dict],
    cookies_file: Path | None,
    requested: str | None = None,
) -> tuple[list[tuple[dict, dict | None]], dict]:
    """Run live Tier-1 trend analysis across peak hours, Google Trends, and YouTube Shorts."""
    tier1_window = get_active_tier1_window()
    google_trends = fetch_google_trends_tier1()
    flat_gt = " | ".join(t.lower() for items in google_trends.values() for t in items)

    if requested:
        req_low = requested.strip().lower()
        for t in TOPICS:
            if t["name"].lower() == req_low or t["slug"].lower() == req_low or req_low in t["header"].lower():
                report = {
                    "tier1_window": tier1_window,
                    "google_trends_sample": {k: v[:4] for k, v in google_trends.items()},
                    "mode": "requested_topic",
                    "top_signals": [],
                }
                return [(t, None)], report
        report = {
            "tier1_window": tier1_window,
            "google_trends_sample": {k: v[:4] for k, v in google_trends.items()},
            "mode": "dynamic_requested",
            "top_signals": [],
        }
        return [(_build_dynamic_topic(requested), None)], report

    recent_names = {(e.get("topic") or "").strip().lower() for e in history[-6:]}
    recent_headers = {(e.get("header") or "").strip().lower() for e in history[-6:]}
    recent_words = {
        w
        for h in (recent_names | recent_headers)
        for w in re.findall(r"[a-z]{3,}", h)
        if w not in ("funny", "funniest", "moments", "fails")
    }
    base = ytdlp_base_cmd(cookies_file)
    candidates = []

    for window_label, recency_weight, feed_url in TRENDING_SEARCH_FEEDS:
        try:
            proc = subprocess.run(
                [*base, "--flat-playlist", "--playlist-end", "12", "-J", feed_url],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40,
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
            if (
                topic["name"].lower() in recent_names
                or topic["header"].lower() in recent_headers
                or any(w in topic["header"].lower() for w in recent_words)
            ):
                continue

            gt_boost = 1.25 if any(term in flat_gt for term in topic["match_terms"]) else 1.0
            perf_boost = 1.0
            try:
                import analytics_feedback
                perf_boost = analytics_feedback.get_topic_multiplier(topic["name"], topic["header"])
            except Exception:
                pass
            score = views * recency_weight * topic.get("tier1_priority", 1.0) * gt_boost * perf_boost
            candidates.append({
                "score": score,
                "topic": topic,
                "ref": {
                    "title": title,
                    "url": e.get("url") or f"https://www.youtube.com/watch?v={e.get('id')}",
                    "view_count": views,
                    "window": window_label,
                    "gt_boost": gt_boost > 1.0,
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

    # Fill remaining queue with Tier-1 prioritized topics not recently posted
    remaining = sorted(
        [t for t in TOPICS if t["name"].lower() not in recent_names and t["header"].lower() not in seen_topics],
        key=lambda t: t.get("tier1_priority", 1.0),
        reverse=True,
    )
    for topic in remaining:
        seen_topics.add(topic["header"].lower())
        ordered.append((topic, None))

    report = {
        "tier1_window": tier1_window,
        "google_trends_sample": {k: v[:4] for k, v in google_trends.items()},
        "mode": "auto_trend_discovery",
        "top_signals": [
            {"topic": c["topic"]["name"], "views": c["ref"]["view_count"], "title": c["ref"]["title"]}
            for c in candidates[:5]
        ],
    }
    return ordered or [(TOPICS[0], None)], report


def _is_clean_raw_title(title: str) -> bool:
    tl = title.lower()
    if not title or any(b in tl for b in BLOCKED_CLIP_TERMS):
        return False
    return True


def search_youtube_cc_candidates(topic: dict, used_ids: set[str], cookies_file: Path | None) -> list[dict]:
    """Search YouTube strictly with Creative Commons filter (sp=EgIwAQ%3D%3D)."""
    base = ytdlp_base_cmd(cookies_file)
    seen = set(used_ids)
    results: list[dict] = []

    for q in topic.get("cc_queries", ()):
        url = f"https://www.youtube.com/results?search_query={urllib.parse.quote(q)}&sp=EgIwAQ%3D%3D"
        try:
            proc = subprocess.run(
                [*base, "--flat-playlist", "--playlist-end", "10", "-J", url],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=35,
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
            if not _is_clean_raw_title(title):
                continue
            dur = e.get("duration")
            if dur is not None and (dur < 8 or dur > 240):
                continue
            seen.add(vid)
            results.append({
                "id": vid,
                "title": title,
                "duration": dur or 35,
                "is_vertical": False,
                "url": e.get("url") or f"https://www.youtube.com/watch?v={vid}",
                "source": "youtube_cc",
                "license_status": "cc_by",
                "channel": e.get("channel") or e.get("uploader") or "Creator",
                "priority": 0,
            })
    return results


def search_archive_org_candidates(topic: dict, used_ids: set[str]) -> list[dict]:
    """Search Internet Archive for Public Domain / CC funny clips."""
    seen = set(used_ids)
    results: list[dict] = []
    q_base = " OR ".join(topic.get("keywords", ("funny",))[:3])
    query = f"({q_base}) AND mediatype:(movies) AND (licenseurl:*creativecommons* OR licenseurl:*publicdomain*)"
    api = (
        "https://archive.org/advancedsearch.php"
        f"?q={urllib.parse.quote(query)}&fl[]=identifier,title,licenseurl&rows=10&page=1&output=json"
    )
    try:
        req = urllib.request.Request(api, headers={"User-Agent": "Mozilla/5.0 (compatible; ElinaRanksBot/2.0)"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            docs = json.loads(resp.read().decode("utf-8")).get("response", {}).get("docs", [])
    except Exception:
        return results

    for d in docs:
        ident = d.get("identifier")
        if not ident or ident in seen:
            continue
        title = str(d.get("title") or "").strip()
        if not _is_clean_raw_title(title):
            continue
        seen.add(ident)
        results.append({
            "id": ident,
            "title": title,
            "duration": 30,
            "is_vertical": False,
            "url": f"https://archive.org/details/{ident}",
            "source": "archive_org",
            "license_status": "public_domain_or_cc",
            "channel": "Internet Archive",
            "priority": 0,
        })
    return results


def search_dailymotion_candidates(topic: dict, used_ids: set[str]) -> list[dict]:
    """Query Dailymotion's public API for short, clean unwatermarked clips."""
    seen = set(used_ids)
    matched, fallback = [], []

    for q in topic.get("dm_queries", ()):
        for page in (1, 2):
            api_url = (
                "https://api.dailymotion.com/videos"
                f"?search={urllib.parse.quote(q)}"
                f"&shorter_than=3&longer_than=0.14&flags=no_live&limit=25&page={page}"
                "&fields=id,title,duration,url,aspect_ratio,owner.screenname"
            )
            try:
                req = urllib.request.Request(
                    api_url,
                    headers={"User-Agent": "Mozilla/5.0 (compatible; ElinaRanksBot/2.0)"},
                )
                with urllib.request.urlopen(req, timeout=12) as resp:
                    items = json.loads(resp.read().decode("utf-8")).get("list") or []
            except Exception as exc:
                print(f"[dm search err] q={q!r} page={page}: {exc}", flush=True)
                continue

            for e in items:
                vid = e.get("id")
                if not vid or vid in seen:
                    continue
                title = (e.get("title") or "").strip()
                if not _is_clean_raw_title(title):
                    continue
                dur = e.get("duration") or 0
                if dur < 8 or dur > 150:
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
                    "license_status": "raw_creator_clip",
                    "channel": e.get("owner.screenname") or "Dailymotion",
                    "priority": 1,
                }
                if any(kw in title.lower() for kw in topic["keywords"]):
                    matched.append(item)
                else:
                    fallback.append(item)

    matched.sort(key=lambda x: (not x["is_vertical"], x["duration"] > 60, x["duration"]))
    fallback.sort(key=lambda x: (not x["is_vertical"], x["duration"] > 60, x["duration"]))
    return matched + fallback


def search_youtube_raw_candidates(topic: dict, used_ids: set[str], cookies_file: Path | None) -> list[dict]:
    """Search YouTube for raw/unedited stream & creator clips."""
    seen = set(used_ids)
    matched, fallback = [], []
    base = ytdlp_base_cmd(cookies_file)

    for query in topic.get("yt_queries", ()):
        try:
            proc = subprocess.run(
                [*base, "--flat-playlist", "--playlist-end", "15", "-J", query],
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
            vid = e.get("id")
            if not vid or vid in seen:
                continue
            title = (e.get("title") or "").strip()
            if not _is_clean_raw_title(title):
                continue
            dur = e.get("duration")
            if dur is not None and (dur < 8 or dur > 210):
                continue
            seen.add(vid)
            item = {
                "id": vid,
                "title": title,
                "duration": dur or 35,
                "is_vertical": False,
                "url": e.get("url") or f"https://www.youtube.com/watch?v={vid}",
                "source": "youtube_raw",
                "license_status": "raw_creator_clip",
                "channel": e.get("channel") or e.get("uploader") or "YouTube",
                "priority": 2,
            }
            if any(kw in title.lower() for kw in topic["keywords"]):
                matched.append(item)
            else:
                fallback.append(item)

    matched.sort(key=lambda x: (x["duration"] > 90, x["duration"]))
    fallback.sort(key=lambda x: (x["duration"] > 90, x["duration"]))
    return matched + fallback


def search_social_urls_duckduckgo(
    topic: dict,
    used_ids: set[str],
    domains: tuple[str, ...] = ("tiktok.com", "instagram.com/reel", "clips.twitch.tv"),
) -> list[dict]:
    """Discover public TikTok/Instagram/Twitch clip URLs via DuckDuckGo HTML search (best-effort)."""
    seen = set(used_ids)
    results: list[dict] = []
    # Quick reachability check on tiktok.com only if requested; never block on ISP-blocked domains
    for q in topic.get("social_queries", ())[:1]:
        for dom in domains:
            ddg_q = f"site:{dom} {q}"
            url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote(ddg_q)}"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=8) as resp:
                    html = resp.read().decode("utf-8", errors="replace")
            except Exception:
                continue

            links = re.findall(r'uddg=([^"&]+)', html)
            for raw_link in links[:6]:
                target = urllib.parse.unquote(raw_link)
                if not any(d in target for d in ("tiktok.com/", "instagram.com/reel/", "clips.twitch.tv/")):
                    continue
                if "/tag/" in target or "/discover/" in target:
                    continue
                vid = re.sub(r"[^A-Za-z0-9_-]+", "_", target)[-24:]
                if vid in seen:
                    continue
                seen.add(vid)
                src_name = "tiktok" if "tiktok.com" in target else ("instagram" if "instagram.com" in target else "twitch")
                results.append({
                    "id": vid,
                    "title": f"{topic['header']} {src_name} clip",
                    "duration": 20,
                    "is_vertical": True,
                    "url": target,
                    "source": src_name,
                    "license_status": "social_clip",
                    "channel": src_name.title(),
                    "priority": 3,
                })
    return results


def search_multi_source_candidates(
    topic: dict,
    used_ids: set[str],
    cookies_file: Path | None,
    license_mode: str = "transformative",
    include_social: bool = False,
) -> list[dict]:
    """Gather & rank candidates across YouTube CC, Dailymotion, YouTube Raw, and optional social."""
    yt_cc = search_youtube_cc_candidates(topic, used_ids, cookies_file)

    if license_mode == "cc_only":
        arch = search_archive_org_candidates(topic, used_ids | {c["id"] for c in yt_cc})
        return yt_cc + arch

    seen = set(used_ids) | {c["id"] for c in yt_cc}
    dm = search_dailymotion_candidates(topic, seen)
    seen |= {c["id"] for c in dm}
    yt_raw = search_youtube_raw_candidates(topic, seen, cookies_file)
    seen |= {c["id"] for c in yt_raw}

    social: list[dict] = []
    if include_social:
        social = search_social_urls_duckduckgo(topic, seen)

    # Prioritize CC-BY first, then clean unwatermarked Dailymotion, then YouTube raw, then social
    return yt_cc + dm + yt_raw + social


def verify_youtube_cc_license(url: str, cookies_file: Path | None) -> tuple[bool, str, str]:
    """Verify via yt-dlp whether a YouTube video carries Creative Commons Attribution."""
    base = ytdlp_base_cmd(cookies_file)
    try:
        proc = subprocess.run(
            [*base, "-J", "--skip-download", url],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=25,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return False, "", ""
        info = json.loads(proc.stdout)
        lic = (info.get("license") or "").strip()
        channel = (info.get("channel") or info.get("uploader") or "Creator").strip()
        is_cc = "creative commons" in lic.lower()
        return is_cc, lic, channel
    except Exception:
        return False, "", ""


def find_smart_peak_window(
    path: Path,
    duration: float,
    min_len: float = 6.2,
    max_len: float = 9.2,
) -> tuple[float, float]:
    """Select a 6.2-9.2s window capturing comedic setup (~2.4s) + audio payoff + reaction."""
    target_len = min(max_len, max(min_len, duration * 0.45))
    if duration <= target_len + 0.4:
        return 0.0, round(min(duration, max_len), 2)

    try:
        raw = subprocess.check_output(
            [
                "ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "8000",
                "-t", f"{min(duration, 75.0):.2f}", "-f", "s16le", "-",
            ],
            timeout=30,
        )
        samples = array.array("h")
        samples.frombytes(raw)
        bucket = 4000  # 0.5s buckets
        rms = [
            math.sqrt(sum(x * x for x in samples[i:i + bucket]) / bucket)
            for i in range(0, len(samples) - bucket, bucket)
        ]
        if len(rms) < 4:
            return 0.0, round(target_len, 2)
        start_b = min(len(rms) - 1, 2)
        end_b = max(start_b + 1, len(rms) - 2)
        best_b = max(range(start_b, end_b), key=lambda idx: rms[idx])
        peak_t = best_b * 0.5 + 0.25
        # Keep away from intro (0..0.8s) and outro Subscribe cards (last 1.6s) on longer clips
        min_start = 0.8 if duration > target_len + 2.6 else 0.0
        max_start = max(min_start, duration - target_len - (1.6 if duration > target_len + 2.6 else 0.0))
        start_t = max(min_start, min(max_start, peak_t - target_len * 0.38))
        return round(start_t, 2), round(target_len, 2)
    except Exception:
        start_t = max(0.0, min(duration - target_len, duration * 0.25))
        return round(start_t, 2), round(target_len, 2)


def derive_post_title_and_mood(source_title: str, topic: dict, idx: int) -> tuple[str, str]:
    """Derive a clean, native-English in-clip post title (<=34 chars) and mood tag."""
    tl = (source_title or "").lower()
    if any(w in tl for w in ("rage", "angry", "scream", "mad", "slam", "loses it", "snapped")):
        mood = "rage"
    elif any(w in tl for w in ("sad", "cry", "crying", "heartbreak", "emotional", "depressed")):
        mood = "sad"
    elif any(w in tl for w in ("shock", "unexpected", "scare", "prank", "wtf", "insane")):
        mood = "shock"
    elif any(w in tl for w in ("fail", "crash", "fall", "miss", "regret", "slip")):
        mood = "fail"
    else:
        mood = topic.get("default_mood", "funny")

    templates = topic.get("post_templates") or ["Wait for the ending..."]
    # Always use crisp, Tier-1 native-English reaction hooks rather than noisy source upload titles
    return templates[idx % len(templates)][:34], mood
