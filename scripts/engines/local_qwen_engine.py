"""Subprocess wrapper around the isolated local Qwen3-TTS GPU environment."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any


class LocalQwenError(RuntimeError):
    """Actionable error raised when invoking the local Qwen3-TTS engine."""


def get_local_venv_python(scripts_dir: Path) -> Path | None:
    """Return path to scripts/.venv-local Python executable if it exists."""
    candidates = [
        scripts_dir / ".venv-local" / "Scripts" / "python.exe",
        scripts_dir / ".venv-local" / "bin" / "python",
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def _probe_python_for_qwen(python_exe: str) -> dict[str, Any]:
    probe_code = (
        "import json, importlib.util; "
        "has_qwen = importlib.util.find_spec('qwen_tts') is not None; "
        "has_torch = importlib.util.find_spec('torch') is not None; "
        "cuda = False; gpu = ''; "
        "exec(\"import torch; cuda=bool(torch.cuda.is_available()); gpu=torch.cuda.get_device_name(0) if cuda else ''\") if has_torch else None; "
        "print(json.dumps({'has_qwen_tts': has_qwen, 'has_torch': has_torch, 'cuda': cuda, 'gpu': gpu}))"
    )
    try:
        proc = subprocess.run(
            [python_exe, "-c", probe_code],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            data = json.loads(proc.stdout.strip().splitlines()[-1])
            data["python"] = python_exe
            return data
    except Exception as exc:
        return {
            "python": python_exe,
            "has_qwen_tts": False,
            "has_torch": False,
            "cuda": False,
            "gpu": "",
            "error": str(exc),
        }
    return {
        "python": python_exe,
        "has_qwen_tts": False,
        "has_torch": False,
        "cuda": False,
        "gpu": "",
    }


def resolve_local_python(scripts_dir: Path) -> dict[str, Any]:
    """Detect whether .venv-local (preferred) or current Python has qwen_tts installed."""
    venv_py = get_local_venv_python(scripts_dir)
    if venv_py is not None:
        info = _probe_python_for_qwen(str(venv_py))
        info["source"] = ".venv-local"
        return info

    info = _probe_python_for_qwen(sys.executable)
    info["source"] = "current-python"
    return info


def check_local_ready(scripts_dir: Path, model_dir: str = "") -> dict[str, Any]:
    """Return structured readiness summary for the local Qwen3-TTS engine."""
    info = resolve_local_python(scripts_dir)
    model_path = Path(model_dir) if model_dir else None
    model_dir_exists = bool(model_path and model_path.is_dir())
    return {
        "ready": bool(info.get("has_qwen_tts")),
        "python": info.get("python", ""),
        "source": info.get("source", ""),
        "has_torch": bool(info.get("has_torch")),
        "has_qwen_tts": bool(info.get("has_qwen_tts")),
        "cuda": bool(info.get("cuda")),
        "gpu": str(info.get("gpu") or ""),
        "local_model_dir": str(model_path) if model_path else "",
        "local_model_dir_exists": model_dir_exists,
    }


def synthesize_multi_speaker_batch(
    scripts_dir: Path,
    items: list[dict[str, str]],
    speakers: dict[str, dict[str, Any]],
    model_id_or_path: str,
    work_dir: Path,
) -> list[Path]:
    """Execute local_qwen_worker.py once for one or multiple speakers."""
    if not items:
        return []

    resolved_speakers: dict[str, dict[str, str]] = {}
    for key, spec in speakers.items():
        ref_audio = Path(spec["ref_audio"])
        if not ref_audio.is_file():
            raise LocalQwenError(
                f"本地参考干音不存在（{key}）：{ref_audio}。"
                f"请先用 `dub.py extract-ref --type voice --name {key}` 截取 3～15 秒干声。"
            )
        resolved_speakers[str(key)] = {
            "ref_audio": str(ref_audio.resolve()),
            "ref_text": str(spec.get("ref_text") or ""),
            "language": str(spec.get("language") or "Chinese"),
        }

    info = resolve_local_python(scripts_dir)
    if not info.get("has_qwen_tts"):
        raise LocalQwenError(
            "尚未安装本地离线引擎 (qwen-tts)。请运行：\n"
            f'  powershell -ExecutionPolicy Bypass -File "{scripts_dir / "install_local_engine.ps1"}"'
        )

    work_dir.mkdir(parents=True, exist_ok=True)
    out_paths: list[Path] = []
    job_chunks: list[dict[str, Any]] = []
    for idx, item in enumerate(items):
        out_wav = work_dir / f"local_chunk_{idx:04d}.wav"
        out_paths.append(out_wav)
        job_chunks.append(
            {
                "index": idx,
                "voice_key": str(item["voice_key"]),
                "text": str(item["text"]),
                "out_wav": str(out_wav),
            }
        )

    job = {
        "model_id_or_path": model_id_or_path,
        "speakers": resolved_speakers,
        "chunks": job_chunks,
    }
    job_json = work_dir / "qwen_job.json"
    job_json.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")

    worker_py = scripts_dir / "engines" / "local_qwen_worker.py"
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run(
        [info["python"], str(worker_py), "--job-json", str(job_json)],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise LocalQwenError(
            f"本地 Qwen3-TTS 推理失败 (code {proc.returncode})：\n{proc.stderr[-2000:]}"
        )

    missing = [p for p in out_paths if not p.is_file() or p.stat().st_size == 0]
    if missing:
        raise LocalQwenError(f"本地推理未产出预期音频文件：{', '.join(str(p) for p in missing)}")

    return out_paths


def synthesize_batch(
    scripts_dir: Path,
    chunks: list[str],
    ref_audio: Path,
    ref_text: str,
    language: str,
    model_id_or_path: str,
    work_dir: Path,
) -> list[Path]:
    """Single-speaker convenience wrapper around synthesize_multi_speaker_batch."""
    return synthesize_multi_speaker_batch(
        scripts_dir=scripts_dir,
        items=[{"voice_key": "default", "text": text} for text in chunks],
        speakers={
            "default": {
                "ref_audio": ref_audio,
                "ref_text": ref_text,
                "language": language,
            }
        },
        model_id_or_path=model_id_or_path,
        work_dir=work_dir,
    )
