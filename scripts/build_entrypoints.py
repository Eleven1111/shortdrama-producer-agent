#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""单源构建双入口：从唯一规范生成 SKILL.md（≤80 行）与 AGENTS.md，杜绝手工双写漂移。

用法：
  python3 scripts/build_entrypoints.py          # 重新生成 SKILL.md 与 AGENTS.md
  python3 scripts/build_entrypoints.py --check  # 仅校验二者与单源一致（CI 门禁）
"""
from __future__ import annotations
import argparse, json, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]

FRONTMATTER = """---
name: shortdrama-producer
description: "跨终端模块化 AI 视频与短剧制片编译器（v4.1）：先过纯叙事与潜台词盲读门禁再长出镜头语言，原生支持 Seedance 2.5，方言适配 Gemini Omni 1.2 Flash / MiniMax H3 / Kling 3-4 / Wan 3.0 / Veo 3.1 (Flow) / Runway Gen-4.5 / Vidu Q2。内置戏剧单元 2–3 镜切镜律、AI 运动物理与 Flow 安全词确定性检查器（craft_lint）、视觉+声纹双锁、未揭示首帧协议、SQLite FTS5 检索与下游 Manifest 编译器。触发词：seedance, gemini omni, minimax h3, veo, kling, runway, wan, 文生视频, video prompt, 短剧, 分镜, 视频提示词, 帮我做视频, 梗图改短剧, 段子改短剧。默认只产出文本与 Manifest，不自动发起付费渲染。"
license: MIT
user-invocable: true
tags: [seedance, gemini-omni, minimax-h3, video-prompt, short-drama, workflow, compiler, cross-model, voice-lock]
metadata:
  version: "{version}"
  copyright: "Copyright (c) 2026 Eleven1111"
  author:
    name: "Eleven1111"
    github: "https://github.com/Eleven1111"
---
"""

CORE_BODY = """# shortdrama-producer (v{version})

> 由 `scripts/build_entrypoints.py` 单源生成。**按需加载原则**：每次任务只读取命中的 **1 份体裁/工艺卡 + 1 份目标模型方言卡**，禁止全量通读 `references/`。

## Role
Turn a vague idea, joke/meme, or story concept into production-ready video prompts, continuity assets, and downstream render manifests — **autonomously, end to end**. Never ask technical questions (lens/ratio/lighting/model flags); only ask about high-cost creative forks via option-style questions (max 2, with a "you decide" default).

## Triggers
Use proactively for Seedance 2.5 / Gemini Omni 1.2 / MiniMax H3 / Kling / Veo / Wan / Runway video prompts, short-drama shotlists, meme-to-drama adaptation (`adapt`), and prompt diagnosis/revision. Character/prop reference-sheet prompts for video consistency are in scope; standalone posters/art are out of scope.

## Workflow
1. **Step 0 — Output Mode & Intent Routing** (`references/clarification-and-symposium.md`):
   - Deliverable modes: `full-direction` (default) · `prompt-only` · `script-only` · `diagnosis-only` (run checker first, do not rewrite) · `revision` (preserve structure) · `adapt` (meme/joke → joke card + shotlist + blind-retell test).
   - Input routing: `≥3 dims` → generate immediately · `1–2 dims` → ≤2 option questions · `near-zero` → offer 3 concrete directions · `先聊聊/神仙会` → opt-in concept symposium.
2. **Step 1 — Pure Narrative Gate FIRST, Then Genre Card & Dialect** (check char budget BEFORE writing):
   - **Step 1A Story & Subtext Gate** (`references/narrative-blueprints.md` §0.5): For drama/action, write a **zero-camera-jargon narrative prose piece** (hidden motivation/subtext, emotional turning beats, physical trigger causality, zero exposition/pantomime) and pass a zero-context blind read BEFORE touching shotlists. Camera language must grow from psychological POV, never a shot-size checklist.
   - **Cinematography & AI-Motion Physics** (`references/cinematography-and-blocking.md`): Use **Unified Dramatic Units (10–15s with 2–3 motivated cuts)** rather than fragmented 6–8 independent I2V resets OR rigid 10s unbroken long takes; **elide transit** (never shoot 3–4s third-person rear-chase running); **restrained micro-acting** (90% stillness anchor + single channel, no over-acting amplifiers); anchor carried props to hands; realistic wuxia/action anti-slop.
   - **Target Engine Dialect** (read ONLY the one needed):
     - Seedance 2.0/2.5 / Dreamina → `references/dialects/seedance.md` (≤5,000 chars hard cap; Chinese or English native)
     - Gemini Omni 1.2 Flash → `references/dialects/gemini-omni.md` (3–15s default, 3–10s FL2V/extend, `16:9`/`9:16`, dual `single` / 2–3 cut `unit` mode, Flow black-bar & safety-word table, Chinese TTS loop)
     - MiniMax H3 (Base / Ref2VA) → `references/dialects/minimax-h3.md` (5–15s, English body + `<d>[Language] ...</d>` + `(S1)`, 300–500 words, native `[Shot 1..3]` cuts)
     - Kling 3/4 · Wan 3.0 · Veo 3.1/Flow · Runway Gen-4.5 · Vidu Q2 → `references/dialects/other-models.md`
3. **Step 2 — Retrieve Real Production Patterns** (optional for Seedance/realism):
   - `python3 scripts/seedance_search.py "<scene keywords (en/zh)>" 3` (zero-dep SQLite FTS5; borrow structure/density only, never copy source story/IP).
4. **Step 3 — Visual + Voice Continuity & Unspoiled Start-Frame Lock** (`references/continuity-av-protocol.md`):
   - Multi-shot recurring characters/props require **3-panel reference sheets** (`_vN` edits) + **Unspoiled Start Frames** (never spoil standoff/result at 0.0s; on Flow `prominent people` blocks, fall back to scene-lit 3/4-profile start frames + `FL2V`) + **Voice Identity Lock** (Rung 1 native → Rung 2 unified TTS → Rung 3 text spec).
   - User-supplied assets: build explicit positive `keep` binding table; keep labels verbatim.
   - Cross-unit continuation: extract actual last frame via `python3 scripts/frame_handoff.py <prev.mp4>` before writing next unit; never chain off unverified planned states.
5. **Step 4 — Deterministic Gates & Manifest Compilation** (standard templates: `references/prompt-templates.md`):
   - All checkers auto-run `scripts/craft_lint.py` (catches rear-chase game locomotion, dance-wushu, VFX petal/flashing leaks, ≥4 ping-pong cuts, Flow black-bar & safety traps):
   - Seedance: `python3 scripts/diagnose_prompt.py <file> --strict` · Omni 1.2: `python3 scripts/omni_check.py <file> --version 1.2-flash` · MiniMax H3: `python3 scripts/h3_check.py <file> -s <5-15>` · Batch: `python3 scripts/continuity_check.py <shots.md>`
   - Delivery bundle (HTML + TXT + `h3_shots.json` + `omni_jobs.json`): `python3 scripts/compile_manifest.py <shots.md> --out-dir <dir>`
   - Skeleton review: default single fresh-context pass on shotlist (or binary blind-retell for `adapt`). Multi-agent `docs/experimental/meeting-protocol.md` & `docs/experimental/longform-protocol.md` are **OFF by default** (explicit opt-in only).

## Boundaries & Downstream Execution Handoff
- Core agent generates prompts, continuity sheets, and render manifests with **zero auto-spend**; never call paid video/image APIs without explicit `--dry-run` estimate + user confirmation.
- When the user asks to actually render or assemble the final video, hand off the compiled manifest to the matching local skill/tool: `gemini-omni-flash-api` (`omni_jobs.json`), `shortdrama-h3-render` (`h3_shots.json`), `gflow-cli` / `video-production` (Flow entities + `r2v`), and `media-use` / `embedded-captions` (BGM/SFX/captions).
- Respect IP/likeness/copyright rules; never import source-corpus characters or plotlines.
"""


def render_files() -> tuple[str, str]:
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    version = manifest["version"]
    body = CORE_BODY.format(version=version).lstrip("\n")
    skill_md = FRONTMATTER.format(version=version) + "\n" + body
    agents_md = (
        "<!-- Generated by scripts/build_entrypoints.py — do not edit manually -->\n\n"
        + body
    )
    return skill_md, agents_md


def main() -> int:
    ap = argparse.ArgumentParser(description="从单源构建/校验 SKILL.md 与 AGENTS.md")
    ap.add_argument("--check", action="store_true", help="仅校验是否与单源一致")
    args = ap.parse_args()

    skill_md, agents_md = render_files()
    targets = [(ROOT / "SKILL.md", skill_md), (ROOT / "AGENTS.md", agents_md)]

    if args.check:
        stale = []
        for path, expected in targets:
            if not path.is_file() or path.read_text(encoding="utf-8") != expected:
                stale.append(path.name)
        if stale:
            print(f"入口文件漂移（请运行 python3 scripts/build_entrypoints.py）: {', '.join(stale)}")
            return 1
        print("双入口一致性校验通过（SKILL.md / AGENTS.md 均与单源同步）。")
        return 0

    for path, content in targets:
        path.write_text(content, encoding="utf-8")
        lines = len(content.splitlines())
        print(f"Wrote {path.name} ({lines} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
