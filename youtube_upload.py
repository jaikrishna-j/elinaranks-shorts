"""Direct YouTube Data API v3 uploader for @elinaranks Shorts.

Setup (one time):
  1. Place Google Cloud OAuth Desktop credentials at C:\\shorts_mcp\\client_secret.json
  2. Run: py C:\\shorts_mcp\\youtube_upload.py --auth-only

Upload a Short:
  py C:\\shorts_mcp\\youtube_upload.py "C:\\shorts_mcp\\output\\funny_dogs_top5_audio.mp4" ^
     --title "Ranking The Funniest Dog Moments" ^
     --description "..." --tags "usa,viral,funny,shorts" --privacy public
"""
import argparse
import json
import os
import sys
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

BASE = Path(__file__).parent
DEFAULT_SECRETS = BASE / "client_secret.json"
DEFAULT_TOKEN = BASE / "youtube_token.json"
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]
ANALYTICS_SCOPES = [*SCOPES, "https://www.googleapis.com/auth/yt-analytics.readonly"]


def get_youtube_service(
    client_secrets: Path = DEFAULT_SECRETS,
    token_path: Path = DEFAULT_TOKEN,
    allow_interactive: bool = False,
    include_analytics: bool = False,
):
    """Return an authenticated YouTube Data API v3 client, refreshing or prompting OAuth."""
    creds = None
    active_scopes = ANALYTICS_SCOPES if include_analytics else SCOPES
    if token_path.is_file():
        creds = Credentials.from_authorized_user_file(str(token_path))

    missing_scope = bool(
        creds and include_analytics and not set(active_scopes).issubset(set(creds.scopes or ()))
    )
    if not creds or not creds.valid or missing_scope:
        if creds and creds.expired and creds.refresh_token and not missing_scope:
            creds.refresh(Request())
        else:
            if not client_secrets.is_file():
                raise FileNotFoundError(
                    f"Missing OAuth client secrets file: {client_secrets}\n"
                    "Download Desktop App OAuth JSON from Google Cloud Console -> APIs & Services -> Credentials "
                    f"and save it as {client_secrets}"
                )
            if os.environ.get("CI") or (not allow_interactive and not sys.stdin.isatty()):
                raise RuntimeError(
                    "YouTube OAuth token is missing or expired and cannot be refreshed interactively in CI. "
                    "Re-run 'py C:\\shorts_mcp\\youtube_upload.py --auth-only' locally and update YOUTUBE_TOKEN_JSON."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(client_secrets), active_scopes)
            creds = flow.run_local_server(port=0, prompt="consent")
        token_path.write_text(creds.to_json(), encoding="utf-8")

    return build("youtube", "v3", credentials=creds)


def verify_channel(youtube) -> dict:
    """Return the authenticated channel's id, title, and customUrl."""
    resp = youtube.channels().list(part="snippet,statistics", mine=True).execute()
    items = resp.get("items", [])
    if not items:
        raise RuntimeError("No YouTube channel found on the authenticated Google account.")
    ch = items[0]
    snippet = ch.get("snippet", {})
    return {
        "id": ch["id"],
        "title": snippet.get("title"),
        "handle": snippet.get("customUrl"),
        "subscribers": ch.get("statistics", {}).get("subscriberCount"),
    }


def upload_short(
    video_path: str | Path,
    title: str,
    description: str,
    tags: list[str] | None = None,
    category_id: str = "15",
    privacy_status: str = "public",
    publish_at: str | None = None,
    made_for_kids: bool = False,
    notify_subscribers: bool = True,
    client_secrets: Path = DEFAULT_SECRETS,
    token_path: Path = DEFAULT_TOKEN,
) -> dict:
    """Upload a vertical Short via resumable YouTube Data API v3 upload."""
    path = Path(video_path)
    if not path.is_file():
        raise FileNotFoundError(f"Video file not found: {path}")

    youtube = get_youtube_service(client_secrets, token_path)
    channel = verify_channel(youtube)

    status = {
        "privacyStatus": "private" if publish_at else privacy_status,
        "selfDeclaredMadeForKids": made_for_kids,
    }
    if publish_at:
        status["publishAt"] = publish_at

    body = {
        "snippet": {
            "title": title[:100],
            "description": description,
            "tags": tags or ["usa", "viral", "funny", "shorts"],
            "categoryId": category_id,
            "defaultLanguage": "en",
            "defaultAudioLanguage": "en",
        },
        "status": status,
    }

    media = MediaFileUpload(str(path), mimetype="video/mp4", chunksize=4 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
        notifySubscribers=notify_subscribers,
    )

    response = None
    while response is None:
        chunk_status, response = request.next_chunk()
        if chunk_status:
            print(f"Upload progress: {int(chunk_status.progress() * 100)}%", flush=True)

    video_id = response["id"]
    return {
        "video_id": video_id,
        "url": f"https://www.youtube.com/shorts/{video_id}",
        "channel": channel,
        "privacy_status": status["privacyStatus"],
        "publish_at": publish_at,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload a YouTube Short via YouTube Data API v3.")
    parser.add_argument("video", nargs="?", help="Path to the .mp4 video file to upload.")
    parser.add_argument("--auth-only", action="store_true", help="Authenticate and verify channel without uploading.")
    parser.add_argument("--auth-analytics", action="store_true", help="Include yt-analytics.readonly scope when authenticating.")
    parser.add_argument("--title", default="Ranking The Funniest Dog Moments")
    parser.add_argument(
        "--description",
        default=(
            "Ranking The Funniest Dog Moments\n\n"
            "Welcome! Here you'll find ranked clips edited from scratch with pacing, "
            "sound cues, and visual highlights so there's never any dead air.\n\n"
            "#usa #viral #funny #shorts"
        ),
    )
    parser.add_argument("--tags", default="usa,viral,funny,shorts,funny dogs,ranking,elinaranks")
    parser.add_argument("--category-id", default="15", help="YouTube category ID (15=Pets & Animals, 23=Comedy).")
    parser.add_argument("--privacy", default="public", choices=["public", "private", "unlisted"])
    parser.add_argument("--publish-at", default=None, help="Optional ISO-8601 UTC/offset schedule time.")
    parser.add_argument("--client-secrets", default=str(DEFAULT_SECRETS))
    parser.add_argument("--token", default=str(DEFAULT_TOKEN))
    args = parser.parse_args()

    try:
        if args.auth_only:
            yt = get_youtube_service(
                Path(args.client_secrets),
                Path(args.token),
                allow_interactive=True,
                include_analytics=args.auth_analytics,
            )
            ch = verify_channel(yt)
            print(json.dumps({"status": "authenticated", "channel": ch}, indent=2))
            return

        if not args.video:
            parser.error("Provide a video path or pass --auth-only.")

        tag_list = [t.strip() for t in args.tags.split(",") if t.strip()]
        res = upload_short(
            video_path=args.video,
            title=args.title,
            description=args.description,
            tags=tag_list,
            category_id=args.category_id,
            privacy_status=args.privacy,
            publish_at=args.publish_at,
            client_secrets=Path(args.client_secrets),
            token_path=Path(args.token),
        )
        print(json.dumps(res, indent=2))
    except HttpError as exc:
        print(f"YouTube API error ({exc.resp.status}): {exc}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
