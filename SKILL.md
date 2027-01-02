---
name: shortdrama-producer
description: "AI 短剧、商业广告与视频制片编译器（v5.7.0）：Stage 0–9 制片与质检工具（content_type 分流、≤30s 四项最小故事标准与氛围豁免、10 对故事盲读校准与 8 次续写原创性检查、商业广告包与 3×2 概念矩阵、GB 45438-2025/广告合规门禁、创意账本与投放回流、连载双账本、按帧合成与独立审片）。"
license: MIT
user-invocable: true
tags: [seedance, gemini-omni, minimax-h3, google-flow, video-prompt, short-drama, workflow, compiler, voice-lock]
metadata:
  version: "5.7.0"
  copyright: "Copyright (c) 2026 Eleven1111"
  author:
    name: "Eleven1111"
    github: "https://github.com/Eleven1111"
---

# shortdrama-producer (v5.7.0)

只加载当前步骤需要的卡片。完整操作见 `docs/upgrade.md`，旧版详表留在 `docs/workflow-legacy.md` 供查阅。默认离线，不上传、不提交。任何付费生成都需要用户明确授权、总预算和单任务上限。独立审核与最终接受由人负责。

## 0–2 需求和剧本
0. 确定交付范围、内容类型（`drama`/`ad`/`branded_drama`/`mood`）、画幅、时长、媒介、目标模型与授权。只写提示词或 ≤30 秒单镜可直接去第 4 步。商业广告与品牌短剧先走 `packs/ad-creative/ad-creative-protocol.md`（10 项商业简报、四目标路由、三道检验、3×2 概念矩阵）并用 `packs/ad-creative/ad_gate.py` 校验。全权委托也保留构思复核、剧本盲读、预演盲看、两镜试拍和成片盲审，按 `references/clarification-and-symposium.md` 分派独立视角。
1. 写出主角目标、阻力、选择和后果；≤30s 剧情短片过 4 项最小故事标准（人/处境、正在发生的问题、改变、可见结果），`mood` 豁免改查观看体验。长篇按需查 `references/narrative-blueprints.md` 与 `references/story-and-dialogue-craft.md`，四阶对抗和主控思想为选修。
2. 先写独立剧本，分开读动作与对白并填写观众状态表（知道/期待/在乎/变化/欠账）。用 `scripts/script_lint.py`、`scripts/prep_script_review.py`（分段盲读与 8 次续写原创性检验）、`scripts/review_lab.py`（10 对故事盲读校准 ≥9/10 方获放行权）和 `scripts/preflight.py` 校验。不要凭正则替代审读。动画参考 `references/animation-and-emotional-short.md`。连载用 `packs/series/series-microdrama-protocol.md` 与 `packs/series/world_state_check.py`（变现模式必填、悬念欠账双账本、反伪标签检测）。港式动作可查 `packs/hk-craft/craft_hk_dramaturgy.md` 和 `packs/hk-craft/craft_hk_kinetic_editing.md`。

## 3–6 资产、分镜和试拍
3. 锁定单人图、道具、场景和音色，确认使用权。用 `scripts/voice_cast_check.py` 检查配音。按需查 `references/continuity-av-protocol.md` 和 `references/scoring-and-sound-design.md`。
4. 一镜一个难点，明确动作起止、机位动机、声画关系与精确屏显。查 `references/cinematography-and-blocking.md`。用 `scripts/compile_manifest.py` 编译，Markdown 保留手写正文，结构化 JSON 分模型输出。只查目标方言及对应检查器。
   - Omni 默认用 `references/dialects/gemini-omni.md`、`scripts/omni_check.py`。H3 用 `references/dialects/minimax-h3.md`、`scripts/h3_check.py`。
   - Seedance 用 `references/dialects/seedance.md`、`scripts/diagnose_prompt.py`。其他模型查 `references/dialects/other-models.md`，不得使用退役模型。优先查询 `scripts/runs.py` 的授权实拍案例，必要时仅将 `packs/seedance-retrieval/seedance_search.py` 作为结构参考。
   - 执行 `scripts/pipeline.py` 的阶段 4、4.5，复核 `scripts/craft_lint.py`、`scripts/continuity_check.py` 和 `scripts/edit_check.py`。用 `scripts/animatic.py` 预演，盲看关键帧并检查实体、文字与时间线。
5. 先试拍两镜，选对白和动作难点，确认身份、口型、手与道具后才批量。未经授权只输出试拍计划。
6. 用 `scripts/flow_batch.py` 检查缓存与风险。可选 `scripts/render.py` 默认演练。逐镜检查，三次止损，改拍结果或简化动作。中断先查原任务。记录结果、费用、人工用时与创意字段至 `scripts/runs.py`（`import-delivery` 回流投放数据、`concept-report` 按目标比较，样本不足输出未定）。

## 7–9 剪辑、审片和交付
7. 按实际表演选入出点。用 `scripts/score_spotting.py` 点乐，`scripts/assemble.py` 按帧合成并复核原声、字幕、响度和台账。出片前与交付时运行 `scripts/compliance_check.py`（宣称台账、高风险词转人工、GB 45438-2025 AI 标识、广告身份与海外规则；装饰角标仍禁）。兼容工具见 `scripts/rough_cut.py`、`scripts/frame_handoff.py` 和 `scripts/cut_audit_frames.py`。
8. 先盲看复述，再看 `scripts/audit_pack.py` 的探针、切点和实体矩阵。按 `references/post-cut-and-qa.md` 检查缺陷，有争议的片段交人判断。先本地修复，再按需重拍，改片后重新审查。
9. 运行 `scripts/preflight.py` 的 deliver 阶段，核对摘要、审核证据和资源收口。可要求外部签名。完整性通过仍需人工确认内容，保留不确定项。
