# 参考干音目录 (`assets/voices/`)

本目录存放**本地离线引擎 (`--engine local` / Qwen3-TTS)** 所需的零样本参考干音。

## 命名与格式要求
- `couqie.wav` — 凑企鹅（高松灯风格）参考干音
- `hajimi.wav` — 哈基米（东海帝王/萌系元气）参考干音
- `manbo.wav` — 曼波（诗歌剧/快节奏解说）参考干音

## 准备建议
1. 时长 **3～15 秒**，单人清晰干声，尽量无背景音乐（BGM）和明显混响。
2. **凑企鹅关键技巧**：保留适度气声与呼吸感，切得太死反而缺少灵魂。
3. 提供逐字对应的 `ref_text`（写进 `config/voices.yaml` 的 `local.ref_text`）可显著提升音色相似度与咬字自然度；若暂时为空，引擎会自动回退到 `x_vector_only_mode`。

## 从视频/音频快速截取
可直接用本技能自带的 `extract-ref` 命令从任意 `.mp4` / `.mkv` / `.mp3` / `.wav` 切出并自动更新 `voices.yaml`：

```powershell
uv run --project scripts python scripts/dub.py extract-ref `
  --input "D:\素材\高松灯片段.mp4" `
  --type voice `
  --name couqie `
  --start 00:05 `
  --duration 8 `
  --ref-text "参考音频里逐字对应的台词"
```
