"""Visual & audio quality gate + viral retention ordering for @elinaranks clips.

Rejects low-quality candidates (baked-in black pillarbox/letterbox bars, blurry
upscales, static slideshows) and scores each clip's visual motion + audio burst
energy so the Short opens with a 2nd-best hook (#N) and peaks at #1.
"""
from __future__ import annotations

import array
import math
import subprocess
from pathlib import Path

from PIL import Image, ImageFilter, ImageStat


def _extract_sample_frames(path: Path, duration: float, size: int = 160) -> list[Image.Image]:
    """Extract 3 square-scaled RGB frames at 25%, 50%, 75% of the clip."""
    frames: list[Image.Image] = []
    for frac in (0.25, 0.50, 0.75):
        ts = max(0.1, duration * frac)
        try:
            raw = subprocess.check_output(
                [
                    "ffmpeg", "-v", "error", "-ss", f"{ts:.2f}", "-i", str(path),
                    "-frames:v", "1", "-vf", f"scale={size}:{size}",
                    "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
                ],
                timeout=15,
            )
            if len(raw) == size * size * 3:
                frames.append(Image.frombytes("RGB", (size, size), raw))
        except Exception:
            continue
    return frames


def _strip_is_black(img: Image.Image, box: tuple[int, int, int, int]) -> bool:
    crop = img.crop(box).convert("L")
    stat = ImageStat.Stat(crop)
    return stat.mean[0] < 13.0 and stat.stddev[0] < 7.5


def inspect_clip_quality(path: Path, duration: float) -> dict:
    """Analyze black bars, sharpness, motion delta, and audio burst energy."""
    frames = _extract_sample_frames(path, duration, size=160)
    if not frames:
        return {"ok": False, "reason": "no_sample_frames", "energy": 0.0}

    # 1. Black-bar / letterbox / pillarbox detection on outer 10% borders
    black_bar_hits = 0
    for img in frames:
        w, h = img.size
        left_bar = _strip_is_black(img, (0, 0, int(w * 0.10), h))
        right_bar = _strip_is_black(img, (int(w * 0.90), 0, w, h))
        top_bar = _strip_is_black(img, (0, 0, w, int(h * 0.10)))
        bot_bar = _strip_is_black(img, (0, int(h * 0.90), w, h))
        if (left_bar and right_bar) or (top_bar and bot_bar):
            black_bar_hits += 1

    if black_bar_hits >= max(2, len(frames)):
        return {"ok": False, "reason": "baked_black_bars", "energy": 0.0}

    # 2. Sharpness (edge density on center 60% crop)
    sharp_vals = []
    for img in frames:
        w, h = img.size
        center = img.crop((int(w * 0.2), int(h * 0.2), int(w * 0.8), int(h * 0.8))).convert("L")
        edges = center.filter(ImageFilter.FIND_EDGES)
        sharp_vals.append(ImageStat.Stat(edges).mean[0])
    sharpness = sum(sharp_vals) / len(sharp_vals)
    if sharpness < 5.0:
        return {"ok": False, "reason": f"too_blurry({sharpness:.1f})", "energy": 0.0}

    # 3. Motion energy across frames
    motion_vals = []
    for i in range(1, len(frames)):
        b1 = frames[i - 1].tobytes()
        b2 = frames[i].tobytes()
        diff = sum(abs(a - b) for a, b in zip(b1, b2)) / len(b1)
        motion_vals.append(diff)
    motion = sum(motion_vals) / len(motion_vals) if motion_vals else 10.0
    if motion < 1.2 and len(frames) >= 2:
        return {"ok": False, "reason": f"static_image({motion:.2f})", "energy": 0.0}

    # 4. Audio RMS burst energy
    peak_rms = 0.0
    burst_ratio = 1.0
    try:
        raw_a = subprocess.check_output(
            ["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
            timeout=15,
        )
        samples = array.array("h")
        samples.frombytes(raw_a)
        bucket = 2000  # 0.25s buckets
        rms_list = [
            math.sqrt(sum(x * x for x in samples[i:i + bucket]) / bucket)
            for i in range(0, len(samples) - bucket, bucket)
        ]
        if rms_list:
            peak_rms = max(rms_list)
            med_rms = sorted(rms_list)[len(rms_list) // 2]
            burst_ratio = min(8.0, peak_rms / max(med_rms, 120.0))
    except Exception:
        pass

    energy = (motion * 2.5) + (sharpness * 0.6) + (peak_rms / 500.0) + (burst_ratio * 4.0)
    return {
        "ok": True,
        "reason": "pass",
        "sharpness": round(sharpness, 2),
        "motion": round(motion, 2),
        "burst_ratio": round(burst_ratio, 2),
        "energy": round(energy, 2),
    }


def order_clips_for_retention(chosen: list[dict]) -> list[dict]:
    """Order clips for peak Shorts retention: #N = 2nd-best hook, #1 = #1 climax, middle = ascending."""
    if len(chosen) < 3:
        return chosen
    by_energy = sorted(chosen, key=lambda c: c.get("energy_score", 0.0), reverse=True)
    climax = by_energy[0]          # #1 finale
    hook_opener = by_energy[1]     # #N opener (stops swipe-away!)
    middle_ascending = list(reversed(by_energy[2:]))  # lowest -> 3rd-highest escalating toward #1
    ordered = [hook_opener, *middle_ascending, climax]

    n = len(ordered)
    for idx, item in enumerate(ordered):
        item["rank"] = n - idx
    return ordered
