#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""preflight.py — 短剧全链路三阶段确定性前置与交付放行门禁（纯 Python stdlib）。

三阶段物理门禁：
  --stage script     : Stage 2 剧本定稿门禁（script_lint + 禁英文 Prompt 混入 + 对白/默片校验 + 日历闭环）
  --stage pre-render : Stage 4 渲染前总闸门（一角一音色 / 资产 SSOT 与跨版本隔离 / 日历算术 / 后端时长画幅 / 运镜与 ASL 死水 / 零角标 / 真实配乐）
  --stage deliver    : Stage 9 交付放行门禁（independent_auditor=true + PASS + 0 CRITICAL + 真实 MP4 SHA256 核验 + GPU/定时任务归零）
"""
from __future__ import annotations

import argparse
import datetime
import json
import pathlib
import re
import shutil
import statistics
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
AD_CREATIVE_DIR = HERE.parent / "packs" / "ad-creative"
for _p in (str(HERE), str(AD_CREATIVE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import ad_gate  # noqa: E402
import assemble
import audit_evidence
import common_io  # noqa: E402
import compliance_check  # noqa: E402
import edit_check  # noqa: E402
import model_specs  # noqa: E402
import prompt_compiler
import prep_script_review  # noqa: E402
import score_spotting  # noqa: E402
import rulebook
import script_lint  # noqa: E402
import voice_cast_check  # noqa: E402

PROMPT_LEAK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Duration/Aspect 规格头", re.compile(r"(?m)^\s*(?:Duration|Aspect\s+ratio)\s*[:：]", re.I)),
    ("H3/Omni 结构段", re.compile(r"\b(?:integrated_multimodal_description|subject_definitions|overall_soundscape)\b")),
    ("Seedance 锚点语法", re.compile(r"<<<[^<>]+>>>")),
)

ZH_NUM = {
    "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6,
    "七": 7, "八": 8, "九": 9, "十": 10, "十一": 11, "十二": 12,
}
MONTH_LABEL_RE = re.compile(r"(?:^|[\s·•\-/,(])(十二|十一|十|[一二三四五六七八九]|1[0-2]|0?[1-9])月(?![前后])")
REL_MONTH_RE = re.compile(r"(十二|十一|十|[一二三四五六七八九两]|\d+)\s*个月([前后])")
VERSION_TOKEN_RE = re.compile(r"(?:^|[_/.-])(v\d+)(?:$|[_/.-])", re.I)

# 2026-12 retired / deprecated video models blacklist (single source: model_specs.py)
RETIRED_MODEL_RE = model_specs.RETIRED_MODEL_RE


def _zh_or_int(tok: str) -> int | None:
    tok = tok.strip()
    if tok in ZH_NUM:
        return ZH_NUM[tok]
    if tok.isdigit():
        return int(tok)
    return None


def _shift_month(year: int, month: int, delta_months: int) -> tuple[int, int]:
    total = year * 12 + (month - 1) + delta_months
    return total // 12, (total % 12) + 1


def check_calendar_anchors(anchors: list[dict]) -> list[str]:
    """Validate calendar arithmetic consistency across timeline_anchors."""
    errors: list[str] = []
    if not anchors:
        return errors

    base_anchor = next((a for a in anchors if isinstance(a, dict) and a.get("base_anchor")), None)
    if base_anchor is None:
        base_anchor = next((a for a in anchors if isinstance(a, dict) and a.get("iso_date")), None)

    base_date: datetime.date | None = None
    if base_anchor and base_anchor.get("iso_date"):
        try:
            base_date = datetime.date.fromisoformat(str(base_anchor["iso_date"])[:10])
        except ValueError:
            errors.append(f"时间线基准锚点 iso_date 非法: {base_anchor.get('iso_date')!r}")
            return errors

    # Track per-anchor parsed dates relative to base or first anchor
    anchor_dates: list[tuple[str, datetime.date]] = []
    for idx, anc in enumerate(anchors):
        if not isinstance(anc, dict):
            continue
        aid = str(anc.get("id") or f"anchor_{idx + 1}")
        label = str(anc.get("label") or anc.get("text") or "")
        iso_raw = anc.get("iso_date")
        parsed_date: datetime.date | None = None
        if iso_raw:
            try:
                parsed_date = datetime.date.fromisoformat(str(iso_raw)[:10])
            except ValueError:
                errors.append(f"时间锚点 `{aid}` iso_date 非法: {iso_raw!r}")
                continue

        # Determine relative month offset from explicit field or label text ("四个月前")
        rel_months = anc.get("rel_months")
        if rel_months is None:
            m_rel = REL_MONTH_RE.search(label)
            if m_rel:
                n = _zh_or_int(m_rel.group(1))
                if n is not None:
                    rel_months = -n if m_rel.group(2) == "前" else n

        # Determine baseline date for this anchor
        ref_date = base_date
        if anc.get("relative_to"):
            target = next((d for name, d in anchor_dates if name == anc["relative_to"]), None)
            if target:
                ref_date = target

        label_month = None
        m_lbl = MONTH_LABEL_RE.search(label)
        if m_lbl:
            label_month = _zh_or_int(m_lbl.group(1))

        if parsed_date is not None and label_month is not None and parsed_date.month != label_month:
            errors.append(
                f"时间锚点 `{aid}` 标签月份({label_month}月)与 iso_date({parsed_date.isoformat()}) 自相矛盾"
            )

        if rel_months is not None and ref_date is not None and not anc.get("base_anchor"):
            exp_y, exp_m = _shift_month(ref_date.year, ref_date.month, int(rel_months))
            if parsed_date is not None and (parsed_date.year != exp_y or parsed_date.month != exp_m):
                errors.append(
                    f"时间线日历算术矛盾 `{aid}` (`{label}`): 从基准 {ref_date.strftime('%Y-%m')} "
                    f"偏移 {int(rel_months):+d} 月应为 {exp_y:04d}-{exp_m:02d}，实际为 {parsed_date.strftime('%Y-%m')}"
                )
            if label_month is not None and label_month != exp_m:
                errors.append(
                    f"时间线日历算术矛盾 `{aid}` (`{label}`): 从基准 {ref_date.strftime('%Y-%m')} "
                    f"偏移 {int(rel_months):+d} 月应为 {exp_m}月，文本却写为 {label_month}月"
                )

        if parsed_date is not None:
            anchor_dates.append((aid, parsed_date))
        elif ref_date is not None and rel_months is not None:
            exp_y, exp_m = _shift_month(ref_date.year, ref_date.month, int(rel_months))
            anchor_dates.append((aid, datetime.date(exp_y, exp_m, min(ref_date.day, 28))))

    return errors


def check_script_stage(
    script_text: str,
    *,
    mode: str = "drama",
    content_type: str | None = None,
    silent_film: bool = False,
    manifest: dict | None = None,
    review_text: str | None = None,
    blind_read: dict | None = None,
    calibration: dict | None = None,
    duration_s: float | None = None,
    brief: dict | None = None,
    creative_tests: dict | None = None,
    base_dir: pathlib.Path | None = None,
) -> dict:
    """Validate Stage 2 independent screenplay (script.md)."""
    header_ct = ad_gate._parse_headers(script_text).get("content_type", "").strip().lower()
    explicit_ct_errors: list[str] = []
    if content_type is None and not ((manifest or {}).get("meta") or {}).get("content_type") and not (manifest or {}).get("content_type"):
        if header_ct and header_ct not in compliance_check.VALID_CONTENT_TYPES:
            explicit_ct_errors.append(
                f"非法 # content_type: `{header_ct}`（允许：{', '.join(compliance_check.VALID_CONTENT_TYPES)}）"
            )
    eff_type = str(
        content_type
        or ((manifest or {}).get("meta") or {}).get("content_type")
        or (manifest or {}).get("content_type")
        or (header_ct if header_ct in compliance_check.VALID_CONTENT_TYPES else "")
        or (mode if mode in compliance_check.VALID_CONTENT_TYPES else "drama")
    ).strip().lower()
    if eff_type not in compliance_check.VALID_CONTENT_TYPES:
        eff_type = "drama"

    lint_res = script_lint.lint_script(script_text, mode=mode, content_type=eff_type)
    errors = list(explicit_ct_errors) + list(lint_res["errors"])
    warnings = list(lint_res["warnings"])
    metrics = dict(lint_res["metrics"])

    for label, pat in PROMPT_LEAK_PATTERNS:
        if pat.search(script_text):
            errors.append(
                f"独立剧本 Stage 2 禁止混入 `{label}` —— 剧本只写分场/动作/中文台词/时间锚点，Prompt 留在 Stage 4"
            )

    if not silent_film and eff_type != "mood" and lint_res["metrics"]["dialogue_lines"] == 0:
        errors.append("未解析到任何有效台词行（Stage 2 剧本须含可读对白；纯默片请加 --silent-film 或将 content_type 设为 mood）")

    if manifest and isinstance(manifest.get("timeline_anchors"), list):
        errors.extend(check_calendar_anchors(manifest["timeline_anchors"]))

    if eff_type in {"ad", "branded_drama"}:
        ad_res = ad_gate.check_ad_script(
            script_text,
            brief=brief,
            manifest=manifest,
            creative_tests=creative_tests,
            content_type=eff_type,
        )
        errors.extend(ad_res["errors"])
        warnings.extend(ad_res["warnings"])
        metrics["ad_gate"] = ad_res["metrics"]

        comp_res = compliance_check.check_compliance(
            manifest, script_text, stage="script", content_type=eff_type, base_dir=base_dir
        )
        errors.extend(comp_res["errors"])
        warnings.extend(comp_res["warnings"])
        metrics["compliance"] = {
            "errors": len(comp_res["errors"]),
            "warnings": len(comp_res["warnings"]),
            "human_review_items": len(comp_res["human_review_items"]),
        }

    if review_text is not None:
        r_res = prep_script_review.verify_review(script_text, review_text, require_pass=True)
        errors.extend(r_res["errors"])
        warnings.extend(r_res["warnings"])
        metrics["review_verification"] = r_res["metrics"]

    if blind_read is not None and hasattr(prep_script_review, "verify_blind_read"):
        b_res = prep_script_review.verify_blind_read(
            script_text,
            blind_read,
            calibration=calibration,
            duration_s=duration_s,
            content_type=eff_type,
        )
        errors.extend(b_res["errors"])
        warnings.extend(b_res["warnings"])
        metrics["blind_read"] = b_res["metrics"]

    return {
        "stage": "script",
        "errors": errors,
        "warnings": warnings,
        "metrics": metrics,
    }


def _flatten_voice_entries(manifest: dict) -> list[dict]:
    cast = manifest.get("cast") or {}
    items: list[dict] = []

    if isinstance(cast, dict):
        for role_key, cfg in cast.items():
            if not isinstance(cfg, dict):
                continue
            items.append({
                "id": f"cast:{role_key}",
                "character": cfg.get("base_character") or role_key,
                "voice_id": cfg.get("voice_id") or cfg.get("voice") or "",
                "pitch": cfg.get("pitch", 0),
                "emotion": cfg.get("emotion", ""),
                "speed": cfg.get("speed", 1.0),
            })

    for sh in manifest.get("shots") or []:
        sid = sh.get("id") or "?"
        for idx, dlg in enumerate(sh.get("dialogue") or [], 1):
            if not isinstance(dlg, dict):
                continue
            char = str(dlg.get("character") or dlg.get("speaker") or dlg.get("spk") or "").strip()
            base = voice_cast_check.normalize_role(char)
            cast_cfg = cast.get(char) or cast.get(base) or {}
            vid = dlg.get("voice_id") or dlg.get("voice") or cast_cfg.get("voice_id") or ""
            items.append({
                "id": str(dlg.get("id") or f"{sid}_{idx}"),
                "character": char,
                "base_character": dlg.get("base_character") or base,
                "voice_id": vid,
                "pitch": dlg.get("pitch") if dlg.get("pitch") is not None else cast_cfg.get("pitch", 0),
                "emotion": dlg.get("emotion") or cast_cfg.get("emotion") or "",
                "speed": dlg.get("speed") if dlg.get("speed") is not None else cast_cfg.get("speed", 1.0),
                "atempo": dlg.get("atempo"),
                "duration": dlg.get("dur") or dlg.get("duration"),
                "window_dur": dlg.get("window_dur") or (
                    (float(dlg["t1"]) - float(dlg["t0"])) if dlg.get("t0") is not None and dlg.get("t1") is not None else None
                ),
            })
    return items


def check_prerender_stage(
    manifest: dict,
    manifest_dir: pathlib.Path,
    *,
    skip_file_check: bool = False,
    require_keyframes: bool = False,
    brief: dict | None = None,
    creative_tests: dict | None = None,
) -> dict:
    """Validate Stage 4 production_manifest.json before batch video rendering."""
    errors: list[str] = []
    warnings: list[str] = []

    shots = manifest.get("shots") or []
    if not shots:
        return {"stage": "pre-render", "errors": ["production_manifest.json 中 shots 为空"], "warnings": [], "metrics": {}}

    meta = manifest.get("meta") or {}
    medium = str(meta.get("medium") or "drama").lower()
    content_type = str(meta.get("content_type") or manifest.get("content_type") or "drama").strip().lower()
    backend = str(meta.get("backend") or "flow").lower()

    durations = []
    try:
        plan = assemble.build_cinema_plan(manifest, manifest_dir)
        for item in plan["items"]:
            if item["kind"] == "shot":
                durations.append(assemble.planned_duration(item, plan["fps"]))
        for entry in [*(s.get("editorial") or {} for s in shots), *(manifest.get("timeline") or [])]:
            if "target_duration_s" in entry:
                target = entry["target_duration_s"]
                if type(target) not in (int, float) or not 0 < target < float("inf"):
                    errors.append("target_duration_s 必须为有限正数")
    except (TypeError, ValueError, OverflowError) as exc:
        errors.append(f"剪辑计划无效: {exc}")

    # 1. Voice cast lock (when cast or shot dialogue exists)
    voice_items = _flatten_voice_entries(manifest)
    if voice_items:
        vres = voice_cast_check.check_voice_manifest({"lines": voice_items}, require_asr=False, allow_emotion_variants=True)
        errors.extend(vres["errors"])
        warnings.extend(vres["warnings"])

    # 2. Asset SSOT & cross-version isolation
    assets = manifest.get("assets") or {}
    project_ver = str(meta.get("version_tag") or "").lower()
    if not project_ver:
        for part in manifest_dir.parts:
            if re.fullmatch(r"v\d+", part, re.I):
                project_ver = part.lower()
                break

    asset_versions_seen: dict[str, set[str]] = {}
    for aid, _, apath, allow_cross in common_io.extract_asset_entries(manifest):
        if apath and not skip_file_check and not (manifest_dir / apath).exists():
            errors.append(f"资产 SSOT 缺失文件: assets[{aid}] -> {apath}")
        if apath and project_ver:
            path_vers = {m.group(1).lower() for m in VERSION_TOKEN_RE.finditer(apath)}
            for pv in path_vers:
                if pv != project_ver and not allow_cross:
                    errors.append(f"跨版本资产目录污染: 项目 `{project_ver}` 引用了 `{aid}` 路径 `{apath}`")

    for sh in shots:
        sid = sh.get("id") or "?"
        post = sh.get("post") or {}
        override = bool(post.get("version_override"))
        raw_refs = sh.get("refs")
        if raw_refs is not None and not isinstance(raw_refs, (list, tuple)):
            raw_refs = []
        for ref in raw_refs or []:
            ref_str = ref.get("path") or ref.get("id") or "" if isinstance(ref, dict) else str(ref)
            if not ref_str:
                continue
            if not skip_file_check:
                path = prompt_compiler.resolve_refs([ref], assets)[0]
                if not (manifest_dir / path).is_file():
                    errors.append(f"镜 {sid}: refs `{ref_str}` 引用文件不存在")
            base_entity = re.sub(r"_v\d+$", "", ref_str, flags=re.I)
            m_v = re.search(r"_(v\d+)$", ref_str, re.I)
            if m_v and not override:
                asset_versions_seen.setdefault(base_entity, set()).add(m_v.group(1).lower())
        if require_keyframes and not skip_file_check:
            sf = sh.get("start_frame")
            if sf and not (manifest_dir / sf).exists():
                errors.append(f"镜 {sid}: start_frame 文件缺失 `{sf}`")

    for ent, vers in sorted(asset_versions_seen.items()):
        if len(vers) > 1:
            errors.append(f"跨版本资产混用: 实体 `{ent}` 同时出现版本 {sorted(vers)}（请锁定单一当前版本或显式标注 version_override）")

    # 3. Calendar arithmetic closure
    if isinstance(manifest.get("timeline_anchors"), list):
        errors.extend(check_calendar_anchors(manifest["timeline_anchors"]))

    # 4. Backend retired-model blacklist, duration & aspect ratio bounds + Corner badge block + Editorial grammar
    for field_name in ("backend", "model"):
        val = str(meta.get(field_name) or "").strip()
        if val and RETIRED_MODEL_RE.match(val):
            errors.append(
                f"已停用/退市模型硬阻断: meta.{field_name}=`{val}` —— 请迁移至在役主力模型（见 references/dialects/other-models.md）"
            )

    cam_moves: list[str | None] = []
    for sh in shots:
        sid = sh.get("id") or "?"
        retired_flagged = False
        for field_name in ("backend", "model"):
            sval = str(sh.get(field_name) or "").strip()
            if sval and RETIRED_MODEL_RE.match(sval):
                errors.append(
                    f"镜 {sid}: 已停用/退市模型硬阻断（{field_name}=`{sval}`）—— 禁止路由退役接口"
                )
                retired_flagged = True
        cfg = model_specs.resolve_effective_shot_config(sh, meta)
        if not cfg["is_retired"] or not retired_flagged:
            s_errs, s_warns = model_specs.validate_effective_shot_config(
                cfg,
                check_aspect=(cfg["duration"] is not None or bool(sh.get("aspect_ratio"))),
            )
            # Avoid duplicating project-level retired error already emitted above
            for e in s_errs:
                if not (cfg["is_retired"] and "已停用/退市模型硬阻断" in e and any("meta." in ex for ex in errors)):
                    errors.append(f"镜 {sid}: {e}")
            warnings.extend(f"镜 {sid}: {w}" for w in s_warns)
        neg_val = cfg["negative"]
        if neg_val:
            neg_target = cfg["raw_model"] if cfg["model_key"] else cfg["fallback_spec_key"]
            for nw in model_specs.lint_negative_polarity(neg_val, neg_target):
                warnings.append(f"镜 {sid}: {nw}")

        ed = sh.get("editorial") or {}
        cam = sh.get("camera") or ed.get("camera_move")
        if not cam and sh.get("body"):
            cam = edit_check._infer_camera_move_from_body(str(sh["body"]))
        cam_moves.append(str(cam).lower() if cam else None)

        post = sh.get("post") or {}
        if medium not in {"news", "docu", "documentary"} and post.get("badge_overlay"):
            errors.append(f"镜 {sid}: 剧情/动画片（medium={medium}）严禁角标/PPT 贴片（badge_overlay=true）")

    # ASL deadlock check
    asl = round(statistics.mean(durations), 2) if durations else None
    dur_std = round(statistics.pstdev(durations), 2) if len(durations) >= 2 else 0.0
    if len(durations) >= 4 and asl is not None and asl >= 10.0 and dur_std < 0.6:
        warnings.append(f"ASL 等长长镜，请复核节奏: {len(durations)} 镜 ASL={asl}s ≥ 10s 且 σ={dur_std}s < 0.6s")

    # Camera push ratio check
    push_count = sum(1 for m in cam_moves if m == "push")
    push_ratio = round(push_count / len(shots), 3) if shots else 0.0
    if len(shots) >= 4 and push_count >= 2 and push_ratio > 0.25:
        errors.append(f"全片推镜占比过高硬阻断: {push_count}/{len(shots)} = {push_ratio:.0%} > 25%")

    # Optional editorial sequence consistency whenever any shot carries scale/facing/motion metadata
    has_editorial_meta = any(
        any((sh.get("editorial") or {}).get(k) is not None for k in ("scale", "facing", "motion_dir", "trim_in", "trim_out"))
        for sh in shots
    )
    if has_editorial_meta and shots:
        pseudo_shots = []
        for idx, sh in enumerate(shots, 1):
            ed = sh.get("editorial") or {}
            pseudo_shots.append({
                "n": idx,
                "total": len(shots),
                "header": f"# shot {idx} / {len(shots)}",
                "time_jump": ed.get("cut_type") == "time_jump",
                "edit": ed,
                "drama": sh.get("drama") or {},
                "body": sh.get("body") or "",
                "parse_errors": [],
                "duration": sh.get("duration"),
                "scale": ed.get("scale"),
                "scale_explicit": ed.get("scale") is not None,
                "facing": ed.get("facing"),
                "motion_dir": ed.get("motion_dir"),
                "cut_explicit": (ed.get("cut_type") is not None or ed.get("cut") is not None),
                "cut_type": edit_check._norm_cut_type(
                    str(ed.get("cut_type") if ed.get("cut_type") is not None else ed.get("cut"))
                    if (ed.get("cut_type") is not None or ed.get("cut") is not None)
                    else None
                ),
                "subject": str(ed.get("subject") or "").lower(),
                "impact_beat": bool(ed.get("impact_beat")),
                "axis_reset": bool(ed.get("axis_reset")),
                "turnaround": bool(ed.get("turnaround")),
                "trim_in": ed.get("trim_in"),
                "trim_out": ed.get("trim_out"),
                "camera_move": cam_moves[idx - 1],
            })
        ed_res = edit_check.check_editorial(pseudo_shots, advisory_asl=True)
        for e in ed_res["errors"]:
            if e not in errors:
                errors.append(e)
        for w in ed_res["warnings"]:
            if w not in warnings:
                warnings.append(w)

    # 5. Audio spotting check (single score_file, multi-cue cues[], Spot SFX sfx_cues[], composer guard)
    spotting = manifest.get("audio_spotting") or {}
    sound_bed = manifest.get("sound_bed") or {}
    score_file = spotting.get("score_file") or sound_bed.get("file")
    score_source = str(spotting.get("score_source") or sound_bed.get("name") or "").lower()
    if any(tok in score_source for tok in ("sine", "synth_sine", "python_sine")):
        errors.append(f"严禁使用合成正弦波假配乐（score_source={score_source!r}）—— 改用 flowmusic 真实器乐 WAV")
    for pkey in ("prompt", "score_prompt"):
        leaked = score_spotting.find_forbidden_composer_names(str(spotting.get(pkey) or ""))
        if leaked:
            errors.append(f"audio_spotting.{pkey} 含真实作曲家/影片名（{', '.join(leaked)}），必触发 FlowMusic 风控中止，请改写为纯声学原型描述")
    if score_file and not skip_file_check:
        sf_path = pathlib.Path(score_file)
        if not sf_path.is_absolute():
            sf_path = manifest_dir / sf_path
        if not sf_path.is_file():
            errors.append(f"音频统筹配乐文件缺失: {score_file}")
    for ci, cue in enumerate(spotting.get("cues") or []):
        if not isinstance(cue, dict):
            errors.append(f"audio_spotting.cues[{ci}] 必须为对象")
            continue
        cid = str(cue.get("id") or f"M{ci + 1}")
        c_src = str(cue.get("source") or "").lower()
        if any(tok in c_src for tok in ("sine", "synth_sine", "python_sine")):
            errors.append(f"分幕配乐 Cue {cid} 严禁使用合成正弦波假配乐（source={c_src!r}）")
        c_leaked = score_spotting.find_forbidden_composer_names(str(cue.get("prompt") or ""))
        if c_leaked:
            errors.append(f"分幕配乐 Cue {cid} prompt 含真实作曲家/影片名（{', '.join(c_leaked)}）")
        c_start = cue.get("start_s", 0.0)
        c_end = cue.get("end_s")
        if c_start < 0 or (c_end is not None and c_end <= c_start):
            errors.append(f"分幕配乐 Cue {cid} 时段无效: [{c_start}, {c_end}]")
        c_file = cue.get("file")
        if not c_file:
            errors.append(f"分幕配乐 Cue {cid} 缺少 file 路径")
        elif not skip_file_check:
            cp = pathlib.Path(str(c_file))
            if not cp.is_absolute():
                cp = manifest_dir / cp
            if not cp.is_file():
                errors.append(f"分幕配乐 Cue {cid} 文件缺失: {c_file}")
    for si, scue in enumerate(spotting.get("sfx_cues") or []):
        if not isinstance(scue, dict):
            errors.append(f"audio_spotting.sfx_cues[{si}] 必须为对象")
            continue
        sid_c = str(scue.get("id") or f"sfx_{si + 1:02d}")
        hit_s = float(scue.get("hit_s", -1.0))
        peak_off = float(scue.get("peak_offset_s", 0.0))
        if hit_s < 0.0:
            errors.append(f"Spot SFX {sid_c} hit_s 无效: {hit_s}")
        if peak_off < 0.0:
            errors.append(f"Spot SFX {sid_c} peak_offset_s 不能为负: {peak_off}")
        elif hit_s >= 0.0 and (hit_s - peak_off) < 0.0:
            warnings.append(f"Spot SFX {sid_c}: hit_s({hit_s:.2f}s) - peak_offset_s({peak_off:.2f}s) < 0，起音将被截断至 0.0s")
        s_file = scue.get("file")
        if not s_file:
            errors.append(f"Spot SFX {sid_c} 缺少 file 路径")
        elif not skip_file_check:
            sp = pathlib.Path(str(s_file))
            if not sp.is_absolute():
                sp = manifest_dir / sp
            if not sp.is_file():
                errors.append(f"Spot SFX {sid_c} 文件缺失: {s_file}")

    # 6. Compliance & Ad-Creative gate check (AI disclosure statutory layer is separate from post.badge_overlay)
    ad_gate_metrics = None
    if content_type in {"ad", "branded_drama"}:
        ad_res = ad_gate.check_ad_script(
            "",
            brief=brief,
            manifest=manifest,
            creative_tests=creative_tests,
            content_type=content_type,
        )
        errors.extend(ad_res["errors"])
        warnings.extend(ad_res["warnings"])
        ad_gate_metrics = ad_res["metrics"]

    compliance_metrics = None
    if content_type in {"ad", "branded_drama"} or isinstance(manifest.get("compliance"), dict):
        comp_res = compliance_check.check_compliance(
            manifest,
            stage="pre-render",
            base_dir=manifest_dir,
            content_type=content_type,
            skip_file_check=skip_file_check,
        )
        errors.extend(comp_res["errors"])
        warnings.extend(comp_res["warnings"])
        compliance_metrics = {
            "errors": len(comp_res["errors"]),
            "warnings": len(comp_res["warnings"]),
            "human_review_items": len(comp_res["human_review_items"]),
            "verified_on": comp_res["verified_on"],
        }

    return {
        "stage": "pre-render",
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "content_type": content_type,
            "shots": len(shots),
            "voice_entries": len(voice_items),
            "asl_s": asl,
            "duration_std_s": dur_std,
            "push_ratio": push_ratio,
            **({"ad_gate": ad_gate_metrics} if ad_gate_metrics is not None else {}),
            **({"compliance": compliance_metrics} if compliance_metrics is not None else {}),
        },
    }


_sha256_file = common_io.sha256_file


def detect_test_pattern(video: pathlib.Path) -> bool | None:
    """Compare the first frame and sampled interior frames against standard charts."""
    if not shutil.which("ffmpeg"):
        return None
    def sample(*args, frames=1):
        return subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *args,
                               "-vf", ("fps=2," if frames > 1 else "") + "scale=64:36:flags=area", "-frames:v", str(frames),
                               "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                              timeout=12, capture_output=True, check=True).stdout
    try:
        frame = sample("-i", str(video))
        if len(frame) != 64 * 36 * 3:
            return None
        size = len(frame)
        frames = [frame]
        interior = sample("-i", str(video), frames=600)
        frames.extend(interior[i:i+size] for i in range(0, len(interior), size))
        for pattern in ("smptebars", "smptehdbars", "testsrc", "testsrc2",
                        "testsrc=s=240x320", "testsrc=s=360x640", "testsrc2=s=360x640"):
            chart = sample("-f", "lavfi", "-i", pattern)
            if any(sum(abs(x-y) < 24 for x,y in zip(f[::7], chart[::7])) > .84 * len(chart[::7])
                   and sum(abs(x-y) < 24 for x,y in zip(f, chart)) > .84 * size for f in frames):
                return True
        return False
    except (OSError, subprocess.SubprocessError):
        return None


def check_deliver_stage(
    video_path: pathlib.Path,
    verdict_path: pathlib.Path,
    *,
    manifest: dict | None = None,
    review_key: pathlib.Path | None = None,
    signature: pathlib.Path | None = None,
    require_signed_review: bool = False,
    allow_legacy_verdict: bool = False,
    require_ai_disclosure: bool = False,
    base_dir: pathlib.Path | None = None,
) -> dict:
    """Validate Stage 9 final delivery gate (PASS verdict + SHA256 + teardown == 0)."""
    errors: list[str] = []
    warnings: list[str] = []

    if not video_path.is_file():
        errors.append(f"交付成片不存在: {video_path}")
    if not verdict_path.is_file():
        errors.append(f"独立审片裁决文件不存在: {verdict_path}")
    if errors:
        return {"stage": "deliver", "errors": errors, "warnings": warnings, "metrics": {}}

    chart = detect_test_pattern(video_path)
    if chart is None:
        warnings.append("彩条检测未完成，请人工检查")
    if chart:
        errors.append("抽样画面与标准测试彩条匹配，请核对交付文件")
    actual_sha = _sha256_file(video_path)
    raw = verdict_path.read_bytes()
    verdict_data = json.loads(raw)
    verified = False
    if review_key or signature:
        if not (review_key and signature):
            errors.append("必须同时提供外部审核公钥与裁决签名")
        else:
            try:
                result = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(review_key),
                                         "-signature", str(signature)], input=raw,
                                        capture_output=True, timeout=10)
                verified = result.returncode == 0
            except (OSError, subprocess.SubprocessError):
                verified = False
            if not verified:
                errors.append("审核签名验证失败，请核对公钥与原始裁决文件")

    if require_signed_review and not verified:
        errors.append("签名审核模式缺少有效的独立审核签名")
    if verdict_data.get("independent_auditor") is not True:
        errors.append("audit_verdict.json 缺少 `independent_auditor: true` —— 严禁作者自审放行")
    if str(verdict_data.get("verdict") or "").upper() != "PASS":
        errors.append(f"独立审片未放行（verdict={verdict_data.get('verdict')!r} != 'PASS'）")
    crit = int(verdict_data.get("critical_count") or 0)
    defects_crit = sum(
        1 for d in (verdict_data.get("defects") or [])
        if isinstance(d, dict) and str(d.get("severity") or "").upper() == "CRITICAL"
    )
    if crit != 0 or defects_crit != 0:
        errors.append(f"独立审片仍存在 CRITICAL 缺陷（critical_count={crit}, list={defects_crit}），不可交付")

    expected_sha = str(verdict_data.get("video_sha256") or "").strip().lower()
    if not expected_sha:
        errors.append("audit_verdict.json 缺少 `video_sha256` —— 无法确认审片版本与待交付成片一致")
    elif expected_sha != actual_sha.lower():
        errors.append(
            f"成片 SHA256 不一致（审片针对 {expected_sha[:12]}…，实际文件为 {actual_sha[:12]}…）—— 改片后必须触发同子代理差异复审"
        )

    strict = (
        require_signed_review
        or not allow_legacy_verdict
        or bool((manifest or {}).get("audit_policy") or verdict_data.get("audit_policy") or verdict_data.get("probes_sha256"))
    )
    probes_path = verdict_path.parent / "physical_probes.json"
    if not strict and probes_path.is_file():
        strict = "cut_review" in json.loads(probes_path.read_bytes())
    if strict:
        errors.extend(audit_evidence.verify_evidence(verdict_data, verdict_path.parent, actual_sha, manifest))
    else:
        warnings.append("旧版裁决仅验证基本结果，未核查逐项终审证据")
    teardown = verdict_data.get("teardown") or (manifest or {}).get("teardown")
    if strict and (not isinstance(teardown, dict) or any(
        type(teardown.get(k)) is not int for k in ("active_gpu_sessions", "active_autopilot_jobs")
    )):
        errors.append("交付需明确记录 GPU 会话与后台任务剩余数量")
    elif isinstance(teardown, dict):
        gpu = int(teardown.get("active_gpu_sessions") or 0)
        auto = int(teardown.get("active_autopilot_jobs") or 0)
        if gpu != 0:
            errors.append(f"检测到残留 GPU 会话未销毁（active_gpu_sessions={gpu} != 0）")
        if auto != 0:
            errors.append(f"检测到残留后台定时任务未停止（active_autopilot_jobs={auto} != 0）")

    # Quick ffprobe sanity check if installed
    has_video = None
    has_audio = None
    if shutil.which("ffprobe"):
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", str(video_path)],
            capture_output=True, text=True, check=False,
        )
        if proc.returncode != 0:
            errors.append(f"ffprobe 读取交付成片失败: {proc.stderr.strip()}")
        else:
            streams = json.loads(proc.stdout).get("streams", [])
            has_video = any(s.get("codec_type") == "video" for s in streams)
            has_audio = any(s.get("codec_type") == "audio" for s in streams)
            if not has_video:
                errors.append("交付成片缺少视频流")
            if not has_audio:
                warnings.append("交付成片未检测到音频流")

    need_ai_disclosure = require_ai_disclosure or bool(
        ((manifest or {}).get("compliance") or {}).get("require_ai_disclosure")
    )
    ai_disclosure_verified: bool | None = None
    if need_ai_disclosure:
        if not shutil.which("ffprobe"):
            ai_disclosure_verified = False
            errors.append("缺少 ffprobe，无法核验 AI 生成内容隐式标识元数据（需 format.tags.aigc_disclosure 或含 AIGC 的 comment）")
        else:
            meta_ok, meta_err = compliance_check._check_video_aigc_metadata(video_path)
            ai_disclosure_verified = meta_ok
            if not meta_ok:
                errors.append(meta_err)

    content_type = str(((manifest or {}).get("meta") or {}).get("content_type") or (manifest or {}).get("content_type") or "drama").strip().lower()
    if manifest and (content_type in {"ad", "branded_drama"} or isinstance(manifest.get("compliance"), dict)):
        comp_res = compliance_check.check_compliance(
            manifest,
            stage="deliver",
            video_path=video_path,
            base_dir=base_dir or video_path.parent,
            content_type=content_type,
            require_ai_disclosure=require_ai_disclosure,
        )
        if ai_disclosure_verified is None and any(
            f.get("rule_id") == "AI_DISCLOSURE_CN" and f.get("detail") == "implicit_metadata"
            for f in comp_res["findings"]
        ):
            ai_disclosure_verified = False
        elif ai_disclosure_verified is None and (
            content_type in {"ad", "branded_drama"}
            or ((manifest.get("compliance") or {}).get("ai_disclosure") or {}).get("enabled") is True
        ):
            ai_disclosure_verified = not any("隐式标识" in e for e in comp_res["errors"])
        for ce in comp_res["errors"]:
            if ce not in errors:
                errors.append(ce)
        for cw in comp_res["warnings"]:
            if cw not in warnings:
                warnings.append(cw)

    return {
        "stage": "deliver",
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "signature_verified": verified,
            "legacy_unverified": not strict,
            "content_review": "pending_human_confirmation",
            "test_pattern": chart,
            "actual_sha256": actual_sha,
            "verdict": verdict_data.get("verdict"),
            "critical_count": crit,
            "has_video": has_video,
            "has_audio": has_audio,
            "ai_disclosure_verified": ai_disclosure_verified,
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="shortdrama-producer v5.0 三阶段确定性门禁")
    ap.add_argument("target", nargs="?", help="输入路径（script.md / production_manifest.json / final.mp4）")
    ap.add_argument("--stage", required=True, choices=["script", "pre-render", "deliver"])
    ap.add_argument("--script", help="显式指定 script.md 路径")
    ap.add_argument("--review", help="script 阶段独立双盲推敲审读报告路径（校验 100%% 逐句覆盖 + PASS + 0 阻断）")
    ap.add_argument("--blind-read", help="script 阶段分段盲读结果 JSON 路径")
    ap.add_argument("--calibration", help="script 阶段盲读校准证书 JSON 路径（>=9/10 获放行权）")
    ap.add_argument("--duration-s", type=float, default=None, help="script 阶段目标片长（<=30s 启用最小故事标准）")
    ap.add_argument("--brief", help="ad/branded_drama 一页商业简报 JSON 路径")
    ap.add_argument("--creative-tests", help="ad/branded_drama 三道创意检验记录 JSON 路径")
    ap.add_argument("--manifest", help="显式指定 production_manifest.json 路径")
    ap.add_argument("--require-signed-review", action="store_true")
    ap.add_argument("--allow-legacy-verdict", action="store_true", help="显式放行无 physical_probes.json 的历史裁决")
    ap.add_argument("--require-ai-disclosure", action="store_true", help="deliver 阶段强制核验 AI 生成内容隐式标识元数据")
    ap.add_argument("--advisory-craft", action="store_true", help="按登记表将经验检查降为警告或建议")
    ap.add_argument("--mute-rule", action="append", default=[], help="仅用于经验规则对照实验")
    ap.add_argument("--rule-log", type=pathlib.Path, help="追加规则命中记录，不含剧本正文")
    ap.add_argument("--review-key", type=pathlib.Path, help="独立审核方的可信公钥 PEM")
    ap.add_argument("--signature", type=pathlib.Path, help="原始裁决 JSON 的 SHA256 分离签名")
    ap.add_argument("--video", help="deliver 阶段待交付 .mp4 路径")
    ap.add_argument("--verdict", help="deliver 阶段独立审片 audit_verdict.json 路径")
    ap.add_argument("--mode", choices=["generic", "drama", "microdrama", "ad", "branded_drama", "mood"], default="drama")
    ap.add_argument("--content-type", choices=list(compliance_check.VALID_CONTENT_TYPES), default=None)
    ap.add_argument("--silent-film", action="store_true", help="script 阶段允许零对白纯默片")
    ap.add_argument("--skip-file-check", action="store_true", help="pre-render 阶段跳过本地媒体文件存在性检查")
    ap.add_argument("--require-keyframes", action="store_true", help="pre-render 阶段强制核验 start_frame 文件已落盘")
    ap.add_argument("--strict", action="store_true", help="将 warning 也视为非零退出码")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    manifest_data = None
    manifest_dir = pathlib.Path.cwd()
    if args.manifest:
        mp = pathlib.Path(args.manifest).expanduser().resolve()
        manifest_data = json.loads(mp.read_text(encoding="utf-8"))
        manifest_dir = mp.parent

    brief_data = json.loads(pathlib.Path(args.brief).read_text(encoding="utf-8")) if args.brief else None
    tests_data = json.loads(pathlib.Path(args.creative_tests).read_text(encoding="utf-8")) if args.creative_tests else None

    if args.stage == "script":
        sp = args.script or args.target
        if not sp:
            print("[ERROR] --stage script 需提供剧本文件路径", file=sys.stderr)
            return 1
        txt = pathlib.Path(sp).read_text(encoding="utf-8", errors="replace")
        review_txt = (
            pathlib.Path(args.review).read_text(encoding="utf-8", errors="replace")
            if args.review
            else None
        )
        blind_data = json.loads(pathlib.Path(args.blind_read).read_text(encoding="utf-8")) if args.blind_read else None
        cal_data = json.loads(pathlib.Path(args.calibration).read_text(encoding="utf-8")) if args.calibration else None
        res = check_script_stage(
            txt,
            mode=args.mode,
            content_type=args.content_type,
            silent_film=args.silent_film,
            manifest=manifest_data,
            review_text=review_txt,
            blind_read=blind_data,
            calibration=cal_data,
            duration_s=args.duration_s,
            brief=brief_data,
            creative_tests=tests_data,
            base_dir=manifest_dir if args.manifest else pathlib.Path(sp).expanduser().resolve().parent,
        )
    elif args.stage == "pre-render":
        mp_raw = args.manifest or args.target
        if not mp_raw:
            print("[ERROR] --stage pre-render 需提供 production_manifest.json 路径", file=sys.stderr)
            return 1
        mp = pathlib.Path(mp_raw).expanduser().resolve()
        manifest_data = json.loads(mp.read_text(encoding="utf-8"))
        res = check_prerender_stage(
            manifest_data,
            mp.parent,
            skip_file_check=args.skip_file_check,
            require_keyframes=args.require_keyframes,
            brief=brief_data,
            creative_tests=tests_data,
            base_dir=manifest_dir if args.manifest else pathlib.Path(sp).expanduser().resolve().parent,
        )
    else:
        vp_raw = args.video or args.target or (manifest_data.get("output_video") if manifest_data else None)
        ver_raw = args.verdict or (manifest_data.get("audit_verdict_ref") if manifest_data else None)
        if not vp_raw or not ver_raw:
            print("[ERROR] --stage deliver 需提供 --video 与 --verdict 路径", file=sys.stderr)
            return 1
        vp = pathlib.Path(vp_raw)
        if not vp.is_absolute() and not vp.exists():
            vp = manifest_dir / vp
        ver = pathlib.Path(ver_raw)
        if not ver.is_absolute() and not ver.exists():
            ver = manifest_dir / ver
        res = check_deliver_stage(vp, ver, manifest=manifest_data, review_key=args.review_key,
                                  signature=args.signature, require_signed_review=args.require_signed_review,
                                  allow_legacy_verdict=args.allow_legacy_verdict,
                                  require_ai_disclosure=args.require_ai_disclosure,
                                  base_dir=manifest_dir if args.manifest else vp.parent)

    try:
        rulebook.apply(res, advisory=args.advisory_craft, muted=args.mute_rule, log=args.rule_log)
    except ValueError as exc:
        ap.error(str(exc))

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"preflight [{res['stage']}] | errors={len(res['errors'])} warnings={len(res['warnings'])}")
        for e in res["errors"]:
            print(f"  [ERROR] {e}")
        for w in res["warnings"]:
            print(f"  [WARN]  {w}")
        for advice in res["advice"]:
            print(f"  [建议] {advice}")
        if not res["errors"] and res["stage"] == "deliver":
            print("  文件完整性通过，内容待人确认。")
        elif not res["errors"] and not res["warnings"]:
            print("  全部门禁通过。")

    if res["errors"] or (args.strict and res["warnings"]):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
