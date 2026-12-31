# Contributing to ElinaRanks Shorts MCP

Contributions, bug reports, and pull requests are welcome.

## Local Setup

1. Ensure **Python 3.12+**, **FFmpeg**, and **Deno** are installed on your `PATH`.
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Never commit OAuth credentials or cookies (`client_secret.json`, `youtube_token.json`, `youtube_cookies.txt`).

## Pull Requests

- Keep changes focused and modular across `shorts_mcp.py`, `auto_short.py`, `build_longform.py`, and helper modules.
- Verify Python syntax before opening a PR:
  ```bash
  python -m py_compile shorts_mcp.py auto_short.py build_longform.py quality_gate.py sfx_engine.py trends_and_sources.py voice_and_captions.py youtube_upload.py
  ```
