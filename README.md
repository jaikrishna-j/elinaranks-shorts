# ElinaRanks Shorts MCP (`shorts_editor`)

An open-source **Model Context Protocol (MCP) server** and autonomous video-production pipeline for building ranked YouTube Shorts (`1080x1920`, `60 fps`) and weekly `16:9` long-form compilations (`build_longform.py`) using FFmpeg, `yt-dlp`, Edge TTS, Faster-Whisper, and YouTube Data API v3.

## Features

- **MCP Server (`shorts_mcp.py`)**: Exposes `shorts_editor` tools to any MCP-compatible AI client (`search_funny_clips`, `download_clip`, `build_top5_short`, `build_ranked_short`, `upload_short_to_youtube`, `generate_metadata`).
- **Autonomous Daily Pipeline (`auto_short.py`)**: Discovers trending topics (`trends_and_sources.py`), enforces clip quality checks (`quality_gate.py`), generates voiceover & synced captions (`voice_and_captions.py`), layers procedural SFX (`sfx_engine.py`), and uploads via OAuth (`youtube_upload.py`).
- **Weekly Long-Form Builder (`build_longform.py`)**: Compiles ranked clips into `16:9` long-form videos.
- **Analytics Feedback Loop (`analytics_feedback.py`)**: Tracks uploaded video performance to inform future runs.
- **GitHub Actions Ready**: Includes scheduled workflows in `.github/workflows/auto-short.yml` and `.github/workflows/weekly-longform.yml`.

## Requirements

- Python 3.12+
- `ffmpeg` on `PATH`
- `deno` (for `yt-dlp` YouTube JS challenges)
- Python packages in `requirements.txt`:
  - `mcp>=1.0.0`
  - `yt-dlp[default,curl-cffi]>=2025.1.15`
  - `pillow>=10.0.0`
  - `edge-tts>=7.0.0`
  - `faster-whisper>=1.1.0`
  - `google-api-python-client>=2.150.0`, `google-auth>=2.35.0`, `google-auth-oauthlib>=1.2.1`

## Quick Start

```bash
git clone https://github.com/jaikrishna-j/elinaranks-shorts.git
cd elinaranks-shorts
pip install -r requirements.txt
```

### Run as an MCP Server

```bash
python shorts_mcp.py
```

### Run the Autonomous Short Pipeline

```bash
python auto_short.py --privacy unlisted --clip-count 6 --license-mode transformative
```

### Generate the Procedural SFX Bank

```bash
python sfx_engine.py
```

## Configuration & Secrets

Never commit OAuth credentials. Store `client_secret.json` and `youtube_token.json` locally (ignored via `.gitignore`) or pass them through GitHub Actions Secrets (`YOUTUBE_CLIENT_SECRET_JSON`, `YOUTUBE_TOKEN_JSON`, `YOUTUBE_COOKIES_TXT`).

## License

Released under the [MIT License](LICENSE).
