# shortdrama-producer-agent

**把一个点子变成电影级 AI 短剧/短片的端到端制片工具（v5.4.0）**

做 AI 短剧最头疼的从来不是“生成一条好看的 5 秒视频”，而是把它拼成一部**能看进去的完整作品**——角色跨镜换脸、同一人每镜变声、台词像 PPT 朗诵、配乐盖过人声、剪完才发现前后穿帮、重抽几轮烧光额度。

`shortdrama-producer-agent` 把真实剧组的制片流程拆成 **Stage 0–9 闭环**，用纯本地零密钥的 Python 脚本和 FFmpeg 把关每一步：**30 秒以内的单镜直接走快车道一步出片；超过 30 秒的完整短片，从剧本、定妆试音、分镜点乐、零 GPU 预演、小样试拍到电影级混音与独立审片全链路跑通。**

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Version](https://img.shields.io/badge/version-5.4.0-blue.svg)](manifest.json)
[![Corpus](https://img.shields.io/badge/corpus-1%2C076%20clean%20patterns-green.svg)](packs/seedance-retrieval/seedance_corpus.jsonl.gz)
[![Dependencies](https://img.shields.io/badge/dependencies-python3%20stdlib%20%2B%20ffmpeg%2FPillow-brightgreen.svg)](scripts)
[![CI](https://github.com/Eleven1111/shortdrama-producer-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Eleven1111/shortdrama-producer-agent/actions/workflows/ci.yml)

语言：[中文](#中文) · [English](#english)

---

## 中文

### v5.4.0 更新了什么

这次升级重点补齐了 AI 短片最容易露怯的**配乐与电影级混音**环节（全部零第三方依赖，纯 Python 标准库 + FFmpeg）：

- **告别“一首 BGM 循环铺到底”**：支持按剧情转折把全片拆成多段配乐（`audio_spotting.cues`），每段独立控制音量和淡入淡出，高潮前留出带防咔哒微斜坡的静音空拍。
- **音效卡点不再慢半拍**：新增独立点位音效（`audio_spotting.sfx_cues`），自动按声音的感知峰值提前落点（`起音 = 画面撞击点 - 起音爬坡时长`），关门、落锁、重击严丝合缝。
- **对白清楚、音乐不打架**：把原来生硬的瞬间压低音量，改为前瞻 `0.20s` 平滑下压 + 句尾 `0.30s` 平滑回弹，并自动清理 `32 Hz` 以下手机破音低频、在 `2.6 kHz` 人声清晰区温和让位 `-3 dB`。
- **自动出点乐表，且不撞平台风控**：新增 [score_spotting.py](scripts/score_spotting.py)，自动根据剪辑切点拟合节奏 BPM、标出无对白的开放气口，并内置 6 套纯声学电影配乐原型（详见 [配乐与声音设计协议](references/scoring-and-sound-design.md)）；`preflight.py` 会自动拦截真实作曲家和电影名，防止触发 FlowMusic / Lyria 风控中断。
- **广播级响度与手机外放质检**：成片与审片包自动测量 EBU R128 积分响度（LUFS）、真峰值（dBTP）以及单声道折叠相位损耗（防竖屏短剧在手机外放时声音发虚），并支持 `--export-score-stem` 单独导出纯配乐分轨方便听审。

---

### 它能帮你解决哪些问题

1. **短平快 vs 完整短片自动分流**
   - 只要写一条 `≤30s` 提示词或单镜，走 1 步快车道直接按目标模型方言检查并输出；
   - 做 `>30s` 剧情/动画短片，按 **Stage 0–9** 推进；即使你授权“全权自动推进”，关键关卡（剧本盲读、动态分镜验收、2 镜试拍、终片盲审）也会自动派独立子代理把关，不偷工减料。
2. **先把故事和台词写对，再动镜头**
   - 用 3–5 场完整戏替代碎片化 PPT，把空洞形容词翻译成镜头拍得出来的动作；
   - 写完剧本先跑静态检查与双盲读本（分别只看默片动作、只听纯台词），把逻辑漏洞和解说腔拦在零成本阶段。
3. **人、物、声、数字跨镜不穿帮**
   - 角色三视图与道具/场景母板锁定视觉身份，支持跨场回切状态追踪和后期固定屏幕精确烧字（详见 [视听连续性协议](references/continuity-av-protocol.md)）；
   - 多角色强制“一角一音色”，禁止拿同一音色改音调冒充不同角色。
4. **先预演、再试拍，不盲目烧 GPU**
   - 批量生成前，5 秒本地合成零视频 GPU 的动态分镜预演（`animatic.py`）先看节奏；
   - 只抽 2 条最高风险镜头做金丝雀试拍，验完动态和口型再全量渲染，单镜最多 3 次止损降维。
5. **电影级后期合成 + 独立审片放行**
   - 先挑有效表演定入出点，再按整数帧合成母带、字幕与呼吸转场卡（`assemble.py`）；
   - 生成实体对比大图、切点前后对照图和物理探针包（`audit_pack.py`），由独立审片视角按时间码逐项核验后放行（详见 [后期精剪与审片协议](references/post-cut-and-qa.md)）。

### 支持的主流视频模型

- **Gemini Omni 1.2 Flash / Google Flow**（默认主流后端，`3–15s`，内置 `omni_check.py`）
- **Seedance 2.0 / 2.5**（中英原生、`≤5,000` 字预算、`diagnose_prompt.py`，附带按需检索包 `packs/seedance-retrieval/`）
- **MiniMax H3**（按需启用，支持 Base / Ref2VA 与原生语言标签，`h3_check.py`）
- **Kling 3.0 Omni / 4.0 · Wan 3.0 · Veo 3.1 (Flow) · Runway Gen-4.5 · Vidu Q2**

---

### 安装与快速上手

本仓库 100% 离线、不含任何密钥或私人路径，也不会自动扣费调用付费 API（真正渲染需由本地执行器经 `--dry-run` 确认后运行）。

```bash
git clone https://github.com/Eleven1111/shortdrama-producer-agent.git
cd shortdrama-producer-agent

# 推荐用软链安装，避免多工具之间版本分叉
./install.sh --link
```

常用命令示例：

```bash
# 1. 剧本双盲审读与前置检查
python3 scripts/prep_script_review.py prep script.md --mode drama --out script_review_pack.md
python3 scripts/preflight.py script.md --stage script --mode drama --review script_review.md --strict

# 2. 编译制作清单、生成电影点乐表、跑渲染前总检与 5 秒动态分镜预演
python3 scripts/compile_manifest.py shots.md --out-dir dist/demo --title "短剧样片"
python3 scripts/score_spotting.py dist/demo/production_manifest.json --out dist/demo/score_spotting.json
python3 scripts/preflight.py dist/demo/production_manifest.json --stage pre-render
python3 scripts/animatic.py dist/demo/production_manifest.json --out dist/demo/animatic.mp4

# 3. 合成终片（可同步导出纯配乐分轨）、生成审片包并执行交付放行检查
python3 scripts/assemble.py dist/demo/production_manifest.json --out dist/demo/final.mp4 --export-score-stem dist/demo/score_stem.wav
python3 scripts/audit_pack.py dist/demo/final.mp4 --out-dir dist/demo/audit_pack --manifest dist/demo/production_manifest.json --ledger dist/demo/final_timeline_ledger.json
python3 scripts/preflight.py --stage deliver --manifest dist/demo/production_manifest.json --video dist/demo/final.mp4 --verdict dist/demo/audit_pack/audit_verdict.json
```

### 目录结构

```text
shortdrama-producer-agent/
├── SKILL.md & AGENTS.md          # 单源自动生成的 Agent 入口（SKILL.md ≤ 90 行）
├── manifest.json                 # 包元数据与全量依赖清单（v5.4.0）
├── install.sh                    # 跨终端安装脚本（支持 --link / --update）
├── scripts/                      # 剧本/连续性/方言/声线/点乐/预演/母带合成/审片与交付脚本
├── references/                   # 剧作、导演调度、视听连续性、配乐混音、后期审片与 4 份模型方言卡
├── packs/                        # 按需扩展包：连载微短剧 series/ · 港片工艺 hk-craft/ · Seedance 检索
├── docs/                         # 评测与扩展参考文档
├── tests/                        # 单元测试、负控测试与端到端合成测试
├── LICENSE                       # MIT License
└── NOTICE.md                     # 第三方开源方法论与数据声明
```

---

## English

### What is this?

**shortdrama-producer-agent (v5.4.0)** is an offline, zero-secret production pipeline for turning a story idea into a finished AI short film or micro-drama—without the usual failure modes (face drift, voice switching across shots, exposition-heavy scripts, BGM drowning dialogue, or wasted GPU rerolls).

- **Fast Lane (`≤30s` / prompt-only)**: 1-step dialect-checked prompt output for Gemini Omni 1.2 Flash (Google Flow), Seedance 2.0/2.5, MiniMax H3, Kling, Wan, Veo, Runway, and Vidu.
- **Full Closed Loop (`>30s`, Stage 0–9)**: Blind-reviewed screenplay → character/prop look-dev & 1-character-1-voice lock → comb-filter cut spotting & Flow-safe acoustic scoring (`score_spotting.py`, `references/scoring-and-sound-design.md`) → 5-second zero-GPU animatic (`animatic.py`) → 2-shot pilot → integer-frame mastering (`assemble.py` with multi-cue scores, perceived-peak Spot SFX, smooth ramp ducking, 2.6 kHz dialogue-pocket EQ, and EBU R128 measurement) → independent blind audit (`audit_pack.py` with HD entity sheets, cut pairs, dialogue sync check, and mono-fold phase probe) → SHA256 delivery gate (`preflight.py --stage deliver`).
- **Extensible & Zero-Bloat**: Core scripts run on Python 3 stdlib + `ffmpeg`/`ffprobe` (+ `Pillow` for captions/cards). Optional genre packs live in `packs/` (`series/`, `hk-craft/`, `seedance-retrieval/`).

### Install & Verify

```bash
git clone https://github.com/Eleven1111/shortdrama-producer-agent.git
cd shortdrama-producer-agent
./install.sh --link                 # symlink to Codex/Antigravity, Claude Code, WorkBuddy
python3 scripts/validate_structure.py
python3 -m pytest -q
```

### License & Attribution

Released under the [MIT License](LICENSE). See [NOTICE.md](NOTICE.md) for upstream methodology attributions and dataset notices.
