---
name: shortdrama-producer
description: "AI 短剧与视频制片编译器（v5.6.0）：Stage 0–9 制片与质检工具（≤30s 快车道、Stage 1–2 四大第一性原理叙事开关/广义素材改编/去修辞物理翻译与双盲预检、Stage 3 定妆试音配乐、Stage 4 四轨声景/前置降维/退役模型门禁与 5s animatic、Stage 5–6 试拍与五维降维止损、Stage 7 选材精剪与按帧合成、Stage 8 配音抽查与成片盲审、Stage 9 逐项证据核验）。"
license: MIT
user-invocable: true
tags: [seedance, gemini-omni, minimax-h3, google-flow, video-prompt, short-drama, workflow, compiler, voice-lock]
metadata:
  version: "5.6.0"
  copyright: "Copyright (c) 2026 Eleven1111"
  author:
    name: "Eleven1111"
    github: "https://github.com/Eleven1111"
---

# shortdrama-producer (v5.6.0)

只加载当前步骤需要的卡片。完整操作见 `docs/upgrade.md`，旧版详表留在 `docs/workflow-legacy.md` 供查阅。默认离线，不上传、不提交。任何付费生成都需要用户明确授权、总预算和单任务上限。独立审核与最终接受由人负责。

## 0–2 需求和剧本
0. 确定交付范围、画幅、时长、媒介、目标模型与授权。只写提示词或 ≤30 秒单镜可直接去第 4 步。全权委托也保留构思复核、剧本盲读、预演盲看、两镜试拍和成片盲审，按 `references/clarification-and-symposium.md` 分派独立视角。
1. 写出主角目标、阻力、选择和后果。短片优先保留改变决定的动作与反应。长篇按需查 `references/narrative-blueprints.md` 与 `references/story-and-dialogue-craft.md`，四阶对抗和主控思想为选修。
2. 先写独立剧本，分开读动作与对白。用 `scripts/script_lint.py`、`scripts/prep_script_review.py` 和 `scripts/preflight.py` 校验。不要凭正则替代审读。动画参考 `references/animation-and-emotional-short.md`。连载用 `packs/series/series-microdrama-protocol.md` 与 `packs/series/world_state_check.py`。港式动作可查 `packs/hk-craft/craft_hk_dramaturgy.md` 和 `packs/hk-craft/craft_hk_kinetic_editing.md`。

## 3–6 资产、分镜和试拍
3. 锁定单人图、道具、场景和音色，确认使用权。用 `scripts/voice_cast_check.py` 检查配音。按需查 `references/continuity-av-protocol.md` 和 `references/scoring-and-sound-design.md`。
4. 一镜一个难点，明确动作起止、机位动机、声画关系与精确屏显。查 `references/cinematography-and-blocking.md`。用 `scripts/compile_manifest.py` 编译，Markdown 保留手写正文，结构化 JSON 分模型输出。只查目标方言及对应检查器。
   - Omni 默认用 `references/dialects/gemini-omni.md`、`scripts/omni_check.py`。H3 用 `references/dialects/minimax-h3.md`、`scripts/h3_check.py`。
   - Seedance 用 `references/dialects/seedance.md`、`scripts/diagnose_prompt.py`。其他模型查 `references/dialects/other-models.md`，不得使用退役模型。优先查询 `scripts/runs.py` 的授权实拍案例，必要时仅将 `packs/seedance-retrieval/seedance_search.py` 作为结构参考。
   - 执行 `scripts/pipeline.py` 的阶段 4、4.5，复核 `scripts/craft_lint.py`、`scripts/continuity_check.py` 和 `scripts/edit_check.py`。用 `scripts/animatic.py` 预演，盲看关键帧并检查实体、文字与时间线。
5. 先试拍两镜，选对白和动作难点，确认身份、口型、手与道具后才批量。未经授权只输出试拍计划。
6. 用 `scripts/flow_batch.py` 检查缓存与风险。可选 `scripts/render.py` 默认演练。逐镜检查，三次止损，改拍结果或简化动作。中断先查原任务。记录所有结果、费用及人工用时。

## 7–9 剪辑、审片和交付
7. 按实际表演选入出点。用 `scripts/score_spotting.py` 点乐，`scripts/assemble.py` 按帧合成并复核原声、字幕、响度和台账。兼容工具见 `scripts/rough_cut.py`、`scripts/frame_handoff.py` 和 `scripts/cut_audit_frames.py`。
8. 先盲看复述，再看 `scripts/audit_pack.py` 的探针、切点和实体矩阵。按 `references/post-cut-and-qa.md` 检查缺陷，有争议的片段交人判断。先本地修复，再按需重拍，改片后重新审查。
9. 运行 `scripts/preflight.py` 的 deliver 阶段，核对摘要、审核证据和资源收口。可要求外部签名。完整性通过仍需人工确认内容，保留不确定项。
