#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""单源构建双入口：从唯一规范生成 SKILL.md（≤90 行）与 AGENTS.md，杜绝手工双写漂移。

用法：
  python3 scripts/build_entrypoints.py          # 重新生成 SKILL.md 与 AGENTS.md
  python3 scripts/build_entrypoints.py --check  # 仅校验二者与单源一致（CI 门禁）
"""
from __future__ import annotations
import argparse, json, pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]

FRONTMATTER = """---
name: shortdrama-producer
description: "AI 短剧与视频制片编译器（v{version}）：Stage 0–9 完整端到端制片闭环（≤30s 快车道、Stage 1–2 四大第一性原理叙事开关/广义素材改编/去修辞物理翻译与双盲预检、Stage 3 定妆试音配乐、Stage 4 四轨声景/前置降维/退役模型门禁与 5s animatic、Stage 5–6 试拍与五维降维止损、Stage 7 选材精剪与按帧合成、Stage 8 配音抽查与成片盲审、Stage 9 逐项证据核验）。"
license: MIT
user-invocable: true
tags: [seedance, gemini-omni, minimax-h3, google-flow, video-prompt, short-drama, workflow, compiler, voice-lock]
metadata:
  version: "{version}"
  copyright: "Copyright (c) 2026 Eleven1111"
  author:
    name: "Eleven1111"
    github: "https://github.com/Eleven1111"
---
"""

CORE_BODY = """# shortdrama-producer (v{version})

> 由 `scripts/build_entrypoints.py` 单源生成。**按需加载原则**：每次任务只读取命中的体裁/工艺卡与目标引擎方言卡，禁止全量通读 `references/` 或 `packs/`。

## Role & Routing Discipline
Turn an idea, meme (`adapt`), or story concept into production-ready scripts, continuity assets, checked prompts, and cinema-mastered deliverables — **autonomously, end to end**. Never ask technical questions (lens/ratio/lighting/model flags); ask ≤2 option questions only for high-cost creative forks.
- **Fast Lane (`≤30s` single-shot or `prompt-only`)**: Stage 0 → target dialect card + `omni_check.py` / `h3_check.py` / `diagnose_prompt.py` (1 step, zero extra ceremony).
- **Autonomy-Mode Mandatory Subagent Contract** (`references/clarification-and-symposium.md`): When the user grants full autonomy ("不用请示我"), **NEVER skip** Stage 1 symposium, Stage 2 table read, Stage 4 animatic blind check, Stage 5 2-shot pilot check, or Stage 8 §5 blind audit — dispatch them automatically to fresh subagents.

## Stage 0–9 Full Production Closed Loop (`>30s` Drama / Animation)
1. **Stage 0 · Intake & Anchor** (`references/clarification-and-symposium.md`): Lock deliverable mode (`full-direction`, `prompt-only`, `script-only`, `diagnosis-only`, `revision`, `adapt`), medium, ratio, autonomy mode, and default backend (**Google Flow / Gemini Omni 1.2 Flash** by default; use MiniMax H3 only on explicit need). Optionally run `python3 scripts/pipeline.py probe --manifest <m> --json` (parallel proxy/TUN Fake-IP health, optional `--probe-colab`, Flow safety-word pre-scan; `recommended_model_tier: "fast"` for deterministic runs).
2. **Stage 1 · Concept, Adaptation & Story Logic Blueprint** (`references/narrative-blueprints.md`, `references/story-and-dialogue-craft.md`): Lock single primary genre via 4 first-principles switches (Information Gap / Expectation Subversion / Irreversible Cost / AV Attention), run lightweight symposium (same-seed switch-turning for `adapt` + Devil's Advocate) → 3–5 real dramatic scenes (or 4-beat False Confirmation twist for `30–90s` high-concept shorts; plus Controlling Idea × Counter-Idea, True Dilemma & 4-tier antagonism for `>60s` drama — skipped in `≤30s` Fast Lane), pass Stage 1 binary `[是/否]` gate & zero-context blind read.
   - Load ONLY matching genre pack: Commercial 60–100 ep microdrama → `packs/series/series-microdrama-protocol.md` (`packs/series/world_state_check.py`) · Animation/emotional/thriller → `references/animation-and-emotional-short.md` · HK suspense/action craft → `packs/hk-craft/craft_hk_dramaturgy.md` & `packs/hk-craft/craft_hk_kinetic_editing.md`.
3. **Stage 2 · Decoupled Screenplay & Dual-Blind Review (`script.md`)**: Lock Stage 2A Voice Bible & Scene Contracts (McKee Gap / minimum conservative action; Scale Firewall: zero shot/4–6s/15-char caps in Stage 1–2), write pure Chinese action/dialogue with rhetoric-to-observable translation, Exposition as Ammunition & IF-THEN surgical fixes (`references/story-and-dialogue-craft.md`). Run `python3 scripts/script_lint.py script.md --mode drama` & `python3 scripts/prep_script_review.py prep script.md --mode drama --out script_review_pack.md`, dispatch fresh subagent for View-A Logic + View-B Dialogue-Ear review → `script_review.md` (max 1 full + 1 diff), then lock via `python3 scripts/preflight.py script.md --stage script --review script_review.md --strict`.
   - For each decisive scene, test desire → resistance → choice → consequence. Identify the person whose mind changes and cover that reaction. Remove repeated explanations by testing a version without the line. Respect observational, silent and non-narrative work.
4. **Stage 3 · Look-Dev & Audio Bible (`references/continuity-av-protocol.md`, `references/scoring-and-sound-design.md`)**: Lock 3-panel `_vN` character sheets (for look-dev/keyframing; pass clean single-pose plates to video ref slots to prevent twin/split artifacts), Asset SSOT master prop/location plates (never mix `v1/` into `v2/`), 1 aesthetic hero frame, 1-line TTS audition per character (unique `voice_id`, `pitch=0`, fixed `emotion`), voice plan, and FlowMusic/Lyria-safe archetype score (`cues[]`, zero composer names, zero synthetic sine BGM).
5. **Stage 4 · Shotlist, 4-Track Soundscape, Compile, `preflight` & 5s Animatic (`references/cinematography-and-blocking.md`)**:
   - Target dialect card (load ONE, or route per-shot across active models; never route retired models): `references/dialects/gemini-omni.md` (`3–15s`, Flow black-bar & safety words) · `references/dialects/minimax-h3.md` (`5–15s`, `<d>[Language]` + `(S1)`) · `references/dialects/seedance.md` (`≤5,000` chars; optional `packs/seedance-retrieval/seedance_search.py`) · `references/dialects/other-models.md`.
   - Plan 4-track soundscape + 1–3s J/L-Cut & pre-emptive AI-safe framing before compiling; run `scripts/craft_lint.py`, `scripts/omni_check.py`/`scripts/h3_check.py`/`scripts/diagnose_prompt.py`, `scripts/continuity_check.py`, `scripts/edit_check.py` (blocks `ASL≥10s & σ<0.6`, `push_ratio>25%`, warns 0 J/L-Cut mechanical cuts), `scripts/voice_cast_check.py --require-asr`, `scripts/compile_manifest.py` (emits extended `production_manifest.json` + HTML/EDL/FCPXML), `scripts/score_spotting.py` (comb-filter cut BPM, dialogue pockets & Spot SFX onset schedule), `python3 scripts/pipeline.py run --stage 4 --manifest production_manifest.json` (aggregates `scripts/preflight.py` + `scripts/flow_batch.py` safety lint), then keyframes + `python3 scripts/animatic.py production_manifest.json --out animatic.mp4` (`--encoder auto` prefers VideoToolbox on macOS intermediates; `--skip-animatic` opt-out; 0 video GPU), then `python3 scripts/pipeline.py keyframe-audit` before any batch video render (intercepts C2/C3/C5 static defects at 0 video cost).
   - Carry start/end states, time tracks, exact facts and counters into the sidecar (`references/continuity-av-protocol.md` §四). Use `post.review_motion` on risky interactions. Plan clean plates for precise text, times and counters. Split difficult contact into intent, occlusion and result.
6. **Stage 5 · 2-Shot Motion Pilot (Canary)**: Render ONLY 2 high-risk shots (1 dialogue CU + 1 action/prop shot) and inspect `0.5s` frame strips + ASR before batch launch.
7. **Stage 6 · Batch Render & Per-Clip `0.5s` Micro-QA**: Hand off `production_manifest.json` / `flow_manifest.json` / `omni_jobs.json` / `h3_shots.json` via explicit `--dry-run` confirmation (`scripts/flow_batch.py plan` emits single-wave plan with content-hash cache hits from `scripts/pipeline.py cache`) to local execution adapters (never auto-spend in core skill; verify all clips in parallel via `scripts/flow_batch.py verify` for resolution/fps/duration/first-frame RMSE, inspect exceptions & `0.5s` frames, keep `scripts/frame_handoff.py` for continuous cross-unit handoff).
8. **Stage 7 · Cinema Mastering (`scripts/assemble.py`)** (`references/post-cut-and-qa.md`, `references/scoring-and-sound-design.md`): Review actual takes independently of generation lengths. Mark usable ranges, choose reaction/insert coverage and discard weak material. Record selected in/out and reason, compare to target_duration_s. Assemble on an integer frame clock (audio activity estimates, explicit dialogue windows, multi-cue `cues[]` + perceived-peak `sfx_cues[]`, smooth ramp ducking & 2.6 kHz dialogue-pocket EQ, `15ms` click-free silence vacuums, optional `--export-score-stem`, Pillow breath cards/subs, EBU R128 LUFS/TruePeak & exact `timeline_ledger.json`). Legacy fast rough-cut remains available via `scripts/rough_cut.py`.
9. **Stage 8 · Adversarial §5 Blind Audit & Surgical Repair Loop**: Run `python3 scripts/audit_pack.py final.mp4 --out-dir audit_pack --manifest production_manifest.json --ledger final_timeline_ledger.json` (parallel probes/frames/cuts; entity HD matrices `qa_char_*`/`qa_prop_*`/`qa_loc_*`, two-stage cut pairs `scripts/cut_audit_frames.py`, `physical_probes.json`, `blind_audit_prompt.md`). Give an independent viewer only the final video first (large films may shard parallel scene review via `scripts/pipeline.py scene-audit` / `scene-merge`). Record recall before revealing probes. Then check state strips, edit decisions, native stems, mixed dialogue vs scheduled cues and visible lips separately. Complete the evidence template in `audit_pack/audit_verdict.json` and self-check with `scripts/pipeline.py verdict-check` before returning. Missing evidence stays PENDING. On `FAIL`: **Tier 1** 0-GPU local fix → **Tier 2** 1–3 clip reroll → **Same-Auditor Diff Re-Audit**.
10. **Stage 9 · Delivery & Teardown Gate**: Run `python3 scripts/preflight.py --stage deliver --manifest production_manifest.json --video final.mp4 --verdict audit_pack/audit_verdict.json` (verifies `PASS`, 0 CRITICAL, `independent_auditor=true`, matching master/manifest/probes, timecoded evidence and MP4 `SHA256`, `active_gpu_sessions == 0`, `active_autopilot_jobs == 0`), inspect `references/prompt-templates.md` only if template authoring is requested, then optionally draft social pack & log telemetry.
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
