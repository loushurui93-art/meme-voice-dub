"""Unified dual-engine meme voice dubbing CLI (Fish Audio + local Qwen3-TTS).

Subcommands:
  doctor       Check FFmpeg, Fish Audio API key, local Qwen3-TTS venv/CUDA, voices, and SFX files.
  voices       List configured voices, aliases, bindings, and SFX slots.
  config-fish  Save and verify Fish Audio API key in config/.env (masked output).
  search-fish  Search Fish Audio community/workspace voice models and bind or register new voices.
  synth        Synthesize narration audio (MP3/WAV) with multi-speaker, BGM, SFX, loudnorm, and SRT.
  extract-ref  Slice a reference voice or SFX WAV from any local video/audio file and register it.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np
import yaml

VERSION = "0.2.0"

SCRIPTS_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPTS_DIR.parent
CONFIG_PATH = SKILL_DIR / "config" / "voices.yaml"
ENV_PATH = SKILL_DIR / "config" / ".env"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from engines import fish_engine, load_env_file, local_qwen_engine, mock_engine  # noqa: E402
from pipeline import audio_post, script_parser, srt_writer  # noqa: E402


def _force_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.is_file():
        raise FileNotFoundError(f"配置文件不存在：{CONFIG_PATH}")
    data = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    data.setdefault("defaults", {})
    data.setdefault("voices", {})
    data.setdefault("sfx", {})
    return data


def save_config(cfg: dict[str, Any]) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(
        yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def _find_voice(cfg: dict[str, Any], query: str) -> tuple[str, dict[str, Any]] | None:
    voices: dict[str, Any] = cfg.get("voices") or {}
    q = query.strip()
    if q in voices:
        return q, voices[q]
    q_low = q.lower()
    for key, vcfg in voices.items():
        if key.lower() == q_low:
            return key, vcfg
        aliases = [str(a).strip().lower() for a in (vcfg.get("aliases") or [])]
        if q_low in aliases:
            return key, vcfg
        disp = str(vcfg.get("display_name") or "").strip().lower()
        if disp and q_low == disp:
            return key, vcfg
    return None


def resolve_voice(cfg: dict[str, Any], query: str) -> tuple[str, dict[str, Any]]:
    hit = _find_voice(cfg, query)
    if hit is not None:
        return hit
    available = ", ".join((cfg.get("voices") or {}).keys())
    raise SystemExit(f"错误：未找到音色 `{query}`。可用音色键：{available}（可运行 `dub.py voices` 查看全部别名）")


def _speaker_short_name(voice_cfg: dict[str, Any], voice_key: str) -> str:
    display = str(voice_cfg.get("display_name") or voice_key).strip()
    short = re.split(r"[（(]", display, maxsplit=1)[0].strip()
    return short or voice_key


def resolve_sfx(cfg: dict[str, Any], query: str) -> tuple[str | None, dict[str, Any] | None]:
    sfx_map: dict[str, Any] = cfg.get("sfx") or {}
    q = query.strip()
    if q in sfx_map:
        return q, sfx_map[q]
    q_low = q.lower()
    for key, scfg in sfx_map.items():
        if key.lower() == q_low:
            return key, scfg
        aliases = [str(a).strip().lower() for a in (scfg.get("aliases") or [])]
        if q_low in aliases:
            return key, scfg
    return None, None


def resolve_asset_path(rel_or_abs: str) -> Path:
    p = Path(rel_or_abs)
    return p if p.is_absolute() else (SKILL_DIR / p)


def _select_engine(
    requested: str,
    api_key: str,
    active_voices: list[tuple[str, dict[str, Any]]],
    ref_audio_override: Path | None,
    local_info_fn,
) -> tuple[str, dict[str, Any] | None]:
    if requested == "local":
        return "local", local_info_fn()
    if requested != "auto":
        return requested, None

    all_fish_ready = bool(active_voices) and all(
        bool((vcfg.get("fish") or {}).get("reference_id") or (vcfg.get("fish") or {}).get("search_query"))
        for _, vcfg in active_voices
    )
    if api_key and all_fish_ready:
        return "fish", None

    local_info = local_info_fn()
    if local_info.get("ready") and active_voices:
        all_local_refs = True
        for _, vcfg in active_voices:
            local_cfg = vcfg.get("local") or {}
            local_ref = ref_audio_override if len(active_voices) == 1 and ref_audio_override else (
                resolve_asset_path(str(local_cfg["ref_audio"])) if local_cfg.get("ref_audio") else None
            )
            if not (local_ref and local_ref.is_file()):
                all_local_refs = False
                break
        if all_local_refs:
            return "local", local_info

    voice_key = active_voices[0][0] if active_voices else "couqie"
    env_file_hint = str(ENV_PATH)
    install_ps1 = str(SCRIPTS_DIR / "install_local_engine.ps1")
    raise SystemExit(
        "当前没有可直接使用的语音引擎，请任选其一完成配置：\n"
        "  方案 A（云端秒用，推荐）：运行一行命令写入并校验 Fish Audio API Key（默认免费档 s2.1-pro-free）：\n"
        "    dub.py config-fish --api-key <你的_FISH_API_KEY>\n"
        f"    （也可手动在环境变量或 `{env_file_hint}` 中填入 FISH_API_KEY）\n"
        "  方案 B（本地 RTX 4060 / CUDA 离线克隆）：\n"
        f"    1) powershell -ExecutionPolicy Bypass -File \"{install_ps1}\"\n"
        f"    2) dub.py extract-ref --input <素材视频或音频> --type voice --name {voice_key} --start 00:05 --duration 8"
    )


def _mask_secret(secret: str) -> str:
    s = secret.strip()
    if len(s) <= 8:
        return "***"
    prefix = s[:8] if s.startswith("sk-fish-") else s[:4]
    return f"{prefix}***...{s[-4:]}"


def cmd_config_fish(args: argparse.Namespace) -> int:
    api_key = str(args.api_key or "").strip()
    if not api_key:
        print("错误：--api-key 不能为空。", file=sys.stderr)
        return 1
    model = str(args.model or "s2.1-pro-free").strip() or "s2.1-pro-free"

    verified = False
    verify_note = "已跳过在线校验 (--no-verify)"
    if not args.no_verify:
        try:
            hits = fish_engine.search_models(api_key=api_key, title="凑企鹅", page_size=1)
            verified = True
            verify_note = (
                f"在线校验通过（检索到 {hits[0]['title']}）"
                if hits
                else "在线校验通过（API Key 有效）"
            )
        except fish_engine.FishAudioError as exc:
            print(f"错误: API Key 校验失败 — {exc}", file=sys.stderr)
            return 1

    ENV_PATH.parent.mkdir(parents=True, exist_ok=True)
    ENV_PATH.write_text(
        f"FISH_API_KEY={api_key}\nFISH_MODEL={model}\n",
        encoding="utf-8",
    )
    gitignore_path = ENV_PATH.parent / ".gitignore"
    if not gitignore_path.is_file():
        gitignore_path.write_text(".env\n", encoding="utf-8")
    else:
        existing = gitignore_path.read_text(encoding="utf-8").splitlines()
        if ".env" not in [line.strip() for line in existing]:
            with gitignore_path.open("a", encoding="utf-8") as fh:
                fh.write("\n.env\n")

    os.environ["FISH_API_KEY"] = api_key
    os.environ["FISH_MODEL"] = model

    masked = _mask_secret(api_key)
    payload = {
        "env_path": str(ENV_PATH.resolve()),
        "api_key_masked": masked,
        "fish_model": model,
        "verified": verified,
        "verify_note": verify_note,
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("Fish Audio 配置已保存！")
        print(f"  配置文件: {payload['env_path']}")
        print(f"  API Key:  {masked}")
        print(f"  默认模型: {model}")
        print(f"  状态:     {verify_note}")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    cfg = load_config()
    defaults = cfg.get("defaults") or {}
    api_key = os.environ.get("FISH_API_KEY", "").strip()
    local_model_dir = (
        os.environ.get("QWEN_TTS_MODEL_DIR", "").strip()
        or str(defaults.get("local_model_dir") or "").strip()
    )

    try:
        ffmpeg_path = audio_post.resolve_ffmpeg()
        ffmpeg_ok = True
        ffmpeg_err = ""
    except Exception as exc:
        ffmpeg_path = ""
        ffmpeg_ok = False
        ffmpeg_err = str(exc)

    local_info = local_qwen_engine.check_local_ready(SCRIPTS_DIR, local_model_dir)

    voices_status: dict[str, Any] = {}
    for key, vcfg in (cfg.get("voices") or {}).items():
        fish_cfg = vcfg.get("fish") or {}
        local_cfg = vcfg.get("local") or {}
        ref_rel = str(local_cfg.get("ref_audio") or "")
        ref_path = resolve_asset_path(ref_rel) if ref_rel else None
        voices_status[key] = {
            "display_name": vcfg.get("display_name", key),
            "fish_reference_id": str(fish_cfg.get("reference_id") or ""),
            "fish_search_query": str(fish_cfg.get("search_query") or ""),
            "local_ref_audio": str(ref_path) if ref_path else "",
            "local_ref_exists": bool(ref_path and ref_path.is_file()),
            "local_has_ref_text": bool(str(local_cfg.get("ref_text") or "").strip()),
        }

    sfx_status: dict[str, Any] = {}
    for key, scfg in (cfg.get("sfx") or {}).items():
        sfx_rel = str(scfg.get("file") or "")
        sfx_path = resolve_asset_path(sfx_rel) if sfx_rel else None
        sfx_status[key] = {
            "file": str(sfx_path) if sfx_path else "",
            "exists": bool(sfx_path and sfx_path.is_file()),
            "fallback_text": str(scfg.get("fallback_text") or ""),
        }

    report = {
        "skill_dir": str(SKILL_DIR),
        "config_path": str(CONFIG_PATH),
        "ffmpeg": {"ok": ffmpeg_ok, "path": ffmpeg_path, "error": ffmpeg_err},
        "fish_audio": {
            "api_key_configured": bool(api_key),
            "default_model": os.environ.get("FISH_MODEL") or str(defaults.get("fish_model") or "s2.1-pro-free"),
            "env_file_exists": ENV_PATH.is_file(),
        },
        "local_qwen_tts": local_info,
        "voices": voices_status,
        "sfx": sfx_status,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    print("=== meme-voice-dub 环境体检 ===")
    print(f"技能目录: {SKILL_DIR}")
    print(f"FFmpeg:   {'[OK] ' + ffmpeg_path if ffmpeg_ok else '[MISSING] ' + ffmpeg_err}")
    print(
        f"Fish API: {'[OK] 已配置 FISH_API_KEY' if api_key else '[未配置] 请在 config/.env 或环境变量设置 FISH_API_KEY'}"
        f" (默认模型: {report['fish_audio']['default_model']})"
    )
    if local_info["ready"]:
        cuda_txt = f"CUDA: {local_info['gpu']}" if local_info["cuda"] else "CPU 模式"
        model_txt = (
            f"本地模型: {local_info['local_model_dir']}"
            if local_info["local_model_dir_exists"]
            else f"默认按需拉取: {defaults.get('local_model_id')}"
        )
        print(f"本地引擎: [OK] Qwen3-TTS 已安装 ({local_info['source']}, {cuda_txt}, {model_txt})")
    else:
        print(
            "本地引擎: [未安装] 可按需运行 "
            f'powershell -ExecutionPolicy Bypass -File "{SCRIPTS_DIR / "install_local_engine.ps1"}"'
        )

    print("\n--- 音色状态 ---")
    for key, st in voices_status.items():
        fish_txt = (
            f"Fish已绑定({st['fish_reference_id'][:8]}...)"
            if st["fish_reference_id"]
            else f"Fish待搜索({st['fish_search_query']})"
        )
        local_txt = "本地干音[OK]" if st["local_ref_exists"] else "本地干音[缺失]"
        print(f"  - {key:8s} {st['display_name']} | {fish_txt} | {local_txt}")

    print("\n--- 梗音效槽位 ---")
    for key, st in sfx_status.items():
        flag = "[OK]" if st["exists"] else "[缺失->回退朗读]"
        print(f"  - {key:10s} {flag} {Path(st['file']).name if st['file'] else ''}")

    return 0


def cmd_voices(args: argparse.Namespace) -> int:
    cfg = load_config()
    if args.json:
        print(
            json.dumps(
                {"voices": cfg.get("voices") or {}, "sfx": cfg.get("sfx") or {}},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    print("=== 可用音色 ===")
    for key, vcfg in (cfg.get("voices") or {}).items():
        aliases = "、".join(vcfg.get("aliases") or [])
        fish_id = str((vcfg.get("fish") or {}).get("reference_id") or "")
        ref_rel = str((vcfg.get("local") or {}).get("ref_audio") or "")
        ref_ok = bool(ref_rel and resolve_asset_path(ref_rel).is_file())
        print(f"\n[{key}] {vcfg.get('display_name', key)}")
        print(f"  别名: {aliases}")
        print(f"  默认语速: {vcfg.get('default_speed', 1.0)} | 句间停顿: {vcfg.get('default_pause_sec', 0.22)}s")
        print(f"  Fish 绑定: {fish_id if fish_id else '未绑定（自动搜索或运行 search-fish --bind）'}")
        print(f"  本地干音: {ref_rel} ({'已就绪' if ref_ok else '未放置'})")
        if vcfg.get("style_notes"):
            print(f"  风格建议: {vcfg['style_notes']}")

    print("\n=== 可用音效槽位 ===")
    for key, scfg in (cfg.get("sfx") or {}).items():
        sfile = str(scfg.get("file") or "")
        exists = bool(sfile and resolve_asset_path(sfile).is_file())
        print(
            f"  [sfx:{key}] {scfg.get('caption', '')} -> {sfile} ({'已就绪' if exists else '缺失'})"
        )
    return 0


def cmd_search_fish(args: argparse.Namespace) -> int:
    api_key = os.environ.get("FISH_API_KEY", "").strip()
    try:
        hits = fish_engine.search_models(
            api_key=api_key,
            title=args.query,
            language=args.language,
            self_only=args.self_only,
            page_size=args.limit,
        )
    except fish_engine.FishAudioError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1

    if not hits:
        print(f"未在 Fish Audio 找到匹配 `{args.query}` 的音色模型。")
        return 0

    if args.json and not args.bind:
        print(json.dumps(hits, ensure_ascii=False, indent=2))
        return 0

    print(f"找到 {len(hits)} 个匹配 `{args.query}` 的 Fish Audio 音色模型：")
    for idx, item in enumerate(hits, start=1):
        langs = ",".join(item.get("languages") or []) or "-"
        print(
            f"  {idx:>2}. {item['id']} | {item['title']} | langs={langs} | likes={item['like_count']}"
        )

    if args.bind:
        pick_idx = args.pick - 1
        if pick_idx < 0 or pick_idx >= len(hits):
            print(f"错误：--pick {args.pick} 超出范围（1～{len(hits)}）。", file=sys.stderr)
            return 1
        selected = hits[pick_idx]
        cfg = load_config()
        existing = _find_voice(cfg, args.bind)
        if existing is not None:
            voice_key, voice_cfg = existing
            voice_cfg.setdefault("fish", {})["reference_id"] = selected["id"]
            if args.speed is not None:
                voice_cfg["default_speed"] = float(args.speed)
            save_config(cfg)
            print(
                f"\n已将音色 `{voice_key}` 绑定到 Fish 模型: {selected['title']} ({selected['id']})"
            )
        else:
            new_key = args.bind.strip()
            extra_aliases = [
                a.strip() for a in str(args.aliases or "").split(",") if a.strip()
            ]
            aliases: list[str] = []
            for cand in [new_key, args.query.strip(), selected["title"].strip(), *extra_aliases]:
                if cand and cand not in aliases:
                    aliases.append(cand)
            cfg.setdefault("voices", {})[new_key] = {
                "display_name": selected["title"] or new_key,
                "aliases": aliases,
                "language": "Chinese",
                "default_speed": float(args.speed) if args.speed is not None else 1.0,
                "default_pause_sec": 0.22,
                "fish": {
                    "reference_id": selected["id"],
                    "search_query": args.query.strip(),
                    "fallback_queries": [],
                },
                "local": {
                    "ref_audio": f"assets/voices/{new_key}.wav",
                    "ref_text": "",
                },
                "style_notes": "",
            }
            save_config(cfg)
            print(
                f"\n已新增并绑定音色 `{new_key}` -> {selected['title']} ({selected['id']})"
            )
    return 0


def _next_meaningful_token(
    tokens: list[script_parser.ScriptToken],
    start_idx: int,
) -> script_parser.ScriptToken | None:
    """Return next token after start_idx ignoring pure VoiceSwitchCue directives."""
    for tok in tokens[start_idx + 1 :]:
        if not isinstance(tok, script_parser.VoiceSwitchCue):
            return tok
    return None


def _build_resolved_actions(
    tokens: list[script_parser.ScriptToken],
    cfg: dict[str, Any],
    initial_voice: tuple[str, dict[str, Any]] | None,
    explicit_speed: float | None,
    explicit_pause: float | None,
    fallback_pause: float,
    missing_sfx_policy: str,
    sfx_captions: bool,
    speaker_prefix: bool,
    warnings: list[str],
) -> list[dict[str, Any]]:
    """Flatten tokens into synthesis/sfx/pause actions before invoking TTS engines."""
    actions: list[dict[str, Any]] = []
    current_voice = initial_voice

    def _compute_trailing_pause(idx: int, vcfg: dict[str, Any] | None) -> float:
        nxt = _next_meaningful_token(tokens, idx)
        if nxt is None or isinstance(nxt, script_parser.PauseCue):
            return 0.0
        if explicit_pause is not None:
            return float(explicit_pause)
        if vcfg is not None:
            return float(vcfg.get("default_pause_sec") or fallback_pause)
        return float(fallback_pause)

    def _require_voice(context: str) -> tuple[str, dict[str, Any]]:
        if current_voice is None:
            raise SystemExit(
                f"错误：在 {context} 之前未指定音色。请传 `--voice <音色名>` 或在文案开头写 `[voice:<音色名>]`。"
            )
        return current_voice

    for idx, tok in enumerate(tokens):
        if isinstance(tok, script_parser.VoiceSwitchCue):
            current_voice = resolve_voice(cfg, tok.voice)
            continue

        if isinstance(tok, script_parser.PauseCue):
            actions.append({"kind": "pause", "duration_sec": tok.duration_sec})
            continue

        if isinstance(tok, script_parser.SpeechChunk):
            vkey, vcfg = _require_voice(f"文本「{tok.subtitle_text[:10]}」")
            spd = float(explicit_speed) if explicit_speed is not None else float(vcfg.get("default_speed") or 1.0)
            sub_txt = tok.subtitle_text
            if speaker_prefix and sub_txt:
                sub_txt = f"{_speaker_short_name(vcfg, vkey)}：{sub_txt}"
            actions.append(
                {
                    "kind": "speech",
                    "voice_key": vkey,
                    "voice_cfg": vcfg,
                    "speed": spd,
                    "text_raw": tok.text_raw,
                    "text_plain": tok.text_plain,
                    "subtitle_text": sub_txt,
                    "trailing_pause_sec": _compute_trailing_pause(idx, vcfg),
                }
            )
            continue

        if isinstance(tok, script_parser.SfxCue):
            sfx_key, scfg = resolve_sfx(cfg, tok.name)
            cur_vcfg = current_voice[1] if current_voice is not None else None
            if scfg is None:
                msg = f"未登记的音效槽位 [sfx:{tok.name}]"
                if missing_sfx_policy == "error":
                    raise SystemExit(f"错误：{msg}")
                if missing_sfx_policy == "skip":
                    warnings.append(f"{msg}，已跳过")
                    continue
                vkey, vcfg = _require_voice(f"音效回退 [sfx:{tok.name}]")
                spd = float(explicit_speed) if explicit_speed is not None else float(vcfg.get("default_speed") or 1.0)
                fallback_text = f"{tok.name}！"
                warnings.append(f"{msg}，已回退用当前音色朗读：{fallback_text}")
                actions.append(
                    {
                        "kind": "speech",
                        "voice_key": vkey,
                        "voice_cfg": vcfg,
                        "speed": spd,
                        "text_raw": fallback_text,
                        "text_plain": fallback_text,
                        "subtitle_text": f"（{tok.name}）" if sfx_captions else "",
                        "trailing_pause_sec": _compute_trailing_pause(idx, vcfg),
                    }
                )
                continue

            sfx_path = resolve_asset_path(str(scfg.get("file") or ""))
            gain_db = float(tok.gain_db) if tok.gain_db is not None else float(scfg.get("gain_db") or 0.0)
            caption = str(scfg.get("caption") or f"（{sfx_key}）") if sfx_captions else ""
            if sfx_path.is_file():
                actions.append(
                    {
                        "kind": "sfx",
                        "sfx_key": sfx_key,
                        "path": sfx_path,
                        "gain_db": gain_db,
                        "subtitle_text": caption,
                        "trailing_pause_sec": _compute_trailing_pause(idx, cur_vcfg),
                    }
                )
            else:
                msg = f"音效文件缺失: {sfx_path} ([sfx:{tok.name}])"
                if missing_sfx_policy == "error":
                    raise SystemExit(f"错误：{msg}")
                if missing_sfx_policy == "skip":
                    warnings.append(f"{msg}，已跳过")
                    continue
                vkey, vcfg = _require_voice(f"音效回退 [sfx:{tok.name}]")
                spd = float(explicit_speed) if explicit_speed is not None else float(vcfg.get("default_speed") or 1.0)
                fallback_text = str(scfg.get("fallback_text") or f"{sfx_key}！")
                warnings.append(f"{msg}，已回退用当前音色朗读：{fallback_text}")
                actions.append(
                    {
                        "kind": "speech",
                        "voice_key": vkey,
                        "voice_cfg": vcfg,
                        "speed": spd,
                        "text_raw": fallback_text,
                        "text_plain": fallback_text,
                        "subtitle_text": caption,
                        "trailing_pause_sec": _compute_trailing_pause(idx, vcfg),
                    }
                )
    return actions


def cmd_synth(args: argparse.Namespace) -> int:
    cfg = load_config()
    defaults = cfg.get("defaults") or {}
    initial_voice = resolve_voice(cfg, args.voice) if args.voice else None

    if args.text_file:
        text = Path(args.text_file).read_text(encoding="utf-8-sig")
    else:
        text = args.text

    max_chars = int(args.max_chars or defaults.get("max_chars_per_segment") or 22)
    explicit_speed = float(args.speed) if args.speed is not None else None
    explicit_pause = float(args.pause) if args.pause is not None else None
    fallback_pause = float(defaults.get("segment_pause_sec") or 0.22)
    sr = int(defaults.get("sample_rate") or 44100)
    missing_sfx_policy = args.missing_sfx or str(defaults.get("missing_sfx") or "tts_fallback")
    loudnorm = not args.no_loudnorm and bool(defaults.get("loudnorm", True))
    target_lufs = float(defaults.get("target_lufs") or -14.0)
    true_peak_db = float(defaults.get("true_peak_db") or -1.5)
    lra = float(defaults.get("lra") or 11.0)
    mp3_bitrate = str(defaults.get("mp3_bitrate") or "192k")
    sfx_captions = not args.no_sfx_captions
    speaker_prefix = bool(args.speaker_prefix)

    tokens = script_parser.parse_script(text, max_chars=max_chars)
    if not tokens:
        raise SystemExit("错误：输入文本解析后为空。")

    warnings: list[str] = []
    actions = _build_resolved_actions(
        tokens=tokens,
        cfg=cfg,
        initial_voice=initial_voice,
        explicit_speed=explicit_speed,
        explicit_pause=explicit_pause,
        fallback_pause=fallback_pause,
        missing_sfx_policy=missing_sfx_policy,
        sfx_captions=sfx_captions,
        speaker_prefix=speaker_prefix,
        warnings=warnings,
    )
    if not actions:
        raise SystemExit("错误：没有可合成的语音或音效片段。")

    speech_actions = [a for a in actions if a["kind"] == "speech"]
    active_voices_map: dict[str, dict[str, Any]] = {}
    for a in speech_actions:
        active_voices_map.setdefault(a["voice_key"], a["voice_cfg"])
    if not active_voices_map and initial_voice is not None:
        active_voices_map[initial_voice[0]] = initial_voice[1]
    active_voices = list(active_voices_map.items())
    voices_used = [k for k, _ in active_voices]
    primary_voice_key = voices_used[0] if voices_used else (initial_voice[0] if initial_voice else "")

    api_key = os.environ.get("FISH_API_KEY", "").strip()
    local_model_dir = (
        args.local_model
        or os.environ.get("QWEN_TTS_MODEL_DIR", "").strip()
        or str(defaults.get("local_model_dir") or "").strip()
    )
    ref_audio_override = Path(args.ref_audio) if args.ref_audio else None

    # Lazy local-engine probe avoids spawning a subprocess when Fish Audio handles the run.
    engine_used, _ = _select_engine(
        requested=args.engine,
        api_key=api_key,
        active_voices=active_voices,
        ref_audio_override=ref_audio_override,
        local_info_fn=lambda: local_qwen_engine.check_local_ready(SCRIPTS_DIR, local_model_dir),
    )

    speech_audios: dict[int, np.ndarray] = {}
    fish_ref_ids_used: dict[str, str] = {}
    fish_model_used = ""
    bgm_applied = False

    with tempfile.TemporaryDirectory(prefix="meme_dub_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)

        if engine_used == "fish":
            fish_model_used = (
                args.fish_model
                or os.environ.get("FISH_MODEL", "").strip()
                or str(defaults.get("fish_model") or "s2.1-pro-free")
            )
            delay_sec = float(defaults.get("fish_request_delay_sec") or 0.35)
            config_dirty = False

            for vkey, vcfg in active_voices:
                if args.reference_id and len(active_voices) == 1:
                    fish_ref_ids_used[vkey] = args.reference_id.strip()
                    continue
                try:
                    ref_id, matched_title, was_auto = fish_engine.resolve_reference_id(
                        api_key, vcfg
                    )
                except fish_engine.FishAudioError as exc:
                    print(f"错误: {exc}", file=sys.stderr)
                    return 1
                fish_ref_ids_used[vkey] = ref_id
                if was_auto:
                    warnings.append(f"自动匹配 Fish 音色 [{vkey}]: {matched_title} ({ref_id})")
                    if args.auto_bind:
                        cfg["voices"][vkey].setdefault("fish", {})["reference_id"] = ref_id
                        config_dirty = True
            if config_dirty:
                save_config(cfg)

            with fish_engine.create_client() as client:
                for s_idx, action in enumerate(speech_actions):
                    if s_idx > 0 and delay_sec > 0:
                        time.sleep(delay_sec)
                    vkey = action["voice_key"]
                    spd = float(action["speed"])
                    try:
                        wav_bytes, need_local_speed = fish_engine.synthesize_wav(
                            api_key=api_key,
                            text=action["text_raw"],
                            reference_id=fish_ref_ids_used[vkey],
                            model=fish_model_used,
                            speed=spd,
                            client=client,
                        )
                    except fish_engine.FishAudioError as exc:
                        print(f"错误: {exc}", file=sys.stderr)
                        return 1
                    chunk_wav = tmp_dir / f"fish_{s_idx:04d}.wav"
                    chunk_wav.write_bytes(wav_bytes)
                    clip = audio_post.load_audio_mono(chunk_wav, target_sr=sr)
                    if need_local_speed and abs(spd - 1.0) > 0.01:
                        clip = audio_post.apply_speed_atempo(clip, sr, spd)
                    speech_audios[id(action)] = clip

        elif engine_used == "local":
            model_id_or_path = (
                local_model_dir
                if local_model_dir
                else str(defaults.get("local_model_id") or "Qwen/Qwen3-TTS-12Hz-0.6B-Base")
            )
            if speech_actions:
                speakers_payload: dict[str, dict[str, Any]] = {}
                for vkey, vcfg in active_voices:
                    local_cfg = vcfg.get("local") or {}
                    ref_audio = (
                        ref_audio_override
                        if ref_audio_override and len(active_voices) == 1
                        else resolve_asset_path(str(local_cfg.get("ref_audio") or ""))
                    )
                    ref_text = (
                        args.ref_text
                        if args.ref_text is not None and len(active_voices) == 1
                        else str(local_cfg.get("ref_text") or "").strip()
                    )
                    speakers_payload[vkey] = {
                        "ref_audio": ref_audio,
                        "ref_text": ref_text,
                        "language": str(vcfg.get("language") or "Chinese"),
                    }
                try:
                    wav_paths = local_qwen_engine.synthesize_multi_speaker_batch(
                        scripts_dir=SCRIPTS_DIR,
                        items=[
                            {"voice_key": a["voice_key"], "text": a["text_plain"]}
                            for a in speech_actions
                        ],
                        speakers=speakers_payload,
                        model_id_or_path=model_id_or_path,
                        work_dir=tmp_dir,
                    )
                except local_qwen_engine.LocalQwenError as exc:
                    print(f"错误: {exc}", file=sys.stderr)
                    return 1
                for action, wav_path in zip(speech_actions, wav_paths):
                    clip = audio_post.load_audio_mono(wav_path, target_sr=sr)
                    spd = float(action["speed"])
                    if abs(spd - 1.0) > 0.01:
                        clip = audio_post.apply_speed_atempo(clip, sr, spd)
                    speech_audios[id(action)] = clip

        elif engine_used == "mock":
            for action in speech_actions:
                clip = mock_engine.synthesize_mock(
                    text=action["text_plain"],
                    voice_key=action["voice_key"],
                    sr=sr,
                    speed=float(action["speed"]),
                )
                speech_audios[id(action)] = clip
        else:
            raise SystemExit(f"错误：不支持的引擎 `{engine_used}`。")

        events: list[audio_post.RenderedEvent] = []
        for action in actions:
            kind = action["kind"]
            if kind == "pause":
                events.append(
                    audio_post.RenderedEvent(
                        kind="pause",
                        audio=None,
                        duration_sec=float(action["duration_sec"]),
                    )
                )
            elif kind == "sfx":
                sfx_clip = audio_post.load_audio_mono(action["path"], target_sr=sr)
                sfx_clip = audio_post.apply_gain_db(sfx_clip, float(action["gain_db"]))
                events.append(
                    audio_post.RenderedEvent(
                        kind="sfx",
                        audio=sfx_clip,
                        subtitle_text=action["subtitle_text"],
                        trailing_pause_sec=float(action["trailing_pause_sec"]),
                    )
                )
            elif kind == "speech":
                events.append(
                    audio_post.RenderedEvent(
                        kind="speech",
                        audio=speech_audios[id(action)],
                        subtitle_text=action["subtitle_text"],
                        trailing_pause_sec=float(action["trailing_pause_sec"]),
                    )
                )

        # Avoid trailing silence if the very last event had a trailing pause
        if events and events[-1].trailing_pause_sec > 0:
            last = events[-1]
            events[-1] = audio_post.RenderedEvent(
                kind=last.kind,
                audio=last.audio,
                duration_sec=last.duration_sec,
                subtitle_text=last.subtitle_text,
                trailing_pause_sec=0.0,
            )

        stitched, subtitles = audio_post.stitch_timeline(events, sr=sr)

        if args.bgm:
            stitched = audio_post.mix_bgm(
                voice_audio=stitched,
                sr=sr,
                bgm_path=Path(args.bgm),
                bgm_gain_db=float(args.bgm_vol),
                fade_sec=float(args.bgm_fade),
            )
            bgm_applied = True

        out_path = Path(args.out)
        export_meta = audio_post.export_audio(
            audio=stitched,
            sr=sr,
            out_path=out_path,
            loudnorm=loudnorm,
            target_lufs=target_lufs,
            true_peak_db=true_peak_db,
            lra=lra,
            mp3_bitrate=mp3_bitrate,
        )

    srt_path_str: str | None = None
    if args.srt or args.srt_out:
        srt_target = Path(args.srt_out) if args.srt_out else out_path.with_suffix(".srt")
        srt_path_str = str(srt_writer.write_srt(subtitles, srt_target))

    summary = {
        "audio_path": export_meta["path"],
        "srt_path": srt_path_str,
        "duration_sec": export_meta["duration_sec"],
        "sample_rate": export_meta["sample_rate"],
        "size_bytes": export_meta["size_bytes"],
        "loudnorm_applied": export_meta["loudnorm_applied"],
        "bgm_applied": bgm_applied,
        "voice": primary_voice_key,
        "voices_used": voices_used,
        "engine_used": engine_used,
        "fish_model": fish_model_used or None,
        "fish_reference_id": fish_ref_ids_used.get(primary_voice_key) or None,
        "fish_reference_ids": fish_ref_ids_used or None,
        "segments_count": len(speech_actions),
        "subtitles_count": len(subtitles),
        "warnings": warnings,
    }

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"生成完成: {summary['audio_path']}")
        print(
            f"  音色: {', '.join(voices_used)} | 引擎: {engine_used}"
            f" | 时长: {summary['duration_sec']:.2f}s"
            f" | BGM: {'是' if bgm_applied else '否'}"
            f" | 响度归一化: {'是' if summary['loudnorm_applied'] else '否'}"
        )
        if srt_path_str:
            print(f"  字幕: {srt_path_str} ({len(subtitles)} 条)")
        for w in warnings:
            print(f"  [提示] {w}")
    return 0


def cmd_extract_ref(args: argparse.Namespace) -> int:
    input_path = Path(args.input)
    name = args.name.strip()
    if not name:
        raise SystemExit("错误：--name 不能为空。")

    rel_target = f"assets/{'voices' if args.type == 'voice' else 'sfx'}/{name}.wav"
    out_path = SKILL_DIR / rel_target

    meta = audio_post.extract_reference_clip(
        input_path=input_path,
        out_path=out_path,
        start=args.start,
        duration=args.duration,
        sr=24000 if args.type == "voice" else 44100,
        normalize=not args.no_normalize,
    )

    cfg = load_config()
    if args.type == "voice":
        voices = cfg.setdefault("voices", {})
        entry = voices.setdefault(
            name,
            {
                "display_name": name,
                "aliases": [name],
                "language": "Chinese",
                "default_speed": 1.0,
                "default_pause_sec": 0.22,
                "fish": {"reference_id": "", "search_query": name, "fallback_queries": []},
                "local": {"ref_audio": rel_target, "ref_text": ""},
                "style_notes": "",
            },
        )
        entry.setdefault("local", {})["ref_audio"] = rel_target
        if args.ref_text is not None:
            entry["local"]["ref_text"] = args.ref_text
    else:
        sfx_map = cfg.setdefault("sfx", {})
        entry = sfx_map.setdefault(
            name,
            {
                "file": rel_target,
                "gain_db": 0.0,
                "caption": f"（{name}）",
                "fallback_text": f"{name}！",
                "aliases": [],
            },
        )
        entry["file"] = rel_target

    save_config(cfg)

    if args.json:
        print(json.dumps({**meta, "registered_as": f"{args.type}:{name}"}, ensure_ascii=False, indent=2))
    else:
        print(f"已截取并登记 {args.type}:{name}")
        print(f"  输出: {meta['path']} ({meta['duration_sec']:.2f}s, {meta['sample_rate']}Hz, mono)")
        print(f"  已更新配置: {CONFIG_PATH}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dub.py",
        description="双引擎梗音色配音 CLI（Fish Audio 云端 + 本地 Qwen3-TTS）",
    )
    parser.add_argument("--version", action="version", version=f"meme-voice-dub {VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="检查 FFmpeg、Fish API、本地模型、音色与音效就绪状态")
    p_doc.add_argument("--json", action="store_true", help="输出 JSON 格式报告")
    p_doc.set_defaults(func=cmd_doctor)

    p_voices = sub.add_parser("voices", help="列出所有可用音色、别名和音效槽位")
    p_voices.add_argument("--json", action="store_true", help="输出 JSON 格式")
    p_voices.set_defaults(func=cmd_voices)

    p_cfg = sub.add_parser("config-fish", help="写入并校验 Fish Audio API Key 到 config/.env")
    p_cfg.add_argument("--api-key", required=True, help="Fish Audio API Key（从 fish.audio/app/api-keys 获取）")
    p_cfg.add_argument("--model", default="s2.1-pro-free", help="默认模型（默认免费档 s2.1-pro-free）")
    p_cfg.add_argument("--no-verify", action="store_true", help="跳过在线校验")
    p_cfg.add_argument("--json", action="store_true", help="输出 JSON 格式")
    p_cfg.set_defaults(func=cmd_config_fish)

    p_search = sub.add_parser("search-fish", help="搜索 Fish Audio 音色模型并绑定或新增到 voices.yaml")
    p_search.add_argument("query", help="搜索关键词，如：凑企鹅、哈基米、曼波、派蒙")
    p_search.add_argument("--language", default=None, help="可选语言过滤，如 zh、ja、en")
    p_search.add_argument("--limit", type=int, default=10, help="返回条数（默认 10）")
    p_search.add_argument("--self-only", action="store_true", help="仅搜索自己账号下的模型")
    p_search.add_argument("--bind", default=None, help="绑定到已有音色键，或不存在时自动新增该音色键（如 paimon）")
    p_search.add_argument("--pick", type=int, default=1, help="绑定第几个搜索结果（从 1 开始，默认 1）")
    p_search.add_argument("--aliases", default=None, help="新增音色时的额外别名（逗号分隔）")
    p_search.add_argument("--speed", type=float, default=None, help="绑定/新增音色时的默认语速")
    p_search.add_argument("--json", action="store_true", help="输出 JSON 格式")
    p_search.set_defaults(func=cmd_search_fish)

    p_synth = sub.add_parser("synth", help="生成视频配音音频（支持多角色切换、BGM 混音与同步 SRT）")
    p_synth.add_argument("--voice", default=None, help="默认音色键或别名（若文案以 [voice:...] 开头可省略）")
    text_group = p_synth.add_mutually_exclusive_group(required=True)
    text_group.add_argument("--text", help="要合成的文案文本")
    text_group.add_argument("--text-file", help="UTF-8/UTF-8-BOM 文案文件路径（推荐）")
    p_synth.add_argument("--out", required=True, help="输出音频路径（支持 .mp3 / .wav）")
    p_synth.add_argument("--engine", choices=["auto", "fish", "local", "mock"], default="auto")
    p_synth.add_argument("--fish-model", default=None, help="如 s2.1-pro-free / s3-pro / s2.1-pro")
    p_synth.add_argument("--reference-id", default=None, help="临时覆盖 Fish Audio reference_id（单音色时生效）")
    p_synth.add_argument("--auto-bind", action="store_true", help="自动搜索到 Fish 模型时写入 voices.yaml")
    p_synth.add_argument("--ref-audio", default=None, help="临时覆盖本地克隆参考干音路径（单音色时生效）")
    p_synth.add_argument("--ref-text", default=None, help="临时覆盖本地克隆参考台词（单音色时生效）")
    p_synth.add_argument("--local-model", default=None, help="临时覆盖本地 Qwen3-TTS 模型 ID 或目录")
    p_synth.add_argument("--speed", type=float, default=None, help="全局覆盖语速倍率（默认取各音色预设）")
    p_synth.add_argument("--pause", type=float, default=None, help="全局覆盖句间停顿秒数（默认取各音色预设）")
    p_synth.add_argument("--max-chars", type=int, default=None, help="单段字幕最大字数（默认 22）")
    p_synth.add_argument("--bgm", default=None, help="可选背景音乐文件（自动循环/裁剪并淡入淡出）")
    p_synth.add_argument("--bgm-vol", type=float, default=-18.0, help="BGM 相对人声的 dB 音量（默认 -18）")
    p_synth.add_argument("--bgm-fade", type=float, default=1.2, help="BGM 淡入淡出时长秒数（默认 1.2）")
    p_synth.add_argument("--no-loudnorm", action="store_true", help="关闭 -14 LUFS 响度归一化")
    p_synth.add_argument("--srt", action="store_true", help="在输出音频同目录生成同名 .srt 字幕")
    p_synth.add_argument("--srt-out", default=None, help="自定义 .srt 输出路径")
    p_synth.add_argument("--speaker-prefix", action="store_true", help="SRT 字幕前添加角色名前缀（适合多人小剧场）")
    p_synth.add_argument("--sfx-captions", action="store_true", default=True, help="SRT 中包含音效字幕（默认开启）")
    p_synth.add_argument("--no-sfx-captions", action="store_true", help="SRT 中隐藏音效字幕")
    p_synth.add_argument(
        "--missing-sfx",
        choices=["tts_fallback", "skip", "error"],
        default=None,
        help="音效文件缺失时的处理方式",
    )
    p_synth.add_argument("--json", action="store_true", help="输出结构化 JSON 结果")
    p_synth.set_defaults(func=cmd_synth)

    p_ext = sub.add_parser("extract-ref", help="从本地视频/音频截取参考干音或梗音效并登记到 voices.yaml")
    p_ext.add_argument("--input", required=True, help="输入视频或音频路径")
    p_ext.add_argument("--type", choices=["voice", "sfx"], required=True, help="类型：voice 或 sfx")
    p_ext.add_argument("--name", required=True, help="注册名，如 couqie / hajimi / gugugaga")
    p_ext.add_argument("--start", default=None, help="起始时间，如 00:05 或 12.5")
    p_ext.add_argument("--duration", type=float, default=None, help="截取时长（秒）")
    p_ext.add_argument("--ref-text", default=None, help="参考干音对应的逐字台词（仅 voice 推荐）")
    p_ext.add_argument("--no-normalize", action="store_true", help="关闭响度预处理与高通滤波")
    p_ext.add_argument("--json", action="store_true", help="输出 JSON 结果")
    p_ext.set_defaults(func=cmd_extract_ref)

    return parser


def main(argv: list[str] | None = None) -> int:
    _force_utf8_stdio()
    load_env_file(ENV_PATH)
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
