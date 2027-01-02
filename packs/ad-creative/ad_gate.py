#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ad_gate.py — 商业广告与品牌短剧确定性校验器（纯 Python stdlib）。

覆盖三道业务门禁：
  1. check-brief  : 一页商业简报 10 项必填字段、四目标校验、禁以完播率作转化主指标、品牌声音线索提醒
  2. check-script : 无品牌/无产品/无目标广告硬阻断（Experiment 5）与三道创意检验（换牌/删除/归因）
  3. check-matrix : 3×2 概念矩阵差异化检验（至少 3 实质不同概念 × 2 开场钩子，拒绝只改字幕/配色/CTA 的伪变体）
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

VALID_OBJECTIVES = ("brand_memory", "conversion", "organic_share", "branded_drama")
REQUIRED_BRIEF_FIELDS = (
    "objective",
    "audience_situation",
    "category_entry_point",
    "barrier",
    "single_proposition",
    "verifiable_proof",
    "brand_assets",
    "cta",
    "platform_placement",
    "guardrails",
)
PSEUDO_DIFF_AXES = {"caption", "subtitle", "color", "colour", "cta", "font", "bgm_only"}
COMPLETION_KPIS = {"completion_rate", "completion", "完播率", "完播"}
SONIC_KEYWORDS_RE = re.compile(r"(?:sound|sonic|audio|jingle|voice|声音|短音|音效|口号声)", re.I)

HEADER_PATTERNS = {
    "brand": re.compile(r"(?m)^\s*#\s*brand\s*[:：]\s*(.+?)\s*$", re.I),
    "objective": re.compile(r"(?m)^\s*#\s*objective\s*[:：]\s*(.+?)\s*$", re.I),
    "cta": re.compile(r"(?m)^\s*#\s*cta\s*[:：]\s*(.+?)\s*$", re.I),
    "product": re.compile(r"(?m)^\s*#\s*product\s*[:：]\s*(.+?)\s*$", re.I),
    "proposition": re.compile(r"(?m)^\s*#\s*(?:proposition|single_proposition)\s*[:：]\s*(.+?)\s*$", re.I),
    "primary_kpi": re.compile(r"(?m)^\s*#\s*primary_kpi\s*[:：]\s*(.+?)\s*$", re.I),
    "content_type": re.compile(r"(?m)^\s*#\s*content_type\s*[:：]\s*(.+?)\s*$", re.I),
}


def _non_empty(val: object) -> bool:
    if val is None:
        return False
    if isinstance(val, str):
        return bool(val.strip())
    if isinstance(val, (list, tuple, set, dict)):
        return len(val) > 0
    return bool(val)


def _has_sonic_asset(brand_assets: object) -> bool:
    if isinstance(brand_assets, dict):
        for k, v in brand_assets.items():
            if SONIC_KEYWORDS_RE.search(str(k)) and _non_empty(v):
                return True
            if isinstance(v, (str, list)) and SONIC_KEYWORDS_RE.search(json.dumps(v, ensure_ascii=False)):
                return True
        return False
    return bool(SONIC_KEYWORDS_RE.search(json.dumps(brand_assets, ensure_ascii=False)))


def _parse_headers(script_text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    if not script_text:
        return out
    for key, pat in HEADER_PATTERNS.items():
        m = pat.search(script_text)
        if m:
            out[key] = m.group(1).strip()
    return out


def _as_text(val: object) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, (dict, list)):
        return json.dumps(val, ensure_ascii=False) if val else ""
    return str(val).strip()


def check_brief(brief: dict) -> dict:
    """Validate the 10-field 1-page commercial brief."""
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(brief, dict):
        return {
            "ok": False,
            "errors": ["商业简报必须为 JSON 对象"],
            "warnings": [],
            "metrics": {"missing_fields": list(REQUIRED_BRIEF_FIELDS)},
        }

    missing = [f for f in REQUIRED_BRIEF_FIELDS if not _non_empty(brief.get(f))]
    if missing:
        errors.append(
            f"商业简报缺必填项（缺项不进入创意）: {', '.join(missing)}"
        )

    objective = str(brief.get("objective") or "").strip().lower()
    if objective and objective not in VALID_OBJECTIVES:
        errors.append(
            f"商业目标 objective=`{objective}` 非法（须四选一：{', '.join(VALID_OBJECTIVES)}）"
        )

    primary_kpi = str(brief.get("primary_kpi") or "").strip().lower()
    if objective == "conversion" and primary_kpi in COMPLETION_KPIS:
        errors.append(
            "转化目标（conversion）禁止以完播率为主指标（primary_kpi）—— 应改用增量转化或 CPA"
        )

    if objective in {"brand_memory", "conversion"} and _non_empty(brief.get("brand_assets")):
        if not _has_sonic_asset(brief.get("brand_assets")):
            warnings.append(
                "品牌记忆/转化建议在 brand_assets 中配置前 2 秒品牌声音线索（短音/音效/口号声），与静音可懂并重"
            )

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "objective": objective or None,
            "missing_fields": missing,
            "has_sonic_asset": _has_sonic_asset(brief.get("brand_assets")) if _non_empty(brief.get("brand_assets")) else False,
            "primary_kpi": primary_kpi or None,
        },
    }


def _check_creative_tests(
    tests: dict | None,
    *,
    objective: str,
    require_tests: bool,
    errors: list[str],
    warnings: list[str],
) -> dict[str, bool | None]:
    result: dict[str, bool | None] = {
        "brand_swap_passed": None,
        "product_removal_passed": None,
        "blind_attribution_passed": None,
    }
    data = tests if isinstance(tests, dict) else {}

    for key, label, hint in (
        ("brand_swap_passed", "换牌测试（Brand-Swap）", "换成竞品故事仍成立，说明品牌无角色，请重塑品牌参与方式"),
        ("product_removal_passed", "删除测试（Product-Removal）", "删掉产品情节毫无损失，说明是硬植入，请让产品参与解决问题"),
    ):
        val = data.get(key)
        result[key] = val if type(val) is bool else None
        if val is False:
            errors.append(f"未通过{label}: {hint}")
        elif require_tests and type(val) is not bool:
            errors.append(f"缺少{label}记录（{key}）")

    # Attribution test: organic_share late-brand exception uses full_watch_attribution_passed
    late_reveal = bool(data.get("brand_late_reveal")) or (
        objective == "organic_share" and type(data.get("full_watch_attribution_passed")) is bool
    )
    if objective == "organic_share" and late_reveal:
        fw = data.get("full_watch_attribution_passed")
        result["blind_attribution_passed"] = fw if type(fw) is bool else None
        if fw is False:
            errors.append("未通过全片归因测试（organic_share 品牌后置例外）: 看完全片后盲看者仍说不出品牌")
        elif require_tests and type(fw) is not bool:
            errors.append("organic_share 品牌后置片缺少全片归因测试记录（full_watch_attribution_passed）")
        elif type(fw) is bool and fw is True:
            warnings.append("已按 organic_share 品牌后置规则改用全片归因测试（full_watch_attribution_passed）")
    else:
        ba = data.get("blind_attribution_passed")
        result["blind_attribution_passed"] = ba if type(ba) is bool else None
        if ba is False:
            errors.append("未通过盲看归因测试（Blind-Attribution）: 遮住片尾后盲看者说不出品牌")
        elif require_tests and type(ba) is not bool:
            errors.append("缺少盲看归因测试记录（blind_attribution_passed）")

    return result


def check_ad_script(
    script_text: str = "",
    *,
    brief: dict | None = None,
    manifest: dict | None = None,
    creative_tests: dict | None = None,
    require_tests: bool = False,
    content_type: str = "ad",
) -> dict:
    """Validate commercial ad / branded_drama script & manifest metadata."""
    errors: list[str] = []
    warnings: list[str] = []

    headers = _parse_headers(script_text)
    mf = manifest if isinstance(manifest, dict) else {}
    comm = mf.get("commercial") if isinstance(mf.get("commercial"), dict) else {}
    br = brief if isinstance(brief, dict) else None

    if br is not None:
        b_res = check_brief(br)
        errors.extend(b_res["errors"])
        warnings.extend(b_res["warnings"])

    brand = (
        _as_text((br or {}).get("brand"))
        or _as_text(comm.get("brand"))
        or _as_text(mf.get("brand"))
        or headers.get("brand", "")
        or _as_text((br or {}).get("brand_assets"))
    )
    objective = (
        str((br or {}).get("objective") or "").strip().lower()
        or str(comm.get("objective") or "").strip().lower()
        or str(mf.get("objective") or "").strip().lower()
        or headers.get("objective", "").strip().lower()
    )
    cta = (
        _as_text((br or {}).get("cta"))
        or _as_text(comm.get("cta"))
        or _as_text(mf.get("cta"))
        or headers.get("cta", "")
    )
    product_or_prop = (
        _as_text((br or {}).get("product"))
        or _as_text((br or {}).get("single_proposition"))
        or _as_text((br or {}).get("verifiable_proof"))
        or _as_text(comm.get("product"))
        or _as_text(comm.get("single_proposition"))
        or _as_text(comm.get("proposition"))
        or _as_text(comm.get("verifiable_proof"))
        or _as_text(mf.get("product"))
        or _as_text(mf.get("claims"))
        or _as_text((mf.get("compliance") or {}).get("claims") if isinstance(mf.get("compliance"), dict) else None)
        or headers.get("product", "")
        or headers.get("proposition", "")
    )
    primary_kpi = (
        str((br or {}).get("primary_kpi") or "").strip().lower()
        or str(comm.get("primary_kpi") or "").strip().lower()
        or str(mf.get("primary_kpi") or "").strip().lower()
        or headers.get("primary_kpi", "").strip().lower()
    )

    if not brand:
        errors.append("广告缺少品牌声明（brand / brand_assets）—— 无品牌广告禁止放行")

    if not objective:
        errors.append(
            f"广告缺少商业目标声明（objective，须四选一：{', '.join(VALID_OBJECTIVES)}）"
        )
    elif objective not in VALID_OBJECTIVES:
        # Avoid duplicate message if brief already checked exact same objective
        if br is None or str(br.get("objective") or "").strip().lower() != objective:
            errors.append(
                f"广告商业目标 objective=`{objective}` 非法（须四选一：{', '.join(VALID_OBJECTIVES)}）"
            )

    if br is None and not (product_or_prop or cta):
        errors.append(
            "广告缺少产品、核心主张或行动引导（product / single_proposition / cta）—— 无产品与商业意图的广告禁止放行"
        )

    if objective == "conversion":
        if not cta:
            errors.append("转化目标（conversion）广告缺少明确行动引导（cta）")
        if primary_kpi in COMPLETION_KPIS and (br is None or str(br.get("primary_kpi") or "").strip().lower() != primary_kpi):
            errors.append("转化目标（conversion）禁止以完播率为主指标（primary_kpi）")

    brand_first_s = comm.get("brand_first_appear_s")
    if brand_first_s is None and br is not None:
        brand_first_s = br.get("brand_first_appear_s")
    if objective == "brand_memory" and isinstance(brand_first_s, (int, float)) and brand_first_s > 2.0:
        warnings.append(
            f"品牌记忆广告 brand_first_appear_s={brand_first_s:.1f}s > 2.0s —— 建议前 2 秒自然给出声画品牌线索"
        )

    if objective == "branded_drama" and br is not None:
        if not (_non_empty(br.get("brand_role")) or _non_empty(comm.get("brand_role"))):
            warnings.append("品牌短剧（branded_drama）建议显式声明品牌剧情功能（brand_role）")

    eff_tests = creative_tests
    if eff_tests is None:
        eff_tests = (br or {}).get("creative_tests") or comm.get("creative_tests")
    test_status = _check_creative_tests(
        eff_tests,
        objective=objective,
        require_tests=require_tests,
        errors=errors,
        warnings=warnings,
    )

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "brand": brand or None,
            "objective": objective or None,
            "cta": cta or None,
            "content_type": content_type,
            "creative_tests_checked": test_status,
        },
    }


def _norm_axis(val: object) -> str:
    return re.sub(r"[\s，。、；：,.!！?？\-_/|]+", "", str(val or "").strip().lower())


def _is_pseudo_diff(concept: dict) -> bool:
    for key in ("diff_only", "variation_type", "changed_axes"):
        raw = concept.get(key)
        if not raw:
            continue
        if isinstance(raw, str):
            tokens = {t.strip().lower() for t in re.split(r"[,;/\s+]+", raw) if t.strip()}
        elif isinstance(raw, (list, tuple, set)):
            tokens = {str(t).strip().lower() for t in raw if str(t).strip()}
        else:
            continue
        if tokens and tokens.issubset(PSEUDO_DIFF_AXES):
            return True
    return False


def check_concept_matrix(matrix: dict) -> dict:
    """Validate a 3x2 concept matrix (3 distinct concepts x 2 distinct hooks)."""
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(matrix, dict):
        return {
            "ok": False,
            "errors": ["概念矩阵必须为 JSON 对象"],
            "warnings": [],
            "metrics": {"concept_count": 0, "variant_count": 0, "distinct_concepts": 0, "shared_body_reuse_count": 0},
        }

    concepts = matrix.get("concepts") or []
    variants = matrix.get("variants") or []
    if not isinstance(concepts, list):
        return {
            "ok": False,
            "errors": ["concepts 必须为数组"],
            "warnings": [],
            "metrics": {"concept_count": 0, "variant_count": 0, "distinct_concepts": 0, "shared_body_reuse_count": 0},
        }

    if len(concepts) < 3:
        errors.append(f"概念数量不足：至少需 3 个实质不同的概念（当前 {len(concepts)} 个）")

    axes_keys = ("audience_situation", "buying_motive", "narrative_format")
    seen_ids: set[str] = set()
    normalized_concepts: list[tuple[str, tuple[str, str, str]]] = []
    hooks_by_concept: dict[str, list[str]] = {}

    for idx, c in enumerate(concepts, 1):
        if not isinstance(c, dict):
            errors.append(f"concepts[{idx - 1}] 必须为对象")
            continue
        cid = str(c.get("id") or f"concept_{idx}").strip()
        if cid in seen_ids:
            errors.append(f"概念 id 重复: `{cid}`")
        seen_ids.add(cid)

        missing_axes = [k for k in axes_keys if not _non_empty(c.get(k))]
        if missing_axes:
            errors.append(f"概念 `{cid}` 缺少差异化维度字段: {', '.join(missing_axes)}")

        if _is_pseudo_diff(c):
            errors.append(
                f"概念 `{cid}` 仅改变字幕/颜色/行动文案，不计为新概念 —— 须在处境、购买动机或叙事形式上至少改变 2 项"
            )

        sig = tuple(_norm_axis(c.get(k)) for k in axes_keys)
        normalized_concepts.append((cid, sig))

        raw_hooks = c.get("hooks")
        h_list: list[str] = []
        if isinstance(raw_hooks, list):
            for h in raw_hooks:
                if isinstance(h, dict):
                    label = str(h.get("hook") or h.get("opening") or h.get("type") or h.get("id") or "").strip()
                else:
                    label = str(h or "").strip()
                if label:
                    h_list.append(label)
        hooks_by_concept[cid] = h_list

    # Pairwise differentiation: >= 2 of 3 axes must differ
    non_distinct_ids: set[str] = set()
    for i in range(len(normalized_concepts)):
        id_a, sig_a = normalized_concepts[i]
        for j in range(i + 1, len(normalized_concepts)):
            id_b, sig_b = normalized_concepts[j]
            if not all(sig_a) or not all(sig_b):
                continue
            diffs = sum(1 for a, b in zip(sig_a, sig_b) if a != b)
            if diffs < 2:
                non_distinct_ids.add(id_b)
                errors.append(
                    f"概念 `{id_a}` 与 `{id_b}` 差异维度不足（仅差 {diffs} 项，需在处境/购买动机/叙事形式中至少差 2 项；只改字幕/颜色/CTA 不计为新概念）"
                )

    # Also gather hooks from variants[] if supplied
    variant_count = 0
    body_keys_by_concept: dict[str, dict[str, int]] = {}
    if isinstance(variants, list) and variants:
        variant_count = 0
        for vi, v in enumerate(variants):
            if not isinstance(v, dict):
                errors.append(f"variants[{vi}] 必须为对象")
                continue
            vcid = str(v.get("concept_id") or "").strip()
            h_lbl = str(v.get("hook") or v.get("hook_type") or v.get("opening") or "").strip()
            if not vcid or vcid not in seen_ids:
                errors.append(f"variants[{vi}] 缺少有效 concept_id（须匹配 concepts 中的 id）")
                continue
            if not h_lbl:
                errors.append(f"variants[{vi}] 缺少 hook/hook_type/opening 描述")
                continue
            variant_count += 1
            hooks_by_concept.setdefault(vcid, []).append(h_lbl)
            bkey = str(v.get("body_cache_key") or "").strip()
            shared = v.get("shared_body_shots")
            if bkey:
                body_keys_by_concept.setdefault(vcid, {})
                body_keys_by_concept[vcid][bkey] = body_keys_by_concept[vcid].get(bkey, 0) + 1
            elif isinstance(shared, list) and shared:
                sig_body = json.dumps(sorted(str(x) for x in shared), ensure_ascii=False)
                body_keys_by_concept.setdefault(vcid, {})
                body_keys_by_concept[vcid][sig_body] = body_keys_by_concept[vcid].get(sig_body, 0) + 1
    else:
        variant_count = sum(len(v) for v in hooks_by_concept.values())

    for cid, h_list in hooks_by_concept.items():
        uniq_hooks = {_norm_axis(h) for h in h_list if _norm_axis(h)}
        if len(uniq_hooks) < 2:
            errors.append(
                f"概念 `{cid}` 不同开场钩子不足（当前 {len(uniq_hooks)} 种，至少需 2 种不同开场）"
            )

    if variant_count < 6:
        errors.append(f"3×2 矩阵总变体数不足（当前 {variant_count} 条，至少需 6 条）")

    shared_reuse = 0
    for cid, bmap in body_keys_by_concept.items():
        reused = sum(cnt - 1 for cnt in bmap.values() if cnt >= 2)
        shared_reuse += reused
        if reused == 0 and len(hooks_by_concept.get(cid, [])) >= 2:
            warnings.append(f"概念 `{cid}` 未检测到主体镜头缓存复用（shared_body_shots / body_cache_key）")

    distinct_concepts = max(0, len(normalized_concepts) - len(non_distinct_ids))
    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "concept_count": len(concepts),
            "variant_count": variant_count,
            "distinct_concepts": distinct_concepts,
            "shared_body_reuse_count": shared_reuse,
        },
    }


def _emit(res: dict, as_json: bool, strict: bool, label: str) -> int:
    if as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"ad_gate [{label}] | errors={len(res['errors'])} warnings={len(res['warnings'])}")
        for e in res["errors"]:
            print(f"  [ERROR] {e}")
        for w in res["warnings"]:
            print(f"  [WARN]  {w}")
        if not res["errors"] and not res["warnings"]:
            print("  全部广告门禁通过。")
    if res["errors"] or (strict and res["warnings"]):
        return 1
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="商业广告与品牌短剧确定性校验器")
    sub = ap.add_subparsers(dest="command", required=True)

    p_b = sub.add_parser("check-brief", help="校验 10 项必填商业简报 JSON")
    p_b.add_argument("file", type=pathlib.Path)
    p_b.add_argument("--strict", action="store_true")
    p_b.add_argument("--json", action="store_true")

    p_s = sub.add_parser("check-script", help="校验广告剧本与三道创意检验")
    p_s.add_argument("file", type=pathlib.Path)
    p_s.add_argument("--brief", type=pathlib.Path)
    p_s.add_argument("--manifest", type=pathlib.Path)
    p_s.add_argument("--creative-tests", type=pathlib.Path)
    p_s.add_argument("--require-tests", action="store_true")
    p_s.add_argument("--content-type", choices=["ad", "branded_drama"], default="ad")
    p_s.add_argument("--strict", action="store_true")
    p_s.add_argument("--json", action="store_true")

    p_m = sub.add_parser("check-matrix", help="校验 3×2 概念矩阵差异化与缓存复用")
    p_m.add_argument("file", type=pathlib.Path)
    p_m.add_argument("--strict", action="store_true")
    p_m.add_argument("--json", action="store_true")

    args = ap.parse_args()
    try:
        if args.command == "check-brief":
            res = check_brief(json.loads(args.file.read_text(encoding="utf-8")))
            return _emit(res, args.json, args.strict, "brief")
        if args.command == "check-script":
            txt = args.file.read_text(encoding="utf-8", errors="replace")
            br = json.loads(args.brief.read_text(encoding="utf-8")) if args.brief else None
            mf = json.loads(args.manifest.read_text(encoding="utf-8")) if args.manifest else None
            ct = json.loads(args.creative_tests.read_text(encoding="utf-8")) if args.creative_tests else None
            res = check_ad_script(
                txt, brief=br, manifest=mf, creative_tests=ct,
                require_tests=args.require_tests, content_type=args.content_type,
            )
            return _emit(res, args.json, args.strict, "script")
        res = check_concept_matrix(json.loads(args.file.read_text(encoding="utf-8")))
        return _emit(res, args.json, args.strict, "matrix")
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
