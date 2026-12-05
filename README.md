# shortdrama-producer-agent

**模块化 AI 视频与短剧制片编译器（v4.6.0）** — 从一句大白话、一个热帖或一张梗图，端到端产出过闸的跨模型视频 Prompt、60–100 集商业竖屏微短剧工业剧本与状态账本、港式戏剧动力学与剪辑文法图谱（含运镜多样性门禁）、2D 悬疑/成长动画工艺、视觉+声纹双锁连续性设定（含一角一音色门禁 `voice_cast_check.py`）、EDL/FCPXML 时间线、Google Flow 清单及本地粗剪拼片闭环。

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Version](https://img.shields.io/badge/version-4.6.0-blue.svg)](manifest.json)
[![Corpus](https://img.shields.io/badge/corpus-1%2C076%20clean%20patterns-green.svg)](scripts/seedance_corpus.jsonl.gz)
[![Dependencies](https://img.shields.io/badge/dependencies-python3%20stdlib%20only-brightgreen.svg)](scripts)
[![CI](https://github.com/Eleven1111/shortdrama-producer-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Eleven1111/shortdrama-producer-agent/actions/workflows/ci.yml)

语言：[中文](#中文) · [English](#english)

---

## 中文

### 核心能力

1. **极薄单源路由内核（`SKILL.md` ≤ 80 行）**：`scripts/build_entrypoints.py` 从唯一真源同步生成 `SKILL.md` 与 `AGENTS.md`，按需挂载 **1 份体裁工艺卡 + 1 份目标引擎方言卡**，释放前沿模型原生导演能力。
2. **2026-12 主流视频模型方言对齐**：
   - **Seedance 2.0 / 2.5**（中文/英文原生、`≤5,000` 字符硬预算前置、50 槽多模态、`diagnose_prompt.py --strict`）
   - **Gemini Omni 1.2 Flash**（`3–15s` 默认、`3–10s` 首尾帧与续写、`16:9`/`9:16`、无引号对白、`omni_check.py` + 中文口播 TTS 限幅对位闭环）
   - **MiniMax H3**（Base 三段 + Ref2VA 六段、英文正文 + `<d>[Language]` + `(S1)`、`h3_check.py`）
   - **Kling 3.0 Omni / 4.0 · Wan 3.0 · Veo 3.1 (Flow) · Runway Gen-4.5 · Vidu Q2**（已标记 OpenAI Sora 2 退市）
3. **视觉四级锁 + 声纹三级锁**：三面板设定图与 `_vN` 改图演进解决换脸，配合平台角色实体 / `@Audio` / `<Audio>` / 统一 TTS 干声（Voice Rung 1–3）彻底根治“跨镜换声”。
4. **零依赖工程工具链（纯 Python stdlib）**：
   - `scripts/seedance_search.py`：SQLite FTS5 BM25 本地索引（支持中英查询，暖查询 <70ms，Recall@5 = 100%）
   - `scripts/compile_manifest.py`：一键编译可复制 `index.html`、`all_prompts.txt`、`prompts/shot_NN.txt`、`h3_shots.json`、`omni_jobs.json`、`rough_cut.edl`、`rough_cut.fcpxml` 与 `production_manifest.json`（含 `sound_bed` / `lighting_bible`）
   - `scripts/edit_check.py`：确定性剪辑文法与戏剧节奏门禁（180° 轴线视线匹配、景别阶梯防跳切、ASL 波形方差、AI 安全手柄预算、戏肉账本平直告警与集尾高点截断）
   - `scripts/rough_cut.py`：本地 `ffmpeg` 粗剪装配器（裁头去尾 + 动作重叠微偏移 + 变速 + J/L-Cut 声画错位混音 + 全局持续环境底噪铺底，支持 `--dry-run`）
   - `scripts/frame_handoff.py`：封装 `ffmpeg` / `ffprobe` 抽取上一镜真实末帧 PNG 并做时长/音轨健康体检
   - `scripts/continuity_check.py`：核查序列头、结构化 JSON 状态冲突、大小写及分隔符锚点漂移
5. **零自动扣费边界**：核心包只编译文本与 Manifest；真实渲染与后期通过显式 `--dry-run` 估算与用户确认门移交下游工具链执行。

### 安装与使用

```bash
git clone https://github.com/Eleven1111/shortdrama-producer-agent.git
cd shortdrama-producer-agent

# 推荐：使用软链模式（--link），彻底避免多终端副本分叉
./install.sh --link

# 或按拷贝/克隆模式安装与更新
./install.sh --target codex
./install.sh --update
```

常用 CLI 工具：

```bash
# 1. 检索真实片场写法（支持中英文）
python3 scripts/seedance_search.py "雨夜便利店" 3

# 2. 交付前确定性门禁
python3 scripts/diagnose_prompt.py shot01.txt --strict --max-chars 5000
python3 scripts/omni_check.py omni_shot.txt --version 1.2-flash
python3 scripts/h3_check.py h3_shot.txt --mode ref2va -s 10
python3 scripts/continuity_check.py shots.md
python3 scripts/edit_check.py shots.md --episode-end

# 3. 编译网页复制包 + H3 / Omni 渲染 Manifest + EDL/FCPXML 时间线
python3 scripts/compile_manifest.py shots.md --out-dir dist/demo --title "短剧样片"

# 4. 本地粗剪拼片（先 --dry-run 预览时间线，再实拼带 J/L-Cut 与 room_tone 底噪的粗剪片）
python3 scripts/rough_cut.py dist/demo/production_manifest.json --out dist/demo/rough_cut.mp4 --dry-run

# 5. 抽取已接受实拍镜头的真实末帧并做音画体检
python3 scripts/frame_handoff.py dist/demo/videos/shot_01.mp4 --json
```

### 输出结构（`compile_manifest.py`）

```text
dist/<project>/
├── index.html               # 零外部依赖复制页（逐镜 Copy + Copy All）
├── all_prompts.txt          # 含序列头的完整纯文本包
├── prompts/shot_NN.txt      # 剥离注释头的逐镜干净正文
├── h3_shots.json            # MiniMax H3 批处理渲染清单
├── omni_jobs.json           # Gemini Omni 1.2 批处理清单（默认 360p 预览）
├── rough_cut.edl            # CMX 3600 剪辑决策表（可导入 DaVinci / PR / 剪映专业版）
├── rough_cut.fcpxml         # Final Cut Pro XML v1.10 时间线（含裁切/标记/全局底噪轨）
└── production_manifest.json # 项目级总元数据（镜数/时长/剪辑图谱/sound_bed/lighting_bible）
```

### 目录树

```text
shortdrama-producer-agent/
├── SKILL.md & AGENTS.md          # 单源自动生成的双入口（SKILL.md ≤ 80 行）
├── manifest.json                 # 包元数据与全量依赖清单（v4.6.0）
├── install.sh                    # 跨终端安装脚本（支持 --link / --update）
├── scripts/                      # FTS5 检索 / 方言与剪辑门禁 / 清单与 EDL·FCPXML 编译器 / 本地粗剪器 / 抽帧交接 / 双入口构建与防腐校验
├── references/                   # 核心工艺卡（含港式戏剧动力学与剪辑文法）+ 4 份模型方言卡 + 实证 JSON 底座
├── docs/experimental/            # 显式 Opt-in 实验协议（会议层 / 长片五层栈）
├── eval/render_loop/             # 盲测 A/B 评测框架（dry/manual/ark/omni/h3，带原子检查点）
├── tests/                        # 全量 unittest/pytest 回归测试与安装测试
├── LICENSE                       # MIT License
└── NOTICE.md                     # 第三方开源方法论与数据声明
```

### 设计哲学

- **工程的归工程，模型的归模型**：字数预算、锚点漂移、HTML 打包、Manifest 导出与视频抽帧全部下沉为毫秒级确定性脚本；大模型专注剧作、导演调度与方言转译。
- **按需加载，不做经院堆砌**：单次任务只挂载命中的 1 份体裁卡 + 1 份方言卡；未经 A/B 证实的实验性多智能体会议层默认关闭，避免空烧算力。
- **诚实边界**：所有未经真实付费渲染证实的假设明确标注 `UNVERIFIED`；严禁拿计划态冒充像素观测态。

### 许可与致谢

本项目采用 [MIT License](LICENSE) 开源；引用的第三方开源方法论与数据集归属详见 [NOTICE.md](NOTICE.md)。

---

## English

### Overview

**shortdrama-producer-agent (v4.6.0)** is a zero-dependency, modular AI video and short-drama compiler. Turn a plain idea, a meme/joke (`adapt`), or a story outline into checked prompts, visual + voice continuity locks (`voice_cast_check.py`), editorial shot graphs (with camera-diversity gate), copyable HTML bundles, NLE timelines (`rough_cut.edl`, `rough_cut.fcpxml`), local `ffmpeg` rough cuts (`rough_cut.py`), and downstream render manifests (`h3_shots.json`, `omni_jobs.json`, `flow_manifest.json`).

- **Thin Single-Source Entrypoints**: `scripts/build_entrypoints.py` generates both `SKILL.md` (`≤80` lines) and `AGENTS.md` from one SSOT, loading only the active genre card and engine dialect card on demand.
- **2026-12 Model Matrix**: Native **Seedance 2.0/2.5** (`≤5,000` char budget), **Gemini Omni 1.2 Flash** (`3–15s` T2V/I2V/R2V, `3–10s` FL2V/extend, `16:9`/`9:16`, plus Chinese TTS lip-sync repair loop), **MiniMax H3** (Base & 6-section Ref2VA), **Kling 3.0 Omni / 4.0**, **Wan 3.0**, **Veo 3.1 / Flow**, **Runway Gen-4.5**, and **Vidu Q2** (OpenAI Sora 2 marked sunset).
- **Visual + Voice Continuity Locks**: 3-panel `_vN` character sheets paired with a 3-rung **Voice Identity Lock** (platform entity/audio slot → unified TTS dry track → text spec fallback) to prevent cross-shot voice drift.
- **Deterministic Stdlib Tooling**: SQLite FTS5 BM25 retriever (`seedance_search.py`), strict dialect/continuity/editorial checkers (`diagnose_prompt.py`, `omni_check.py`, `h3_check.py`, `continuity_check.py`, `edit_check.py`), bundle/timeline compiler (`compile_manifest.py` → HTML/JSON/EDL/FCPXML), local `ffmpeg` rough-cut assembler (`rough_cut.py`), and `ffmpeg`/`ffprobe` last-frame visual handoff (`frame_handoff.py`).
- **Zero Auto-Spend Guarantee**: Core authoring never triggers paid API calls automatically; rendering is handed off via explicit `--dry-run` plans and user confirmation gates.

### Installation & Verification

```bash
git clone https://github.com/Eleven1111/shortdrama-producer-agent.git
cd shortdrama-producer-agent
./install.sh --link                 # symlink to Codex/Antigravity, Claude Code, WorkBuddy
python3 scripts/validate_structure.py
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

### License & Attribution

Released under the [MIT License](LICENSE). See [NOTICE.md](NOTICE.md) for upstream methodology attributions and dataset notices.
