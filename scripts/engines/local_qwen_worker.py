"""Standalone Qwen3-TTS local worker executed inside scripts/.venv-local."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _pick_dtype(torch_mod, device: str):
    if device.startswith("cuda"):
        if hasattr(torch_mod.cuda, "is_bf16_supported") and torch_mod.cuda.is_bf16_supported():
            return torch_mod.bfloat16
        return torch_mod.float16
    return torch_mod.float32


def _load_model(qwen_cls, model_id_or_path: str, device: str, dtype):
    try:
        return qwen_cls.from_pretrained(
            model_id_or_path,
            device_map=device,
            dtype=dtype,
            attn_implementation="sdpa",
        )
    except TypeError:
        # Fallback for older/different wrapper signatures
        try:
            return qwen_cls.from_pretrained(
                model_id_or_path,
                device_map=device,
                torch_dtype=dtype,
                attn_implementation="sdpa",
            )
        except Exception:
            return qwen_cls.from_pretrained(
                model_id_or_path,
                device_map=device,
                torch_dtype=dtype,
            )
    except Exception:
        return qwen_cls.from_pretrained(
            model_id_or_path,
            device_map=device,
            dtype=dtype,
        )


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Run local Qwen3-TTS voice cloning batch job.")
    parser.add_argument("--job-json", required=True, help="Path to JSON job specification.")
    args = parser.parse_args()

    job_path = Path(args.job_json)
    job = json.loads(job_path.read_text(encoding="utf-8"))

    import soundfile as sf
    import torch
    from qwen_tts import Qwen3TTSModel

    device = "cuda:0" if torch.cuda.is_available() else "cpu"
    dtype = _pick_dtype(torch, device)
    model_id_or_path = str(job["model_id_or_path"])
    chunks = list(job["chunks"])

    # Support multi-speaker jobs via `speakers` map, keeping backwards compatibility
    # with legacy single-speaker `ref_audio`/`ref_text`/`language` payloads.
    speakers: dict[str, dict[str, str]] = {}
    if isinstance(job.get("speakers"), dict) and job["speakers"]:
        for key, spec in job["speakers"].items():
            speakers[str(key)] = {
                "ref_audio": str(spec["ref_audio"]),
                "ref_text": str(spec.get("ref_text") or "").strip(),
                "language": str(spec.get("language") or "Chinese"),
            }
    else:
        speakers["default"] = {
            "ref_audio": str(job["ref_audio"]),
            "ref_text": str(job.get("ref_text") or "").strip(),
            "language": str(job.get("language") or "Chinese"),
        }

    print(
        f"[qwen3-worker] Loading {model_id_or_path} on {device} ({dtype})...",
        file=sys.stderr,
        flush=True,
    )
    model = _load_model(Qwen3TTSModel, model_id_or_path, device, dtype)

    prompts: dict[str, object] = {}
    for spk_key, spec in speakers.items():
        x_vector_only = not bool(spec["ref_text"])
        if x_vector_only:
            print(
                f"[qwen3-worker] Speaker '{spk_key}' ref_text is empty -> using x_vector_only_mode=True "
                "(adding ref_text improves timbre fidelity).",
                file=sys.stderr,
                flush=True,
            )
        prompts[spk_key] = model.create_voice_clone_prompt(
            ref_audio=spec["ref_audio"],
            ref_text=spec["ref_text"] if spec["ref_text"] else None,
            x_vector_only_mode=x_vector_only,
        )

    default_key = next(iter(speakers.keys()))
    for chunk in chunks:
        spk_key = str(chunk.get("voice_key") or default_key)
        spec = speakers[spk_key]
        text = str(chunk["text"])
        out_wav = Path(chunk["out_wav"])
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        wavs, sr = model.generate_voice_clone(
            text=text,
            language=spec["language"],
            voice_clone_prompt=prompts[spk_key],
        )
        sf.write(str(out_wav), wavs[0], sr)
        print(
            f"[qwen3-worker] Rendered chunk {chunk['index'] + 1}/{len(chunks)} ({spk_key}) -> {out_wav.name}",
            file=sys.stderr,
            flush=True,
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
