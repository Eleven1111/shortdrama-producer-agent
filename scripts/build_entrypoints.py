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
description: "AI 短剧与视频制片编译器（v{version}）：纯叙事盲读、60–100 集微短剧工业协议、港式戏剧动力学与动作情绪剪辑图谱（edit_check/EDL/FCPXML/rough_cut 粗剪装配）、3–6s 短镜优先与 Asset SSOT 母板锁（默认只出文本不自动付费渲染）。"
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
   - Deliverable modes: `full-direction` (default) · `prompt-only` · `script-only` · `diagnosis-only` (run checker / Braintrust 4-lens read-only critique first, do not rewrite) · `revision` (preserve structure) · `adapt` (meme/joke → joke card + shotlist + blind-retell test).
   - Input routing: `≥3 dims` (≤30s) → generate immediately · `1–2 dims` → ≤2 option questions · `near-zero` → offer 3 concrete directions · `>30s` story film or `script-only` outline → proactively propose 1-round lightweight symposium (with Devil's Advocate) before locking shotlist.
2. **Step 1 — Pure Narrative Gate FIRST, Then Genre Card & Dialect** (check char budget BEFORE writing):
   - **Step 1A Story & Subtext Gate** (`references/narrative-blueprints.md` §0.5): For drama/action, write a **zero-camera-jargon narrative prose piece** (hidden motivation/subtext, emotional turning beats, physical trigger causality, pivotal dialogue visual proof) and pass a zero-context blind read BEFORE touching shotlists.
   - **Commercial Series / Vertical Microdrama (60–100 eps)** (`references/series-microdrama-protocol.md`, load ONLY for multi-episode series): Run DSR 5-stage decoupled pipeline — Logline stress test & Series Bible (4-tier villain ladder + Character Voice Bible) → 5-batch season arc + BNDT backward prop tree + 🔥/💰 matrix → 4-beat 90s skeleton (Mute Test + Early-Cut 2s Button) + Script-Doctor pass (anti-AI-ism, anti-villain-bleaching) → Live-Action 14-field / AI Dual-Track shotlist → 50-point gate + `world-state.json` update.
   - **Animation & Emotional / Thriller Short (1–10 min)** (`references/animation-and-emotional-short.md`, load ONLY for animation/growth shorts): Universal animation base (Color Script, 3-state prop, material physics, 2D camera diversity `≤20%` push-in, pre-climax silence, `≥2s` resonance) + Pixar growth route (Want/Need, pain test, What-If) OR Satoshi Kon thriller route (causal ring chain, graphic match-cut, zero corner badges).
   - **HK Dramaturgy & Kinetic Editing (on-demand)** (`references/craft_hk_dramaturgy.md`, `references/craft_hk_kinetic_editing.md`, `UNVERIFIED` pending sequence A/B): Dramatic Ledger (`scene_meat`/`power_shift`/`info_gap`/`ticking_clock`), claustrophobic 9:16 spatial subtext & prop-action translation, `signature_prop_habit`/`dignity_trigger`/`colloquial_cadence`, TVB cliffhanger cut; Action Overlap (`impact_beat` double-take), Dynamic ASL waveform, J/L-Cut audio bridge, Trim Handles (`≥0.3s`), continuous `sound_bed` & `lighting_bible`.
   - **Cinematography & AI-Motion Physics** (`references/cinematography-and-blocking.md`): **Beat-driven duration** — default **`3–6s`** for single-action/reaction/insert/transition shots (`5–6s` on H3); reserve **`8–12s` Unified Dramatic Units (2–3 motivated cuts)** ONLY for continuous multi-beat dialogue/blocking. **Elide transit** (no rear-chase running); **floor-object perspective** (high-angle/full-body + `no counter/pedestal`); **9:16 Y/Z-axis + OLED safe zone (`660×960 px`)**; **restrained micro-acting** (90% stillness anchor); realistic wuxia anti-slop.
   - **Target Engine Dialect** (read ONLY the one needed):
     - Seedance 2.0/2.5 / Dreamina → `references/dialects/seedance.md` (≤5,000 chars hard cap; Chinese or English native)
     - Gemini Omni 1.2 Flash → `references/dialects/gemini-omni.md` (3–15s default, 3–10s FL2V/extend, `16:9`/`9:16`, dual `single` / 2–3 cut `unit` mode, Flow black-bar & safety-word table, Chinese TTS loop)
     - MiniMax H3 (Base / Ref2VA) → `references/dialects/minimax-h3.md` (5–15s, prefer `5–6s` for single-beat shots, English body + `<d>[Language] ...</d>` + `(S1)`, 300–500 words, native `[Shot 1..3]` cuts)
     - Kling 3/4 · Wan 3.0 · Veo 3.1/Flow · Runway Gen-4.5 · Vidu Q2 → `references/dialects/other-models.md`
3. **Step 2 — Retrieve Real Production Patterns** (optional for Seedance/realism):
   - `python3 scripts/seedance_search.py "<scene keywords (en/zh)>" 3` (zero-dep SQLite FTS5; borrow structure/density only, never copy source story/IP).
4. **Step 3 — Visual + Voice Continuity & Asset SSOT** (`references/continuity-av-protocol.md`):
   - Multi-shot recurring characters require **3-panel reference sheets** (`_vN` edits); props/walls spanning `≥3` shots require **unique master plates (Asset SSOT)**; **never mix `v1/` keyframes into `v2/`**.
   - **Unspoiled Start Frames** (never spoil standoff/result at 0.0s; on Flow `prominent people` blocks, fall back to scene-lit 3/4-profile start frames + `FL2V`) + **Voice Identity Lock** (Rung 1 native → Rung 2 unified TTS → Rung 3 text spec).
   - Cross-unit continuation: extract actual last frame via `python3 scripts/frame_handoff.py <prev.mp4>` before writing next unit; never chain off unverified planned states.
5. **Step 4 — Deterministic Gates, Manifest & Post-Cut Multimodal QA** (`references/prompt-templates.md`, `references/post-cut-and-qa.md`):
   - Script & Series Gates: `python3 scripts/script_lint.py <ep.md> --mode microdrama` (AI-ism, unfilmable psychology, docu/exposition-dump, dialogue caps, villain bleaching) · `python3 scripts/world_state_check.py <world-state.json>` (knowledge boundary, BNDT prop paradox, 3-in-a-row twist anti-entropy) · `python3 scripts/voice_cast_check.py <voice_manifest.json> --require-asr` (one-character-one-voice lock, `pitch=0`, speed/atempo & lip-span guard)
   - Prompt & Editorial Gates (auto-run `scripts/craft_lint.py`): Seedance `diagnose_prompt.py --strict` · Omni 1.2 `omni_check.py --version 1.2-flash` · H3 `h3_check.py -s <5-15>` · Batch `continuity_check.py <shots.md>` · Editorial `python3 scripts/edit_check.py <shots.md> --episode-end` · Bundle + EDL/FCPXML `python3 scripts/compile_manifest.py <shots.md> --out-dir <dir>` · Local Rough Cut `python3 scripts/rough_cut.py <manifest.json> --out rough_cut.mp4 --dry-run`
   - Post-render QA: align dubs to 20ms native lip-movement spans, trim static holds (`≤2s`), repair localized artifacts via clean-frame overlay, extract high-res cut pairs (`scripts/cut_audit_frames.py`) + Pillow face-consistency grid + machine-computed timeline, and run a **mandatory fresh-context independent multimodal review (C1–C5)** — never self-approve.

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
