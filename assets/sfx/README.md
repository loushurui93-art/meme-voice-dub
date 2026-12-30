# 梗音效槽位目录 (`assets/sfx/`)

本目录存放可在文案中通过内联标记自动混入时间轴的短音效文件。

## 默认槽位
- `gugugaga.wav` — 文案写 `[sfx:gugugaga]` 或 `【sfx:咕咕嘎嘎】` 自动插入
- `manbo.wav` — 文案写 `[sfx:manbo]` 自动插入
- `hajimi.wav` — 文案写 `[sfx:hajimi]` 自动插入

支持在标记中调节音量，例如：`[sfx:gugugaga vol=+2dB]`、`[sfx:manbo vol=-3dB]`。

## 当音效文件缺失时
CLI 根据 `--missing-sfx`（默认 `tts_fallback`）优雅处理：
- `tts_fallback`：自动用当前角色音色朗读 `voices.yaml` 中配置的 `fallback_text`（如“咕咕嘎嘎！”）
- `skip`：跳过音效并给出提示
- `error`：直接报错退出

## 从视频/音频快速截取音效
```powershell
uv run --project scripts python scripts/dub.py extract-ref `
  --input "D:\素材\咕咕嘎嘎.mp4" `
  --type sfx `
  --name gugugaga `
  --start 00:01 `
  --duration 1.5
```
