"""Deterministic UTF-8 SRT subtitle writer."""

from __future__ import annotations

from pathlib import Path

from pipeline.audio_post import SubtitleEntry


def format_srt_timestamp(seconds: float) -> str:
    """Format seconds as HH:MM:SS,mmm."""
    total_ms = max(0, int(round(seconds * 1000.0)))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"


def render_srt(entries: list[SubtitleEntry]) -> str:
    """Render a list of SubtitleEntry items to SRT text."""
    blocks: list[str] = []
    for idx, entry in enumerate(entries, start=1):
        start_sec = max(0.0, entry.start_sec)
        end_sec = max(start_sec + 0.05, entry.end_sec)
        blocks.append(
            f"{idx}\n"
            f"{format_srt_timestamp(start_sec)} --> {format_srt_timestamp(end_sec)}\n"
            f"{entry.text.strip()}"
        )
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def write_srt(entries: list[SubtitleEntry], out_path: Path) -> Path:
    """Write SRT entries to a UTF-8 file."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(render_srt(entries), encoding="utf-8")
    return out_path.resolve()
