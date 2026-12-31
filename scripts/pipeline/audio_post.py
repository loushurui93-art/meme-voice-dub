"""FFmpeg-backed audio decoding, speed control, SFX mixing, loudnorm, and clip extraction."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf


@dataclass(frozen=True)
class RenderedEvent:
    kind: str  # "speech" | "sfx" | "pause"
    audio: np.ndarray | None
    duration_sec: float = 0.0
    subtitle_text: str | None = None
    trailing_pause_sec: float = 0.0


@dataclass(frozen=True)
class SubtitleEntry:
    index: int
    start_sec: float
    end_sec: float
    text: str


def resolve_ffmpeg() -> str:
    """Return system ffmpeg path if available, otherwise bundled imageio-ffmpeg binary."""
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg
    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).is_file():
            return exe
    except Exception as exc:  # pragma: no cover - defensive fallback
        raise RuntimeError(
            "FFmpeg not found in PATH and imageio-ffmpeg failed to provide a binary."
        ) from exc
    raise RuntimeError(
        "FFmpeg not found. Install ffmpeg or run `uv sync` to fetch imageio-ffmpeg."
    )


def _run_ffmpeg(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"FFmpeg command failed (code {proc.returncode}): {' '.join(cmd)}\n{proc.stderr[-1500:]}"
        )
    return proc


def load_audio_mono(path: Path, target_sr: int) -> np.ndarray:
    """Decode any audio/video file to mono float32 PCM at target_sr.

    Uses soundfile directly when sample rate already matches target_sr; otherwise delegates
    resampling to FFmpeg's anti-aliased polyphase resampler instead of linear interpolation.
    """
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Audio file not found: {path}")

    ext = path.suffix.lower()
    if ext in {".wav", ".flac", ".ogg"}:
        try:
            info = sf.info(str(path))
            if info.samplerate == target_sr:
                data, _ = sf.read(str(path), dtype="float32", always_2d=False)
                if data.ndim > 1:
                    data = np.mean(data, axis=1)
                return data.astype(np.float32)
        except Exception:
            pass  # Fall through to ffmpeg decoding/resampling for unusual codecs

    ffmpeg = resolve_ffmpeg()
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        tmp_wav = Path(tmp.name)
    try:
        _run_ffmpeg(
            [
                ffmpeg,
                "-y",
                "-i",
                str(path),
                "-vn",
                "-ac",
                "1",
                "-ar",
                str(target_sr),
                "-c:a",
                "pcm_f32le",
                str(tmp_wav),
            ]
        )
        data, _ = sf.read(str(tmp_wav), dtype="float32", always_2d=False)
        if data.ndim > 1:
            data = np.mean(data, axis=1)
        return data.astype(np.float32)
    finally:
        tmp_wav.unlink(missing_ok=True)


def _build_atempo_chain(speed: float) -> str:
    """Build valid ffmpeg atempo filter chain (each stage in [0.5, 2.0])."""
    speed = max(0.25, min(float(speed), 4.0))
    factors: list[float] = []
    remaining = speed
    while remaining > 2.0:
        factors.append(2.0)
        remaining /= 2.0
    while remaining < 0.5:
        factors.append(0.5)
        remaining /= 0.5
    factors.append(remaining)
    return ",".join(f"atempo={f:.4f}" for f in factors)


def apply_speed_atempo(audio: np.ndarray, sr: int, speed: float) -> np.ndarray:
    """Pitch-preserving speed adjustment using ffmpeg atempo."""
    if audio.size == 0 or abs(speed - 1.0) <= 0.01:
        return audio.astype(np.float32, copy=False)

    ffmpeg = resolve_ffmpeg()
    filter_expr = _build_atempo_chain(speed)
    with tempfile.TemporaryDirectory() as tmp_dir:
        in_wav = Path(tmp_dir) / "in.wav"
        out_wav = Path(tmp_dir) / "out.wav"
        sf.write(str(in_wav), audio.astype(np.float32), sr, subtype="FLOAT")
        _run_ffmpeg(
            [
                ffmpeg,
                "-y",
                "-i",
                str(in_wav),
                "-af",
                filter_expr,
                "-ac",
                "1",
                "-ar",
                str(sr),
                "-c:a",
                "pcm_f32le",
                str(out_wav),
            ]
        )
        data, _ = sf.read(str(out_wav), dtype="float32", always_2d=False)
        if data.ndim > 1:
            data = np.mean(data, axis=1)
        return data.astype(np.float32)


def apply_gain_db(audio: np.ndarray, gain_db: float) -> np.ndarray:
    """Apply gain in dB with gentle peak clamping to avoid digital clipping."""
    if abs(gain_db) <= 1e-4:
        return np.clip(audio, -0.99, 0.99).astype(np.float32)
    scale = float(10.0 ** (gain_db / 20.0))
    return np.clip(audio * scale, -0.99, 0.99).astype(np.float32)


def _apply_edge_fade(audio: np.ndarray, sr: int, fade_ms: float = 8.0) -> np.ndarray:
    if audio.size == 0 or fade_ms <= 0:
        return audio
    fade_samples = min(int(sr * fade_ms / 1000.0), audio.shape[0] // 4)
    if fade_samples <= 1:
        return audio
    out = audio.copy()
    ramp = np.linspace(0.0, 1.0, fade_samples, dtype=np.float32)
    out[:fade_samples] *= ramp
    out[-fade_samples:] *= ramp[::-1]
    return out


def stitch_timeline(
    events: list[RenderedEvent],
    sr: int,
    fade_ms: float = 8.0,
) -> tuple[np.ndarray, list[SubtitleEntry]]:
    """Concatenate rendered events and compute exact sample-accurate SRT entries."""
    segments: list[np.ndarray] = []
    subtitles: list[SubtitleEntry] = []
    cursor = 0
    sub_idx = 1

    for ev in events:
        if ev.kind == "pause":
            n_samples = max(0, int(round(ev.duration_sec * sr)))
            if n_samples > 0:
                segments.append(np.zeros(n_samples, dtype=np.float32))
                cursor += n_samples
            continue

        if ev.audio is None or ev.audio.size == 0:
            continue

        clip = _apply_edge_fade(ev.audio.astype(np.float32), sr, fade_ms=fade_ms)
        start_sample = cursor
        segments.append(clip)
        cursor += clip.shape[0]
        end_sample = cursor

        if ev.subtitle_text and ev.subtitle_text.strip():
            subtitles.append(
                SubtitleEntry(
                    index=sub_idx,
                    start_sec=start_sample / float(sr),
                    end_sec=end_sample / float(sr),
                    text=ev.subtitle_text.strip(),
                )
            )
            sub_idx += 1

        if ev.trailing_pause_sec > 0:
            gap_samples = int(round(ev.trailing_pause_sec * sr))
            if gap_samples > 0:
                segments.append(np.zeros(gap_samples, dtype=np.float32))
                cursor += gap_samples

    if not segments:
        return np.zeros(0, dtype=np.float32), []
    return np.concatenate(segments).astype(np.float32), subtitles


def mix_bgm(
    voice_audio: np.ndarray,
    sr: int,
    bgm_path: Path,
    bgm_gain_db: float = -18.0,
    fade_sec: float = 1.2,
) -> np.ndarray:
    """Loop/trim a BGM track to exact voice_audio length and mix underneath cleanly."""
    if voice_audio.size == 0:
        return voice_audio.astype(np.float32, copy=False)

    bgm = load_audio_mono(Path(bgm_path), target_sr=sr)
    if bgm.size == 0:
        return voice_audio.astype(np.float32, copy=False)

    target_len = voice_audio.shape[0]
    if bgm.shape[0] < target_len:
        # Loop BGM with a tiny crossfade seam when long enough to avoid clicks
        xfade = min(int(sr * 0.03), bgm.shape[0] // 4)
        if xfade > 4 and bgm.shape[0] > xfade * 2:
            looped = bgm.copy()
            while looped.shape[0] < target_len:
                ramp_out = np.linspace(1.0, 0.0, xfade, dtype=np.float32)
                ramp_in = 1.0 - ramp_out
                overlap = looped[-xfade:] * ramp_out + bgm[:xfade] * ramp_in
                looped = np.concatenate([looped[:-xfade], overlap, bgm[xfade:]])
            bgm = looped[:target_len]
        else:
            reps = int(np.ceil(target_len / float(bgm.shape[0])))
            bgm = np.tile(bgm, reps)[:target_len]
    else:
        bgm = bgm[:target_len].copy()

    # Balance levels relative to RMS so quiet/loud BGM tracks behave predictably
    voice = voice_audio.astype(np.float32)
    voice_rms = float(np.sqrt(np.mean(np.square(voice))))
    bgm_rms = float(np.sqrt(np.mean(np.square(bgm))))
    target_voice_rms = float(10.0 ** (-18.0 / 20.0))

    if voice_rms > 1e-5:
        voice_scaled = voice * (target_voice_rms / voice_rms)
    else:
        voice_scaled = voice

    if bgm_rms > 1e-6:
        target_bgm_rms = float(10.0 ** ((-18.0 + float(bgm_gain_db)) / 20.0))
        bgm_scaled = bgm * (target_bgm_rms / bgm_rms)
    else:
        bgm_scaled = bgm

    dur_sec = target_len / float(sr)
    if fade_sec > 0 and target_len > 4:
        fade_in_n = min(int(round(min(fade_sec, dur_sec * 0.2) * sr)), target_len // 2)
        fade_out_n = min(int(round(min(fade_sec, dur_sec * 0.25) * sr)), target_len // 2)
        if fade_in_n > 1:
            bgm_scaled[:fade_in_n] *= np.linspace(0.0, 1.0, fade_in_n, dtype=np.float32)
        if fade_out_n > 1:
            bgm_scaled[-fade_out_n:] *= np.linspace(1.0, 0.0, fade_out_n, dtype=np.float32)

    mixed = voice_scaled + bgm_scaled
    peak = float(np.max(np.abs(mixed)))
    if peak > 0.99:
        mixed = mixed * (0.99 / peak)
    return mixed.astype(np.float32)


def export_audio(
    audio: np.ndarray,
    sr: int,
    out_path: Path,
    loudnorm: bool = True,
    target_lufs: float = -14.0,
    true_peak_db: float = -1.5,
    lra: float = 11.0,
    mp3_bitrate: str = "192k",
) -> dict:
    """Export stitched mono audio to MP3 or WAV with optional EBU R128 loudness normalization."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if audio.size == 0:
        raise ValueError("Cannot export empty audio timeline.")

    duration_sec = audio.shape[0] / float(sr)
    ffmpeg = resolve_ffmpeg()
    apply_ln = bool(loudnorm and duration_sec >= 0.4)
    ext = out_path.suffix.lower()

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        raw_wav = Path(tmp.name)

    try:
        sf.write(str(raw_wav), np.clip(audio, -0.99, 0.99), sr, subtype="PCM_24")
        cmd = [ffmpeg, "-y", "-i", str(raw_wav)]
        if apply_ln:
            cmd.extend(["-af", f"loudnorm=I={target_lufs}:TP={true_peak_db}:LRA={lra}"])
        cmd.extend(["-ar", str(sr), "-ac", "1"])

        if ext == ".mp3":
            cmd.extend(["-c:a", "libmp3lame", "-b:a", mp3_bitrate])
        elif ext == ".wav":
            cmd.extend(["-c:a", "pcm_s16le"])
        else:
            # Let ffmpeg infer codec for other extensions (.m4a, .ogg, .flac)
            pass

        cmd.append(str(out_path))
        _run_ffmpeg(cmd)
    finally:
        raw_wav.unlink(missing_ok=True)

    return {
        "path": str(out_path.resolve()),
        "duration_sec": round(duration_sec, 3),
        "sample_rate": sr,
        "size_bytes": out_path.stat().st_size,
        "loudnorm_applied": apply_ln,
    }


def extract_reference_clip(
    input_path: Path,
    out_path: Path,
    start: str | None = None,
    duration: float | None = None,
    sr: int = 24000,
    normalize: bool = True,
) -> dict:
    """Slice a clean mono WAV reference voice or SFX clip from any video/audio file."""
    input_path = Path(input_path)
    out_path = Path(out_path)
    if not input_path.is_file():
        raise FileNotFoundError(f"Input media not found: {input_path}")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    ffmpeg = resolve_ffmpeg()
    cmd = [ffmpeg, "-y"]
    if start:
        cmd.extend(["-ss", str(start)])
    cmd.extend(["-i", str(input_path)])
    if duration is not None:
        cmd.extend(["-t", f"{float(duration):.3f}"])
    cmd.append("-vn")
    if normalize:
        cmd.extend(["-af", "highpass=f=70,loudnorm=I=-16:TP=-1.5:LRA=11"])
    cmd.extend(["-ac", "1", "-ar", str(sr), "-c:a", "pcm_s16le", str(out_path)])
    _run_ffmpeg(cmd)

    data, out_sr = sf.read(str(out_path), dtype="float32", always_2d=False)
    actual_dur = (data.shape[0] / float(out_sr)) if data.size > 0 else 0.0
    return {
        "path": str(out_path.resolve()),
        "sample_rate": int(out_sr),
        "channels": 1 if data.ndim == 1 else int(data.shape[1]),
        "duration_sec": round(actual_dur, 3),
        "size_bytes": out_path.stat().st_size,
    }
