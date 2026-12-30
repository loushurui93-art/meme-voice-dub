"""Deterministic offline mock synthesizer for pipeline testing and dry-runs."""

from __future__ import annotations

import numpy as np

VOICE_BASE_FREQ = {
    "couqie": 523.25,  # C5 - light/airy
    "hajimi": 659.25,  # E5 - bright/cute
    "manbo": 440.00,   # A4 - brisk narrator
}


def synthesize_mock(text: str, voice_key: str, sr: int = 44100, speed: float = 1.0) -> np.ndarray:
    """Generate a pleasant deterministic pitched chime sequence proportional to text length."""
    visible_len = max(1, len("".join(text.split())))
    base_dur = max(0.45, visible_len * 0.18)
    duration = max(0.25, base_dur / max(0.5, min(speed, 2.0)))
    n_samples = int(round(duration * sr))
    t = np.linspace(0.0, duration, num=n_samples, endpoint=False, dtype=np.float32)

    base_freq = VOICE_BASE_FREQ.get(voice_key, 493.88)
    # Two subtle harmonic tones with gentle amplitude modulation to resemble speech cadence
    freq = base_freq * (1.0 + 0.08 * np.sin(2.0 * np.pi * 2.5 * t))
    phase = 2.0 * np.pi * np.cumsum(freq) / float(sr)
    wave = 0.25 * np.sin(phase) + 0.08 * np.sin(2.0 * phase)

    envelope = 0.55 + 0.45 * np.sin(2.0 * np.pi * 4.0 * t)
    audio = (wave * envelope).astype(np.float32)
    return np.clip(audio, -0.95, 0.95)
