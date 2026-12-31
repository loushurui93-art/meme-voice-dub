"""Automated verification suite for meme-voice-dub."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import httpx
import numpy as np
import pytest
import soundfile as sf

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import dub  # noqa: E402
from engines import fish_engine  # noqa: E402
from pipeline import audio_post, script_parser, srt_writer  # noqa: E402


def _parse_srt(text: str) -> list[tuple[int, float, float, str]]:
    pattern = re.compile(
        r"(\d+)\s*\n"
        r"(\d{2}):(\d{2}):(\d{2}),(\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2}),(\d{3})\s*\n"
        r"([^\n]+)",
        re.MULTILINE,
    )
    entries = []
    for m in pattern.finditer(text):
        idx = int(m.group(1))
        s = int(m.group(2)) * 3600 + int(m.group(3)) * 60 + int(m.group(4)) + int(m.group(5)) / 1000.0
        e = int(m.group(6)) * 3600 + int(m.group(7)) * 60 + int(m.group(8)) + int(m.group(9)) / 1000.0
        entries.append((idx, s, e, m.group(10).strip()))
    return entries


def test_script_parser_directives_and_tags() -> None:
    sample = (
        "[sigh] 今天写代码又报错了……真的好累啊，明明刚才还能跑起来的，怎么一改就炸了呢？"
        "[pause:0.5s] 【sfx:咕咕嘎嘎 vol=+2dB】 Hello world this is a test [chuckle]!"
    )
    tokens = script_parser.parse_script(sample, max_chars=18)

    speech_tokens = [t for t in tokens if isinstance(t, script_parser.SpeechChunk)]
    pause_tokens = [t for t in tokens if isinstance(t, script_parser.PauseCue)]
    sfx_tokens = [t for t in tokens if isinstance(t, script_parser.SfxCue)]

    assert len(speech_tokens) >= 3
    assert len(pause_tokens) == 1 and abs(pause_tokens[0].duration_sec - 0.5) < 1e-6
    assert len(sfx_tokens) == 1
    assert sfx_tokens[0].name == "咕咕嘎嘎"
    assert sfx_tokens[0].gain_db == 2.0

    # Fish emotion tags preserved in text_raw, stripped from text_plain and subtitle_text
    assert any("[sigh]" in t.text_raw for t in speech_tokens)
    assert any("[chuckle]" in t.text_raw for t in speech_tokens)
    for t in speech_tokens:
        assert "[sigh]" not in t.text_plain
        assert "[chuckle]" not in t.text_plain
        assert "[sigh]" not in t.subtitle_text
        assert "[chuckle]" not in t.subtitle_text


def test_doctor_and_voices_cli_utf8() -> None:
    doc_proc = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "dub.py"), "doctor", "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert doc_proc.returncode == 0, doc_proc.stderr
    report = json.loads(doc_proc.stdout)
    assert report["ffmpeg"]["ok"] is True
    assert "couqie" in report["voices"]
    assert "hajimi" in report["voices"]
    assert "manbo" in report["voices"]

    voices_proc = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "dub.py"), "voices"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert voices_proc.returncode == 0, voices_proc.stderr
    assert "凑企鹅" in voices_proc.stdout
    assert "哈基米" in voices_proc.stdout
    assert "曼波" in voices_proc.stdout


def test_synth_mock_mp3_wav_srt_and_loudnorm(tmp_path: Path) -> None:
    script_file = tmp_path / "script.txt"
    script_file.write_text(
        "[sigh] 今天又写 bug 了……[pause:0.4s] 好想变成一只企鹅啊！[sfx:gugugaga]",
        encoding="utf-8",
    )
    out_mp3 = tmp_path / "couqie_test.mp3"
    out_wav = tmp_path / "couqie_test.wav"
    out_srt = tmp_path / "couqie_test.srt"

    # Default missing-sfx policy is tts_fallback
    proc_mp3 = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "dub.py"),
            "synth",
            "--engine",
            "mock",
            "--voice",
            "凑企鹅",
            "--text-file",
            str(script_file),
            "--out",
            str(out_mp3),
            "--srt-out",
            str(out_srt),
            "--json",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc_mp3.returncode == 0, proc_mp3.stderr
    meta = json.loads(proc_mp3.stdout)
    assert out_mp3.is_file() and out_mp3.stat().st_size > 1000
    assert out_srt.is_file()
    assert meta["loudnorm_applied"] is True
    assert meta["voice"] == "couqie"
    assert meta["engine_used"] == "mock"
    assert any("gugugaga" in w for w in meta["warnings"])

    # Verify SRT format, stripped tags, SFX caption, and exact timing alignment
    srt_text = out_srt.read_text(encoding="utf-8")
    assert "[sigh]" not in srt_text
    assert "（咕咕嘎嘎）" in srt_text
    entries = _parse_srt(srt_text)
    assert len(entries) >= 3
    for i in range(len(entries) - 1):
        assert entries[i][2] <= entries[i + 1][1] + 1e-3

    # Verify generated MP3 is actually decodable by FFmpeg and duration matches SRT end
    decoded = audio_post.load_audio_mono(out_mp3, target_sr=44100)
    decoded_dur = decoded.shape[0] / 44100.0
    assert abs(decoded_dur - entries[-1][2]) <= 0.25

    # Also test WAV export + skip missing SFX policy
    proc_wav = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "dub.py"),
            "synth",
            "--engine",
            "mock",
            "--voice",
            "曼波",
            "--text-file",
            str(script_file),
            "--out",
            str(out_wav),
            "--missing-sfx",
            "skip",
            "--srt",
            "--json",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc_wav.returncode == 0, proc_wav.stderr
    wav_meta = json.loads(proc_wav.stdout)
    assert out_wav.is_file() and out_wav.stat().st_size > 1000
    assert wav_meta["srt_path"] is not None
    wav_srt_text = Path(wav_meta["srt_path"]).read_text(encoding="utf-8")
    assert "（咕咕嘎嘎）" not in wav_srt_text


def test_synth_real_sfx_mixing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Create a real temporary SFX WAV and test mixing without polluting skill assets/
    sfx_wav = tmp_path / "custom_gugu.wav"
    sr = 44100
    t = np.linspace(0.0, 0.35, int(sr * 0.35), endpoint=False, dtype=np.float32)
    sf.write(str(sfx_wav), 0.3 * np.sin(2.0 * np.pi * 880.0 * t), sr)

    cfg = dub.load_config()
    cfg["sfx"]["gugugaga"]["file"] = str(sfx_wav)
    monkeypatch.setattr(dub, "load_config", lambda: cfg)

    out_wav = tmp_path / "mixed.wav"
    out_srt = tmp_path / "mixed.srt"
    rc = dub.main(
        [
            "synth",
            "--engine",
            "mock",
            "--voice",
            "couqie",
            "--text",
            "测试真实音效混音[sfx:gugugaga vol=-3dB]",
            "--out",
            str(out_wav),
            "--srt-out",
            str(out_srt),
        ]
    )
    assert rc == 0
    assert out_wav.is_file()
    entries = _parse_srt(out_srt.read_text(encoding="utf-8"))
    assert entries[-1][3] == "（咕咕嘎嘎）"
    # SFX cue duration matches our 0.35s WAV
    assert abs((entries[-1][2] - entries[-1][1]) - 0.35) < 0.03


def test_extract_ref_clip(tmp_path: Path) -> None:
    src_wav = tmp_path / "src_stereo.wav"
    out_wav = tmp_path / "ref_mono.wav"
    sr = 48000
    t = np.linspace(0.0, 3.0, sr * 3, endpoint=False, dtype=np.float32)
    stereo = np.stack([0.25 * np.sin(2.0 * np.pi * 440.0 * t), 0.25 * np.sin(2.0 * np.pi * 440.0 * t)], axis=1)
    sf.write(str(src_wav), stereo, sr)

    meta = audio_post.extract_reference_clip(
        input_path=src_wav,
        out_path=out_wav,
        start="00:00.5",
        duration=1.2,
        sr=24000,
        normalize=True,
    )
    assert out_wav.is_file()
    assert meta["sample_rate"] == 24000
    assert meta["channels"] == 1
    assert abs(meta["duration_sec"] - 1.2) < 0.08


def test_fish_engine_search_retry_and_prosody_fallback() -> None:
    # 1. Model search parsing
    def search_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/model"
        assert request.url.params.get("title") == "凑企鹅"
        assert request.headers.get("Authorization") == "Bearer test-key"
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "_id": "model-123",
                        "title": "凑企鹅 2.0",
                        "description": "高松灯企鹅配音",
                        "languages": ["zh"],
                        "like_count": 999,
                        "task_count": 5000,
                    }
                ]
            },
        )

    hits = fish_engine.search_models(
        api_key="test-key",
        title="凑企鹅",
        transport=httpx.MockTransport(search_handler),
    )
    assert len(hits) == 1
    assert hits[0]["id"] == "model-123"
    assert hits[0]["title"] == "凑企鹅 2.0"

    # 2. TTS: first 429 retry, then 400 with prosody -> fallback without prosody -> 200
    calls: list[dict] = []

    def tts_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        calls.append({"headers": dict(request.headers), "body": body})
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "0.1"}, text="rate limited")
        if len(calls) == 2:
            assert "prosody" in body
            return httpx.Response(400, text="prosody not supported on free tier")
        assert "prosody" not in body
        return httpx.Response(200, content=b"RIFF_FAKE_WAV_BYTES")

    wav_bytes, need_local_speed = fish_engine.synthesize_wav(
        api_key="test-key",
        text="[sigh] 测试",
        reference_id="model-123",
        model="s2.1-pro-free",
        speed=1.15,
        transport=httpx.MockTransport(tts_handler),
        sleep_fn=lambda _: None,
    )
    assert wav_bytes == b"RIFF_FAKE_WAV_BYTES"
    assert need_local_speed is True
    assert len(calls) == 3
    assert calls[0]["headers"]["model"] == "s2.1-pro-free"


def test_config_fish_writes_env_and_masks_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_env = tmp_path / "config" / ".env"
    monkeypatch.setattr(dub, "ENV_PATH", fake_env)

    secret_key = "sk-fish-TEST_FAKE_SECRET_VALUE_9876"
    called: list[str] = []

    def fake_search(api_key: str, title: str, page_size: int = 1):
        called.append(api_key)
        return [{"id": "m1", "title": "高松灯（企鹅）"}]

    monkeypatch.setattr(fish_engine, "search_models", fake_search)

    rc = dub.main(["config-fish", "--api-key", secret_key, "--json"])
    assert rc == 0
    assert called == [secret_key]
    assert fake_env.is_file()
    content = fake_env.read_text(encoding="utf-8")
    assert f"FISH_API_KEY={secret_key}" in content
    assert "FISH_MODEL=s2.1-pro-free" in content
    assert (tmp_path / "config" / ".gitignore").is_file()

    out = capsys.readouterr().out
    assert secret_key not in out
    payload = json.loads(out)
    assert payload["verified"] is True
    assert payload["fish_model"] == "s2.1-pro-free"
    assert "9876" in payload["api_key_masked"]

    # Also test --no-verify
    rc2 = dub.main(["config-fish", "--api-key", secret_key, "--model", "s3-pro", "--no-verify"])
    assert rc2 == 0
    assert "FISH_MODEL=s3-pro" in fake_env.read_text(encoding="utf-8")
    out2 = capsys.readouterr().out
    assert secret_key not in out2


def test_explicit_pause_does_not_double_count(tmp_path: Path) -> None:
    out_wav = tmp_path / "pause_check.wav"
    out_srt = tmp_path / "pause_check.srt"
    rc = dub.main(
        [
            "synth",
            "--engine",
            "mock",
            "--voice",
            "couqie",
            "--text",
            "第一句[pause:0.5s]第二句",
            "--out",
            str(out_wav),
            "--srt-out",
            str(out_srt),
        ]
    )
    assert rc == 0
    entries = _parse_srt(out_srt.read_text(encoding="utf-8"))
    assert len(entries) == 2
    gap = entries[1][1] - entries[0][2]
    # Exact 0.50s gap, NOT default_pause_sec (0.28s) + 0.50s = 0.78s
    assert abs(gap - 0.50) < 0.02


def test_utf8_bom_text_file(tmp_path: Path) -> None:
    script_file = tmp_path / "bom_script.txt"
    script_file.write_text("你好呀，这是带BOM的文件！", encoding="utf-8-sig")
    assert script_file.read_bytes().startswith(b"\xef\xbb\xbf")

    out_wav = tmp_path / "bom.wav"
    out_srt = tmp_path / "bom.srt"
    rc = dub.main(
        [
            "synth",
            "--engine",
            "mock",
            "--voice",
            "hajimi",
            "--text-file",
            str(script_file),
            "--out",
            str(out_wav),
            "--srt-out",
            str(out_srt),
        ]
    )
    assert rc == 0
    srt_text = out_srt.read_text(encoding="utf-8")
    assert "\ufeff" not in srt_text
    assert "你好呀" in srt_text


def test_multi_speaker_dialogue_mock_and_fish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # 1. Mock multi-speaker without --voice (starts with [voice:...]) + --speaker-prefix
    out_mp3 = tmp_path / "dialogue.mp3"
    out_srt = tmp_path / "dialogue.srt"
    rc = dub.main(
        [
            "synth",
            "--engine",
            "mock",
            "--text",
            "[voice:couqie] 你好……[pause:0.3s][voice:manbo] 曼波来啦！",
            "--out",
            str(out_mp3),
            "--srt-out",
            str(out_srt),
            "--speaker-prefix",
            "--json",
        ]
    )
    assert rc == 0
    meta = json.loads(capsys.readouterr().out)
    assert meta["voices_used"] == ["couqie", "manbo"]
    assert meta["voice"] == "couqie"
    entries = _parse_srt(out_srt.read_text(encoding="utf-8"))
    assert len(entries) == 2
    assert entries[0][3].startswith("凑企鹅：")
    assert entries[1][3].startswith("曼波：")
    assert abs((entries[1][1] - entries[0][2]) - 0.30) < 0.02

    # 2. Fish multi-speaker: verifies distinct reference_id per speaker & single keep-alive client
    sr = 24000
    t = np.linspace(0.0, 0.3, int(sr * 0.3), endpoint=False, dtype=np.float32)
    fake_wav_path = tmp_path / "tiny.wav"
    sf.write(str(fake_wav_path), 0.2 * np.sin(2.0 * np.pi * 440.0 * t), sr, subtype="PCM_16")
    fake_wav_bytes = fake_wav_path.read_bytes()

    sent_refs: list[str] = []
    client_creations = 0
    real_create_client = fish_engine.create_client

    def tts_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        sent_refs.append(body["reference_id"])
        return httpx.Response(200, content=fake_wav_bytes)

    def fake_create_client(*args, **kwargs):
        nonlocal client_creations
        client_creations += 1
        return real_create_client(transport=httpx.MockTransport(tts_handler))

    monkeypatch.setenv("FISH_API_KEY", "sk-fish-TEST_KEY")
    monkeypatch.setattr(fish_engine, "create_client", fake_create_client)

    cfg = dub.load_config()
    cfg["defaults"]["fish_request_delay_sec"] = 0.0
    cfg["voices"]["couqie"]["fish"]["reference_id"] = "ref-couqie-id"
    cfg["voices"]["manbo"]["fish"]["reference_id"] = "ref-manbo-id"
    monkeypatch.setattr(dub, "load_config", lambda: cfg)

    out_fish = tmp_path / "dialogue_fish.wav"
    rc_fish = dub.main(
        [
            "synth",
            "--engine",
            "fish",
            "--text",
            "[voice:couqie] 你好……[voice:manbo] 曼波来啦！",
            "--out",
            str(out_fish),
            "--json",
        ]
    )
    assert rc_fish == 0
    assert client_creations == 1
    assert sent_refs == ["ref-couqie-id", "ref-manbo-id"]
    fish_meta = json.loads(capsys.readouterr().out)
    assert fish_meta["voices_used"] == ["couqie", "manbo"]
    assert fish_meta["fish_reference_ids"] == {
        "couqie": "ref-couqie-id",
        "manbo": "ref-manbo-id",
    }


def test_search_fish_bind_creates_new_voice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_copy = json.loads(json.dumps(dub.load_config()))
    saved: list[dict] = []

    monkeypatch.setenv("FISH_API_KEY", "sk-fish-TEST_KEY")
    monkeypatch.setattr(dub, "load_config", lambda: cfg_copy)
    monkeypatch.setattr(dub, "save_config", lambda c: saved.append(c))
    monkeypatch.setattr(
        fish_engine,
        "search_models",
        lambda **kwargs: [
            {
                "id": "paimon-id-001",
                "title": "派蒙（中文）",
                "description": "",
                "languages": ["zh"],
                "like_count": 500,
                "task_count": 1200,
            }
        ],
    )

    rc = dub.main(
        [
            "search-fish",
            "派蒙",
            "--bind",
            "paimon",
            "--pick",
            "1",
            "--aliases",
            "派蒙,应急食品",
            "--speed",
            "1.08",
        ]
    )
    assert rc == 0
    assert len(saved) == 1
    new_voice = saved[0]["voices"]["paimon"]
    assert new_voice["fish"]["reference_id"] == "paimon-id-001"
    assert new_voice["default_speed"] == 1.08
    assert "应急食品" in new_voice["aliases"]
    assert "派蒙" in new_voice["aliases"]


def test_fish_engine_timeout_retry() -> None:
    attempts = 0

    def flaky_handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ReadTimeout("simulated timeout", request=request)
        return httpx.Response(200, content=b"RIFF_OK_AFTER_RETRY")

    wav_bytes, need_speed = fish_engine.synthesize_wav(
        api_key="test-key",
        text="你好",
        reference_id="model-123",
        model="s2.1-pro-free",
        transport=httpx.MockTransport(flaky_handler),
        sleep_fn=lambda _: None,
    )
    assert attempts == 2
    assert wav_bytes == b"RIFF_OK_AFTER_RETRY"
    assert need_speed is False


def test_bgm_mixing_preserves_duration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sr = 44100
    t = np.linspace(0.0, 1.0, sr, endpoint=False, dtype=np.float32)
    bgm_wav = tmp_path / "bgm_short.wav"
    sf.write(str(bgm_wav), 0.4 * np.sin(2.0 * np.pi * 220.0 * t), sr)

    out_mp3 = tmp_path / "with_bgm.mp3"
    out_srt = tmp_path / "with_bgm.srt"
    rc = dub.main(
        [
            "synth",
            "--engine",
            "mock",
            "--voice",
            "hajimi",
            "--text",
            "测试背景音乐自动循环叠加，而且完全不影响字幕时间轴的精准同步！",
            "--bgm",
            str(bgm_wav),
            "--bgm-vol",
            "-18",
            "--bgm-fade",
            "0.5",
            "--out",
            str(out_mp3),
            "--srt-out",
            str(out_srt),
            "--json",
        ]
    )
    assert rc == 0
    meta = json.loads(capsys.readouterr().out)
    assert meta["bgm_applied"] is True
    assert out_mp3.is_file() and out_mp3.stat().st_size > 1000
    entries = _parse_srt(out_srt.read_text(encoding="utf-8"))
    decoded = audio_post.load_audio_mono(out_mp3, target_sr=44100)
    decoded_dur = decoded.shape[0] / 44100.0
    assert decoded_dur > 1.5  # Longer than 1.0s BGM -> proves looping happened
    assert abs(decoded_dur - entries[-1][2]) <= 0.25


def test_ffmpeg_resampling_24k_to_44k(tmp_path: Path) -> None:
    src_wav = tmp_path / "src_24k.wav"
    sr_in = 24000
    t = np.linspace(0.0, 1.0, sr_in, endpoint=False, dtype=np.float32)
    sf.write(str(src_wav), 0.3 * np.sin(2.0 * np.pi * 1000.0 * t), sr_in)

    out_44k = audio_post.load_audio_mono(src_wav, target_sr=44100)
    assert out_44k.dtype == np.float32
    assert abs(out_44k.shape[0] - 44100) < 256
    assert float(np.max(np.abs(out_44k))) > 0.2


