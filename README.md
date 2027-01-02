# shortdrama-producer-agent

**给 AI 装上一套完整剧组：把一个点子变成电影级 AI 短剧、商业广告与短片（v5.7.0）**

用 AI 生成一条好看的 5 秒视频已经不难，但要把它做成一部**真正能看进去的短片或短剧**，几乎所有人都会踩进同一批坑：
- **换脸与穿帮**：同一个角色切个镜头就换了人，手里拿的道具下一秒凭空消失；
- **串戏与变声**：同一角色每镜音色乱飘，甚至不同角色听起来像同一个人；
- **剧本像 PPT 朗诵**：全是旁白解说和空洞形容词，画面演不出来；
- **声音粗糙**：一首 BGM 从头循环到尾盖过对白，音效慢半拍，手机外放发闷或破音；
- **盲抽烧额度**：不看节奏直接全片开渲，剪完才发现节奏拖沓或动作崩坏，返工烧光算力。

短剧制片与本地质检工具，覆盖从剧本、分镜到合成和交付检查的 Stage 0–9；v5.7.0 新增 `content_type` 四分类路由、10 对故事盲读校准与 8 次续写原创性检查、`packs/ad-creative/` 商业广告包、`scripts/compliance_check.py` 合规门禁、`runs.py` 创意账本投放回流、连载 `suspense_debts` 双账本与 20 题基准（core 10 + ad 6 + story 4）。视频生成依赖外部服务，内容质量由人确认。详见 [逐项复核](docs/v5.6-audit.md)、[5.7 使用说明](docs/upgrade.md) 和 [二十题基线](benchmark/README.md)。

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Version](https://img.shields.io/badge/version-5.7.0-blue.svg)](manifest.json)
[![Corpus](https://img.shields.io/badge/corpus-20%20original%20%2B%201%2C062%20stats-green.svg)](packs/seedance-retrieval/seedance_corpus.jsonl.gz)
[![Dependencies](https://img.shields.io/badge/dependencies-python3%20stdlib%20%2B%20ffmpeg%2FPillow-brightgreen.svg)](scripts)
[![CI](https://github.com/Eleven1111/shortdrama-producer-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Eleven1111/shortdrama-producer-agent/actions/workflows/ci.yml)

语言：[中文](#中文) · [English](#english)

---

## 中文

### 这个项目适合谁？

- 想用 AI 从零做出 **30 秒–5 分钟完整剧情短片、动画短片、品牌故事片或连载竖屏微短剧**的创作者；
- 需要为 **Google Flow (Gemini Omni 1.2 Flash)、Seedance、MiniMax H3、Kling、Veo、Runway** 等主流视频模型批量写高质量、不踩风控词、跨镜连贯提示词的导演与制片人；
- 希望在本地用纯命令行（Python 3 标准库 + FFmpeg）完成**动态分镜预演、整数帧剪辑、电影级多轨混音、字幕合成与自动化审片**的开发者。

---

### 两种使用模式

| 模式 | 适用场景 | 怎么跑 |
|---|---|---|
| **快车道（Fast Lane）** | `≤30 秒`单镜、只需要提示词、或诊断改写单条 Prompt | 跳过繁琐仪式，直接按目标视频模型方言生成提示词并自动过检（防黑边、防风控词、防超字数）。 |
| **多镜制片（Stage 0–9）** | 多镜剧情片、动画短片、连载微短剧 | 按阶段进行剧本盲读、动态分镜验收、两镜试拍和成片复核。独立性由审核流程和人员安排保障。 |

---

### 全链路功能一览（从想法到成片的 10 个阶段）

1. **Stage 0 · 需求定锚**：自动判断你的目标（全片制作 / 只写剧本 / 只出提示词 / 梗图改编 / 诊断返修）、画幅比例（`9:16` 竖屏或 `16:9` 横屏）与默认视频后端，绝不用一堆镜头焦距、采样参数打扰你；可选 `pipeline.py probe` 并行探测网络代理（含 TUN Fake-IP）/可选 Colab 连通性与 Flow 敏感词。
2. **Stage 1 · 故事立意与类型蓝图**：用“信息差、预期反转、不可逆代价、视听注意力”四个底层开关把点子变成能成立的戏，支持把热梗/段子改编成短剧；长篇剧情片可选用**主控思想 × 反思想前置占优、两善/两害真困境与四阶对抗光谱**（`≤30s` 快车道跳过），并内置悬疑反转、情感动画、港式动作、商业连载微短剧等独立方法论。
3. **Stage 2 · 电影剧本与双盲审读**：
   - 把空洞修辞翻译成镜头拍得出来的具体动作，按「**最小保守行动 → 鸿沟（The Gap）→ 策略升级**」与**解说弹药化**打磨冲突，强制拦截“PPT 碎片场”和“过半篇幅靠旁白硬念”（`script_lint.py`）；
   - 机械拆分出**纯默片动作版**与**纯台词版**（`prep_script_review.py`），交给独立视角双盲审读（含 5 项纯台词耳检与解说弹药化检验），把剧本毛病消灭在零成本阶段；连载剧的 `packs/series/world_state_check.py` 额外拦截 `value_turn` 首尾不变废戏与连续 3 集纯揭示驱动，并对 `value_tier` 停滞/两极乒乓预警。
4. **Stage 3 · 美术定妆、声纹锁定与电影配乐圣经**：
   - **视觉身份锁**：先定角色三视图、核心道具/高频场景母板与定调图，视频生成槽自动切换纯净单人参考图，严禁跨版本混用旧底图；
   - **一角一音色铁律**：每个说话角色分配唯一 `voice_id`、锁死 `pitch=0` 与稳定情绪基准，先做 1 句试音并用 `voice_cast_check.py` 拦截串戏；
   - **电影级配乐设计**：内置 6 套纯声学第一性原理配乐原型（[配乐与声音设计协议](references/scoring-and-sound-design.md)），不写任何真实作曲家或电影名（避免触发 FlowMusic / Lyria 风控中断），严禁合成正弦波假配乐。
5. **Stage 4 · 分镜、四轨声景、切点点乐与零 GPU 预演**：
   - **多模型方言适配与退役模型拦截**：结构化 JSON 分镜按模型生成不同提示词，旧 Markdown 保留手写正文，提前规避 AI 高危构图（如正面小字手机屏、复杂手指纠缠、背后长距跟跑），按 180° 轴线、J/L-Cut 声画错位与节奏方差做静态校验（`edit_check.py` / `craft_lint.py` / `continuity_check.py`）；
   - **跨场状态与精确屏显契约**：跨场回切时自动追踪人物/道具状态、时间线日历与递增/递减读数，固定屏幕上的文字和数字留白到后期精确烧录（`continuity_contract.py`）；
   - **电影点乐表**：`score_spotting.py` 根据剪辑切点自动拟合节奏 BPM、标出无对白的开放气口（≥1.2s），并按感知峰值前移算法排好音效落点；
   - **5 秒本地动态分镜与出片前关键帧盲审（零视频 GPU）**：`pipeline.py run --stage 4` 聚合阶段检查与 `flow_batch.py lint` 敏感词扫词；`animatic.py`（macOS 支持 `--encoder auto` VideoToolbox 加速与 `--workers` 并行片段渲染）在数秒内把首帧图、配音和节奏拼成 `animatic.mp4`，并导出标准 `EDL` 与 `FCPXML` 时间线（`compile_manifest.py`）；全量出片前先用 `pipeline.py keyframe-audit` + `keyframe-verdict-check` 拦截静态服饰/道具/光影/敏感词硬伤。
6. **Stage 5 · 2 镜金丝雀试拍**：批量渲染前，只抽 2 条最高风险镜头（1 条正面开口对白特写 + 1 条复杂动作/道具交互）做试拍，按 `0.5s` 间隔抽帧验动态、验微表情克制度和口型，确认不翻车再全量开跑。
7. **Stage 6 · 批量渲染、缓存复用与单镜止损**：渲染前用 `flow_batch.py plan` 生成单波次离线计划并接入 `pipeline.py cache` 内容哈希增量缓存（返工跳过未变更镜）；落盘后用 `flow_batch.py verify` 并行核查分辨率、帧率、时长与首帧 RMSE，配合 `0.5s` 抽帧与 ASR 口吃检测，相邻镜头支持抽真实末帧无缝交接（`frame_handoff.py`）；单镜最多重试 3 次，按五维降维阶梯止损，绝不无限烧卡。
8. **Stage 7 · 选材精剪与电影级母带合成（`assemble.py`）**：
   - 先静音看素材挑出有效表演区间定入出点，按严格整数帧时钟（`24fps CFR`）合成，按所选范围去掉开头结尾僵停；
   - **多段配乐与心理声学混音**：支持按剧情转折分段编排多条配乐（`cues[]`）与按感知峰值提前落点的点位音效（`sfx_cues[]`）；对白响起时自动前瞻 `0.20s` 平滑压低配乐、句尾 `0.30s` 平滑回弹，在 `2.6 kHz` 人声清晰区温和让位 `-3 dB` 并切去 `32 Hz` 以下破音低频，高潮前留出带 `15ms` 防咔哒斜坡的静音真空；
   - 自动渲染高清中文字幕、极简纯黑呼吸转场卡与片头片尾卡，支持导出独立纯配乐分轨（`--export-score-stem`），并输出带 EBU R128 响度实测的机器账本 `timeline_ledger.json`。
9. **Stage 8 · 对抗式独立盲审与外科修复（`audit_pack.py` + `dialogue_sync.py`）**：
   - 一键生成审片证据包（独立探针、抽帧与切点对照图多线程并行加速）：含物理探针（CFR/黑边/闪黑/静帧/EBU R128 真峰值/手机单声道折叠相位损耗）、按角色/道具/场景聚类的参考图高清对照矩阵、切点前后精准对照图，以及终版混音中对白波形的毫秒级同步抽查；
   - 独立审片视角**先盲看终片**再对照探针逐项填写带时间码的裁决（详见 [后期精剪与审片协议](references/post-cut-and-qa.md)）；多场次长片支持 `pipeline.py scene-audit` / `scene-merge` 并行分场盲审，交回前用 `pipeline.py verdict-check` 自检时间戳与字段完整性；发现问题先走零算力本地修补，必要时定向补拍 1–3 镜并做差异复审。
10. **Stage 9 · 交付检查**　核对审核记录、文件哈希及资源收口声明。文件完整性通过后仍需人工确认内容和审核者身份。

---

### 支持的视频模型与按需扩展包

**主流视频模型方言**（内置校验器，随时可按镜头混用）：
- **Gemini Omni 1.2 Flash / Google Flow**（默认后端，`3–15s`，内置 `omni_check.py`）
- **Seedance 2.0 / 2.5**（中英原生、`≤5,000` 字预算、`diagnose_prompt.py`）
- **MiniMax H3**（Base / Ref2VA、原语言标签 `<d>[Language]`、`h3_check.py`）
- **Kling 3.0 Omni / 4.0 · Wan 3.0 · Veo 3.1 (Flow) · Runway Gen-4.5 · Vidu Q2**

**按需扩展包（`packs/`，用到哪类题材才加载，不占平时上下文）**：
- `packs/ad-creative/`：商业广告与品牌短剧协议（10 项简报、四目标打法、三道创意检验、3×2 概念矩阵）+ `ad_gate.py`。
- `packs/series/`：60–100 集商业连载竖屏微短剧协议 + 双账本校验器（`world_state_check.py`，变现模式必填、悬念欠账表、反伪标签重复检测）。
- `packs/hk-craft/`：港式戏剧动力学（戏肉/权力反转/集尾卡点）与动作动能剪辑协议。
- `packs/seedance-retrieval/`：20 条原创范式卡（14 短剧 + 6 商业广告）+ 1,062 条元数据派生结构统计与 SQLite FTS5 本地零依赖检索器（`seedance_search.py`）。

---

### 从零开始：安装与使用

#### 1. 环境准备与安装

只需要 **Python 3.10+** 和 **FFmpeg / FFprobe**（渲染字幕与呼吸转场卡时可选安装 `Pillow`）。核心工具可离线使用。可选渲染执行器默认演练，实际生成需要外部账号、付费授权和积分上限。

```bash
git clone https://github.com/Eleven1111/shortdrama-producer-agent.git
cd shortdrama-producer-agent

# 推荐软链安装（自动挂载到 Codex / Antigravity / Claude Code / WorkBuddy）
./install.sh --link
```

#### 2. 直接用自然语言指挥 AI 助手

安装完成后，在你的 AI 助手中直接发需求即可，不需要记任何内部脚本名：

- **只写单镜提示词（走快车道）**：
  > “帮我写一条 8 秒竖屏 Gemini Omni 提示词：雨夜便利店门口，穿黄色雨衣的女孩把一把旧钥匙塞进失物招领箱，最后抬头看了眼玻璃反光。”
- **做一个完整 60 秒短片（自动跑 Stage 0–9）**：
  > “我想做一个 60 秒的黑色悬疑短片，讲一个外卖员凌晨送餐发现收件地址是自己家。走完整流程，先把剧本和分镜做扎实，不用问我技术参数。”
- **把一个段子/热梗改成短剧**：
  > “把这个段子改编成 45 秒反转动画短片，要有视觉包袱，不要靠旁白硬讲：[粘贴段子]。”

#### 3. 本地命令行工具（进阶 / 自动化流水线）

如果你想手动或集成到脚本里运行各个质检与合成工具：

```bash
# 剧本双盲拆包与剧本定稿门禁
python3 scripts/prep_script_review.py prep script.md --mode drama --out script_review_pack.md
python3 scripts/preflight.py script.md --stage script --mode drama --review script_review.md --strict

# 分镜编译（生成 manifest / HTML / EDL / FCPXML）、点乐表、Stage 4 聚合门禁、动态分镜与出片前关键帧盲审
python3 scripts/compile_manifest.py shots.md --out-dir dist/demo --title "短剧样片"
python3 scripts/score_spotting.py dist/demo/production_manifest.json --out dist/demo/score_spotting.json
python3 scripts/pipeline.py run --stage 4 --manifest dist/demo/production_manifest.json
python3 scripts/animatic.py dist/demo/production_manifest.json --out dist/demo/animatic.mp4 --encoder auto
python3 scripts/pipeline.py keyframe-audit dist/demo/production_manifest.json --out-dir dist/demo/keyframe_audit

# 批量渲染前环境探测、Flow 敏感词扫词、单波次计划与并行成片核验
python3 scripts/pipeline.py probe --manifest dist/demo/production_manifest.json --json
python3 scripts/flow_batch.py lint dist/demo/production_manifest.json
python3 scripts/flow_batch.py plan dist/demo/production_manifest.json --out dist/demo/flow_batch_plan.json
python3 scripts/flow_batch.py verify dist/demo/production_manifest.json --clips-dir dist/demo/clips

# 单项质检（模型方言 / 连续性 / 剪辑文法 / 声线一致）
python3 scripts/omni_check.py omni_shot.txt --version 1.2-flash
python3 scripts/h3_check.py h3_shot.txt --mode ref2va -s 6
python3 scripts/continuity_check.py shots.md
python3 scripts/edit_check.py shots.md --episode-end
python3 scripts/voice_cast_check.py voice_manifest.json --require-asr

# 电影级母带合成（支持导出纯配乐分轨）、生成审片包、裁决自检与交付放行门禁
python3 scripts/assemble.py dist/demo/production_manifest.json --out dist/demo/final.mp4 --export-score-stem dist/demo/score_stem.wav
python3 scripts/audit_pack.py dist/demo/final.mp4 --out-dir dist/demo/audit_pack --manifest dist/demo/production_manifest.json --ledger dist/demo/final_timeline_ledger.json
python3 scripts/pipeline.py verdict-check dist/demo/audit_pack/audit_verdict.json
python3 scripts/preflight.py --stage deliver --manifest dist/demo/production_manifest.json --video dist/demo/final.mp4 --verdict dist/demo/audit_pack/audit_verdict.json
```

---

### 目录结构

```text
shortdrama-producer-agent/
├── SKILL.md & AGENTS.md          # 单源自动生成的 Agent 入口（SKILL.md ≤ 90 行）
├── manifest.json                 # 包元数据与全量依赖清单（v5.7.0）
├── install.sh                    # 跨终端安装脚本（支持 --link / --update）
├── scripts/                      # 剧本/连续性/方言/声线/点乐/预演/母带合成/审片与交付脚本
├── references/                   # 剧作、导演调度、视听连续性、配乐混音、后期审片与 4 份模型方言卡
├── packs/                        # 按需扩展包：商业广告 ad-creative/ · 连载微短剧 series/ · 港片工艺 hk-craft/ · Seedance 检索
├── docs/                         # 检索评测与扩展参考文档
├── tests/                        # 全量单元测试、负控变异测试与端到端 FFmpeg 合成测试
├── LICENSE                       # MIT License
└── NOTICE.md                     # 第三方开源方法论与数据声明
```

---

## English

### What is `shortdrama-producer-agent`?

**shortdrama-producer-agent (v5.7.0)** provides local production and QA tools for short dramas, commercial ads, branded microdramas, and mood shorts. Rendering requires an external provider. The optional gflow runner defaults to dry-run. Delivery checks verify files, compliance rules, and recorded evidence. A human must confirm content quality.

### How it works

- **Fast Lane (`≤30s` single-shot or prompt-only)**: Go straight from idea to dialect-checked prompts for **Gemini Omni 1.2 Flash (Google Flow)**, **Seedance 2.0/2.5**, **MiniMax H3**, **Kling**, **Wan**, **Veo**, **Runway**, and **Vidu**.
- **Full Studio Loop (`>30s`, Stage 0–9)**:
  1. **Story Craft & Blind-Reviewed Screenplay**: Turn ideas or memes into 3–5 real dramatic scenes with observable physical action; apply McKee-style story gates (Controlling Idea × Counter-Idea, True Dilemma, 4-tier antagonism, the Gap / minimum conservative action, and Exposition as Ammunition), lint out exposition (`script_lint.py`), and run dual-blind silent-visual + 5-check dialogue-ear reviews (`prep_script_review.py`). Series episodes also check `value_turn` nonevents, revelation streaks, and `value_tier` progression (`packs/series/world_state_check.py`).
  2. **Look-Dev, Voice Lock & Scoring Bible**: Lock 3-panel character sheets, prop/location master plates, 1-character-1-voice TTS casts (`voice_cast_check.py`), and Flow/Lyria-safe pure-acoustic scoring archetypes ([references/scoring-and-sound-design.md](references/scoring-and-sound-design.md)).
  3. **Shotlist, Spotting, 0-GPU Animatic & Keyframe Audit**: Track cross-scene continuity & exact screen numbers (`continuity_contract.py`), fit cut-aligned BPM & dialogue pockets (`score_spotting.py`), export HTML/EDL/FCPXML (`compile_manifest.py`), run aggregated Stage 4 checks (`pipeline.py run --stage 4`), render fast intermediates (`animatic.py --encoder auto` with VideoToolbox on macOS + parallel clips), and catch static defects before video rendering (`pipeline.py keyframe-audit` / `keyframe-verdict-check`).
  4. **Canary Pilot, Cached Batch Flow & Surgical Mastering**: Test the 2 riskiest shots before batch rendering; optionally run `pipeline.py probe`, `flow_batch.py lint/plan` (with `pipeline.py cache` content-hash hits), and parallel `flow_batch.py verify`. Assemble on an exact integer frame clock (`assemble.py`) with multi-cue scores, perceived-peak Spot SFX, smooth ramp ducking, 2.6 kHz dialogue-pocket EQ, Pillow captions/breath cards, optional isolated score-stem export, and EBU R128 loudness metering.
  5. **Parallel Blind Audit & Delivery Gate**: Build HD entity sheets, cut-point pairs, dialogue-sync checks, and EBU R128 + mono-fold phase probes in parallel (`audit_pack.py`, `dialogue_sync.py`); optionally shard large films across scenes (`pipeline.py scene-audit` / `scene-merge`), self-check verdicts (`pipeline.py verdict-check`), and verify timecoded independent approval, `SHA256`, and teardown (`preflight.py --stage deliver`).
- **Opt-in Genre Packs (`packs/`)**: Commercial ads & branded microdrama (`packs/ad-creative/`), vertical serialized microdrama with dual-ledger & mandatory monetization (`packs/series/`), HK kinetic dramaturgy & editing (`packs/hk-craft/`), and offline Seedance pattern search with 20 original cards (`packs/seedance-retrieval/`).

### Quick Start

```bash
git clone https://github.com/Eleven1111/shortdrama-producer-agent.git
cd shortdrama-producer-agent
./install.sh --link                 # symlink into Codex/Antigravity, Claude Code, WorkBuddy
python3 scripts/validate_structure.py
python3 -m pytest -q
```

### License & Attribution

Released under the [MIT License](LICENSE). See [NOTICE.md](NOTICE.md) for upstream methodology attributions and dataset notices.
