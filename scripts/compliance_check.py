#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""compliance_check.py — 出片前与交付双阶段广告/AI 合规预检器（纯 Python stdlib）。

免责声明：本模块为产品合规预检辅助工具，不替代专业法律意见；规则随法规与平台要求变化，
每条内置规则均记录核实日期（verified_on），上线前须对照最新法规与平台规范人工复核。

覆盖 6 类检查：
  1. claims              — 宣称台账：功效/排名/数据/对比须绑定证据与适用范围，无证据阻断
  2. high_risk_terms     — 高风险词：绝对化用语 / 保健治疗功能 / 保证性承诺（转人工复核）
  3. ai_disclosure       — AI 生成标识（GB 45438-2025：起始画面边缘/角落，字高≥最短边5%，≥2s，含生成/合成）
  4. ad_identity         — 广告身份（《互联网广告管理办法》第九条：种草/测评带购物链接须标“广告”）
  5. microdrama_filing   — 微短剧发行信息（2026-09 起：许可/批准/节目编号与推广素材适配，提示人工）
  6. overseas_markets    — 海外投放按市场加载（EU 2026-08-02 / US-NY 2026-01 合成表演者披露）
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import shutil
import subprocess
import sys

VALID_CONTENT_TYPES = ("drama", "ad", "branded_drama", "mood")
VERIFIED_ON = "2027-01-02"
DISCLAIMER = "产品合规预检辅助，不替代法律意见；上线前请结合最新法规与平台规则人工复核。"

RULES_META: dict[str, dict] = {
    "CLAIM_LEDGER": {
        "rule_id": "CLAIM_LEDGER",
        "market": "CN",
        "law_ref": "《广告法》第十一条（引证内容真实并标明出处）",
        "effective_date": "2021-04-29",
        "verified_on": VERIFIED_ON,
    },
    "ABS_SUPERLATIVE": {
        "rule_id": "ABS_SUPERLATIVE",
        "market": "CN",
        "law_ref": "《广告法》第九条（禁止国家级、最高级、最佳等用语）",
        "effective_date": "2021-04-29",
        "verified_on": VERIFIED_ON,
    },
    "HEALTH_TREATMENT": {
        "rule_id": "HEALTH_TREATMENT",
        "market": "CN",
        "law_ref": "《广告法》第十七/十八条（禁止非药品/保健食品宣称疾病治疗功能）",
        "effective_date": "2021-04-29",
        "verified_on": VERIFIED_ON,
    },
    "GUARANTEED_PROMISE": {
        "rule_id": "GUARANTEED_PROMISE",
        "market": "CN",
        "law_ref": "《广告法》第四/二十五/二十八条（禁止虚假或保证性承诺）",
        "effective_date": "2021-04-29",
        "verified_on": VERIFIED_ON,
    },
    "AI_DISCLOSURE_CN": {
        "rule_id": "AI_DISCLOSURE_CN",
        "market": "CN",
        "law_ref": "《人工智能生成合成内容标识办法》第四/十条及 GB 45438-2025",
        "effective_date": "2025-09-01",
        "verified_on": VERIFIED_ON,
    },
    "AI_MICRODRAMA_CN": {
        "rule_id": "AI_MICRODRAMA_CN",
        "market": "CN",
        "law_ref": "《微短剧发展管理办法》第三十四条（每集明显位置 AI 标识；具体措辞待向平台核实）",
        "effective_date": "2026-09-01",
        "verified_on": VERIFIED_ON,
    },
    "AD_IDENTITY_CN": {
        "rule_id": "AD_IDENTITY_CN",
        "market": "CN",
        "law_ref": "《互联网广告管理办法》第九条（体验分享/测评附购物链接须显著标明“广告”）",
        "effective_date": "2023-05-01",
        "verified_on": VERIFIED_ON,
    },
    "MICRODRAMA_FILING_CN": {
        "rule_id": "MICRODRAMA_FILING_CN",
        "market": "CN",
        "law_ref": "微短剧片头许可/批准/节目编号及推广素材与正片适配要求",
        "effective_date": "2026-09-01",
        "verified_on": VERIFIED_ON,
    },
    "EU_AI_TRANSPARENCY": {
        "rule_id": "EU_AI_TRANSPARENCY",
        "market": "EU",
        "law_ref": "EU AI Act Transparency Obligations (Code of Practice on AI-generated content)",
        "effective_date": "2026-08-02",
        "verified_on": VERIFIED_ON,
    },
    "US_NY_SYNTHETIC_PERFORMER": {
        "rule_id": "US_NY_SYNTHETIC_PERFORMER",
        "market": "US-NY",
        "law_ref": "New York Synthetic Performer Disclosure Law for Advertisements",
        "effective_date": "2026-01-29",
        "verified_on": VERIFIED_ON,
    },
}

HIGH_RISK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ABS_SUPERLATIVE",
        re.compile(
            r"(?:国家级|最高级|最佳|全国第一|全网第一|行业第一|销量第一|全球第一|世界第一|第一品牌|唯一指定|顶级|极品|永久有效|史上最)",
        ),
    ),
    (
        "HEALTH_TREATMENT",
        re.compile(
            r"(?:三天根治|[一二三四五六七八九十\d]+天根治|根治|治疗|治愈|抗癌|防癌|降血压|降血糖|消炎杀菌|药效|包治|祛斑根除)",
        ),
    ),
    (
        "GUARANTEED_PROMISE",
        re.compile(
            r"(?:百分之百有效|100\s*%\s*有效|100\s*%\s*见效|保证有效|保证治愈|稳赚不赔|保本保息|零风险|包过|无效全额退[款费]?)",
        ),
    ),
)

# Phrases that require substantiation in the claims ledger (errors when unsubstantiated)
SUBSTANTIATION_CLAIM_RE = re.compile(
    r"(?:(?:[一二三四五六七八九十\d]+天)?根治|治疗|治愈|抗癌|降血压|降血糖"
    r"|百分之百有效|\d+(?:\.\d+)?\s*%\s*(?:有效|见效|提升|改善|修复|用户|受访者)"
    r"|全国第一|全网第一|销量第一|行业第一|全球第一|世界第一|第一品牌|NO\.?\s*1"
    r"|临床证明|实验证明|检测报告显示|对比竞品|国家认证|国家级|不拔干|零刺激)",
    re.I,
)

# Standalone ranking term check when accompanied by comparative/ranking context
RANK_FIRST_RE = re.compile(r"(?:排名|销量|口碑|效果|市场|全国|全网|全球|世界|行业).{0,4}第一|第一(?:名|品牌|选择)")

ALLOWED_BADGE_POSITIONS = {
    "top-left", "top-right", "bottom-left", "bottom-right",
    "top-center", "bottom-center", "left", "right", "top", "bottom",
}

SEEDING_FORMAT_RE = re.compile(r"(?:seeding|review|experience_share|种草|测评|体验分享|带货|开箱)", re.I)


def _rule_entry(rule_id: str, term: str, detail: str, *, severity: str, action: str) -> dict:
    meta = RULES_META[rule_id]
    return {
        "rule_id": rule_id,
        "severity": severity,
        "action": action,
        "term": term,
        "detail": detail,
        "market": meta["market"],
        "law_ref": meta["law_ref"],
        "effective_date": meta["effective_date"],
        "verified_on": meta["verified_on"],
    }


def _collect_manifest_text(manifest: dict, script_text: str | None = None) -> str:
    chunks: list[str] = []
    if script_text:
        chunks.append(script_text)
    if manifest.get("title"):
        chunks.append(str(manifest["title"]))
    commercial = manifest.get("commercial") or {}
    for k in ("single_claim", "claim", "tagline", "cta", "proof", "voiceover"):
        if commercial.get(k):
            chunks.append(str(commercial[k]))
    for k in ("cta", "claim"):
        if manifest.get(k):
            chunks.append(str(manifest[k]))
    for c in manifest.get("cards") or []:
        if isinstance(c, dict):
            for k in ("text", "sub_text"):
                if c.get(k):
                    chunks.append(str(c[k]))
    for sh in manifest.get("shots") or []:
        if not isinstance(sh, dict):
            continue
        if sh.get("body"):
            chunks.append(str(sh["body"]))
        if sh.get("prompt"):
            chunks.append(str(sh["prompt"]))
        for dlg in sh.get("dialogue") or []:
            if isinstance(dlg, dict) and dlg.get("text"):
                chunks.append(str(dlg["text"]))
        for ov in sh.get("overlays") or []:
            if isinstance(ov, str):
                chunks.append(ov)
            elif isinstance(ov, dict) and ov.get("text"):
                chunks.append(str(ov["text"]))
    return "\n".join(chunks)


def _normalize_claims(manifest: dict) -> list[dict]:
    items: list[dict] = []
    compliance = manifest.get("compliance") or {}
    commercial = manifest.get("commercial") or {}
    for src in (compliance.get("claims"), commercial.get("claims"), manifest.get("claims")):
        if not isinstance(src, list):
            continue
        for c in src:
            if isinstance(c, str) and c.strip():
                items.append({"text": c.strip()})
            elif isinstance(c, dict):
                items.append(c)
    # Deduplicate exact identical claims preserving first entry with evidence
    dedup: dict[str, dict] = {}
    for c in items:
        txt = str(c.get("text") or c.get("claim") or "").strip()
        key = txt.lower()
        if not key:
            dedup[f"__empty_{len(dedup)}"] = c
            continue
        if key not in dedup or (not dedup[key].get("evidence_file") and not dedup[key].get("evidence_ref") and (c.get("evidence_file") or c.get("evidence_ref"))):
            dedup[key] = c
    return list(dedup.values())


def _norm_claim_key(text: str) -> str:
    return re.sub(r"[\s，。、；：,.!！?？\"'“”‘’()（）\[\]【】]+", "", str(text or "").strip().lower())


def _is_claim_covered(hit: str, substantiated_texts: list[str]) -> bool:
    """Require exact normalized match (or registered claim covering the entire hit); never let a short stub waive a broader claim."""
    nh = _norm_claim_key(hit)
    if not nh:
        return False
    for st in substantiated_texts:
        ns = _norm_claim_key(st)
        if not ns:
            continue
        if nh == ns:
            return True
        if len(nh) >= 2 and nh in ns:
            return True
    return False


def _is_valid_ad_identity(comp: dict, ad_id_cfg: dict, ad_label: str) -> bool:
    """Require structured positive disclosure — never substring-match negated prose."""
    neg_re = re.compile(r"(?:非|不[是接做含]|无|没有|并非)\s*【?\s*广告")
    if ad_id_cfg.get("enabled") is True:
        lbl = ad_label or "广告"
        if "广告" in lbl and not neg_re.search(lbl):
            return True
    elif ad_id_cfg.get("enabled") is not False and ad_label and ("广告" in ad_label) and not neg_re.search(ad_label):
        return True
    discs = comp.get("disclosures")
    if isinstance(discs, list):
        for item in discs:
            s = str(item or "").strip()
            if s in {"广告", "【广告】", "广告标识"}:
                return True
    return False


def _is_claim_substantiated(claim_entry: dict, base_dir: pathlib.Path | None, *, skip_file_check: bool) -> tuple[bool, str]:
    ev_file = str(claim_entry.get("evidence_file") or "").strip()
    ev_ref = str(claim_entry.get("evidence_ref") or "").strip()
    scope = str(claim_entry.get("scope") or "").strip()
    if not ev_file and not ev_ref:
        return False, "缺少证据文件或来源引用（evidence_file / evidence_ref）"
    if not scope:
        return False, "缺少宣称适用范围（scope）"
    if ev_file and base_dir is not None and not skip_file_check:
        p = pathlib.Path(ev_file)
        if not p.is_absolute():
            p = base_dir / p
        if not p.is_file():
            return False, f"证据文件不存在: {ev_file}"
    return True, ""


def _frame_dimensions(manifest: dict) -> tuple[int, int]:
    meta = manifest.get("meta") or {}
    if meta.get("width") and meta.get("height"):
        return int(meta["width"]), int(meta["height"])
    ratio = str(meta.get("aspect_ratio") or "9:16")
    return (1080, 1920) if ratio == "9:16" else (1920, 1080)


def _check_video_aigc_metadata(video_path: pathlib.Path) -> tuple[bool, str]:
    if not shutil.which("ffprobe"):
        return False, "缺少 ffprobe，无法核验 AI 生成内容隐式标识元数据"
    fproc = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", str(video_path)],
        capture_output=True, text=True, check=False,
    )
    if fproc.returncode != 0:
        return False, f"ffprobe 读取格式元数据失败: {fproc.stderr.strip()}"
    try:
        raw_tags = (json.loads(fproc.stdout).get("format") or {}).get("tags") or {}
    except ValueError:
        raw_tags = {}
    tags = {str(k).lower(): str(v).strip() for k, v in raw_tags.items() if v is not None}
    raw_disc = tags.get("aigc_disclosure", "")
    has_aigc_tag = False
    if raw_disc:
        try:
            disc_obj = json.loads(raw_disc)
            has_aigc_tag = isinstance(disc_obj, dict) and disc_obj.get("aigc") is True
        except ValueError:
            has_aigc_tag = False
    has_aigc_comment = tags.get("comment", "").strip().lower().startswith("aigc:")
    if has_aigc_tag or has_aigc_comment:
        return True, ""
    return False, "缺少 AI 生成内容隐式标识元数据（需 format.tags.aigc_disclosure 合法 JSON 且 aigc=true，或 comment 以 AIGC: 开头）"


def check_compliance(
    manifest: dict | None,
    script_text: str | None = None,
    *,
    stage: str = "pre-render",
    video_path: pathlib.Path | None = None,
    base_dir: pathlib.Path | None = None,
    markets: list[str] | None = None,
    content_type: str | None = None,
    require_ai_disclosure: bool = False,
    skip_file_check: bool = False,
) -> dict:
    """Run deterministic advertising & AI compliance checks."""
    mf = manifest if isinstance(manifest, dict) else {}
    meta = mf.get("meta") or {}
    comp = mf.get("compliance") if isinstance(mf.get("compliance"), dict) else {}
    comm = mf.get("commercial") if isinstance(mf.get("commercial"), dict) else {}

    eff_type = str(content_type or meta.get("content_type") or mf.get("content_type") or "drama").strip().lower()
    if eff_type not in VALID_CONTENT_TYPES:
        eff_type = "drama"

    eff_markets_raw = markets if markets is not None else (comp.get("markets") or meta.get("markets") or ["CN"])
    if isinstance(eff_markets_raw, str):
        eff_markets = [m.strip().upper() for m in eff_markets_raw.split(",") if m.strip()]
    else:
        eff_markets = [str(m).strip().upper() for m in eff_markets_raw if str(m).strip()]
    if not eff_markets:
        eff_markets = ["CN"]

    errors: list[str] = []
    warnings: list[str] = []
    infos: list[str] = []
    findings: list[dict] = []
    human_review_items: list[dict] = []

    text_blob = _collect_manifest_text(mf, script_text)

    # 1. Claims ledger check
    claims = _normalize_claims(mf)
    substantiated_texts: list[str] = []
    for idx, cl in enumerate(claims, 1):
        ctxt = str(cl.get("text") or cl.get("claim") or "").strip()
        ok_ev, reason = _is_claim_substantiated(cl, base_dir, skip_file_check=skip_file_check)
        if not ok_ev:
            msg = f"宣称台账第 {idx} 条（`{ctxt or '未命名'}`）未通过核验：{reason}"
            errors.append(msg)
            findings.append(_rule_entry("CLAIM_LEDGER", ctxt or f"claim_{idx}", msg, severity="ERROR", action="block"))
        elif ctxt:
            substantiated_texts.append(ctxt)

    # Scan script/manifest text for unsubstantiated efficacy/ranking/data claims
    unsubst_seen: set[str] = set()
    for m in SUBSTANTIATION_CLAIM_RE.finditer(text_blob):
        hit = m.group(0).strip()
        if hit in unsubst_seen:
            continue
        if _is_claim_covered(hit, substantiated_texts):
            continue
        unsubst_seen.add(hit)
        msg = f"未建账功效/排名/数据宣称 `{hit}`：须在 compliance.claims 登记证据文件（evidence_file/evidence_ref）与适用范围（scope）"
        errors.append(msg)
        findings.append(_rule_entry("CLAIM_LEDGER", hit, msg, severity="ERROR", action="block"))

    # 2. High-risk terms (flagged for human review, NOT mechanically convicted)
    hr_seen: set[tuple[str, str]] = set()
    for rule_id, pat in HIGH_RISK_PATTERNS:
        for m in pat.finditer(text_blob):
            term = m.group(0).strip()
            if (rule_id, term) in hr_seen:
                continue
            hr_seen.add((rule_id, term))
            detail = f"命中高风险广告用语 `{term}`（{RULES_META[rule_id]['law_ref']}）—— 请转人工法务复核，不机械定罪"
            warnings.append(detail)
            entry = _rule_entry(rule_id, term, detail, severity="WARN", action="human_review")
            findings.append(entry)
            human_review_items.append(entry)

    # Also detect standalone rank-1 phrasing if not already captured
    for m in RANK_FIRST_RE.finditer(text_blob):
        term = m.group(0).strip()
        if ("ABS_SUPERLATIVE", term) not in hr_seen:
            hr_seen.add(("ABS_SUPERLATIVE", term))
            detail = f"命中排名类高风险用语 `{term}`（{RULES_META['ABS_SUPERLATIVE']['law_ref']}）—— 请转人工复核"
            warnings.append(detail)
            entry = _rule_entry("ABS_SUPERLATIVE", term, detail, severity="WARN", action="human_review")
            findings.append(entry)
            human_review_items.append(entry)

    # 3. AI generated disclosure (GB 45438-2025)
    disc_cfg = comp.get("ai_disclosure") if isinstance(comp.get("ai_disclosure"), dict) else {}
    need_ai = bool(
        require_ai_disclosure
        or comp.get("require_ai_disclosure") is True
        or comp.get("ai_generated") is True
        or eff_type in {"ad", "branded_drama"}
    )
    if stage in {"pre-render", "deliver"} and (need_ai or disc_cfg.get("enabled")):
        w, h = _frame_dimensions(mf)
        min_side = min(w, h)
        min_font_px = round(min_side * 0.05)
        if disc_cfg.get("enabled") is not True:
            msg = "缺少法定 AI 生成内容显式标识（compliance.ai_disclosure.enabled 必须为 true，GB 45438-2025）"
            errors.append(msg)
            findings.append(_rule_entry("AI_DISCLOSURE_CN", "ai_disclosure", msg, severity="ERROR", action="block"))
        else:
            pos = str(disc_cfg.get("position") or "top-right").strip().lower()
            if pos not in ALLOWED_BADGE_POSITIONS:
                msg = f"AI 标识位置非法: `{pos}`（须位于画面边缘或角落）"
                errors.append(msg)
                findings.append(_rule_entry("AI_DISCLOSURE_CN", pos, msg, severity="ERROR", action="block"))
            start_s = float(disc_cfg.get("start_s", 0.0))
            if start_s != 0.0:
                msg = f"AI 标识须从起始画面（start_s=0）出现，当前 start_s={start_s}"
                errors.append(msg)
                findings.append(_rule_entry("AI_DISCLOSURE_CN", f"start_s={start_s}", msg, severity="ERROR", action="block"))
            if "duration_s" in disc_cfg and disc_cfg["duration_s"] is not None:
                dur_s = float(disc_cfg["duration_s"])
                if dur_s < 2.0:
                    msg = f"AI 标识持续时间不足（duration_s={dur_s}s < 2.0s，GB 45438-2025）"
                    errors.append(msg)
                    findings.append(_rule_entry("AI_DISCLOSURE_CN", f"duration_s={dur_s}", msg, severity="ERROR", action="block"))
            label = str(disc_cfg.get("explicit_label") or "").strip()
            if not label or not any(tok in label for tok in ("生成", "合成")):
                msg = f"AI 显式标识文字 `{label or '(空)'}` 须包含“生成”或“合成”字样（GB 45438-2025）"
                errors.append(msg)
                findings.append(_rule_entry("AI_DISCLOSURE_CN", label or "(empty)", msg, severity="ERROR", action="block"))
            if disc_cfg.get("font_size_px") is not None:
                fpx = float(disc_cfg["font_size_px"])
                if fpx < min_font_px:
                    msg = f"AI 标识文字高度不足（font_size_px={fpx} < 最短边 5% = {min_font_px}px，GB 45438-2025）"
                    errors.append(msg)
                    findings.append(_rule_entry("AI_DISCLOSURE_CN", f"font_size_px={fpx}", msg, severity="ERROR", action="block"))
            if eff_type == "branded_drama":
                infos.append(
                    "AI 微短剧上线前请向平台复核：国标要求含“生成/合成”字样，部分提示称须标“AI 辅助制作”。"
                )
        if stage == "deliver" and video_path is not None and video_path.is_file():
            meta_ok, meta_err = _check_video_aigc_metadata(video_path)
            if not meta_ok:
                errors.append(meta_err)
                findings.append(_rule_entry("AI_DISCLOSURE_CN", "implicit_metadata", meta_err, severity="ERROR", action="block"))

    # 4. Ad identity disclosure (《互联网广告管理办法》第九条)
    ad_format = str(comp.get("ad_format") or comm.get("ad_format") or meta.get("ad_format") or "").strip()
    has_link = bool(comp.get("has_shopping_link") or comm.get("has_shopping_link") or comm.get("shopping_link"))
    is_seeding_with_link = bool(has_link or (SEEDING_FORMAT_RE.search(ad_format) and bool(comm.get("cta") or mf.get("cta"))))
    if eff_type in {"ad", "branded_drama"} and is_seeding_with_link:
        ad_id_cfg = comp.get("ad_identity") if isinstance(comp.get("ad_identity"), dict) else {}
        ad_label = str(ad_id_cfg.get("label") or "").strip()
        if not ad_label and isinstance(comp.get("ad_identity"), str):
            ad_label = comp["ad_identity"].strip()
        has_ad_word = _is_valid_ad_identity(comp, ad_id_cfg, ad_label)
        if not has_ad_word:
            msg = "种草/测评/带购物链接广告须显著标明“广告”身份（《互联网广告管理办法》第九条）"
            errors.append(msg)
            findings.append(_rule_entry("AD_IDENTITY_CN", "ad_identity", msg, severity="ERROR", action="block"))

    # 5. Microdrama filing metadata (2026-09)
    filing = comp.get("microdrama_filing") if isinstance(comp.get("microdrama_filing"), dict) else None
    is_cn_micro = bool(filing is not None or comp.get("distribution") == "cn_microdrama" or meta.get("distribution") == "cn_microdrama")
    if eff_type in {"drama", "branded_drama"} and is_cn_micro:
        fl = filing or {}
        missing_fl = [
            k for k in ("series_title", "license_or_program_no")
            if not str(fl.get(k) or "").strip()
        ]
        if missing_fl:
            detail = f"微短剧发行信息待补齐（缺 {', '.join(missing_fl)}）：2026-09 起片头须标许可证/批准/节目编号"
            warnings.append(detail)
            entry = _rule_entry("MICRODRAMA_FILING_CN", ",".join(missing_fl), detail, severity="WARN", action="human_review")
            findings.append(entry)
            human_review_items.append(entry)
        if fl.get("promo_matches_feature") is False:
            detail = "推广素材与正片内容未确认适配（promo_matches_feature=false），请人工复核"
            warnings.append(detail)
            entry = _rule_entry("MICRODRAMA_FILING_CN", "promo_matches_feature", detail, severity="WARN", action="human_review")
            findings.append(entry)
            human_review_items.append(entry)

    # 6. Overseas market rules
    if "EU" in eff_markets and (need_ai or disc_cfg.get("enabled")):
        eu_ok = bool(disc_cfg.get("enabled") is True and disc_cfg.get("implicit_metadata", True) is True)
        if not eu_ok:
            msg = "欧盟投放（2026-08-02 起）须同时满足可见与机器可读 AI 透明度披露"
            errors.append(msg)
            findings.append(_rule_entry("EU_AI_TRANSPARENCY", "EU", msg, severity="ERROR", action="block"))

    if "US-NY" in eff_markets and eff_type in {"ad", "branded_drama"} and comp.get("has_synthetic_performer") is True:
        ny_disc = comp.get("synthetic_performer_disclosure")
        ny_ok = bool((isinstance(ny_disc, dict) and ny_disc.get("enabled") is True) or (isinstance(ny_disc, str) and ny_disc.strip()))
        if not ny_ok:
            msg = "纽约州广告出现合成表演者须显著披露（compliance.synthetic_performer_disclosure）"
            errors.append(msg)
            findings.append(_rule_entry("US_NY_SYNTHETIC_PERFORMER", "US-NY", msg, severity="ERROR", action="block"))

    return {
        "ok": len(errors) == 0,
        "stage": stage,
        "content_type": eff_type,
        "markets": eff_markets,
        "verified_on": VERIFIED_ON,
        "disclaimer": DISCLAIMER,
        "errors": errors,
        "warnings": warnings,
        "infos": infos,
        "findings": findings,
        "human_review_items": human_review_items,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="出片前与交付双阶段广告/AI 合规预检器")
    ap.add_argument("target", nargs="?", help="production_manifest.json 或剧本文本路径")
    ap.add_argument("--manifest", help="production_manifest.json 路径")
    ap.add_argument("--script", help="script.md 路径")
    ap.add_argument("--video", help="deliver 阶段成片路径")
    ap.add_argument("--stage", choices=["script", "pre-render", "deliver"], default="pre-render")
    ap.add_argument("--content-type", choices=list(VALID_CONTENT_TYPES), default=None)
    ap.add_argument("--markets", help="逗号分隔投放市场，如 CN,EU,US-NY")
    ap.add_argument("--require-ai-disclosure", action="store_true")
    ap.add_argument("--skip-file-check", action="store_true")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    manifest_data: dict | None = None
    base_dir: pathlib.Path | None = None
    script_text: str | None = None

    m_raw = args.manifest
    s_raw = args.script
    if args.target and not m_raw and not s_raw:
        tp = pathlib.Path(args.target)
        if tp.suffix.lower() == ".json":
            m_raw = args.target
        else:
            s_raw = args.target

    if m_raw:
        mp = pathlib.Path(m_raw).expanduser().resolve()
        manifest_data = json.loads(mp.read_text(encoding="utf-8"))
        base_dir = mp.parent
    if s_raw:
        sp = pathlib.Path(s_raw).expanduser().resolve()
        script_text = sp.read_text(encoding="utf-8", errors="replace")
        if base_dir is None:
            base_dir = sp.parent

    markets = [x.strip() for x in args.markets.split(",") if x.strip()] if args.markets else None
    vp = pathlib.Path(args.video).expanduser().resolve() if args.video else None

    res = check_compliance(
        manifest_data,
        script_text,
        stage=args.stage,
        video_path=vp,
        base_dir=base_dir,
        markets=markets,
        content_type=args.content_type,
        require_ai_disclosure=args.require_ai_disclosure,
        skip_file_check=args.skip_file_check,
    )

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(
            f"compliance_check [{res['stage']}] type={res['content_type']} "
            f"errors={len(res['errors'])} warnings={len(res['warnings'])}"
        )
        for e in res["errors"]:
            print(f"  [ERROR] {e}")
        for w in res["warnings"]:
            print(f"  [WARN]  {w}")
        for info in res["infos"]:
            print(f"  [INFO]  {info}")
        print(f"  注：{res['disclaimer']}（verified_on={res['verified_on']}）")
    return 1 if (res["errors"] or (args.strict and res["warnings"])) else 0


if __name__ == "__main__":
    sys.exit(main())
