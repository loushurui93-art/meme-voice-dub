# 环境配置与启用指南

本技能支持 **Fish Audio 云端**（推荐，开箱即用、效果最好）与 **本地 GPU 离线克隆**（Qwen3-TTS）双引擎。完成任意一种配置即可生成真实人声。

---

## 方式 A：Fish Audio 云端秒用（推荐，默认免费档 `s2.1-pro-free`）

1. 打开 https://fish.audio/app/api-keys 注册/登录并复制一个 API Key。
2. **一行命令写入并自动在线校验**（同时自动生成 `config/.gitignore` 防止泄露）：
   ```bash
   uv run --project scripts python scripts/dub.py config-fish --api-key "你的_FISH_API_KEY"
   ```
   - 默认使用官方当前可用的免费档 **`s2.1-pro-free`**（个人体验/轻度创作 0 API 费用）。
   - 如果账户已充值 API 额度并想追求更高稳定性/延迟表现，可加 `--model s3-pro` 或 `--model s2.1-pro`。
   - 也可以跳过命令行，直接复制 `config/.env.example` 为 `config/.env` 手动填入 `FISH_API_KEY`（或设为系统环境变量）。
3. **预设音色已预绑定**：`couqie`（凑企鹅 / 高松灯）、`hajimi`（哈基米）、`manbo`（曼波）已预填高赞公开社区 Model ID。想换其他版本或添加新角色时运行：
   ```bash
   uv run --project scripts python scripts/dub.py search-fish "凑企鹅"
   uv run --project scripts python scripts/dub.py search-fish "凑企鹅" --bind couqie --pick 1
   ```
4. 体检验证：
   ```bash
   uv run --project scripts python scripts/dub.py doctor
   ```

> 提示：免费档偶发限流时，CLI 会自动指数退避重试；若某模型拒绝 `prosody` 调速参数，会自动去掉该字段重试并改用 FFmpeg `atempo` 无变调本地调速。本机如开启了 HTTP/SOCKS 代理，已内置 `httpx[socks]`（`socksio`）自动支持。

---

## 方式 B：本机 NVIDIA 显卡离线零样本克隆（Qwen3-TTS）

适合需要 **100% 离线、无限免费、克隆独家干声** 的场景（以 RTX 4060 8GB 为例）：
- `0.6B-Base`：模型约 2.5～2.8GB（含独立 PyTorch 环境共约 7～8GB），推理显存约 3.2～4.8GB，8GB 笔记本边开剪映边跑也很稳。
- `1.7B-Base`：模型约 4.5～5.0GB（共约 9～10GB），推理显存约 6.0～8.0GB，音质更好但需腾空显存。

1. **Windows 一键安装**（创建隔离的 Python 3.12 CUDA 环境，不污染系统 Python）：
   ```powershell
   powershell -ExecutionPolicy Bypass -File "scripts\install_local_engine.ps1"
   ```
   - 想装 `1.7B` 可加 `-ModelSize 1.7B`；
   - 如果 `cu128` 轮子下载失败，可加 `-CudaIndex cu124` 或 `-CudaIndex cu121`；
   - 海外网络更顺畅可加 `-Source huggingface`。
   （macOS / Linux 可在 `scripts/.venv-local` 中用 `uv pip install` 安装 `torch`、`qwen-tts`、`soundfile` 与 `huggingface_hub` / `modelscope`。）
2. 准备 3～15 秒干净的参考干音（可用 `extract-ref` 直接从视频/音频切出并自动登记）：
   ```bash
   uv run --project scripts python scripts/dub.py extract-ref --input "<素材视频或音频>" --type voice --name couqie --start 00:05 --duration 8 --ref-text "参考干音里逐字对应的台词"
   ```
   （同样可为 `hajimi`、`manbo` 和梗音效 `gugugaga` 各截取一段。）
3. 强制走本地离线引擎合成：
   ```bash
   uv run --project scripts python scripts/dub.py synth --engine local --voice couqie --text-file script.txt --out out.mp3 --srt
   ```

---

## 启用到全局（跨项目、跨 Agent 共用）

本技能遵循开放标准 Agent Skills 目录结构（`SKILL.md`）。

- **推荐一键安装（自动识别 Claude Code / Codex / Cursor / Antigravity 等）**：
  ```bash
  npx skills add loushurui93-art/meme-voice-dub -g
  ```
- **Windows 本地脚本同步**（默认同步到 `$HOME\.agents\skills\meme-voice-dub` 并自动联接已存在的 `~/.claude/skills` 与 `~/.codex/skills`）：
  ```powershell
  powershell -ExecutionPolicy Bypass -File "scripts\install_global.ps1" -Mode Junction
  ```
  或独立拷贝（排除大体积 venv/models，可保留已有配置）：
  ```powershell
  powershell -ExecutionPolicy Bypass -File "scripts\install_global.ps1" -Mode Copy -Force -KeepConfig
  ```
  Copy 模式下首次在全局目录使用前执行一次 `uv sync --directory "$HOME\.agents\skills\meme-voice-dub\scripts"` 安装轻量依赖即可。
