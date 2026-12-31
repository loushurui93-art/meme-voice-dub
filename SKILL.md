---
name: meme-voice-dub
license: MIT
compatibility: Requires uv (Python >=3.10); supports Windows, macOS, and Linux.
description: >-
  Generate viral meme-style voiceover audio (MP3/WAV) and exact-sync SRT subtitles for videos using a dual-engine pipeline (Fish Audio cloud API + local offline Qwen3-TTS voice cloning). Supports 凑企鹅 (臭企鹅/高松灯/咕咕嘎嘎), 哈基米 (东海帝王/hachimi), 曼波 (诗歌剧/manbo), custom cloned voices, inline SFX cues ([sfx:gugugaga]), pause tags, and EBU R128 -14 LUFS loudness normalization. Trigger whenever the user asks to configure a Fish Audio API key, generate, dub, or synthesize audio/配音/旁白/字幕 in 哈基米, 曼波, 凑企鹅, 高松灯, or meme/anime character voices, or asks to extract reference voice/SFX clips for dubbing.
---

# Meme Voice Dubbing (`meme-voice-dub`)

Use this skill to generate video-ready narration audio (`.mp3` / `.wav`) and frame-accurate `.srt` subtitles in viral character timbres (**凑企鹅 / couqie**, **哈基米 / hajimi**, **曼波 / manbo**, or any custom voice registered in `config/voices.yaml`).

Locate the skill root directory (`<SKILL_DIR>`) from the folder containing this `SKILL.md`. Always invoke the CLI via `uv run --project "<SKILL_DIR>/scripts" python "<SKILL_DIR>/scripts/dub.py" ...` so dependencies stay isolated and cross-platform (Windows / macOS / Linux).

## First-Time Setup (When User Provides a Fish Audio API Key)

When a user pastes a Fish Audio API key or asks to configure this skill, run the one-line setup command (automatically verifies the key online, writes `config/.env`, and ensures `config/.gitignore` protects it):

```bash
uv run --project "<SKILL_DIR>/scripts" python "<SKILL_DIR>/scripts/dub.py" config-fish --api-key "<KEY>"
```

- Default model is Fish Audio's free tier **`s2.1-pro-free`** (zero API credit cost for personal testing & light creation). Users with paid API credit can pass `--model s3-pro` or `--model s2.1-pro`.
- `couqie` (凑企鹅 / 高松灯), `hajimi` (哈基米), and `manbo` (曼波) are **pre-bound** to popular public Chinese community models in `config/voices.yaml`, so you can immediately synthesize a real demo clip after saving the key.
- If a pre-bound model ever returns HTTP 404 or the user prefers a different version, run `search-fish "<关键词>" --bind <voice_key> --pick <N>`.
- **Security**: NEVER echo the user's raw API key back in your chat reply. Refer to it only as saved in `config/.env` (or masked as `sk-fish-***`).

## Standard Workflow

1. **Check environment readiness first** (fast, zero network calls):
   ```bash
   uv run --project "<SKILL_DIR>/scripts" python "<SKILL_DIR>/scripts/dub.py" doctor --json
   ```
   - Inspect `fish_audio.api_key_configured`, `local_qwen_tts.ready`, `voices`, and `sfx`.
   - If **neither** Fish Audio (`FISH_API_KEY`) **nor** local Qwen3-TTS (`.venv-local` + voice `ref_audio`) is ready for the requested voice, stop and guide the user to get a free key at `https://fish.audio/app/api-keys` (or follow `references/setup-guide.md`). **Never** silently substitute `--engine mock` when the user asked for real audio.

2. **Polish the script for character delivery (unless user says verbatim)**:
   - Read `<SKILL_DIR>/references/voice-styles.md` for persona pacing, punctuation, Fish emotion tags (`[sigh]`, `[chuckle]`, `[whisper]`), and inline SFX markers (`[sfx:gugugaga]`, `[sfx:manbo]`, `[sfx:hajimi]`, `[pause:0.5s]`).
   - Write the final script to a temporary UTF-8 `.txt` file (avoids shell quoting/encoding issues with Chinese text and brackets, especially on Windows PowerShell).

3. **Synthesize audio (+ SRT when requested or helpful for video)**:
   ```bash
   uv run --project "<SKILL_DIR>/scripts" python "<SKILL_DIR>/scripts/dub.py" synth --voice "<音色名或别名>" --text-file "<script.txt>" --out "<output.mp3>" --srt --json
   ```
   - **Multi-character dialogue**: Omit `--voice` (or set a default) and put `[voice:couqie]`, `[voice:manbo]`, `[voice:hajimi]` directly inside the script. Pass `--speaker-prefix` to prepend `凑企鹅：` / `曼波：` to SRT subtitles. Both Fish Audio (keep-alive HTTP client) and local Qwen3-TTS (single model load) handle multi-speaker scripts cleanly.
   - **Background music (BGM)**: Pass `--bgm "<music.mp3>" --bgm-vol -18 --bgm-fade 1.2` to auto-loop/trim, fade in/out, and RMS-balance background music underneath the voiceover without altering SRT timing.
   Key optional flags:
   - `--engine auto|fish|local` (default `auto` prefers Fish when `FISH_API_KEY` is set, else local)
   - `--fish-model s2.1-pro-free|s3-pro|s2.1-pro`
   - `--speed <float>` / `--pause <sec>` / `--max-chars <int>`
   - `--no-loudnorm` (loudnorm to `-14 LUFS` is ON by default for Bilibili/Douyin)
   - `--missing-sfx tts_fallback|skip|error` (default `tts_fallback`)
   - `--srt-out <path>` / `--speaker-prefix` / `--no-sfx-captions`
   - `--bgm <path>` / `--bgm-vol <dB>` / `--bgm-fade <sec>`
   - `--auto-bind` (persist auto-matched Fish model ID into `config/voices.yaml`)

4. **Report results cleanly**:
   - Return clickable `file:///` links to the generated audio and `.srt` files, duration, engine used, and any `warnings` (e.g., missing SFX file fell back to TTS reading, or auto-matched Fish model ID).
   - Delete temporary script `.txt` files only if you created them as scratch files inside the workspace; keep user deliverables intact.

## Managing Voices, Search & Reference Clips

- List all registered voices, aliases, bindings, and SFX slots:
  ```bash
  uv run --project "<SKILL_DIR>/scripts" python "<SKILL_DIR>/scripts/dub.py" voices
  ```
- Search & bind a Fish Audio community model (requires `FISH_API_KEY`; automatically creates a new voice entry in `config/voices.yaml` if `<voice_key>` does not exist yet):
  ```bash
  uv run --project "<SKILL_DIR>/scripts" python "<SKILL_DIR>/scripts/dub.py" search-fish "派蒙" --bind paimon --pick 1 --aliases "派蒙,应急食品"
  ```
- Slice a local voice reference clip (3–15s dry vocal) or meme SFX WAV from any video/audio file and auto-register it in `config/voices.yaml`:
  ```bash
  uv run --project "<SKILL_DIR>/scripts" python "<SKILL_DIR>/scripts/dub.py" extract-ref --input "<video_or_audio>" --type voice --name couqie --start 00:05 --duration 8 --ref-text "<逐字台词>"
  ```

## Bundled References & Scripts
- `references/voice-styles.md` — Persona scriptwriting rules, emotion tags, and before/after examples.
- `references/setup-guide.md` — Fish Audio API key setup, local GPU Qwen3-TTS setup, and cross-agent global install guide.
- `scripts/install_local_engine.ps1` — One-command Windows isolated Python 3.12 CUDA setup for Qwen3-TTS (`0.6B` / `1.7B`).
- `scripts/install_global.ps1` — Syncs this skill to `~/.agents/skills/meme-voice-dub/` (`Copy` or `Junction`) and links `~/.claude/skills` and `~/.codex/skills`.

## Safety Note
- For personal/non-commercial creative videos and meme dubbing only. Remind users to respect voice-actor/character rights when publishing commercially.
