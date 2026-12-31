"""Fish Audio REST API client (model search + TTS synthesis with retries and fallbacks)."""

from __future__ import annotations

import time
from typing import Any

import httpx

FISH_API_BASE = "https://api.fish.audio"


class FishAudioError(RuntimeError):
    """Actionable error raised when calling Fish Audio API."""


def create_client(
    timeout: float = 60.0,
    transport: httpx.BaseTransport | None = None,
) -> httpx.Client:
    """Create a reusable HTTPX client for Fish Audio API (keep-alive across chunks)."""
    return httpx.Client(base_url=FISH_API_BASE, timeout=timeout, transport=transport)


def _headers(api_key: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {api_key}"}
    if extra:
        headers.update(extra)
    return headers


def search_models(
    api_key: str,
    title: str,
    language: str | None = None,
    self_only: bool = False,
    page_size: int = 10,
    timeout: float = 30.0,
    transport: httpx.BaseTransport | None = None,
) -> list[dict[str, Any]]:
    """Search Fish Audio community or workspace voice models by title."""
    if not api_key:
        raise FishAudioError(
            "缺少 FISH_API_KEY。请在环境变量或 config/.env 中设置（获取地址：https://fish.audio/app/api-keys）。"
        )
    params: dict[str, Any] = {
        "title": title,
        "self": "true" if self_only else "false",
        "sort_by": "score",
        "page_size": max(1, min(int(page_size), 100)),
    }
    if language:
        params["language"] = language

    try:
        with create_client(timeout=timeout, transport=transport) as client:
            resp = client.get("/model", headers=_headers(api_key), params=params)
    except httpx.HTTPError as exc:
        raise FishAudioError(
            f"Fish Audio 网络请求失败（如开启代理请检查网络/代理状态）: {exc}"
        ) from exc

    if resp.status_code == 401:
        raise FishAudioError("Fish Audio API Key 无效或已过期 (HTTP 401)，请检查 FISH_API_KEY。")
    if resp.status_code != 200:
        raise FishAudioError(
            f"Fish Audio 模型搜索失败 (HTTP {resp.status_code}): {resp.text[:300]}"
        )

    payload = resp.json()
    items = payload.get("items", []) if isinstance(payload, dict) else []
    results: list[dict[str, Any]] = []
    for item in items:
        model_id = item.get("_id") or item.get("id") or ""
        if not model_id:
            continue
        results.append(
            {
                "id": str(model_id),
                "title": str(item.get("title") or ""),
                "description": str(item.get("description") or "").replace("\n", " ")[:120],
                "languages": list(item.get("languages") or []),
                "like_count": int(item.get("like_count") or 0),
                "task_count": int(item.get("task_count") or 0),
            }
        )
    return results


def resolve_reference_id(
    api_key: str,
    voice_cfg: dict[str, Any],
    transport: httpx.BaseTransport | None = None,
) -> tuple[str, str | None, bool]:
    """Return (reference_id, matched_title, was_auto_searched) for a voice entry."""
    fish_cfg = voice_cfg.get("fish") or {}
    bound_id = str(fish_cfg.get("reference_id") or "").strip()
    if bound_id:
        return bound_id, None, False

    queries: list[str] = []
    primary = str(fish_cfg.get("search_query") or "").strip()
    if primary:
        queries.append(primary)
    for fb in fish_cfg.get("fallback_queries") or []:
        fb_str = str(fb).strip()
        if fb_str and fb_str not in queries:
            queries.append(fb_str)

    for q in queries:
        hits = search_models(api_key, title=q, page_size=5, transport=transport)
        if hits:
            top = hits[0]
            return top["id"], top["title"], True

    raise FishAudioError(
        f"未在 Fish Audio 找到匹配音色（已尝试关键词：{', '.join(queries) or '无'}）。"
        "请手动运行 `dub.py search-fish <关键词> --bind <音色名>` 绑定模型 ID。"
    )


def _retry_delay(resp: httpx.Response, attempt: int) -> float:
    retry_after = resp.headers.get("Retry-After")
    if retry_after:
        try:
            return min(max(float(retry_after), 0.1), 15.0)
        except ValueError:
            pass
    return min(0.8 * (2**attempt), 8.0)


def synthesize_wav(
    api_key: str,
    text: str,
    reference_id: str,
    model: str = "s2.1-pro-free",
    speed: float = 1.0,
    volume: float = 0.0,
    timeout: float = 60.0,
    max_retries: int = 3,
    transport: httpx.BaseTransport | None = None,
    client: httpx.Client | None = None,
    sleep_fn=time.sleep,
) -> tuple[bytes, bool]:
    """Call Fish Audio POST /v1/tts returning (wav_bytes, need_local_speed_postprocess).

    If the selected model (such as `s2.1-pro-free`) rejects the `prosody` field with HTTP 400/422,
    retries once without `prosody` and returns `need_local_speed_postprocess=True` so FFmpeg
    atempo can apply the requested speed cleanly.
    """
    if not api_key:
        raise FishAudioError(
            "缺少 FISH_API_KEY。请在环境变量或 config/.env 中设置（https://fish.audio/app/api-keys）。"
        )
    if not reference_id:
        raise FishAudioError("缺少 reference_id，请先使用 `search-fish --bind` 绑定音色模型。")

    include_prosody = abs(speed - 1.0) > 0.01 or abs(volume) > 0.01
    used_prosody_fallback = False

    def build_body(with_prosody: bool) -> dict[str, Any]:
        body: dict[str, Any] = {
            "text": text,
            "reference_id": reference_id,
            "format": "wav",
        }
        if with_prosody:
            body["prosody"] = {
                "speed": round(max(0.5, min(float(speed), 2.0)), 3),
                "volume": round(max(-20.0, min(float(volume), 20.0)), 2),
            }
        return body

    headers = _headers(
        api_key,
        {
            "Content-Type": "application/json",
            "model": model,
        },
    )

    owns_client = client is None
    active_client = client if client is not None else create_client(timeout=timeout, transport=transport)
    try:
        attempt = 0
        with_prosody = include_prosody
        while True:
            try:
                resp = active_client.post("/v1/tts", headers=headers, json=build_body(with_prosody))
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt < max_retries:
                    sleep_fn(min(0.8 * (2**attempt), 8.0))
                    attempt += 1
                    continue
                raise FishAudioError(
                    f"Fish Audio 网络超时或连接失败（model={model}，如开启代理请检查网络状态）: {exc}"
                ) from exc

            if resp.status_code == 200:
                if not resp.content:
                    raise FishAudioError("Fish Audio 返回了空音频内容。")
                return resp.content, used_prosody_fallback

            if resp.status_code in {400, 422} and with_prosody:
                # Some free/prototype models reject prosody; retry once without it.
                with_prosody = False
                used_prosody_fallback = True
                continue

            if resp.status_code in {429, 500, 502, 503, 504} and attempt < max_retries:
                sleep_fn(_retry_delay(resp, attempt))
                attempt += 1
                continue

            if resp.status_code == 401:
                raise FishAudioError(
                    "Fish Audio API Key 无效或已过期 (HTTP 401)，请检查 FISH_API_KEY。"
                )
            if resp.status_code == 402:
                raise FishAudioError(
                    f"Fish Audio 模型 `{model}` 需要账户余额 (HTTP 402)。"
                    "可改用免费档 `--fish-model s2.1-pro-free` 或切换本地离线引擎 `--engine local`。"
                )
            if resp.status_code == 404:
                raise FishAudioError(
                    f"Fish Audio 模型 ID `{reference_id}` 不存在或已被下架 (HTTP 404)。"
                    "请重新运行 `dub.py search-fish <关键词> --bind <音色名>` 更新绑定。"
                )
            raise FishAudioError(
                f"Fish Audio 合成失败 (HTTP {resp.status_code}, model={model}): {resp.text[:400]}"
            )
    finally:
        if owns_client:
            active_client.close()
