#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""prep_script_review.py — Stage 2 双盲剧本审读预检包生成器与覆盖校验器（纯 Python stdlib）。

用法：
  python3 scripts/prep_script_review.py prep <script.md> [--mode drama|microdrama] [--out <review_pack.md>]
  python3 scripts/prep_script_review.py verify <script.md> <review.md> [--require-pass] [--json]
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import script_lint  # noqa: E402

LINE_ID_RE = re.compile(r"(?<![A-Za-z0-9_])(S\d+)-L(\d+)(?!\d)")
INDEX_HEADER_RE = re.compile(r"(?m)^#{2,3}\s*逐句扫描索引.*$")
NEXT_SECTION_RE = re.compile(r"(?m)^#{2,3}\s+")
INDEX_SCENE_ROW_RE = re.compile(r"^\s*(?:[-*]\s+)?`?(S\d+)`?\s*[:：]\s*(.+?)\s*$")
LINE_RANGE_RE = re.compile(r"(?<![A-Za-z0-9_])L(\d+)\s*[-–~]\s*L?(\d+)(?!\d)")
SINGLE_LINE_RE = re.compile(r"(?<![A-Za-z0-9_])L(\d+)(?!\d)")
VERDICT_RE = re.compile(r"(?im)^\s*(?:[-*]\s*|\*\*)?VERDICT(?:\*\*)?\s*[:：]\s*(PASS|REVISE|FAIL)(?![A-Za-z0-9_])")
BLOCKER_NEGATED_RE = re.compile(
    r"(?:已解决|0\s*条|无【阻断】|【阻断】\s*[:：]\s*无|无新增|非【阻断】|共\s*\d+\s*条)"
)
LOW_EFFORT_REVIEW_RE = re.compile(
    r"^(?:好|不错|挺好|可以|没问题|通过|合格|正常|无异常|看着还行|还行|ok|good|fine|pass|looks\s*good)+$",
    re.I,
)
NO_CHANGE_RE = re.compile(r"^(?:|无|不变|没有|没变|未变|同上|none|unchanged|n/?a|-|—)$", re.I)
TOKEN_SPLIT_RE = re.compile(r"[A-Za-z0-9]+|[\u4e00-\u9fff]+")


def _clean_review_body(section_text: str) -> str:
    kept: list[str] = []
    for raw in section_text.splitlines():
        st = raw.strip()
        if not st or st.startswith("#") or st.startswith(">"):
            continue
        st = re.sub(r"^[-*+]\s*", "", st)
        st = re.sub(r"`\[?S\d+-L\d+\]?`\s*", "", st)
        st = re.sub(r"【(?:阻断|建议|可选)】\s*[:：]?\s*", "", st)
        if st:
            kept.append(st)
    return " ".join(kept).strip()


def _extract_named_section(text: str, heading_pattern: str) -> str | None:
    m = re.search(rf"(?im)^#{{2,3}}\s*.*(?:{heading_pattern}).*$", text)
    if not m:
        return None
    rest = text[m.end():]
    m_next = NEXT_SECTION_RE.search(rest)
    return rest[:m_next.start()] if m_next else rest


def _is_low_effort_text(body: str, *, min_chars: int = 16) -> bool:
    compact = re.sub(r"[\s，。！？；：、,.!?;:\"'“”‘’()（）\[\]【】—\-·`]+", "", body)
    if len(compact) < min_chars:
        return True
    if LOW_EFFORT_REVIEW_RE.match(compact):
        return True
    return False


def check_audience_state_table(rows_or_markdown: list[dict] | str, *, content_type: str = "drama") -> dict:
    """Validate Audience State Table (知道/期待/在乎/变化/欠账). Flag flat beats where nothing changes."""
    rows: list[dict] = []
    if isinstance(rows_or_markdown, str):
        for raw in rows_or_markdown.splitlines():
            st = raw.strip()
            if not st.startswith("|") or re.match(r"^\s*\|?(?:\s*:?-+:?\s*\|)+\s*$", st):
                continue
            cells = [c.strip() for c in st.strip("|").split("|")]
            if len(cells) < 6 or cells[0] in {"拍号", "beat", "Beat"}:
                continue
            rows.append({
                "beat": cells[0],
                "knows": cells[1],
                "expects": cells[2],
                "cares": cells[3],
                "change": cells[4],
                "debt": cells[5],
            })
    else:
        rows = [r for r in rows_or_markdown if isinstance(r, dict)]

    errors: list[str] = []
    warnings: list[str] = []
    flat_beats: list[str] = []
    opened_debts = 0
    paid_debts = 0

    for idx, r in enumerate(rows, 1):
        bid = str(r.get("beat") or f"B{idx}")
        change = str(r.get("change") or r.get("变化") or "").strip()
        debt = str(r.get("debt") or r.get("欠账") or "").strip()
        if NO_CHANGE_RE.match(change):
            flat_beats.append(bid)
        if any(tok in debt for tok in ("打开", "抛", "埋", "open", "plant", "?")):
            opened_debts += 1
        if any(tok in debt for tok in ("兑现", "回收", "揭晓", "pay", "close", "resolve")):
            paid_debts += 1

    if flat_beats:
        errors.append(f"观众状态表存在零变化拍（三项未变，须删除或合并）: {', '.join(flat_beats)}")
    if content_type in {"drama", "branded_drama"}:
        if not rows:
            errors.append("观众状态表为空（须按拍填写：知道/期待/在乎/变化/欠账）")
        elif opened_debts > 0 and paid_debts == 0:
            errors.append("观众状态表打开了悬念欠账但全篇零兑现")

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "beats": len(rows),
            "flat_beats": flat_beats,
            "opened_debts": opened_debts,
            "paid_debts": paid_debts,
        },
    }


def build_segmented_blind_pack(script_text: str, *, source_name: str = "script.md") -> dict:
    """Split a screenplay into ordered blind-reading segments with metadata/intent stripped."""
    scenes = script_lint.extract_scenes(script_text)
    segments = []
    for idx, sc in enumerate(scenes, 1):
        parts: list[str] = []
        parts.extend(sc["actions"])
        for spk, tag, utt, _ in sc["dialogue"]:
            tag_s = f"（{tag}）" if tag else ""
            parts.append(f"{spk}{tag_s}：{utt}")
        segments.append({
            "segment_index": idx,
            "segment_id": f"SEG_{idx:02d}",
            "text": "\n".join(parts).strip(),
            "questions": {
                "what_happened": "",
                "next_prediction": "",
                "who_care": "",
                "want_continue": None,
            },
        })
    return {
        "schema": "blind-read-pack-v1",
        "source": source_name,
        "instructions": "请勿偷看后续段落。逐段回答四题：发生了什么？接下来会怎样？你在乎谁？还想看吗？",
        "segments": segments,
        "summary": {
            "recall_accurate": None,
            "twist_detected": False,
            "prior_clue_cited": "",
            "drop_off_beat": None,
            "debts_paid_off": None,
            "short_film_30s": {
                "recognizable_person_situation": None,
                "active_problem": None,
                "visible_change": None,
                "visible_result": None,
            },
            "viewing_experience": "",
        },
    }


def verify_blind_read(
    script_text: str,
    blind_read_data: dict,
    *,
    calibration: dict | None = None,
    duration_s: float | None = None,
    content_type: str = "drama",
) -> dict:
    """Evaluate segmented blind-read answers; blocks ONLY when calibration >= 9/10."""
    blocking_authority = bool(
        isinstance(calibration, dict)
        and calibration.get("blocking_authority") is True
        and type(calibration.get("score")) is int
        and calibration.get("score") >= 9
        and calibration.get("total") == 10
    )
    gate_mode = "blocking" if blocking_authority else "advisory"
    issues: list[str] = []
    warnings: list[str] = []

    if content_type == "mood":
        exp = str((blind_read_data.get("summary") or {}).get("viewing_experience") or blind_read_data.get("viewing_experience") or "").strip()
        if len(exp) < 6:
            issues.append("氛围片豁免故事冲突检查，但须填写具体观看体验（viewing_experience）")
        return {
            "ok": True if not blocking_authority else len(issues) == 0,
            "gate_mode": gate_mode,
            "errors": issues if blocking_authority else [],
            "warnings": warnings + ([] if blocking_authority else issues),
            "metrics": {"content_type": content_type, "gate_mode": gate_mode, "mood_exempt": True},
        }

    summary = blind_read_data.get("summary") if isinstance(blind_read_data.get("summary"), dict) else {}
    segs = blind_read_data.get("segments") if isinstance(blind_read_data.get("segments"), list) else []

    if duration_s is not None and duration_s <= 30.0:
        sf = summary.get("short_film_30s") if isinstance(summary.get("short_film_30s"), dict) else blind_read_data
        required_4 = (
            ("recognizable_person_situation", "一个可辨认的人和处境"),
            ("active_problem", "一个正在发生的问题"),
            ("visible_change", "一次改变"),
            ("visible_result", "一个看得见的结果"),
        )
        missing_4 = [label for key, label in required_4 if sf.get(key) is not True]
        if missing_4:
            issues.append(f"≤30s 短片最小故事标准未满足（缺：{' / '.join(missing_4)}）")
        return {
            "ok": True if not blocking_authority else len(issues) == 0,
            "gate_mode": gate_mode,
            "errors": issues if blocking_authority else [],
            "warnings": warnings + ([] if blocking_authority else issues),
            "metrics": {"short_film_30s": True, "missing": missing_4, "gate_mode": gate_mode},
        }

    expected_scenes = script_lint.extract_scenes(script_text)
    if len(segs) < len(expected_scenes):
        issues.append(f"分段盲读段落不足（提交 {len(segs)} 段，剧本共 {len(expected_scenes)} 场）")

    care_targets: list[str] = []
    drop_off_beat = summary.get("drop_off_beat")
    for idx, seg in enumerate(segs, 1):
        ans = seg.get("questions") if isinstance(seg.get("questions"), dict) else seg
        for qk, qlabel in (("what_happened", "发生了什么"), ("next_prediction", "接下来会怎样"), ("who_care", "你在乎谁")):
            if not str(ans.get(qk) or "").strip():
                issues.append(f"分段盲读第 {idx} 段未回答「{qlabel}」")
        wc = str(ans.get("who_care") or "").strip()
        if wc and not NO_CHANGE_RE.match(wc):
            care_targets.append(wc)
        if ans.get("want_continue") is False and drop_off_beat is None:
            drop_off_beat = idx

    recall_val = summary.get("recall_accurate")
    recall_ok = recall_val is True
    if recall_val is False:
        issues.append("分段盲读复述不准确（recall_accurate=false，疑似因果倒序或看不懂）")
    elif recall_val is not True:
        issues.append("分段盲读未填写复述准确性结论（summary.recall_accurate 须明确为 true 或 false）")
    if not care_targets:
        issues.append("分段盲读全篇无任何关心对象（who_care 全空或为“无”，疑似零冲突废戏）")
    empathy_consistent = len(set(care_targets)) <= max(1, len(care_targets) // 2 + 1) if care_targets else False
    if care_targets and not empathy_consistent:
        warnings.append(f"观众关心对象分散不一致: {care_targets}")

    twist_detected = bool(summary.get("twist_detected"))
    prior_clue = str(summary.get("prior_clue_cited") or "").strip()
    twist_earned = (not twist_detected) or bool(prior_clue)
    if twist_detected and not prior_clue:
        issues.append("分段盲读检测到反转但无法指出前文线索（prior_clue_cited 为空）")

    debts_paid = summary.get("debts_paid_off")
    if debts_paid is False:
        issues.append("分段盲读显示悬念欠账未兑现（debts_paid_off=false）")
    elif debts_paid is not True:
        issues.append("分段盲读未填写欠账兑现结论（summary.debts_paid_off 须明确为 true 或 false）")

    if isinstance(blind_read_data.get("audience_state"), list):
        st_res = check_audience_state_table(blind_read_data["audience_state"], content_type=content_type)
        issues.extend(st_res["errors"])

    if not blocking_authority:
        warnings.append("盲读读者尚未通过 10 对校准（>=9/10），当前仅作建议（advisory），不阻断放行。")

    return {
        "ok": True if not blocking_authority else len(issues) == 0,
        "gate_mode": gate_mode,
        "errors": issues if blocking_authority else [],
        "warnings": warnings + ([] if blocking_authority else issues),
        "metrics": {
            "gate_mode": gate_mode,
            "blocking_authority": blocking_authority,
            "recall_accurate": recall_ok,
            "twist_earned": twist_earned,
            "empathy_consistent": empathy_consistent,
            "drop_off_beat": drop_off_beat,
            "debts_paid_off": debts_paid,
        },
    }


def _text_ngrams(text: str) -> set[str]:
    out: set[str] = set()
    for tok in TOKEN_SPLIT_RE.findall(text.lower()):
        if tok.isascii() or len(tok) < 2:
            out.add(tok)
        else:
            for i in range(len(tok) - 1):
                out.add(tok[i : i + 2])
    return out


def check_originality(chosen_twist: dict | str, continuations: list[dict | str], *, min_samples: int = 8, max_hits: int = 2) -> dict:
    """Block predictable twists that appear >=3 times across >=8 independent model continuations."""
    if not isinstance(continuations, list) or len(continuations) < min_samples:
        raise ValueError(f"原创性检查至少需要 {min_samples} 次独立续写样本，当前 {len(continuations) if isinstance(continuations, list) else 0}")

    if isinstance(chosen_twist, dict):
        c_mech = str(chosen_twist.get("mechanism") or "").strip().lower()
        c_txt = str(chosen_twist.get("summary") or chosen_twist.get("text") or "").strip()
    else:
        c_mech = ""
        c_txt = str(chosen_twist).strip()
    if not c_mech and not c_txt:
        raise ValueError("chosen_twist 不能为空")
    c_grams = _text_ngrams(c_txt)

    matched_indices: list[int] = []
    for idx, item in enumerate(continuations, 1):
        if isinstance(item, dict):
            i_mech = str(item.get("mechanism") or "").strip().lower()
            i_txt = str(item.get("summary") or item.get("text") or "").strip()
        else:
            i_mech = ""
            i_txt = str(item).strip()
        if c_mech and i_mech and c_mech == i_mech:
            matched_indices.append(idx)
            continue
        i_grams = _text_ngrams(i_txt)
        if c_grams and i_grams:
            jaccard = len(c_grams & i_grams) / max(1, len(c_grams | i_grams))
            if jaccard >= 0.45:
                matched_indices.append(idx)

    hits = len(matched_indices)
    passed = hits <= max_hits
    errors = []
    if not passed:
        errors.append(
            f"原创性检查未通过：{len(continuations)} 次独立续写中有 {hits} 次出现相同反转机制（>= {max_hits + 1}），"
            "必须更换因果机制，而非只换人名和场景"
        )
    return {
        "ok": passed,
        "errors": errors,
        "hits": hits,
        "total_continuations": len(continuations),
        "matched_indices": matched_indices,
    }


def _index_script_lines(scenes: list[dict]) -> tuple[list[dict], list[str]]:
    """Assign deterministic [Sx-Ly] IDs to every dialogue line across extracted scenes."""
    indexed_scenes: list[dict] = []
    line_ids: list[str] = []
    for sc in scenes:
        sc_copy = dict(sc)
        indexed_dlg: list[dict] = []
        for idx, (spk, tag, utt, is_vo) in enumerate(sc["dialogue"], 1):
            lid = f"{sc['id']}-L{idx}"
            line_ids.append(lid)
            indexed_dlg.append(
                {
                    "id": lid,
                    "line_num": idx,
                    "speaker": spk,
                    "tag": tag,
                    "utterance": utt,
                    "is_vo": is_vo,
                }
            )
        sc_copy["indexed_dialogue"] = indexed_dlg
        indexed_scenes.append(sc_copy)
    return indexed_scenes, line_ids


def build_review_pack(
    script_text: str,
    *,
    mode: str = "drama",
    source_name: str = "script.md",
) -> dict:
    """Build deterministic dual-blind review pack (View A silent action + View B dialogue ear)."""
    lint_res = script_lint.lint_script(script_text, mode=mode)
    raw_scenes = script_lint.extract_scenes(script_text)
    scenes, line_ids = _index_script_lines(raw_scenes)
    m = lint_res["metrics"]

    lines: list[str] = [
        f"# Stage 2 双盲剧本审读预检包 · {source_name}",
        "",
        "> **审读员隔离铁律**：不得引入上游大纲、镜数预算或 `4–6s`/15 字限制；"
        "严禁以镜长倒逼删字压缩人话——电影短台词靠**语境省略 + 行动意图**，绝不靠造书面伪缩写。",
        "",
        "## §1 确定性结构诊断面板",
        "",
        "| 指标 | 实测值 | 口径说明 |",
        "|---|---:|---|",
        f"| 场次数 (`scene_count`) | {m['scene_count']} | 60–180s 故事片建议 3–5 场真正有冲突反转的戏剧场 |",
        f"| 多回合对手戏场数 (`interactive_scene_count`) | {m['interactive_scene_count']} | 含 ≥2 说话角色且 ≥2 句画内对白的场次 |",
        f"| PPT 碎片比 (`ppt_scene_ratio`) | {m['ppt_scene_ratio']:.1%} | 缺乏多回合交互场次占比（`>=70%` 触发碎片预警） |",
        f"| 屏幕/文档 UI 标签数 (`ui_popup_count`) | {m['ui_popup_count']} | 建议全片 `<=5` 处；超过则说明靠字条代戏 |",
        f"| 对白行数 / 中文字数 | {m['dialogue_lines']} 行 / {m['dialogue_cjk_chars']} 字 | 含画内对白与画外旁白 |",
        f"| 旁白占比 (`narration_ratio`) | {m['narration_ratio']:.1%} | 剧情片 `>50%` 硬阻断 |",
        f"| 电报/报月份嫌疑命中 (`telegraph_hits`) | {m['telegraph_hits']} | 画内报月份或压缩通稿词组 |",
        "",
        "### `script_lint` 确定性告警",
    ]
    if not lint_res["errors"] and not lint_res["warnings"]:
        lines.append("- 无 error / 无 warning。")
    else:
        for e in lint_res["errors"]:
            lines.append(f"- **[ERROR]** {e}")
        for w in lint_res["warnings"]:
            lines.append(f"- **[WARN]** {w}")

    lines.extend(
        [
            "",
            "每场关键戏指出谁想改变什么、遇到什么阻力、做出哪项选择、谁因此改变。标出最值得看见的听者反应。"
            "若删掉一句解说仍能理解因果，说明它提供的新意义或建议删除。静观、抒情和非叙事作品按其表达意图判断。",
            "",
            "## §2 视图 A · 纯画面默片视图（已剥离全部对白与旁白）",
            "",
            "> **第一遍 · 故事逻辑与真戏外科（7 轴硬检）**：① 零背景是否看懂？"
            "② 人物行为是否符合自身利益与心理弱点（反降智）？③ 技术/行业/物理机制是否经得起内行追问？"
            "④ 是真戏剧博弈还是“1 镜 = 1 案情节点”的 PPT 幻灯片？⑤ 观众认知曲线与终场是否产生碰撞/反转，而非复读已知案情？"
            "⑥ 鸿沟与最小保守行动：场内角色是否从最小保守起手式受阻裂开鸿沟并升级策略（禁零铺垫暴走或原地斗嘴）？每场首尾价值极性是否真实翻转（禁 Nonevent 废戏）？"
            "⑦ 真困境与辩证深度（>60s 剧情片适用）：高潮选择是否属于两善/两害真困境而非假选择？反派/阻力代言的反思想前 2/3 是否言之成理？高潮是否汇流 ≥2 层冲突（内在/人际/外部）？",
            "",
        ]
    )
    for sc in scenes:
        if sc["transition_before"]:
            lines.append(f"- **转场卡**：`{sc['transition_before']}`")
        header = f"### {sc['id']} · {sc['title']}"
        if sc["slugline"] and sc["slugline"] not in sc["title"]:
            header += f"（{sc['slugline']}）"
        lines.append(header)
        if sc["ui_popups"]:
            lines.append(f"- 屏幕/文档可读标签：`{'` / `'.join(sc['ui_popups'])}`")
        if sc["actions"]:
            for act in sc["actions"]:
                lines.append(f"  {act}")
        else:
            lines.append("  （本场无动作描写）")
        lines.append("")

    lines.extend(
        [
            "## §3 视图 B · 纯台词盲听耳检视图（已剥离全部画面动作）",
            "",
            "> **第二遍 · 台词“推敲”耳检官（5 项硬检）**：① 遮住画面大声念，是否像活人当场说出的话（零伪缩写、零书面播音腔、零格言 VO）？"
            "② 行动动词检验：每句是否在向**面前人**施压/挽尊/试探/反问（若唯一目的只是向观众汇报案情，标【阻断】）？"
            "③ 零画面复读：是否重复报出画面/转场卡已演过的月份与名词？"
            "④ 遮住角色名看分角色汇总，不同角色声口能否区分？"
            "⑤ 解说弹药化：凡携带前史或设定信息的台词，是否在当下交锋中被当作武器/盾牌/筹码打出（而非平和铺陈）？",
            "",
            "### 3.1 按场次顺序对白",
        ]
    )
    by_speaker: dict[str, list[dict]] = {}
    for sc in scenes:
        if not sc["indexed_dialogue"]:
            continue
        lines.append(f"- **{sc['id']} · {sc['title']}**")
        for item in sc["indexed_dialogue"]:
            tag_s = f"（{item['tag']}）" if item["tag"] else ""
            lines.append(f"  - `[{item['id']}]` **{item['speaker']}{tag_s}**：{item['utterance']}")
            by_speaker.setdefault(item["speaker"], []).append(item)

    lines.extend(["", "### 3.2 分角色声口汇总（遮名辨声检）"])
    for spk, items in by_speaker.items():
        lines.append(f"- **{spk}**（{len(items)} 句）")
        for item in items:
            tag_s = f"（{item['tag']}）" if item["tag"] else ""
            lines.append(f"  - `[{item['id']}]`{tag_s}：{item['utterance']}")

    lines.extend(["", "## §4 逐句扫描索引基线", ""])
    for sc in scenes:
        if not sc["indexed_dialogue"]:
            lines.append(f"- {sc['id']}: （无对白）")
        else:
            lids = ", ".join(f"L{it['line_num']}" for it in sc["indexed_dialogue"])
            lines.append(f"- {sc['id']}: {lids}")

    lines.extend([
        "",
        "## §5 观众状态表（每拍一行，替代作者自评）",
        "",
        "> 一拍下来“知道 / 期待 / 在乎”三项都没变，就删除或合并。",
        "",
        "| 拍号 | 知道 | 期待 | 在乎 | 变化 | 欠账 |",
        "|---|---|---|---|---|---|",
    ])
    for sc in scenes:
        lines.append(f"| {sc['id']} | | | | | |")

    return {
        "markdown": "\n".join(lines).rstrip() + "\n",
        "line_ids": line_ids,
        "lint": lint_res,
        "scenes": scenes,
    }


def _extract_index_section(review_text: str) -> str | None:
    m = INDEX_HEADER_RE.search(review_text)
    if not m:
        return None
    rest = review_text[m.end():]
    m_next = NEXT_SECTION_RE.search(rest)
    return rest[:m_next.start()] if m_next else rest


def _parse_scanned_ids(index_body: str) -> set[str]:
    found: set[str] = set()
    for m in LINE_ID_RE.finditer(index_body):
        found.add(f"{m.group(1)}-L{m.group(2)}")

    for raw in index_body.splitlines():
        m_row = INDEX_SCENE_ROW_RE.match(raw)
        if not m_row:
            continue
        sid = m_row.group(1)
        body = m_row.group(2)
        for m_rng in LINE_RANGE_RE.finditer(body):
            start_n, end_n = int(m_rng.group(1)), int(m_rng.group(2))
            if 1 <= start_n <= end_n <= 200:
                for n in range(start_n, end_n + 1):
                    found.add(f"{sid}-L{n}")
        for m_one in SINGLE_LINE_RE.finditer(body):
            found.add(f"{sid}-L{int(m_one.group(1))}")
    return found


def _count_active_blockers(review_text: str, index_body: str | None) -> int:
    body_text = review_text
    if index_body:
        m = INDEX_HEADER_RE.search(review_text)
        if m:
            body_text = review_text[:m.start()]
    count = 0
    for raw in body_text.splitlines():
        line = raw.strip()
        if not line or line.startswith(">") or line.startswith("#"):
            continue
        if "【阻断】" not in line:
            continue
        if BLOCKER_NEGATED_RE.search(line):
            continue
        count += 1
    return count


def verify_review(
    script_text: str,
    review_text: str,
    *,
    require_pass: bool = False,
) -> dict:
    """Verify 100% [Sx-Ly] coverage, 0 phantom IDs, required sections, and optional PASS gate."""
    raw_scenes = script_lint.extract_scenes(script_text)
    _, expected_ids = _index_script_lines(raw_scenes)
    expected_set = set(expected_ids)

    errors: list[str] = []
    warnings: list[str] = []

    has_logic_section = bool(re.search(r"(?:故事逻辑|逻辑与真戏|第一遍)", review_text))
    has_dialogue_section = bool(re.search(r"(?:台词|推敲|耳检|第二遍)", review_text))
    if not has_logic_section:
        errors.append("审读报告缺少第一遍「故事逻辑与真戏外科」章节")
    else:
        logic_sec = _extract_named_section(review_text, r"故事逻辑|逻辑与真戏|第一遍") or ""
        logic_body = _clean_review_body(logic_sec)
        if _is_low_effort_text(logic_body, min_chars=10):
            errors.append("第一遍「故事逻辑与真戏外科」正文过于敷衍或空洞（有效字符须 ≥10 且禁纯水词如“好/不错/没问题”）")
    if not has_dialogue_section:
        errors.append("审读报告缺少第二遍「台词推敲耳检」章节")
    else:
        dlg_sec = _extract_named_section(review_text, r"台词|推敲|耳检|第二遍") or ""
        dlg_body = _clean_review_body(dlg_sec)
        if _is_low_effort_text(dlg_body, min_chars=10):
            errors.append("第二遍「台词推敲耳检」正文过于敷衍或空洞（有效字符须 ≥10 且禁纯水词如“好/不错/没问题”）")

    index_body = _extract_index_section(review_text)
    if index_body is None:
        errors.append("审读报告缺少 `## 逐句扫描索引` 章节")
        scanned_set: set[str] = set()
    else:
        scanned_set = _parse_scanned_ids(index_body)

    cited_set = {f"{m.group(1)}-L{m.group(2)}" for m in LINE_ID_RE.finditer(review_text)}
    missing_ids = [lid for lid in expected_ids if lid not in scanned_set]
    phantom_ids = sorted((scanned_set | cited_set) - expected_set)

    if missing_ids:
        errors.append(f"逐句扫描遗漏台词 ID（共 {len(missing_ids)} 条）: {', '.join(missing_ids[:10])}")
    if phantom_ids:
        errors.append(f"审读报告出现剧本中不存在的幻影 ID: {', '.join(phantom_ids[:10])}")

    m_verdict = VERDICT_RE.search(review_text)
    verdict = m_verdict.group(1).upper() if m_verdict else None
    if verdict is None:
        errors.append("审读报告缺少 `VERDICT: PASS` 或 `VERDICT: REVISE` 结论行")

    active_blockers = _count_active_blockers(review_text, index_body)
    if require_pass:
        if verdict != "PASS":
            errors.append(f"双盲审读未放行（VERDICT={verdict or 'MISSING'}，须为 PASS）")
        if active_blockers > 0:
            errors.append(f"审读报告仍有 {active_blockers} 条未解决的【阻断】项")

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "expected_lines": len(expected_ids),
            "covered_lines": len(expected_set & scanned_set),
            "missing_ids": missing_ids,
            "phantom_ids": phantom_ids,
            "verdict": verdict,
            "active_blockers": active_blockers,
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Stage 2 双盲剧本审读预检包与覆盖校验工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_prep = sub.add_parser("prep", help="生成双盲审读预检包")
    p_prep.add_argument("script", help="待审剧本路径 (script.md)")
    p_prep.add_argument("--mode", choices=["generic", "drama", "microdrama", "ad", "branded_drama", "mood"], default="drama")
    p_prep.add_argument("--content-type", choices=["drama", "ad", "branded_drama", "mood"], default=None)
    p_prep.add_argument("--out", help="输出预检包 Markdown 路径；缺省打印到 stdout")

    p_ver = sub.add_parser("verify", help="校验审读报告逐句覆盖率与放行状态")
    p_ver.add_argument("script", help="原剧本路径 (script.md)")
    p_ver.add_argument("review", help="审读报告路径 (script_review.md)")
    p_ver.add_argument("--require-pass", action="store_true", help="强制要求 VERDICT: PASS 且 0 阻断")
    p_ver.add_argument("--json", action="store_true")

    p_pb = sub.add_parser("prep-blind", help="生成剥离意图与大纲的分段盲读包 JSON")
    p_pb.add_argument("script", help="待审剧本路径 (script.md)")
    p_pb.add_argument("--out", help="输出 JSON 路径；缺省打印 stdout")

    p_vb = sub.add_parser("verify-blind", help="核验分段盲读结果（需 >=9/10 校准证书才具备阻断权）")
    p_vb.add_argument("script")
    p_vb.add_argument("blind_read")
    p_vb.add_argument("--calibration", help="story-calibration-cert-v1 JSON 路径")
    p_vb.add_argument("--duration-s", type=float, default=None)
    p_vb.add_argument("--content-type", choices=["drama", "ad", "branded_drama", "mood"], default="drama")

    p_orig = sub.add_parser("originality-check", help="基于 8 次独立续写检验反转原创性（>=3 次命中即阻断）")
    p_orig.add_argument("samples", help="包含 chosen_twist 与 continuations[8+] 的 JSON 路径")

    args = ap.parse_args()
    if args.cmd == "prep":
        sp = pathlib.Path(args.script)
        text = sp.read_text(encoding="utf-8", errors="replace")
        eff_mode = args.content_type or args.mode
        pack = build_review_pack(text, mode=eff_mode, source_name=sp.name)
        if args.out:
            out_p = pathlib.Path(args.out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(pack["markdown"], encoding="utf-8")
            m = pack["lint"]["metrics"]
            print(
                f"已生成审读预检包: {out_p} | 场次={m['scene_count']} "
                f"对白={len(pack['line_ids'])}行 UI={m['ui_popup_count']}"
            )
        else:
            sys.stdout.write(pack["markdown"])
        return 0

    if args.cmd == "prep-blind":
        sp = pathlib.Path(args.script)
        pack = build_segmented_blind_pack(sp.read_text(encoding="utf-8", errors="replace"), source_name=sp.name)
        payload = json.dumps(pack, ensure_ascii=False, indent=2) + "\n"
        if args.out:
            out_p = pathlib.Path(args.out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(payload, encoding="utf-8")
        else:
            sys.stdout.write(payload)
        return 0

    if args.cmd == "verify-blind":
        sp = pathlib.Path(args.script)
        bp = pathlib.Path(args.blind_read)
        cal = json.loads(pathlib.Path(args.calibration).read_text(encoding="utf-8")) if args.calibration else None
        res = verify_blind_read(
            sp.read_text(encoding="utf-8", errors="replace"),
            json.loads(bp.read_text(encoding="utf-8")),
            calibration=cal,
            duration_s=args.duration_s,
            content_type=args.content_type,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1

    if args.cmd == "originality-check":
        data = json.loads(pathlib.Path(args.samples).read_text(encoding="utf-8"))
        res = check_originality(data["chosen_twist"], data["continuations"])
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1

    sp = pathlib.Path(args.script)
    rp = pathlib.Path(args.review)
    res = verify_review(
        sp.read_text(encoding="utf-8", errors="replace"),
        rp.read_text(encoding="utf-8", errors="replace"),
        require_pass=args.require_pass,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        m = res["metrics"]
        if res["ok"]:
            print(
                f"[PASS] 100% 覆盖（{m['covered_lines']}/{m['expected_lines']} 句），"
                f"0 漏句，0 幻影句，VERDICT={m['verdict']}，active_blockers={m['active_blockers']}"
            )
        else:
            for e in res["errors"]:
                print(f"[ERROR] {e}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
