# shortdrama-producer-agent

**模块化 AI 视频与短剧制片编译器（v5.3.0）** — 打通 **Stage 0–9 完整端到端制片闭环**：支持 `≤30s`/单镜快车道直出与 `>30s` 剧情/动画短片全链路制作；覆盖 **Stage 1–2 四大第一性原理叙事开关、五大类型旋钮、广义素材改编、去修辞物理翻译与双盲预检（`story-and-dialogue-craft.md` + `prep_script_review.py`）**、**Stage 3 定妆/试音/配乐圣经**、**Stage 4 四轨声景、AI 高危构图前置降维、跨场状态连续性与后期屏显契约（`continuity_contract.py`）、`preflight.py` 退役模型硬阻断与 5 秒零视频 GPU 动态分镜 `animatic.py`**、**Stage 5–6 金丝雀试拍与五维降维止损**、**Stage 7 整数帧电影级母带合成 `assemble.py`**、**Stage 8 实体聚类高清矩阵 `audit_pack.py` + 终版配音抽查 `dialogue_sync.py` + `evidence-v1` 时码防伪独立审片（`audit_evidence.py`）**、**Stage 9 SHA256 与资源停机放行**；公开仓 100% 离线零密钥，商业连载 / 港片工艺 / Seedance 检索按需收入 `packs/`。

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Version](https://img.shields.io/badge/version-5.3.0-blue.svg)](manifest.json)
[![Corpus](https://img.shields.io/badge/corpus-1%2C076%20clean%20patterns-green.svg)](packs/seedance-retrieval/seedance_corpus.jsonl.gz)
[![Dependencies](https://img.shields.io/badge/dependencies-python3%20stdlib%20%2B%20ffmpeg%2FPillow-brightgreen.svg)](scripts)
[![CI](https://github.com/Eleven1111/shortdrama-producer-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Eleven1111/shortdrama-producer-agent/actions/workflows/ci.yml)

语言：[中文](#中文) · [English](#english)

---

## 中文

### v5.3 精剪与终审

- 将分镜中的起止状态带进成片清单。按剪辑顺序核对跨场回切、固定事实和递增递减的数值。可在固定屏幕定位合成精确文字或读数。字段示例见 [连续性协议](references/continuity-av-protocol.md)。
- 先挑选有效表演，再定入出点。预演与合成共用剪辑计划，按编码帧数排音。终审核对实剪与目标镜长、保留原声及终版混音中最多五句配音的位置。
- 新清单启用 `evidence-v1`。独立审片先看片，再打开探针。按 [后期审片协议](references/post-cut-and-qa.md) 填写带时间码的裁决。旧清单配旧裁决可执行基础检查。

### 核心能力

1. **极薄单源路由内核（`SKILL.md` ≤ 90 行）与快车道分流**：`scripts/build_entrypoints.py` 从唯一真源同步生成 `SKILL.md` 与 `AGENTS.md`。`≤30s` 单镜或 `prompt-only` 走 1 步快车道；`>30s` 剧情/动画短片强制跑通 **Stage 0–9** 闭环（全权自治模式下自动派新鲜子代理执行神仙会、读本会、Animatic 盲审与 §5 独立审计，严禁跳过）。
2. **Stage 1–2 真戏逻辑、台词引擎与前置 0-GPU 拦截**：`references/story-and-dialogue-craft.md` 以 3–5 场真戏容量、尺度防火墙、四维逻辑蓝图与角色声口 IR 取代碎片化 PPT；`scripts/script_lint.py` 拦截 PPT 碎片场、过度屏幕 UI 标签与 `>50%` 旁白解说；`scripts/prep_script_review.py` 机械剥离视图 A（纯默片逻辑）与视图 B（纯台词耳检 `[Sx-Ly]` + 分角汇总）供独立子代理双盲推敲，并联动 `preflight.py --stage script --review` 校验 100% 覆盖放行；`scripts/animatic.py` 在 5 秒内本地合成零视频 GPU 动态分镜预览。
3. **2026-12 主流视频模型方言对齐**：
   - **Gemini Omni 1.2 Flash / Google Flow**（默认主流后端，`3–15s` 默认、`3–10s` 首尾帧与续写、`16:9`/`9:16`、`omni_check.py`）
   - **Seedance 2.0 / 2.5**（中文/英文原生、`≤5,000` 字符硬预算、`diagnose_prompt.py --strict`、按需检索包 `packs/seedance-retrieval/`）
   - **MiniMax H3**（按需启用，Base 三段 + Ref2VA 六段、`<d>[Language]` + `(S1)`、`h3_check.py`）
   - **Kling 3.0 Omni / 4.0 · Wan 3.0 · Veo 3.1 (Flow) · Runway Gen-4.5 · Vidu Q2**
4. **电影级母带合成与对抗盲审闭环**：
   - `scripts/assemble.py`：整数帧计时与配音排程、原生 SFX / J-L Cut / BGM `-7 dB` 动态压低与静音真空、Pillow 字幕与纯黑呼吸卡（零 `drawtext` 依赖）、严格 CFR 24fps、`-20 dB RMS & peak≤-1.5 dBFS` 响度收窄，输出机器实测 `timeline_ledger.json`；
   - `scripts/audit_pack.py`：产出物理探针 `physical_probes.json`、按 `refs` 聚类的实体高清对照图（`qa_char_*.png` / `qa_prop_*.png` / `qa_loc_*.png`）、两段式精确 Seek 切点对图（`scripts/cut_audit_frames.py`）及对抗式盲审模板；配合 `preflight.py --stage deliver` 校验 `SHA256` 与 GPU/定时任务归零放行。
5. **零自动扣费与可逆瘦身**：公开仓 100% 离线可移植（历史归档位于 `archive/v4.6.0-pre-slim`），不硬编码本机路径或 API 密钥；真实渲染通过本地执行适配器按显式 `--dry-run` 确认后执行。

### 安装与使用

```bash
git clone https://github.com/Eleven1111/shortdrama-producer-agent.git
cd shortdrama-producer-agent

# 推荐：使用软链模式（--link），彻底避免多终端副本分叉
./install.sh --link
```

常用 CLI 工具：

```bash
# 1. Stage 2 双盲剧本推敲、脚本门禁与 Stage 4 渲染前总闸门
python3 scripts/prep_script_review.py prep script.md --mode drama --out script_review_pack.md
python3 scripts/preflight.py script.md --stage script --mode drama --review script_review.md --strict
python3 scripts/compile_manifest.py shots.md --out-dir dist/demo --title "短剧样片"
python3 scripts/preflight.py dist/demo/production_manifest.json --stage pre-render

# 2. 零视频 GPU 动态分镜预演（5s 本地生成 animatic.mp4）
python3 scripts/animatic.py dist/demo/production_manifest.json --out dist/demo/animatic.mp4

# 3. 方言 / 连续性 / 剪辑文法 / 声线门禁
python3 scripts/omni_check.py omni_shot.txt --version 1.2-flash
python3 scripts/h3_check.py h3_shot.txt --mode ref2va -s 10
python3 scripts/continuity_check.py shots.md
python3 scripts/edit_check.py shots.md --episode-end
python3 scripts/voice_cast_check.py voice_manifest.json --require-asr

# 4. Stage 7 电影级母带合成 & Stage 8 对抗审片证据包 & Stage 9 交付放行
python3 scripts/assemble.py dist/demo/production_manifest.json --out dist/demo/final.mp4
python3 scripts/audit_pack.py dist/demo/final.mp4 --out-dir dist/demo/audit_pack --manifest dist/demo/production_manifest.json --ledger dist/demo/final_timeline_ledger.json
python3 scripts/preflight.py --stage deliver --manifest dist/demo/production_manifest.json --video dist/demo/final.mp4 --verdict dist/demo/audit_pack/audit_verdict.json

# 5. 按需检索包（Seedance / 连载微短剧）
python3 packs/seedance-retrieval/seedance_search.py "雨夜便利店" 3
python3 packs/series/world_state_check.py world-state.json --strict
```

### 目录树

```text
shortdrama-producer-agent/
├── SKILL.md & AGENTS.md          # 单源自动生成的双入口（SKILL.md ≤ 90 行）
├── manifest.json                 # 包元数据与全量依赖清单（v5.3.0）
├── install.sh                    # 跨终端安装脚本（支持 --link / --update）
├── scripts/                      # preflight / continuity_contract / animatic / assemble / dialogue_sync / audit_pack / audit_evidence / 方言与剪辑门禁 / 清单编译器 / 双入口防腐校验
├── references/                   # 核心工艺卡（剧本读本会 / 视听双锁 / 导演调度 / 后期盲审）+ 4 份模型方言卡
├── packs/                        # 按需挂载扩展包：series/ · hk-craft/ · seedance-retrieval/
├── docs/                         # 检索评测与实验性参考协议
├── tests/                        # 全量单元测试、带负控变异测试与安装测试
├── LICENSE                       # MIT License
└── NOTICE.md                     # 第三方开源方法论与数据声明
```

---

## English

### Overview

Version 5.3 carries scene state and precise screen values through edit decisions and frame-based mastering. Final review compares the cut to editorial intent and spot-checks dubbed lines against the decoded mix. Independent reviewers must document timecoded observations for the exact master. Visual continuity, lip movement and unwanted speech still require viewing and listening.

**shortdrama-producer-agent (v5.3.0)** is a 100% offline, zero-secret AI video and short-drama compiler implementing the full **Stage 0–9 production closed loop**: a 1-step **Fast Lane** for `≤30s` / `prompt-only` tasks, and full-cycle gating for `>30s` films — 4 first-principles narrative switches & 5-genre routing, generalized material adaptation, rhetoric-to-observable physical translation & IF-THEN surgical fixes (`references/narrative-blueprints.md`, `references/story-and-dialogue-craft.md`, `prep_script_review.py`, `script_lint.py`, and `preflight.py --stage script --review`), visual look-dev & voice audition locks (`voice_cast_check.py`), 4-track soundscape & pre-emptive AI-safe framing, retired-model blacklist & per-shot multi-model pre-render gating + 5-second zero-video-GPU `animatic.py`, 2-shot motion pilots & 5-dimension degradation ladder, cinema mastering (`assemble.py`), entity-grouped HD blind-audit evidence packs (`audit_pack.py`), surgical repair loops, and SHA256 + teardown delivery gates (`preflight.py --stage deliver`).

- **80/20 Extensible Core + Opt-in `packs/`**: Extends `production_manifest.json` while keeping proven checkers (`omni_check.py`, `h3_check.py`, `compile_manifest.py`, `continuity_check.py`, `edit_check.py`, `rough_cut.py`), and isolates optional domain packs (`packs/series/`, `packs/hk-craft/`, `packs/seedance-retrieval/`). Archived `v4.6.0` assets remain recoverable at git tag `archive/v4.6.0-pre-slim`.
- **Autonomy-Safe Quality Gates**: Under full-autonomy mode, concept symposiums, table reads, animatic checks, 2-shot pilots, and §5 blind audits are dispatched automatically to fresh subagents rather than skipped.

### Installation & Verification

```bash
git clone https://github.com/Eleven1111/shortdrama-producer-agent.git
cd shortdrama-producer-agent
./install.sh --link                 # symlink to Codex/Antigravity, Claude Code, WorkBuddy
python3 scripts/validate_structure.py
python3 -m pytest -q
```

### License & Attribution

Released under the [MIT License](LICENSE). See [NOTICE.md](NOTICE.md) for upstream methodology attributions and dataset notices.
