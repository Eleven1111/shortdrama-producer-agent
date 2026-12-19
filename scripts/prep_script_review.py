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
    if not has_dialogue_section:
        errors.append("审读报告缺少第二遍「台词推敲耳检」章节")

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
    p_prep.add_argument("--mode", choices=["generic", "drama", "microdrama"], default="drama")
    p_prep.add_argument("--out", help="输出预检包 Markdown 路径；缺省打印到 stdout")

    p_ver = sub.add_parser("verify", help="校验审读报告逐句覆盖率与放行状态")
    p_ver.add_argument("script", help="原剧本路径 (script.md)")
    p_ver.add_argument("review", help="审读报告路径 (script_review.md)")
    p_ver.add_argument("--require-pass", action="store_true", help="强制要求 VERDICT: PASS 且 0 阻断")
    p_ver.add_argument("--json", action="store_true")

    args = ap.parse_args()
    if args.cmd == "prep":
        sp = pathlib.Path(args.script)
        text = sp.read_text(encoding="utf-8", errors="replace")
        pack = build_review_pack(text, mode=args.mode, source_name=sp.name)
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
