#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""script_lint.py — 短剧/微短剧剧本确定性医生检查器（零依赖）。

用法：
  python3 scripts/script_lint.py <script.md> [--mode generic|drama|microdrama] [--strict] [--json]

覆盖七大剧本高发失效模态（对应 Stage 2 独立剧本读本会门禁）：
  1. AI-ism 黑名单：负向排比（不是X而是Y / 不仅仅是X更是Y）、咨询体抽象词、戏剧性残句、鸡汤式结尾
  1.5 空洞修辞物理翻译拦截（v5.2）：电影感/大片质感/更有张力/氛围感拉满/情绪爆发/自然过渡等空词 → 附带可观测物理替换公式
  2. 不可拍心理描写：动作行直接写“内心十分愤怒 / 心里盘算着 / 意识到”等摄影机拍不到的词
  3. 反派 RLHF 漂白预警：反派突兀忏悔/自我说教（如“我错了，我不该这么做”）
  4. 纪录片解说腔与报幕式对白预警：上帝视角新闻播音旁白、人物替旁白念案情摘要（“正如你所知 / 好在……全重置了”）
  5. 剧情片旁白占比红线（v5.0）：旁白/画外音中文字数占比 >50% 阻断为解说稿
  6. 竖屏微短剧对白体量与句长（--mode microdrama）：有效中文对白 200–300 字目标、单句 >15 字预警
  7. 竖屏制式完整度（--mode microdrama）：≥3 种景别标记与集尾悬念断切/钩子标记
"""
from __future__ import annotations
import argparse, json, pathlib, re, sys

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")

AI_NEG_PARALLEL_RE = re.compile(
    r"(?:不仅仅是|不仅是|这并非|并非)[^，。；！？\n]{1,28}[，,]?\s*(?:更是|而是)"
    r"|不是[^，。；！？\n]{1,18}[，,]?\s*而是"
    r"|\bnot\s+just\s+[^.,;!\n]{1,35},?\s+but\s+(?:also\s+)?"
    r"|\bit'?s\s+not\s+about\s+[^.,;!\n]{1,35}[,;.]?\s*it'?s\s+about\b",
    re.I,
)
DIALOGUE_SOFT_PARALLEL_RE = re.compile(
    r"(?:不仅仅是|不仅是)[^，。；！？\n]{1,28}[，,]?\s*更是"
)
VALID_CONTENT_TYPES = ("drama", "ad", "branded_drama", "mood")

AI_BUZZWORD_RE = re.compile(
    r"(?:深度挖掘|深入剖析|错综复杂|赋能|重塑|帷幕(?:缓缓)?拉开|暗流涌动|命运的齿轮|悄然转动)"
    r"|\b(?:delve\s+into|intricate\s+tapestry|testament\s+to|unraveling\s+the\s+fabric)\b",
    re.I,
)

AI_FRAGMENT_RE = re.compile(
    r"(?:结果呢[？?]\s*一片混乱|答案是[？?]|后果呢[？?])",
    re.I,
)

CHICKEN_SOUP_RE = re.compile(
    r"(?:这(?:个故事)?告诉我们|归根结底|人生(?:就是|本就)如此|真正的(?:爱|强者|赢家|成长)|或许这就是命运)"
    r"|\b(?:in\s+the\s+end,?\s+(?:we\s+all\s+learn|true\s+strength|love\s+conquers))\b",
    re.I,
)

# 1.5 Empty cinematic rhetoric -> observable physical translation hints (v5.2)
EMPTY_RHETORIC_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"(?:更有)?电影感|大片质感|高级感"),
        "空间透视 + 实用光源光比 + 色彩层次 + 单一有动机运镜",
    ),
    (
        re.compile(r"(?:更有|更具|极具)张力|紧张刺激|气氛(?:特别|非常|很|十分|极其|格外)?压抑"),
        "信息差微动作 + 景别压缩 + 配乐静音留单一拟音",
    ),
    (
        re.compile(r"氛围感(?:拉满|十足)?|很有感觉|震撼人心"),
        "物理媒介（雨/雾/反光）+ 实用光源 + 环境底噪",
    ),
    (
        re.compile(r"情绪爆发|大惊失色"),
        "失控微动作 + 道具物理状态（如揉皱纸张/撞门框/僵直停顿）",
    ),
    (
        re.compile(r"自然过渡|丝滑转场"),
        "1–3s J/L-Cut 声桥 + 动作中段硬切",
    ),
)

UNFILMABLE_PSYCH_RE = re.compile(
    r"(?:内心(?:十分|非常|无比|一阵|深处)?(?:愤怒|震惊|痛苦|绝望|煎熬|崩溃|窃喜|暗爽|复杂|挣扎)"
    r"|心里(?:暗想|盘算着|明白|知道|想着|冷笑|一阵发凉)"
    r"|脑海中(?:浮现|闪过|盘算)|暗自下定决心|意识到自己)"
    r"|\b(?:feels?\s+deeply\s+(?:angry|betrayed|conflicted|shocked)|realizes?\s+in\s+(?:his|her|their)\s+heart)\b",
    re.I,
)

VILLAIN_BLEACH_RE = re.compile(
    r"(?:我错了[，,。！!]?\s*(?:请原谅|我忏悔|我不该|是我太贪心)|我不该这么做|我终于明白了爱的真谛)"
    r"|\b(?:I\s+was\s+wrong,?\s+please\s+forgive\s+me|I\s+shouldn'?t\s+have\s+done\s+this)\b",
    re.I,
)

DOCU_NARRATION_RE = re.compile(
    r"(?:据统计|数据显示|据报道|涉案金额高达|这场震惊|这一切(?:都)?要从|让我们(?:把时间拨回|回到)|在[^，。；\n]{2,14}的背景下|业内人士指出)"
    r"|\b(?:according\s+to\s+reports|little\s+did\s+(?:he|she|they)\s+know|in\s+a\s+world\s+where)\b",
    re.I,
)

EXPOSITION_DUMP_RE = re.compile(
    r"(?:正如你所知|你应该还记得[^，。；！？\n]{2,18}(?:之前|上次)|好在[^，。；！？\n]{2,18}(?:也全|全都|都已)(?:重置|更换|重配|换齐|处理完)了|前情提要|顺便交代一下)"
    r"|\b(?:as\s+you\s+(?:already\s+)?know)\b",
    re.I,
)

# 4.5 General spoken-dialogue naturalness & structural gates (zero title-specific nouns)
IN_SCENE_MONTH_RECAP_RE = re.compile(
    r"(?:^|[，。！？；])\s*(?:(?:[一二三四五六七八九十]|1[0-2]|[1-9])月|去年[一二三四五六七八九十\d]+月)"
    r"[^，。！？；你我他她咱那这的]{0,4}(?:合同|名单|代码|报告|面试|转账|签约|录像|邮件|文件|漏洞|事故|泄露|泄密|出事|带毒|被盗|篡改|动手)"
    r"|(?:前情提要|复盘一下|总结一下)"
)

BULLETIN_TELEGRAPH_RE = re.compile(
    r"(?:全员|全体|全面|全线|全网)(?:换|配|停|清|查|升|撤|封|重)[^，。！？；]{1,10}(?:配|换|装|查|锁|清|修|置)"
    r"|(?:^|[，。！？；])\s*[\u4e00-\u9fff]{2}(?:带毒|外泄|被盗|失守|归零|就绪|落网|收网|泄密|曝光|完毕)(?:[，。！？；]|$)"
)

SCENE_HEADING_RE = re.compile(
    r"^#{2,4}\s+.*(?:序幕|尾声|第[一二三四五六七八九十\d]+[场幕]|Scene\s+\d+|SC\s*\d+)",
    re.I,
)
TRANSITION_CARD_RE = re.compile(r"^#{2,4}\s*转场卡\s*[:：]?\s*(.+?)\s*$")
SLUGLINE_RE = re.compile(r"^(?:内景|外景|内外景|INT\.|EXT\.)(?:\s*[·•\-—:]|\s+).+$", re.I)
INLINE_CODE_RE = re.compile(r"`([^`\n]{2,48})`")
UI_ANCHOR_HINT_RE = re.compile(r"(?:[A-Z]{2,}|[_+]|(?:\.(?:zip|pdf|png|jpg|json|log|exe|sh))\b|通道|追踪|弹窗|通知|警报|状态|审批)")
NON_UI_CODE_RE = re.compile(r"^(?:\d{1,2}:\d{2}(?::\d{2})?|\d{4}-\d{2}-\d{2}(?:\s+\d{1,2}:\d{2})?|\$[\d.,]+[BMK]?)$", re.I)

SHOT_SIZE_RE = re.compile(
    r"(大远景|远景|全景|中全景|中景|中近景|近景|大特写|特写|过肩|插入镜|\b(?:EWS|ELS|WS|LS|MWS|MS|MCU|CU|ECU|OTS|INSERT)\b)",
    re.I,
)

CLIFFHANGER_RE = re.compile(
    r"(?:🎣|黑屏断切|黑屏|切黑|骤停|戛然而止|留扣|早切|\bButton\b|\bCliffhanger\b|SMASH\s+CUT\s+TO\s+BLACK)",
    re.I,
)

# Dialogue extraction: supports plain `角色名（提示）："台词"`, Markdown bullets/bold `- **角色名（提示）**：台词`, and Markdown tables
DIALOGUE_LINE_RE = re.compile(
    r"^\s*(?![#△♪📺🎣【\[])"
    r"(?:[-*+>]\s+)*"
    r"(?:\*\*|__)?"
    r"(?P<speaker>[\u4e00-\u9fffA-Za-z0-9_ ·]{1,16}?)"
    r"(?:\*\*|__)?"
    r"(?:\s*[（(](?P<tag>[^）)\n]{0,28})[）)])?"
    r"(?:\*\*|__)?"
    r"\s*[:：]\s*"
    r"(?P<utterance>.+?)\s*$"
)
TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-*:?\s*\|?\s*$")
QUOTED_TEXT_RE = re.compile(r'[“"「『](.+?)[”"」』]')
NARRATION_SPEAKER_RE = re.compile(
    r"(?:旁白|解说|画外|独白|narrator|voiceover|\bvo\b|_vo|\bos\b|_os)",
    re.I,
)
QUOTE_STRIP_RE = re.compile(r'^[“"「『]+|[”"」』]+$')
SENTENCE_SPLIT_RE = re.compile(r"[。！？!?；;\n]+")

META_PREFIXES = {
    "集号", "剧名", "主爽点", "上集钩子", "关键词", "场号", "地点", "人物", "时间",
    "音效", "配乐", "备注", "镜号", "时长", "画幅", "景别", "机位", "运镜",
    "画面", "动作", "构图", "灯光", "提示词", "角色", "台词", "对白", "场次",
    "主题", "前提", "结局", "转场", "衔接", "状态", "声音", "字幕",
    "体裁", "时间线", "时间线基准", "声线角色", "声线角色表", "格式", "风格",
    "duration", "aspect", "ratio", "aspect ratio", "scale", "camera", "prompt",
    "note", "sfx", "bgm", "shot", "scene", "id", "speaker", "text", "line",
    "refs", "start state", "end state", "transition", "edit", "drama", "sound_bed",
    "lighting_bible", "entity glossary", "dialogue", "utterance", "audio",
}


def _strip_md_inline(s: str) -> str:
    return re.sub(r"[*_`]+", "", s).strip()


def _parse_table_dialogue_row(
    line: str, table_spk_col: int | None, table_utt_col: int | None
) -> tuple[list[tuple[str, str, str]], int | None, int | None]:
    """Parse one Markdown table row into dialogue entries and updated column indices."""
    if TABLE_SEP_RE.match(line):
        return [], table_spk_col, table_utt_col
    cells_raw = [c.strip() for c in line.strip("|").split("|")]
    cells = [_strip_md_inline(c) for c in cells_raw]
    lowered = [c.lower() for c in cells]
    if any(c in {"角色", "speaker", "character", "人物", "说话人"} for c in lowered) and any(
        c in {"台词", "对白", "dialogue", "utterance", "line", "text", "内容"} for c in lowered
    ):
        spk_col = next(
            i for i, c in enumerate(lowered)
            if c in {"角色", "speaker", "character", "人物", "说话人"}
        )
        utt_col = next(
            i for i, c in enumerate(lowered)
            if c in {"台词", "对白", "dialogue", "utterance", "line", "text", "内容"}
        )
        return [], spk_col, utt_col

    embedded_hits: list[tuple[str, str, str]] = []
    for cell_r in cells_raw:
        for sub in re.split(r"<br\s*/?>", cell_r, flags=re.I):
            m_sub = DIALOGUE_LINE_RE.match(sub.strip())
            if not m_sub:
                continue
            sp_s = _strip_md_inline(m_sub.group("speaker"))
            tg_s = _strip_md_inline(m_sub.group("tag") or "")
            if not sp_s or sp_s.lower() in META_PREFIXES:
                continue
            ut_s = QUOTE_STRIP_RE.sub("", re.sub(r"[🎣📺].*$", "", m_sub.group("utterance").strip()).strip()).strip()
            ut_s = re.sub(r"[（(]\d+\s*字[）)]$", "", ut_s).strip()
            if ut_s:
                embedded_hits.append((sp_s, tg_s, QUOTE_STRIP_RE.sub("", ut_s).strip()))
    if embedded_hits:
        return embedded_hits, table_spk_col, table_utt_col

    if table_spk_col is not None and table_utt_col is not None:
        if max(table_spk_col, table_utt_col) < len(cells):
            raw_spk = cells[table_spk_col]
            utt_cell = cells[table_utt_col]
        else:
            return [], table_spk_col, table_utt_col
    elif len(cells) >= 2:
        utt_idx = next((i for i, c in enumerate(cells) if QUOTED_TEXT_RE.search(c)), None)
        if utt_idx is None or utt_idx == 0:
            return [], table_spk_col, table_utt_col
        raw_spk = cells[utt_idx - 1]
        if len(raw_spk) > 20 or re.match(r"^(?:\d+(?:\.\d+)?[-–~]?\d*(?:\.\d+)?s?|shot_?\d+)$", raw_spk, re.I):
            raw_spk = cells[utt_idx - 2] if utt_idx >= 2 else ""
        utt_cell = cells[utt_idx]
    else:
        return [], table_spk_col, table_utt_col

    if not raw_spk or not utt_cell or utt_cell in {"—", "-", "无", "None", "(none)"}:
        return [], table_spk_col, table_utt_col
    m_sp = re.match(r"^([\u4e00-\u9fffA-Za-z0-9_ ·]{1,16}?)(?:\s*[（(]([^）)]+)[）)])?$", raw_spk)
    if not m_sp:
        return [], table_spk_col, table_utt_col
    speaker = m_sp.group(1).strip()
    tag = (m_sp.group(2) or "").strip()
    if speaker.lower() in META_PREFIXES:
        return [], table_spk_col, table_utt_col
    utt = QUOTE_STRIP_RE.sub("", re.sub(r"[🎣📺].*$", "", utt_cell).strip()).strip()
    return ([(speaker, tag, utt)] if utt else []), table_spk_col, table_utt_col


def _extract_ui_popups(line: str) -> list[str]:
    hits: list[str] = []
    for m in INLINE_CODE_RE.finditer(line):
        tok = m.group(1).strip()
        if not tok or NON_UI_CODE_RE.match(tok):
            continue
        if UI_ANCHOR_HINT_RE.search(tok):
            hits.append(tok)
    return hits


def extract_scenes(text: str) -> list[dict]:
    """Segment a Markdown screenplay into dramatic scenes with actions, dialogue, and UI popups."""
    scenes: list[dict] = []
    cur: dict | None = None
    pending_transition = ""
    act_heading = ""
    table_spk_col: int | None = None
    table_utt_col: int | None = None

    def _start_scene(title: str, slugline: str = "") -> dict:
        nonlocal pending_transition
        sc = {
            "id": f"S{len(scenes) + 1}",
            "title": title.strip(),
            "slugline": slugline.strip(),
            "transition_before": pending_transition,
            "actions": [],
            "dialogue": [],
            "ui_popups": [],
            "in_scene_speakers": [],
            "in_scene_lines": 0,
        }
        pending_transition = ""
        scenes.append(sc)
        return sc

    def _append_dialogue(entries: list[tuple[str, str, str]]) -> None:
        nonlocal cur
        if not entries:
            return
        if cur is None:
            cur = _start_scene("(未分场)")
        for spk, tag, utt in entries:
            is_vo = bool(NARRATION_SPEAKER_RE.search(f"{spk} {tag}"))
            cur["dialogue"].append((spk, tag, utt, is_vo))
            if not is_vo:
                cur["in_scene_lines"] += 1
                if spk not in cur["in_scene_speakers"]:
                    cur["in_scene_speakers"].append(spk)

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            table_spk_col = None
            table_utt_col = None
            continue

        m_tr = TRANSITION_CARD_RE.match(line)
        if m_tr:
            pending_transition = _strip_md_inline(m_tr.group(1))
            table_spk_col = table_utt_col = None
            continue

        if SCENE_HEADING_RE.match(line):
            heading = _strip_md_inline(re.sub(r"^#+\s*", "", line))
            act_heading = heading
            if cur is None or cur["slugline"] or cur["actions"] or cur["dialogue"]:
                cur = _start_scene(heading)
            else:
                cur["title"] = heading
            table_spk_col = table_utt_col = None
            continue

        if SLUGLINE_RE.match(line):
            if cur is not None and not cur["slugline"] and not cur["actions"] and not cur["dialogue"]:
                cur["slugline"] = line
            else:
                title = f"{act_heading} · {line}" if act_heading and act_heading not in line else line
                cur = _start_scene(title, slugline=line)
            table_spk_col = table_utt_col = None
            continue

        if line == "---" or re.match(r"^#\s+", line):
            table_spk_col = table_utt_col = None
            continue

        if cur is None and line.startswith(">") and "|" in line and not line.lstrip("> ").startswith("|"):
            table_spk_col = table_utt_col = None
            continue

        if "|" in line and (line.startswith("|") or line.count("|") >= 2):
            row_entries, table_spk_col, table_utt_col = _parse_table_dialogue_row(
                line, table_spk_col, table_utt_col
            )
            _append_dialogue(row_entries)
            continue

        table_spk_col = table_utt_col = None

        m = DIALOGUE_LINE_RE.match(line)
        if m:
            speaker = _strip_md_inline(m.group("speaker"))
            tag = _strip_md_inline(m.group("tag") or "")
            if speaker and speaker.lower() not in META_PREFIXES:
                utt = QUOTE_STRIP_RE.sub("", m.group("utterance").strip())
                utt = re.sub(r"[🎣📺].*$", "", utt).strip()
                if utt:
                    _append_dialogue([(speaker, tag, utt)])
                    continue

        if line.startswith("△") or (cur is not None and not line.startswith(">") and not line.startswith("#")):
            if cur is None:
                cur = _start_scene("(未分场)")
            cur["actions"].append(line)
            cur["ui_popups"].extend(_extract_ui_popups(line))

    return [s for s in scenes if s["slugline"] or s["actions"] or s["dialogue"]]


def _extract_dialogue_entries(text: str) -> list[tuple[str, str, str]]:
    """Extract (speaker, stage_tag, utterance) triples from screenplay/Markdown text."""
    return [
        (spk, tag, utt)
        for sc in extract_scenes(text)
        for spk, tag, utt, _ in sc["dialogue"]
    ]


def extract_dialogue_lines(text: str) -> list[tuple[str, str]]:
    """Extract (speaker, utterance) pairs from screenplay/microdrama text."""
    return [(spk, utt) for spk, _, utt in _extract_dialogue_entries(text)]


def lint_script(text: str, *, mode: str = "generic", content_type: str | None = None) -> dict:
    """Return structured dict with errors, warnings, and metrics."""
    errors: list[str] = []
    warnings: list[str] = []

    if content_type is None:
        m_ct = re.search(r"(?m)^\s*#\s*content_type\s*[:：]\s*(\S+)\s*$", text, re.I)
        hdr_ct = m_ct.group(1).strip().lower() if m_ct else ""
        if hdr_ct in VALID_CONTENT_TYPES:
            eff_content_type = hdr_ct
        else:
            eff_content_type = mode if mode in VALID_CONTENT_TYPES else "drama"
    else:
        eff_content_type = content_type.strip().lower()
    if eff_content_type not in VALID_CONTENT_TYPES:
        eff_content_type = "drama"

    # Extract scenes early so dialogue vs non-dialogue checks stay cleanly separated
    scenes = extract_scenes(text)
    actions = "\n".join(line for scene in scenes for line in scene["actions"])
    entries = [
        (spk, tag, utt, is_vo)
        for sc in scenes
        for spk, tag, utt, is_vo in sc["dialogue"]
    ]
    dialogue_text_only = "\n".join(utt for _, _, utt, _ in entries)
    non_dialogue_lines: list[str] = []
    for raw_ln in text.splitlines():
        st = raw_ln.strip()
        if not st:
            continue
        m_d = DIALOGUE_LINE_RE.match(st)
        if m_d and _strip_md_inline(m_d.group("speaker")).lower() not in META_PREFIXES:
            continue
        non_dialogue_lines.append(st)
    non_dialogue_text = "\n".join(non_dialogue_lines)

    # 1. AI-ism blacklist
    hard_neg_hits: list[str] = []
    soft_dlg_hits: list[str] = []
    for m in AI_NEG_PARALLEL_RE.finditer(non_dialogue_text):
        hit = m.group(0)
        if not hit.startswith("不是"):
            hard_neg_hits.append(hit)
    for _, _, utt, is_vo in entries:
        for m in AI_NEG_PARALLEL_RE.finditer(utt):
            hit = m.group(0)
            if hit.startswith("不是"):
                continue
            if not is_vo and DIALOGUE_SOFT_PARALLEL_RE.fullmatch(hit):
                soft_dlg_hits.append(hit)
            else:
                hard_neg_hits.append(hit)
    advice = [m.group(0) for m in AI_NEG_PARALLEL_RE.finditer(actions)
              if m.group(0).startswith("不是")]
    if advice:
        warnings.append(f"动作行可改为正面描述：{advice[0]}")
    if hard_neg_hits:
        uniq = " / ".join(dict.fromkeys(hard_neg_hits[:4]))
        errors.append(
            f"命中 AI-ism 负向排比句式（`{uniq}`）—— 改写为具体动作或带潜台词的短对白"
        )
    if soft_dlg_hits:
        uniq = " / ".join(dict.fromkeys(soft_dlg_hits[:4]))
        warnings.append(
            f"对白命中「不仅是…更是」排比提示（`{uniq}`）—— 请确认符合角色口语，不机械阻断"
        )

    buzz_hits = [m.group(0) for m in AI_BUZZWORD_RE.finditer(text)]
    if buzz_hits:
        uniq = " / ".join(dict.fromkeys(buzz_hits[:5]))
        warnings.append(
            f"命中 AI-ism 咨询体/书面抽象词（`{uniq}`）—— 替换为摄影机可拍的物理细节"
        )

    frag_hits = [m.group(0) for m in AI_FRAGMENT_RE.finditer(text)]
    if frag_hits:
        warnings.append(
            f"命中 AI-ism 戏剧性残句（`{frag_hits[0]}`）—— 直接用画面结果展示，禁自问自答"
        )

    non_empty = [ln.strip() for ln in text.splitlines() if ln.strip()]
    tail_block = "\n".join(non_empty[-3:])
    m_soup = CHICKEN_SOUP_RE.search(tail_block)
    if m_soup:
        errors.append(
            f"结尾命中鸡汤式主题升华（`{m_soup.group(0)}`）—— 遵循晚进早出，切在冲突/反应瞬间"
        )

    # 1.5 Empty cinematic rhetoric with physical translation guidance (v5.2)
    rhetoric_hits: list[str] = []
    for pat, hint in EMPTY_RHETORIC_RULES:
        hits = [m.group(0) for m in pat.finditer(text)]
        if hits:
            rhetoric_hits.extend(hits)
            uniq = " / ".join(dict.fromkeys(hits[:3]))
            warnings.append(
                f"命中空洞修辞词（`{uniq}`）—— 必须翻译为可观测物理指令：{hint}"
            )

    # 2. Unfilmable internal psychology
    psych_hits = [m.group(0) for m in UNFILMABLE_PSYCH_RE.finditer(actions)]
    if psych_hits:
        uniq = " / ".join(dict.fromkeys(psych_hits[:4]))
        (warnings if all("心里明白" in hit for hit in psych_hits) else errors).append(
            f"动作描写命中不可拍心理活动（`{uniq}`）—— 改为摄影机可见的外显物理动作（如指节发白、停顿、避开视线）"
        )

    # 3. Villain RLHF bleaching warning
    m_bleach = VILLAIN_BLEACH_RE.search(text)
    if m_bleach:
        warnings.append(
            f"疑似反派 RLHF 道德漂白/突兀忏悔（`{m_bleach.group(0)}`）—— 核查是否符合人物工具理性，严禁无铺垫洗白"
        )

    # 3.5 Documentary narration & exposition-dump dialogue warning
    docu_hits = [m.group(0) for m in DOCU_NARRATION_RE.finditer(text)]
    if docu_hits:
        uniq = " / ".join(dict.fromkeys(docu_hits[:4]))
        warnings.append(
            f"命中第三人称纪录片/新闻解说腔（`{uniq}`）—— 剧情片改用角色第一人称事后自白（黑色电影独白）或戏内行动/潜台词呈现"
        )

    expo_hits = [m.group(0) for m in EXPOSITION_DUMP_RE.finditer(text)]
    if expo_hits:
        uniq = " / ".join(dict.fromkeys(expo_hits[:4]))
        warnings.append(
            f"命中报幕式案情摘要对白（`{uniq}`）—— 改为生活化电影口语与潜台词，禁让角色替旁白复述设定"
        )

    # 4. Scene structure, UI crutches, dialogue & narration ratio
    scene_count = len(scenes)
    interactive_scene_count = sum(
        1 for sc in scenes if sc["in_scene_lines"] >= 2 and len(sc["in_scene_speakers"]) >= 2
    )
    low_interaction_scenes = scene_count - interactive_scene_count
    ppt_scene_ratio = round(low_interaction_scenes / scene_count, 3) if scene_count else 0.0
    ui_popup_count = sum(len(sc["ui_popups"]) for sc in scenes)

    if mode == "drama" and eff_content_type == "drama" and scene_count >= 5 and ppt_scene_ratio >= 0.70:
        warnings.append(
            f"疑似 PPT 节点式碎片结构（{low_interaction_scenes}/{scene_count} 场缺少多回合对手戏）"
            "—— 合并过场为 3–5 场真正有冲突反转的戏剧场，禁止 1 镜 = 1 案情摘要"
        )
    if mode == "drama" and eff_content_type == "drama" and ui_popup_count > 5:
        warnings.append(
            f"过度依赖屏幕/文档 UI 标签推进剧情（检测到 {ui_popup_count} 处，建议 ≤5 处）"
            "—— 改用人物行动、道具状态与潜台词承载因果"
        )

    dlg_lines = [(spk, utt) for spk, _, utt, _ in entries]
    if len(dlg_lines) >= 8 and len({u.strip() for _,u in dlg_lines}) <= len(dlg_lines) // 3:
        warnings.append("重复对白占比较高，请盲读并确认每次重复是否带来新的选择或后果")
    total_cjk_dlg = sum(len(CJK_RE.findall(u)) for _, u in dlg_lines)
    narration_cjk_chars = sum(
        len(CJK_RE.findall(utt))
        for _, _, utt, is_vo in entries
        if is_vo
    )

    telegraph_hits: list[str] = []
    for _, _, utt, is_vo in entries:
        if not is_vo:
            for m_mr in IN_SCENE_MONTH_RECAP_RE.finditer(utt):
                telegraph_hits.append(m_mr.group(0).strip("，。！？； "))
        for m_bt in BULLETIN_TELEGRAPH_RE.finditer(utt):
            telegraph_hits.append(m_bt.group(0).strip("，。！？； "))

    if telegraph_hits:
        uniq = " / ".join(dict.fromkeys(telegraph_hits[:5]))
        warnings.append(
            f"命中压缩电报体/报月份案情摘要对白（`{uniq}`）—— 禁止生造缩略词或让角色替编剧复盘，改写为真人口语对话"
        )

    narration_ratio = round(narration_cjk_chars / total_cjk_dlg, 3) if total_cjk_dlg else 0.0
    if total_cjk_dlg >= 40 and narration_ratio > 0.50:
        if eff_content_type == "drama":
            errors.append(
                f"剧情片旁白/画外音占比过高（{narration_cjk_chars}/{total_cjk_dlg} = {narration_ratio:.0%} > 50%），"
                "退化为新闻解说稿 —— 压缩旁白，用戏内动作与对手戏承载信息"
            )
        elif eff_content_type == "branded_drama":
            warnings.append(
                f"品牌短剧旁白/画外音占比较高（{narration_cjk_chars}/{total_cjk_dlg} = {narration_ratio:.0%} > 50%）"
                "—— 建议压缩旁白，保留品牌与人物冲突对手戏"
            )

    long_sentences: list[tuple[str, int]] = []
    for _, utt in dlg_lines:
        for seg in SENTENCE_SPLIT_RE.split(utt):
            seg_cjk = len(CJK_RE.findall(seg))
            if seg_cjk > 15:
                long_sentences.append((seg.strip()[:24], seg_cjk))

    shot_sizes = sorted({m.group(1).upper() for m in SHOT_SIZE_RE.finditer(text)})
    has_cliffhanger = bool(CLIFFHANGER_RE.search("\n".join(non_empty[-6:])))

    if mode == "microdrama":
        if total_cjk_dlg > 320:
            warnings.append(
                f"竖屏单集有效中文对白 {total_cjk_dlg} 字（超出 200–300 字区间），易拖慢 60–90s 节奏 —— 压缩寒暄并用动作替代"
            )
        if len(long_sentences) >= 2 or any(n > 22 for _, n in long_sentences):
            sample = ", ".join(f"「{s}…」({n}字)" for s, n in long_sentences[:3])
            warnings.append(
                f"竖屏单句对白超 15 字上限（共 {len(long_sentences)} 句：{sample}）—— 拆短句增强口语刀感"
            )
        if len(shot_sizes) < 3:
            warnings.append(
                f"竖屏剧本景别标注不足 3 种（当前 {len(shot_sizes)} 种：{shot_sizes}）—— 补齐全景/中景/特写等节奏反差"
            )
        if not has_cliffhanger:
            warnings.append(
                "集尾未检测到强卡点/早切断切标记（如 🎣 / 黑屏断切 / Button）—— 核查是否出现软结局"
            )

    return {
        "mode": mode,
        "content_type": eff_content_type,
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "content_type": eff_content_type,
            "scene_count": scene_count,
            "interactive_scene_count": interactive_scene_count,
            "ppt_scene_ratio": ppt_scene_ratio,
            "ui_popup_count": ui_popup_count,
            "dialogue_lines": len(dlg_lines),
            "dialogue_cjk_chars": total_cjk_dlg,
            "narration_cjk_chars": narration_cjk_chars,
            "narration_ratio": narration_ratio,
            "empty_rhetoric_hits": len(rhetoric_hits),
            "telegraph_hits": len(telegraph_hits),
            "over_15_char_sentences": len(long_sentences),
            "shot_sizes_found": shot_sizes,
            "has_tail_cliffhanger": has_cliffhanger,
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="短剧/微短剧剧本确定性医生检查器")
    ap.add_argument("file", nargs="?", help="剧本文件路径；缺省读 stdin")
    ap.add_argument("--mode", choices=["generic", "drama", "microdrama", "ad", "branded_drama", "mood"], default="generic")
    ap.add_argument("--content-type", choices=list(VALID_CONTENT_TYPES), default=None)
    ap.add_argument("--strict", action="store_true", help="将 warning 也视为非零退出码")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if a.file:
        text = pathlib.Path(a.file).read_text(encoding="utf-8", errors="replace")
    elif not sys.stdin.isatty():
        text = sys.stdin.read()
    else:
        ap.print_help()
        return 1

    res = lint_script(text, mode=a.mode, content_type=a.content_type)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        for e in res["errors"]:
            print(f"[ERROR] {e}")
        for w in res["warnings"]:
            print(f"[WARN]  {w}")
        if not res["errors"] and not res["warnings"]:
            m = res["metrics"]
            print(
                f"script_lint 通过（mode={a.mode} | 对白 {m['dialogue_lines']} 行 / "
                f"{m['dialogue_cjk_chars']} 字 | 景别 {len(m['shot_sizes_found'])} 种）"
            )
    if res["errors"] or (a.strict and res["warnings"]):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
