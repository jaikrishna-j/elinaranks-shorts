"""YouTube Data & Analytics feedback loop for @elinaranks.

Pulls live per-video performance (views, likes, comments, engagement rate) for
videos recorded in posted_history.json, plus optional Tier-1 country % and
averageViewPercentage when yt-analytics.readonly scope is authorized.

Outputs C:\\shorts_mcp\\performance_feedback.json and computes topic score
multipliers consumed by trends_and_sources.analyze_tier1_trends().
"""
from __future__ import annotations

import datetime
import json
import os
from pathlib import Path

from googleapiclient.discovery import build

BASE = Path(os.environ.get("SHORTS_MCP_DIR") or Path(__file__).resolve().parent)
HISTORY_PATH = BASE / "posted_history.json"
FEEDBACK_PATH = BASE / "performance_feedback.json"
TIER1_COUNTRIES = {"US", "CA", "GB", "DE", "AU", "NZ", "IE", "NL", "NO", "SE", "CH"}


def load_feedback(max_age_hours: float = 12.0) -> dict:
    """Load cached performance feedback if fresh, else return empty dict."""
    if not FEEDBACK_PATH.is_file():
        return {}
    try:
        data = json.loads(FEEDBACK_PATH.read_text(encoding="utf-8"))
        ts = data.get("updated_at")
        if ts:
            dt = datetime.datetime.fromisoformat(ts)
            age = (datetime.datetime.now(datetime.timezone.utc) - dt.astimezone(datetime.timezone.utc)).total_seconds() / 3600.0
            if age <= max_age_hours:
                return data
    except Exception:
        pass
    return {}


def _fetch_country_tier1_share(creds, start_date: str, end_date: str) -> dict[str, float]:
    """Best-effort fetch of Tier-1 view share (%) via YouTube Analytics API v2."""
    try:
        yta = build("youtubeAnalytics", "v2", credentials=creds)
        resp = yta.reports().query(
            ids="channel==MINE",
            startDate=start_date,
            endDate=end_date,
            metrics="views",
            dimensions="country",
            sort="-views",
            maxResults=25,
        ).execute()
        rows = resp.get("rows") or []
        total = sum(r[1] for r in rows if len(r) >= 2)
        if total <= 0:
            return {}
        tier1 = sum(r[1] for r in rows if len(r) >= 2 and r[0] in TIER1_COUNTRIES)
        by_country = {r[0]: round(100.0 * r[1] / total, 1) for r in rows[:8]}
        return {"tier1_pct": round(100.0 * tier1 / total, 1), "top_countries": by_country}
    except Exception:
        return {}


def refresh_feedback(youtube_service=None) -> dict:
    """Query YouTube API for all posted_history videos and save performance_feedback.json."""
    if not HISTORY_PATH.is_file():
        return {}
    history = json.loads(HISTORY_PATH.read_text(encoding="utf-8-sig"))
    video_map = {e["video_id"]: e for e in history if e.get("video_id")}
    if not video_map:
        return {}

    if youtube_service is None:
        import youtube_upload
        youtube_service = youtube_upload.get_youtube_service()

    ids = list(video_map.keys())
    stats_by_id: dict[str, dict] = {}
    for i in range(0, len(ids), 50):
        batch = ids[i:i + 50]
        resp = youtube_service.videos().list(
            part="statistics,snippet",
            id=",".join(batch),
        ).execute()
        for item in resp.get("items", []):
            vid = item["id"]
            st = item.get("statistics", {})
            views = int(st.get("viewCount", 0))
            likes = int(st.get("likeCount", 0))
            comments = int(st.get("commentCount", 0))
            eng = (likes + comments * 2.0) / max(views, 1)
            stats_by_id[vid] = {
                "video_id": vid,
                "title": item.get("snippet", {}).get("title") or video_map[vid].get("title"),
                "topic": video_map[vid].get("topic") or video_map[vid].get("header") or "Unknown",
                "tier1_window": video_map[vid].get("tier1_window"),
                "views": views,
                "likes": likes,
                "comments": comments,
                "engagement_rate": round(eng, 4),
            }

    # Aggregate topic multipliers
    by_topic: dict[str, list[dict]] = {}
    for row in stats_by_id.values():
        key = row["topic"].strip().lower()
        by_topic.setdefault(key, []).append(row)

    all_views = [r["views"] for r in stats_by_id.values()] or [1]
    channel_median = sorted(all_views)[len(all_views) // 2] or 1

    topic_multipliers: dict[str, float] = {}
    topic_summary: dict[str, dict] = {}
    for t_key, rows in by_topic.items():
        avg_v = sum(r["views"] for r in rows) / len(rows)
        avg_eng = sum(r["engagement_rate"] for r in rows) / len(rows)
        # Scale multiplier between 0.80 and 1.80 based on relative views & engagement
        ratio = avg_v / max(channel_median, 1)
        mult = max(0.80, min(1.80, 0.85 + 0.35 * min(ratio, 2.5) + min(avg_eng * 3.0, 0.25)))
        topic_multipliers[t_key] = round(mult, 3)
        topic_summary[t_key] = {
            "videos": len(rows),
            "avg_views": round(avg_v, 1),
            "avg_engagement": round(avg_eng, 4),
            "multiplier": topic_multipliers[t_key],
        }

    end_dt = datetime.date.today()
    start_dt = end_dt - datetime.timedelta(days=28)
    creds = getattr(getattr(youtube_service, "_http", None), "credentials", None)
    country_stats = _fetch_country_tier1_share(creds, start_dt.isoformat(), end_dt.isoformat()) if creds else {}

    top_videos = sorted(stats_by_id.values(), key=lambda r: r["views"], reverse=True)[:10]
    feedback = {
        "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "channel_median_views": channel_median,
        "total_tracked_videos": len(stats_by_id),
        "country_tier1": country_stats,
        "topic_multipliers": topic_multipliers,
        "topic_summary": topic_summary,
        "top_videos": top_videos,
    }
    FEEDBACK_PATH.write_text(json.dumps(feedback, indent=2) + "\n", encoding="utf-8")
    return feedback


def get_topic_multiplier(topic_name: str, header: str = "") -> float:
    """Return cached or fresh performance multiplier for a topic (default 1.0)."""
    fb = load_feedback()
    if not fb:
        try:
            fb = refresh_feedback()
        except Exception:
            return 1.0
    mults = fb.get("topic_multipliers") or {}
    for candidate in (topic_name.strip().lower(), header.strip().lower()):
        if candidate and candidate in mults:
            return float(mults[candidate])
    return 1.0


if __name__ == "__main__":
    res = refresh_feedback()
    print(json.dumps(res, indent=2))
