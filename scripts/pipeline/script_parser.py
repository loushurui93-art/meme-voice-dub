"""Inline directive parser and Chinese/English smart text segmenter."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Union


@dataclass(frozen=True)
class SpeechChunk:
    text_raw: str       # Preserves Fish Audio emotion tags like [sigh], [chuckle]
    text_plain: str     # Strips Fish Audio emotion tags for local Qwen3-TTS
    subtitle_text: str  # Clean display text for .srt subtitles


@dataclass(frozen=True)
class SfxCue:
    name: str
    gain_db: float | None = None


@dataclass(frozen=True)
class PauseCue:
    duration_sec: float


@dataclass(frozen=True)
class VoiceSwitchCue:
    voice: str


ScriptToken = Union[SpeechChunk, SfxCue, PauseCue, VoiceSwitchCue]

# Matches inline directives: [sfx:name], [sfx:name vol=+2dB], [pause:0.5s], [pause:500ms], [voice:couqie]
# Also accepts full-width brackets 【...】.
DIRECTIVE_RE = re.compile(
    r"[\[\【]\s*(sfx|pause|voice)\s*[:：]\s*([^\]】]+?)\s*[\]\】]",
    re.IGNORECASE,
)

# Matches emotion/prosody tags supported by Fish Audio like [sigh], [chuckle], [whisper], [laughter], [gasp], [pause]
# Any bracketed ASCII alpha/space/hyphen tag that is NOT sfx:/pause: directive.
EMOTION_TAG_RE = re.compile(r"\[[a-zA-Z][a-zA-Z0-9_\s\-]{0,30}\]")

# Hard sentence boundaries (keep punctuation attached to preceding segment)
HARD_PUNCT_RE = re.compile(r"([。！？!?…]+|\n+)")
# Secondary clause boundaries
SOFT_PUNCT_RE = re.compile(r"([，、；,;：:]+)")
# Tokenize keeping emotion tags intact during length-based splitting
PROTECTED_SPAN_RE = re.compile(r"(\[[a-zA-Z][a-zA-Z0-9_\s\-]{0,30}\]|.)")


def strip_emotion_tags(text: str) -> str:
    """Remove Fish Audio inline emotion tags and normalize leftover spacing."""
    cleaned = EMOTION_TAG_RE.sub("", text)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([，。！？、；：,.;:!?])", r"\1", cleaned)
    return cleaned.strip()


def visible_char_count(text: str) -> int:
    """Count visible characters excluding inline emotion tags and outer whitespace."""
    plain = strip_emotion_tags(text)
    return len(re.sub(r"\s+", "", plain))


def _split_keeping_delim(text: str, pattern: re.Pattern[str]) -> list[str]:
    parts = pattern.split(text)
    merged: list[str] = []
    i = 0
    while i < len(parts):
        chunk = parts[i]
        if i + 1 < len(parts):
            delim = parts[i + 1]
            if "\n" in delim:
                if chunk.strip():
                    merged.append(chunk.strip())
            else:
                combined = (chunk + delim).strip()
                if combined:
                    merged.append(combined)
            i += 2
        else:
            if chunk.strip():
                merged.append(chunk.strip())
            i += 1
    return merged


def _hard_split_text(text: str, max_chars: int) -> list[str]:
    """Split a long clause without breaking bracketed emotion tags or English words."""
    spans = PROTECTED_SPAN_RE.findall(text)
    chunks: list[str] = []
    buf: list[str] = []
    vis_count = 0

    for idx, span in enumerate(spans):
        is_tag = bool(EMOTION_TAG_RE.fullmatch(span))
        if not is_tag and not span.isspace():
            vis_count += 1
        buf.append(span)

        if vis_count >= max_chars:
            # Prefer splitting on a space shortly before if inside an ASCII word
            candidate = "".join(buf)
            next_span = spans[idx + 1] if idx + 1 < len(spans) else ""
            if (
                not is_tag
                and span.isascii()
                and span.isalnum()
                and next_span.isascii()
                and next_span.isalnum()
                and " " in candidate
            ):
                split_pos = candidate.rfind(" ")
                head = candidate[:split_pos].strip()
                tail = candidate[split_pos + 1 :]
                if head:
                    chunks.append(head)
                    buf = [tail]
                    vis_count = visible_char_count(tail)
                    continue

            piece = candidate.strip()
            if piece:
                chunks.append(piece)
            buf = []
            vis_count = 0

    tail = "".join(buf).strip()
    if tail:
        chunks.append(tail)
    return chunks


def _pack_short_pieces(pieces: list[str], max_chars: int) -> list[str]:
    """Merge consecutive tiny clauses if they fit comfortably within max_chars."""
    packed: list[str] = []
    for piece in pieces:
        if not piece.strip():
            continue
        if not packed:
            packed.append(piece)
            continue
        prev = packed[-1]
        # Don't merge across terminal sentence punctuation unless prev is tiny (e.g. "哎！" or pure tag)
        prev_vis = visible_char_count(prev)
        piece_vis = visible_char_count(piece)
        if prev_vis == 0:
            packed[-1] = f"{prev} {piece}".strip()
        elif prev_vis + piece_vis <= max_chars and not re.search(r"[。！？!?]\s*$", prev):
            packed[-1] = f"{prev}{piece}" if not (prev[-1].isascii() and piece[0].isascii()) else f"{prev} {piece}"
        else:
            packed.append(piece)
    return packed


def split_text_to_chunks(text: str, max_chars: int = 22) -> list[SpeechChunk]:
    """Split a plain/tagged narration block into video-friendly SpeechChunks."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized:
        return []

    max_chars = max(6, int(max_chars))
    hard_limit = max(max_chars + 4, int(max_chars * 1.4))

    raw_pieces: list[str] = []
    for sentence in _split_keeping_delim(normalized, HARD_PUNCT_RE):
        if visible_char_count(sentence) <= max_chars:
            raw_pieces.append(sentence)
            continue
        clauses = _split_keeping_delim(sentence, SOFT_PUNCT_RE)
        for clause in clauses:
            if visible_char_count(clause) <= hard_limit:
                raw_pieces.append(clause)
            else:
                raw_pieces.extend(_hard_split_text(clause, max_chars))

    packed = _pack_short_pieces(raw_pieces, max_chars)

    chunks: list[SpeechChunk] = []
    for piece in packed:
        raw = re.sub(r"[ \t]{2,}", " ", piece).strip()
        plain = strip_emotion_tags(raw)
        # Skip empty or tag-only chunks if nothing speakable remains
        if not plain or not re.search(r"[\w\u4e00-\u9fff\u3040-\u30ff]", plain):
            continue
        chunks.append(SpeechChunk(text_raw=raw, text_plain=plain, subtitle_text=plain))
    return chunks


def _parse_sfx_body(body: str) -> SfxCue:
    gain_db: float | None = None
    vol_match = re.search(r"\bvol\s*=\s*([+-]?\d+(?:\.\d+)?)\s*(?:dB)?", body, re.IGNORECASE)
    if vol_match:
        gain_db = float(vol_match.group(1))
        body = (body[: vol_match.start()] + body[vol_match.end() :]).strip()
    name = body.strip()
    if not name:
        raise ValueError("Empty SFX name in [sfx:...] directive")
    return SfxCue(name=name, gain_db=gain_db)


def _parse_pause_body(body: str) -> PauseCue:
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(ms|s)?", body.strip(), re.IGNORECASE)
    if not match:
        raise ValueError(f"Invalid pause duration in [pause:{body}]")
    value = float(match.group(1))
    unit = (match.group(2) or "s").lower()
    duration_sec = value / 1000.0 if unit == "ms" else value
    duration_sec = max(0.0, min(duration_sec, 30.0))
    return PauseCue(duration_sec=duration_sec)


def _parse_voice_body(body: str) -> VoiceSwitchCue:
    name = body.strip()
    if not name:
        raise ValueError("Empty voice name in [voice:...] directive")
    return VoiceSwitchCue(voice=name)


def parse_script(text: str, max_chars: int = 22) -> list[ScriptToken]:
    """Parse narration text with inline [sfx:...], [pause:...], and [voice:...] directives."""
    tokens: list[ScriptToken] = []
    cursor = 0

    for match in DIRECTIVE_RE.finditer(text):
        before = text[cursor : match.start()]
        if before.strip():
            tokens.extend(split_text_to_chunks(before, max_chars=max_chars))

        kind = match.group(1).lower()
        body = match.group(2).strip()
        if kind == "sfx":
            tokens.append(_parse_sfx_body(body))
        elif kind == "pause":
            tokens.append(_parse_pause_body(body))
        elif kind == "voice":
            tokens.append(_parse_voice_body(body))
        cursor = match.end()

    after = text[cursor:]
    if after.strip():
        tokens.extend(split_text_to_chunks(after, max_chars=max_chars))

    return tokens
