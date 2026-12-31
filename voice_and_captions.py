"""Neural voiceover commentary (edge-tts) and animated speech captions (faster-whisper) for @elinaranks."""
from __future__ import annotations

import asyncio
import os
import re
import subprocess
from pathlib import Path

_WHISPER_MODEL = None

COMMENTARY_VOICES = (
    "en-US-AndrewMultilingualNeural",
    "en-US-BrianNeural",
    "en-US-GuyNeural",
)


def _get_whisper_model():
    global _WHISPER_MODEL
    if _WHISPER_MODEL is None:
        from faster_whisper import WhisperModel
        _WHISPER_MODEL = WhisperModel("tiny.en", device="cpu", compute_type="int8")
    return _WHISPER_MODEL


def _ass_time(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60.0
    return f"{h}:{m:02d}:{s:05.2f}"


def generate_ass_captions_for_clip(
    video_path: Path,
    ass_out: Path,
    font_name: str = "Arial",
    play_res_x: int = 1080,
    play_res_y: int = 1696,
    margin_v: int = 260,
    font_size: int = 58,
) -> Path | None:
    """Transcribe English speech via faster-whisper and write animated word-highlight ASS captions."""
    try:
        model = _get_whisper_model()
        wav_tmp = ass_out.with_suffix(".wav")
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error", "-i", str(video_path),
                "-vn", "-ac", "1", "-ar", "16000", str(wav_tmp),
            ],
            check=True,
            timeout=25,
        )
        segments, _ = model.transcribe(
            str(wav_tmp),
            language="en",
            beam_size=1,
            vad_filter=True,
            word_timestamps=True,
        )
        words: list[tuple[float, float, str]] = []
        for seg in segments:
            if getattr(seg, "avg_logprob", -0.5) < -1.15:
                continue
            for w in getattr(seg, "words", []) or []:
                txt = re.sub(r"[^A-Za-z0-9'!?.,-]+", "", (w.word or "").strip())
                if not txt:
                    continue
                if float(w.end) <= float(w.start):
                    continue
                words.append((float(w.start), float(w.end), txt.upper()))
        wav_tmp.unlink(missing_ok=True)
    except Exception:
        return None

    # Ignore single hallucinated whisper words ("THANK", "YOU") when there's no real speech
    if len(words) < 2:
        return None
    joined = " ".join(w[2] for w in words)
    if joined in ("THANK YOU", "THANKS FOR WATCHING", "SUBSCRIBE"):
        return None

    # Group into punchy 2-3 word chunks with active-word Gold highlight (&H0000D4FF& in BGR)
    chunks: list[list[tuple[float, float, str]]] = []
    cur: list[tuple[float, float, str]] = []
    for item in words:
        cur.append(item)
        if len(cur) >= 3 or (len(cur) >= 2 and len(" ".join(x[2] for x in cur)) >= 14):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)

    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {play_res_x}\n"
        f"PlayResY: {play_res_y}\n"
        "WrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{font_name},{font_size},&H00FFFFFF,&H0000D4FF,&H00000000,&H80000000,"
        f"-1,0,0,0,100,100,0,0,1,5,2,2,60,60,{margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )

    events: list[str] = []
    for chunk in chunks:
        for active_idx, (st, en, _) in enumerate(chunk):
            # Subtle pop animation (\fscx108\fscy108 -> \fscx100\fscy100) on active word
            parts = []
            for j, (_, _, word_txt) in enumerate(chunk):
                if j == active_idx:
                    parts.append(r"{\c&H0000D4FF&\fscx110\fscy110}" + word_txt + r"{\c&H00FFFFFF&\fscx100\fscy100}")
                else:
                    parts.append(word_txt)
            line_text = " ".join(parts)
            ev_end = en if active_idx + 1 == len(chunk) else max(en, chunk[active_idx + 1][0])
            events.append(f"Dialogue: 0,{_ass_time(st)},{_ass_time(ev_end)},Default,,0,0,0,,{line_text}")

    ass_out.write_bytes((header + "\n".join(events) + "\n").encode("utf-8"))
    return ass_out


async def _tts_save(text: str, out_mp3: Path, voice: str, rate: str = "+15%") -> None:
    import edge_tts
    comm = edge_tts.Communicate(text=text, voice=voice, rate=rate, pitch="+2Hz")
    await comm.save(str(out_mp3))


def synthesize_voice_line(text: str, out_wav: Path, voice: str = COMMENTARY_VOICES[0]) -> Path | None:
    """Synthesize a crisp 48kHz stereo voiceover line using Microsoft Edge Neural TTS."""
    mp3_tmp = out_wav.with_suffix(".mp3")
    for v in (voice, *COMMENTARY_VOICES):
        try:
            asyncio.run(_tts_save(text, mp3_tmp, v))
            if mp3_tmp.is_file() and mp3_tmp.stat().st_size > 0:
                subprocess.run(
                    [
                        "ffmpeg", "-y", "-v", "error", "-i", str(mp3_tmp),
                        "-ar", "48000", "-ac", "2", "-af", "loudnorm=I=-14:TP=-1.5",
                        str(out_wav),
                    ],
                    check=True,
                    timeout=20,
                )
                mp3_tmp.unlink(missing_ok=True)
                return out_wav
        except Exception:
            mp3_tmp.unlink(missing_ok=True)
            continue
    return None


def build_short_commentary_cues(
    header: str,
    starts: list[float],
    tmp_dir: Path,
) -> list[tuple[float, Path]]:
    """Generate short transformative commentary voiceovers at hook (#N), #3, and #1."""
    n = len(starts)
    clean_h = " ".join(header.split())
    cues_spec: list[tuple[float, str, str]] = [
        (0.08, f"Ranking the funniest {clean_h}. Wait for number one!", "vo_intro.wav"),
    ]
    if n >= 4:
        cues_spec.append((starts[n - 3] + 0.08, "Top three starts right here.", "vo_top3.wav"))
    if n >= 2:
        cues_spec.append((starts[n - 1] + 0.08, "And number one broke the internet!", "vo_num1.wav"))

    out: list[tuple[float, Path]] = []
    for ts, text, fname in cues_spec:
        wav = synthesize_voice_line(text, tmp_dir / fname)
        if wav is not None:
            out.append((ts, wav))
    return out
