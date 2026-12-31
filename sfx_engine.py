"""Royalty-free procedural SFX & comedy groove generator for @elinaranks Shorts.

Generates crisp 48kHz stereo WAV sound effects and background grooves in C:\\shorts_mcp\\sfx\\
with zero copyright risk. If custom .wav or .mp3 files with matching stem names exist in
sfx/, those are automatically used instead of synthesized defaults.
"""
from __future__ import annotations

import math
import random
import struct
import wave
from pathlib import Path

SAMPLE_RATE = 48000
SFX_DIR = Path(__file__).resolve().parent / "sfx"

# Mood -> (transition_sfx_stem, punchline_sfx_stem)
MOOD_SFX_MAP: dict[str, tuple[str, str]] = {
    "rage": ("whoosh_punch", "boom_vine"),
    "shock": ("whoosh_punch", "boom_vine"),
    "sad": ("whoosh_smooth", "scratch_record"),
    "fail": ("whoosh_smooth", "boing_funny"),
    "funny": ("whoosh_smooth", "pop_comedy"),
    "wholesome": ("whoosh_smooth", "chime_rank_hi"),
}


def _clamp(x: float) -> float:
    return max(-0.98, min(0.98, x))


def _write_stereo_wav(path: Path, samples_lr: list[tuple[float, float]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = bytearray()
    for l_val, r_val in samples_lr:
        li = int(_clamp(l_val) * 32767.0)
        ri = int(_clamp(r_val) * 32767.0)
        raw.extend(struct.pack("<hh", li, ri))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(bytes(raw))
    return path


def _gen_whoosh(duration: float, f_start: float, f_end: float, punch: float = 0.0) -> list[tuple[float, float]]:
    """Filtered swept air whoosh with subtle stereo width and optional low-end punch."""
    n = int(SAMPLE_RATE * duration)
    rng = random.Random(42 if punch == 0 else 99)
    lp_l = lp_r = bp_l = bp_r = 0.0
    out: list[tuple[float, float]] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        prog = t / duration
        # Smooth bell envelope peaking at 45%
        env = math.sin(math.pi * prog) ** 1.35
        # Swept cutoff frequency
        fc = f_start + (f_end - f_start) * (prog ** 0.85)
        alpha = min(0.85, (2.0 * math.pi * fc) / (2.0 * math.pi * fc + SAMPLE_RATE))
        noise_l = rng.uniform(-1.0, 1.0)
        noise_r = noise_l * 0.7 + rng.uniform(-0.3, 0.3)
        lp_l += alpha * (noise_l - lp_l)
        lp_r += alpha * (noise_r - lp_r)
        bp_l = lp_l - bp_l * 0.04
        bp_r = lp_r - bp_r * 0.04
        sub = 0.0
        if punch > 0 and t < 0.16:
            f_sub = 115.0 - 75.0 * (t / 0.16)
            sub = punch * math.sin(2.0 * math.pi * f_sub * t) * math.exp(-18.0 * t)
        val_l = _clamp(bp_l * env * 0.75 + sub)
        val_r = _clamp(bp_r * env * 0.75 + sub)
        out.append((val_l, val_r))
    return out


def _gen_vine_boom(duration: float = 0.55) -> list[tuple[float, float]]:
    """Punchy sub-bass impact boom (135Hz -> 36Hz) with warm soft saturation."""
    n = int(SAMPLE_RATE * duration)
    phase = 0.0
    rng = random.Random(7)
    out: list[tuple[float, float]] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        freq = 36.0 + 99.0 * math.exp(-26.0 * t)
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        attack = 1.0 - math.exp(-420.0 * t)
        decay = math.exp(-5.4 * t)
        body = math.sin(phase) + 0.32 * math.sin(2.0 * phase)
        # Tiny initial transient click/thud
        thud = 0.25 * rng.uniform(-1.0, 1.0) * math.exp(-85.0 * t)
        sig = math.tanh((body * 1.35 + thud) * attack * decay) * 0.92
        out.append((sig, sig))
    return out


def _gen_pop_comedy(duration: float = 0.16) -> list[tuple[float, float]]:
    """Crisp comedic bubble-pop cue (rapid upward pitch sweep)."""
    n = int(SAMPLE_RATE * duration)
    phase = 0.0
    out: list[tuple[float, float]] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        freq = 440.0 + 920.0 * (1.0 - math.exp(-28.0 * t))
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        env = (1.0 - math.exp(-380.0 * t)) * math.exp(-24.0 * t)
        sig = (math.sin(phase) + 0.2 * math.sin(2.0 * phase)) * env * 0.82
        out.append((sig, sig))
    return out


def _gen_boing_funny(duration: float = 0.42) -> list[tuple[float, float]]:
    """Cartoon spring boing cue with vibrato wobble."""
    n = int(SAMPLE_RATE * duration)
    phase = 0.0
    out: list[tuple[float, float]] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        wobble = math.sin(2.0 * math.pi * 24.0 * t) * math.exp(-4.5 * t)
        freq = 250.0 + 280.0 * (t / duration) + 95.0 * wobble
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        env = (1.0 - math.exp(-220.0 * t)) * math.exp(-5.5 * t)
        sig = (0.75 * math.sin(phase) + 0.25 * math.sin(2.0 * phase)) * env * 0.78
        out.append((sig * 0.98, sig * 1.0))
    return out


def _gen_scratch_record(duration: float = 0.34) -> list[tuple[float, float]]:
    """Quick comedic vinyl record-scratch halt cue."""
    n = int(SAMPLE_RATE * duration)
    phase = 0.0
    rng = random.Random(13)
    out: list[tuple[float, float]] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        prog = t / duration
        # Forward zip then backward scratch drop
        if prog < 0.38:
            freq = 650.0 - 420.0 * (prog / 0.38)
        elif prog < 0.65:
            freq = 230.0 + 520.0 * ((prog - 0.38) / 0.27)
        else:
            freq = 750.0 * math.exp(-8.0 * (prog - 0.65))
        phase += 2.0 * math.pi * max(40.0, freq) / SAMPLE_RATE
        env = math.sin(math.pi * prog) ** 0.6
        grit = 0.18 * rng.uniform(-1.0, 1.0) * env
        sig = (math.tanh(1.6 * math.sin(phase)) * 0.65 + grit) * env * 0.78
        out.append((sig, sig * 0.94))
    return out


def _gen_chime(base_freq: float, duration: float = 0.32) -> list[tuple[float, float]]:
    """Bright two-note marimba/bell chime for rank reveals."""
    n = int(SAMPLE_RATE * duration)
    out: list[tuple[float, float]] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        sig = 0.0
        # Note 1 at t=0
        e1 = (1.0 - math.exp(-320.0 * t)) * math.exp(-13.0 * t)
        sig += (math.sin(2.0 * math.pi * base_freq * t) + 0.25 * math.sin(4.0 * math.pi * base_freq * t)) * e1
        # Note 2 (fifth up) at t=0.07s
        if t >= 0.07:
            t2 = t - 0.07
            f2 = base_freq * 1.498
            e2 = (1.0 - math.exp(-320.0 * t2)) * math.exp(-11.0 * t2)
            sig += (math.sin(2.0 * math.pi * f2 * t2) + 0.25 * math.sin(4.0 * math.pi * f2 * t2)) * e2
        val = sig * 0.45
        out.append((val * 0.95, val))
    return out


def _gen_finale_riser(duration: float = 0.70) -> list[tuple[float, float]]:
    """Short smooth riser into a punchy #1 rank drop."""
    n = int(SAMPLE_RATE * duration)
    phase = 0.0
    rng = random.Random(21)
    lp = 0.0
    out: list[tuple[float, float]] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        prog = t / duration
        if prog < 0.72:
            p = prog / 0.72
            freq = 180.0 + 620.0 * (p ** 2)
            phase += 2.0 * math.pi * freq / SAMPLE_RATE
            lp += 0.12 * (rng.uniform(-1.0, 1.0) - lp)
            sig = (0.45 * math.sin(phase) + 0.45 * lp) * (p ** 1.2) * 0.7
        else:
            t2 = t - duration * 0.72
            freq = 40.0 + 110.0 * math.exp(-28.0 * t2)
            phase += 2.0 * math.pi * freq / SAMPLE_RATE
            sig = math.tanh(1.4 * math.sin(phase)) * math.exp(-8.5 * t2) * 0.9
        out.append((sig, sig))
    return out


def _gen_comedy_groove(duration: float = 12.8) -> list[tuple[float, float]]:
    """Generate a seamless 12.8s (8-bar @ 150 BPM) bouncy plucky comedy groove loop."""
    bpm = 150.0
    beat = 60.0 / bpm  # 0.4s
    step = beat / 2.0  # 0.2s eighth-note grid (64 steps = 12.8s)
    n = int(SAMPLE_RATE * duration)

    # C minor / Dorian playful bounce bass + marimba chord stabs (safe, upbeat)
    bass_notes = [130.81, 0, 155.56, 130.81, 196.00, 0, 174.61, 155.56] * 8
    pluck_notes = [523.25, 622.25, 783.99, 622.25, 587.33, 698.46, 783.99, 932.33] * 8
    rng = random.Random(303)

    out: list[tuple[float, float]] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        step_idx = int(t / step) % len(bass_notes)
        lt = t % step

        # Soft plucky bass
        b_freq = bass_notes[step_idx]
        bass = 0.0
        if b_freq > 0:
            b_env = (1.0 - math.exp(-160.0 * lt)) * math.exp(-10.5 * lt)
            bass = (math.sin(2.0 * math.pi * b_freq * lt) + 0.35 * math.sin(4.0 * math.pi * b_freq * lt)) * b_env * 0.42

        # Playful marimba off-beat pluck
        pluck = 0.0
        if step_idx % 2 == 1:
            p_freq = pluck_notes[step_idx]
            p_env = (1.0 - math.exp(-260.0 * lt)) * math.exp(-14.0 * lt)
            pluck = (math.sin(2.0 * math.pi * p_freq * lt) + 0.18 * math.sin(6.0 * math.pi * p_freq * lt)) * p_env * 0.24

        # Subtle crisp shaker/hi-hat pulse on off-beats
        hat = 0.0
        if step_idx % 2 == 1 and lt < 0.04:
            hat = rng.uniform(-1.0, 1.0) * math.exp(-90.0 * lt) * 0.10

        # Warm kick thump on beats 0, 2, 4, 6
        kick = 0.0
        if step_idx % 2 == 0 and lt < 0.10:
            k_freq = 48.0 + 75.0 * math.exp(-38.0 * lt)
            kick = math.sin(2.0 * math.pi * k_freq * lt) * math.exp(-26.0 * lt) * 0.36

        mix_l = _clamp(bass + kick + pluck * 0.92 + hat * 1.05)
        mix_r = _clamp(bass + kick + pluck * 1.05 + hat * 0.90)
        out.append((mix_l, mix_r))
    return out


def ensure_sfx_bank(sfx_dir: Path = SFX_DIR) -> dict[str, Path]:
    """Ensure all default SFX and groove WAVs exist; return stem -> Path mapping."""
    generators = {
        "whoosh_smooth": lambda: _gen_whoosh(0.28, 380.0, 3200.0, punch=0.0),
        "whoosh_punch": lambda: _gen_whoosh(0.26, 520.0, 4600.0, punch=0.55),
        "boom_vine": lambda: _gen_vine_boom(0.55),
        "pop_comedy": lambda: _gen_pop_comedy(0.16),
        "boing_funny": lambda: _gen_boing_funny(0.42),
        "scratch_record": lambda: _gen_scratch_record(0.34),
        "chime_rank_mid": lambda: _gen_chime(587.33, 0.30),
        "chime_rank_hi": lambda: _gen_chime(783.99, 0.34),
        "finale_riser": lambda: _gen_finale_riser(0.70),
        "bg_comedy_groove": lambda: _gen_comedy_groove(12.8),
    }
    sfx_dir.mkdir(parents=True, exist_ok=True)
    bank: dict[str, Path] = {}
    for stem, fn in generators.items():
        # Prefer custom user .mp3 or .wav if placed in sfx/
        custom = next((p for p in (sfx_dir / f"{stem}.mp3", sfx_dir / f"{stem}.wav") if p.is_file()), None)
        if custom is not None:
            bank[stem] = custom
            continue
        wav_path = sfx_dir / f"{stem}.wav"
        _write_stereo_wav(wav_path, fn())
        bank[stem] = wav_path
    return bank


def select_sfx_for_clip(mood: str, rank: int) -> tuple[str, str]:
    """Return (transition_sfx_stem, reveal_sfx_stem) tailored to clip mood and rank."""
    m = (mood or "funny").strip().lower()
    trans_stem, punch_stem = MOOD_SFX_MAP.get(m, ("whoosh_smooth", "pop_comedy"))
    if rank == 1:
        return "finale_riser", "boom_vine" if m in ("rage", "shock") else "chime_rank_hi"
    if rank <= 3 and m == "funny":
        return trans_stem, "chime_rank_mid"
    return trans_stem, punch_stem


if __name__ == "__main__":
    bank = ensure_sfx_bank()
    print(f"Generated {len(bank)} SFX assets in {SFX_DIR}:")
    for k, v in sorted(bank.items()):
        print(f"  {k}: {v.name} ({v.stat().st_size} bytes)")
