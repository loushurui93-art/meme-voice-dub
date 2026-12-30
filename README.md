# 🐧 Meme Voice Dub (`meme-voice-dub`)

**让你的 AI Agent 秒变 B站 / 抖音整活配音师！**

装上这个 Skill 后，你只需要去 [Fish Audio](https://fish.audio/app/api-keys) 免费拿一个 API Key 发给 Agent——不用改配置文件、不用折腾 FFmpeg、不用自己写脚本——以后在 **Antigravity、Claude Code、Codex、Cursor** 等任意 Agent 里**直接打一句话**，就能生成：

- **凑企鹅（高松灯 / 臭企鹅 / 咕咕嘎嘎）**、**哈基米（东海帝王）**、**曼波（诗歌剧）** 以及任意社区/自定义音色的配音音频（`.mp3` / `.wav`）
- **毫秒级精准对齐的 `.srt` 字幕**，直接拖进 **剪映 / PR / Remotion** 就能用
- 自动完成 **B站/抖音 `-14 LUFS` 响度标准化**、情绪停顿与 **梗音效混音**（如 `[sfx:gugugaga]`）

---

## ✨ 核心亮点

| 特性 | 说明 |
| :--- | :--- |
| **开箱即用** | `config/voices.yaml` 已预绑高赞公开社区模型（凑企鹅 / 哈基米 / 曼波），填完 Key 立刻能出真声 |
| **免费档默认可用** | 默认走 Fish Audio 官方当前可用的免费档 `s2.1-pro-free`（实测单句 ~4 秒返回，个人体验/轻度创作 0 费用） |
| **视频级后期一条龙** | 长文案智能断句 + 采样级精确 `.srt` + 自动剥离字幕里的情绪标签 + EBU R128 `-14 LUFS` 响度统一 |
| **内置 FFmpeg** | 通过 `imageio-ffmpeg` 自动携带二进制，电脑没装全局 FFmpeg 也能直接导出 MP3/WAV 和切素材 |
| **支持系统代理** | 依赖已包含 `httpx[socks]`（`socksio`），开着 HTTP/SOCKS 代理也能稳定直连 |
| **梗音效槽位** | 支持在文案中写 `[sfx:gugugaga]`、`【sfx:咕咕嘎嘎 vol=+2dB】`、`[pause:0.5s]`，缺失音效时默认用当前音色朗读兜底 |
| **双引擎可扩展** | 日常推荐 Fish Audio 云端（0 显存、演技最强）；也支持一键部署本机 NVIDIA 显卡离线 **Qwen3-TTS** 克隆 |
| **跨平台跨 Agent** | 遵循开放 Agent Skills 标准，支持 Windows / macOS / Linux 及主流 Agent 工具 |

---

## 🚀 3 分钟零基础操作指引

### 第 1 步：安装 `uv`（轻量 Python 工具，装一次管永久）

打开终端（Windows PowerShell 或 macOS/Linux 终端）运行：

- **Windows (PowerShell)**：
  ```powershell
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  ```
- **macOS / Linux**：
  ```bash
  curl -LsSf https://astral.sh/uv/install.sh | sh
  ```

### 第 2 步：给你的 Agent 安装本 Skill

- **方式 A（推荐，一行命令全局安装，自动兼容多种 Agent）**：
  ```bash
  npx skills add loushurui93-art/meme-voice-dub -g
  ```
- **方式 B（手动 Git 克隆）**：
  克隆到对应 Agent 的全局技能目录（重启 Agent 或新开会话即可生效）：
  ```bash
  git clone https://github.com/loushurui93-art/meme-voice-dub.git ~/.agents/skills/meme-voice-dub
  ```
  常用 Agent 全局目录参考：
  - **Antigravity**：`~/.agents/skills/meme-voice-dub`（原生自动发现）
  - **Claude Code**：`~/.claude/skills/meme-voice-dub`
  - **Codex**：`~/.codex/skills/meme-voice-dub`
  - *Windows 用户克隆后也可直接运行 `scripts\install_global.ps1 -Mode Junction` 一键联接已检测到的 Agent 目录。*

### 第 3 步：去 Fish Audio 免费拿一个 API Key

1. 打开 **[https://fish.audio/app/api-keys](https://fish.audio/app/api-keys)** 并登录 / 注册账号。
2. 点击 **Create API Key**（创建一个新的 Key）。
3. 复制生成的 Key（形如 `sk-fish-...`）。

> 💡 **不用自己打开任何文件去粘贴 Key！** 直接把下面第 1 条提示词里的 `你的_API_KEY` 换掉，发给你的 Agent，它会自动帮你校验、保存并生成第一条试听音频！

---

## 🔥 直接复制发给 Agent 的提示词合集

### 1️⃣ 首次一键配置 Key + 生成凑企鹅试听（必看）
```text
请使用 meme-voice-dub 技能，帮我配置 Fish Audio API Key：你的_API_KEY（默认免费档 s2.1-pro-free）。配置校验完成后，用「凑企鹅」音色帮我生成一条 10 秒左右的试听配音和 SRT 字幕放到当前目录。
```

### 2️⃣ 凑企鹅（高松灯 / 咕咕嘎嘎）抽象小剧场配音
```text
用凑企鹅音色帮我配这段文案，语速稍微慢一点，帮我按她软糯电波、气声偏重的风格润色停顿和语气词，结尾加上咕咕嘎嘎，导出 MP3 和 SRT 字幕到当前目录：
今天写代码又报错了，我真的不想干了，只想变成一只企鹅。
```

### 3️⃣ 哈基米萌宠 / 日常可爱旁白
```text
用哈基米音色给下面这段短视频文案配音，语气活泼元气一点，同步输出 SRT 字幕方便我拖进剪映：
哇大家快看这只小猫，今天居然又在工位上偷偷打瞌睡，简直可爱到犯规啦！
```

### 4️⃣ 曼波快节奏科普 / 盘点解说
```text
用曼波音色给我配一段 B站 快剪风开场，节奏紧凑一点，导出 WAV 和 SRT 字幕：
注意看！今天直接给你掏出三个让剪辑效率起飞的神仙技巧，最后一个真的离谱！
```

### 5️⃣ 换音色版本 / 搜索添加任意新角色
```text
用 meme-voice-dub 技能在 Fish Audio 里搜一下「派蒙」（或「凑企鹅」的其他高赞版本），把结果列表和点赞数发给我，我挑一个你再帮我绑定成新音色。
```

### 6️⃣ 把本地视频里的「咕咕嘎嘎」切出来当真实音效混音
```text
用 meme-voice-dub 的 extract-ref 功能，把我桌面上的「咕咕嘎嘎.mp4」从 00:01 开始截取 1.5 秒作为 gugugaga 音效并登记，以后配音里出现 [sfx:gugugaga] 就混入这个真实音效。
```

### 7️⃣ 进阶：部署本机显卡离线免费克隆（Qwen3-TTS）
```text
帮我看看 meme-voice-dub 的 setup-guide.md，在我的电脑上安装本地离线 Qwen3-TTS（8GB 显存选 0.6B-Base），装好后告诉我怎么截取 5 到 10 秒干音做离线声音克隆。
```

---

## 🎭 内置预设音色一览

已预绑定高赞中文公开社区模型，开箱即用，随时可用 `search-fish --bind` 替换：

| 音色键 | 触发别名 | 风格特点 | 预绑定社区模型（ID） |
| :--- | :--- | :--- | :--- |
| `couqie` | 凑企鹅、臭企鹅、高松灯、企鹅 | 软糯电波感、气声重、短句停顿多 | 高松灯（企鹅）(`b4f70fdef5f943c2bf43db00e80ad680`) |
| `hajimi` | 哈基米、东海帝王、hachimi | 轻快甜美、元气有节奏感 | 哈基米 (`ae5adc6778ac459e8d6106b82f88fa2b`) |
| `manbo` | 曼波、诗歌剧 | 明快高能、快剪解说网感强 | 曼波 (`0f08cacd3e354471a4b94dd00b4cc4a3`) |

---

## 🏷️ 内联文案标记速查

你可以在文案中自由穿插这些标记（Agent 润色时也会自动帮你加）：

| 标记写法 | 效果 | Fish Audio 云端 | 本地 Qwen3-TTS | SRT 字幕 |
| :--- | :--- | :--- | :--- | :--- |
| `[sigh]` `[chuckle]` `[whisper]` `[laughter]` | 叹气 / 轻笑 / 耳语 / 大笑 | 原样传递生效 | 自动剥离 | 自动剥离 |
| `[pause:0.5s]` / `[pause:300ms]` | 插入精确静音停顿 | 插入静音 | 插入静音 | 不占字幕条 |
| `[sfx:gugugaga]` / `【sfx:咕咕嘎嘎】` | 混入梗音效槽位 | 混入 WAV（缺失则回退朗读） | 同左 | 显示 `（咕咕嘎嘎）` |
| `[sfx:manbo vol=+2dB]` | 带音量微调的音效 | 按 `+2dB` 混入 | 同左 | 显示 `（曼波！）` |

---

## 🛠️ 命令行直接调用（开发者 / 自动化）

```bash
# 1. 环境体检
uv run --project scripts python scripts/dub.py doctor

# 2. 写入并校验 Fish Audio API Key（默认免费档 s2.1-pro-free）
uv run --project scripts python scripts/dub.py config-fish --api-key "你的_FISH_API_KEY"

# 3. 合成 MP3 + 同步 SRT
uv run --project scripts python scripts/dub.py synth --voice 凑企鹅 --text-file script.txt --out demo.mp3 --srt

# 4. 搜索并切换社区音色
uv run --project scripts python scripts/dub.py search-fish "曼波"
uv run --project scripts python scripts/dub.py search-fish "曼波" --bind manbo --pick 1

# 5. 从视频/音频截取参考干音或梗音效
uv run --project scripts python scripts/dub.py extract-ref --input clip.mp4 --type sfx --name gugugaga --start 00:01 --duration 1.5
```

---

## ❓ 常见问题 FAQ

- **会花钱吗？**
  默认使用 Fish Audio 官方免费档模型 **`s2.1-pro-free`**，日常体验和轻度短视频创作无需 API 额度；如需高并发或切换旗舰付费模型（如 `s3-pro`、`s2.1-pro`），在 [Fish Audio Developers Billing](https://fish.audio/app/developers/billing) 充值 API 额度后传 `--fish-model s3-pro` 即可。
- **遇到免费档限流或提示不支持 `prosody` 怎么办？**
  CLI 已内置 429/5xx 指数退避重试；若免费档拒绝 `prosody` 语速字段，会自动去掉该字段重试并改用 FFmpeg `atempo` 做无变调本地调速。
- **国内网络 / 开了代理能用吗？**
  可以。依赖里已内置 `httpx[socks]`（`socksio`），自动兼容系统 HTTP 与 SOCKS 代理。
- **如果某个预绑定的社区模型被作者下架（HTTP 404）怎么办？**
  直接对 Agent 说：`用 search-fish 帮我重新搜一个高赞的凑企鹅模型并绑定`。
- **我的 API Key 安全吗？**
  `config-fish` 会把 Key 保存在本地 `config/.env`（已写入 `.gitignore` 防止误提交），并且命令输出与测试都会自动脱敏。如果你曾在公开聊天记录里粘贴过 Key，建议定期去 Fish Audio 后台轮换。

---

## 📂 目录结构

```text
meme-voice-dub/
├── SKILL.md                  # Agent Skill 标准入口（含完整触发词与工作流）
├── README.md                 # 使用说明与复制即用提示词
├── config/
│   ├── voices.yaml           # 预设音色、别名、社区 Model ID 与音效槽位
│   └── .env.example          # 环境变量模板（真实 .env 已被 .gitignore 忽略）
├── references/
│   ├── voice-styles.md       # 三大音色文案润色与情绪标签指南
│   └── setup-guide.md        # 云端 Key / 本地 Qwen3-TTS / 跨 Agent 部署详解
├── assets/
│   ├── voices/               # 本地离线克隆参考干音槽位（默认空）
│   └── sfx/                  # 梗音效槽位（默认空，缺失自动回退朗读）
├── scripts/
│   ├── dub.py                # 统一 CLI（doctor/voices/config-fish/search-fish/synth/extract-ref）
│   ├── pyproject.toml        # 轻量核心依赖（httpx[socks]/pyyaml/numpy/soundfile/imageio-ffmpeg）
│   ├── engines/              # Fish Audio 云端 + 本地 Qwen3-TTS 隔离 Worker + Mock 引擎
│   ├── pipeline/             # 智能断句/内联解析 + FFmpeg 混音/响度归一化 + SRT 导出
│   ├── install_local_engine.ps1
│   └── install_global.ps1
└── tests/
    └── test_pipeline.py      # 端到端与单元测试套件
```

---

## ⚠️ 免责声明与 License

- 本项目基于 [MIT License](LICENSE) 开源，**仅提供音频合成工作流与工具封装，不包含任何受版权保护的角色干声或音效文件**。
- 生成的配音仅限个人娱乐、学习与非商业二创整活使用。涉及声优/角色肖像与声音权益，请在公开发布或商业使用前自行取得授权。
