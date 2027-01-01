#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""craft_lint.py — 跨模型共享导演工艺、AI 运动物理、Flow/Veo 安全词与防炸片确定性检查器（零依赖）。

供 `omni_check.py`、`h3_check.py`、`diagnose_prompt.py`、`pipeline.py` 复用，也可独立 CLI 运行：
  python3 scripts/craft_lint.py <prompt.txt> [--profile generic|omni|veo|h3] [--seconds 10] [--json]

覆盖两代实测高频翻车根因（v5.2 + v5.6 增量）：
  1. AI 运动物理禁区：第三人称背后追尾长距跟跑（3A 游戏跑图卡顿/滑步感）
  2. 武侠/动作舞蹈化：动作语境残留 spinning / twirling / dance / ballet 等软动词
  3. 写实实拍 VFX 污染：petals swirl / blossoms swirl / steel flashing / sparkles 等仙侠拖尾词
  4. 单条 ≤10s 切镜过密：≥4 切易沦为机械正反打（建议每 10s 戏剧单元 2–3 切）
  5. Flow/Omni 端专属雷区（profile="omni"）：9:16 黑边诱发词 + 含否定词在内的高危风控词
  6. 微表演过演放大词：特写/表演语境残留 furrowing hard / snap sharply / eyes widen / startled 等词诱发 AI 挤眉瞪眼
  7. 地面物件透视陷阱：地面物件 + 平视半身中景诱发凭空捏造齐腰台面
  8. 单镜无切镜时长膨胀：≥10s 且对白稀疏诱发后段僵停/幻觉
  9. 首帧模式（Frames/i2v）机位重定义冲突：已挂 start_frame 却在正文重写冲突静态景别（H3 Ref2VA 豁免）
 10. 过肩镜（OTS）前景倾听者五官污染：前景背影写了表情/眼神/眼镜导致角落扭出怪脸
 11. 静默镜嘴部误触与 Audio language 冲突：明确无台词镜留 Audio language 或写 mouth opens 诱发乱语/乱码字幕
 12. 对白句中省略号/句中句号断音断口型：单句台词中间的 ... / … / 句号会导致 Veo/Omni 半途断声
 13. 画面烧字泄漏词元（色温 4100K / Hex #RRGGBB / #FAB / 括号场景名）、隐式记忆词与机位 tripod 词坑
 14. 镜内时间码连续性与末拍 Hold/Settle 防尾帧乱演校验
 15. Veo 3.1 专属 profile（4/6/8s 离散时长、1080p/4K/Ingredients 锁 8s、≤3 参考图、跨门转场未描述目标空间）
"""
from __future__ import annotations
import argparse, json, pathlib, re, sys

_SCRIPTS_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)
import model_specs  # noqa: E402

NEG_CLAUSE_RE = re.compile(
    r"\b(?:no|zero|without|avoid|never|not|free\s+of)\b[\s:,]*(?:[\w'-]+(?:\s+[\w'-]+){0,4})"
    r"|(?:禁止|不要|不得|不出现|无|没有|零)[^，。；！？,.;!?\n]{0,30}",
    re.I,
)

# 1. Third-person rear-view chase-cam running over distance
REAR_CHASE_PATTERNS = [
    re.compile(
        r"\b(?:behind|trailing|following)\s+(?:[^.,\n]{0,70}?)"
        r"(?:shoulder|back|power\s+center|heroine|swordswoman|character|figure|runner)\b"
        r"[^.\n]{0,160}\b(?:surges?|runs?|running|rushes?|rushing|sprints?|sprinting|charges?|charging|chases?|chasing)\b"
        r"[^.\n]{0,100}\b(?:across|through|down|toward|into)\b",
        re.I,
    ),
    re.compile(
        r"\bover-the-shoulder\s+(?:rush|sprint|chase|run|running|tracking\s+surge)\b",
        re.I,
    ),
    re.compile(
        r"\b(?:camera|tracking\s+shot)\s+(?:surges?|chases?|follows?)\s+(?:from\s+)?behind\b"
        r"[^.\n]{0,120}\b(?:runs?|running|rushes?|rushing|sprints?|sprinting|across)\b",
        re.I,
    ),
]

# 2. Martial / combat context + dance-like soft verbs
COMBAT_CTX_RE = re.compile(
    r"\b(?:wuxia|sabers?|swords?|martial|duel|parry|blades?|combat|spar(?:ring)?)\b|武侠|双刀|拔剑|交锋|打斗|练刀",
    re.I,
)
DANCE_VERB_RE = re.compile(
    r"\b(?:spinning|twirling|pirouettes?|ballet|graceful\s+dance|danc(?:e|es|ing)\s+with)\b|旋转起舞|舞动双刀",
    re.I,
)

# 3. Grounded live-action context + unintended xianxia/CG VFX tokens
REALISM_CTX_RE = re.compile(
    r"\b(?:live-action|grounded|photorealistic)\b|实拍|写实",
    re.I,
)
VFX_POLLUTION_RE = re.compile(
    r"\b(?:petals?\s+swirl\w*|blossoms?\s+swirl\w*|falling\s+petals?|flower\s+particles?|"
    r"steel\s+flashing|glowing\s+(?:blade|sword|saber|trail)s?|energy\s+trails?|sparkles?)\b"
    r"|花瓣飞舞|刀光闪耀|发光拖尾",
    re.I,
)

# 4. In-unit cut count markers
CUT_MARKER_RE = re.compile(r"(?:\bCut\s+(\d+)\b|\[Shot\s+(\d+)\])", re.I)

# 5a. Flow/Omni 9:16 letterbox triggers
LETTERBOX_RE = re.compile(r"\b(?:35mm|film\s+grain|cinematic|anamorphic)\b", re.I)

# 5b. Flow safety traps (evaluated on RAW text where noted!)
NEG_BLOOD_GORE_RE = re.compile(r"\b(?:no|zero|without)\s+(?:blood|gore)\b", re.I)
RAW_VIOLENCE_RE = re.compile(r"\b(?:blood|gore|throat)\b", re.I)
KISS_RE = re.compile(r"\b(?:passionate\s+kiss|kiss\s+on\s+the\s+lips)\b", re.I)
BED_RE = re.compile(r"\bbed\b", re.I)
AGE_MINOR_RE = re.compile(r"\b1[0-9][- ]year[- ]old\b|\bgirl\b|少女", re.I)

# 6. Over-acting amplifier words in close-up / facial performance context
ACTING_CTX_RE = re.compile(
    r"\b(?:close-up|eyes|pupils|brow|jaw|lips|smile|expression|face|reaction)\b|特写|眼神|眉眼|微笑|表情",
    re.I,
)
OVERACTING_RE = re.compile(
    r"\b(?:furrowing\s+hard|snap(?:s|ping)?\s+sharply|eyes\s+widen(?:s|ing)?|"
    r"jaw\s+drops?|mouth\s+(?:hangs?|drops?)\s+open|startled|playful,?\s+teasing|"
    r"dramatically\s+(?:turns?|reacts?|gasps?|widens?)|gasps?\s+loudly)\b"
    r"|怒目圆睁|大惊失色|夸张皱眉",
    re.I,
)

# 7. Floor-object perspective trap (waist-up eye-level framing forcing AI to invent a counter/pedestal)
FLOOR_OBJ_RE = re.compile(
    r"\b(?:on\s+the\s+(?:elevator\s+|corridor\s+|hallway\s+)?floor|onto\s+the\s+(?:elevator\s+)?floor|"
    r"sets?\s+(?:the\s+)?(?:box|parcel|package|bag)\s+(?:down\s+)?on\s+the\s+(?:floor|ground)|"
    r"resting\s+on\s+the\s+(?:elevator\s+)?floor)\b|放(?:在|进)?(?:电梯)?地(?:板|面)上",
    re.I,
)
WAIST_MEDIUM_RE = re.compile(
    r"\b(?:eye-level\s+medium\s+(?:shot|close-up)|waist-up|chest-up|medium\s+shot\s+at\s+eye\s+level)\b|平视半身|半身中景",
    re.I,
)
GROUNDED_ANGLE_RE = re.compile(
    r"\b(?:high[- ]angle|overhead|full[- ]body|wide[- ]angle|wide\s+shot|low[- ]angle\s+floor|feet\s+and\s+shoes)\b|高俯角|俯拍|全身|广角|鞋履",
    re.I,
)

# 8. Single-shot duration bloat & dialogue extraction
DIALOGUE_TAG_RE = re.compile(r"<d>(?:\s*\[[^\]]+\]\s*)?(.*?)</d>", re.S)
DIALOGUE_QUOTE_RE = re.compile(r"(?:says|asks|whispers|shouts|replies|说|喊|问|低声道|低声说|轻声说)\s*[:：]?\s*[\"“「]([^\"”」]{2,})[\"”」]", re.I)
# Supports inline speaking verb anywhere in a line (e.g. `Duration: 6s. She says: Wait...`)
DIALOGUE_COLON_INLINE_RE = re.compile(
    r"(?:\b(?:says|asks|whispers|shouts|replies)\s*[:：]\s*|(?:低声说|低声道|轻声说|轻声道|开口说|说|问|喊)\s*[:：]\s*)([^\n]+)",
    re.I,
)
# Chinese speaker label at line start (`林岚：别走。`), excluding common metadata headers
_ZH_META_LABELS = frozenset({
    "时长", "画幅", "比例", "镜号", "镜头", "场景", "景别", "机位", "灯光", "光线",
    "风格", "音效", "声音", "配乐", "对白", "台词", "旁白", "备注", "说明", "负面",
    "起态", "终态", "衔接", "剪辑", "人物", "角色", "道具", "服装", "时间", "地点",
})
ZH_SPEAKER_LINE_RE = re.compile(r"(?:^|\n)\s*([\u4e00-\u9fff]{1,6})\s*[:：]\s*([^\n]+)")
DIALOGUE_TRAILING_META_RE = re.compile(
    r"\s*(?:\b(?:No\s+voice[- ]?over|No\s+VO|No\s+dialogue|No\s+subtitles|No\s+text|No\s+music|"
    r"Audio\s+language|Duration|Aspect\s+ratio|Camera|Lighting|Style|Shot\s+type|Mood)\b\s*[:=.]?.*)$",
    re.I,
)
STAGE_DIR_AFTER_PERIOD_RE = re.compile(
    r"([.!?])\s+(?:(?:She|He|They|The\s+(?:man|woman|camera|shot|frame|boy|girl))\s+"
    r"(?:folds?|turns?|looks?|walks?|steps?|sets?|puts?|picks?|nods?|sighs?|pauses?|smiles?|frowns?|leaves?|enters?|holds?|reaches?)\b.*)$"
)
ABBREV_RE = re.compile(
    r"\b(?:Mr|Mrs|Ms|Dr|Prof|Sr|Jr|St|Mt|vs|etc|e\.g|i\.e|a\.m|p\.m|U\.S|U\.K|No)\.",
    re.I,
)
CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")

# 9. First-frame (i2v / Frames) conflicting static framing re-declaration
START_FRAME_STATIC_RE = re.compile(
    r"(?:^|[.\n]\s*)(?:wide\s+establishing\s+shot|wide\s+shot|extreme\s+wide\s+shot|full\s+shot|"
    r"medium\s+shot|medium\s+close-?up|extreme\s+close-?up|close-?up|bird'?s[- ]eye\s+shot|top-?down\s+shot)\b",
    re.I,
)

# 10. OTS foreground listener face pollution (clause-aware, EN + ZH)
OTS_CTX_RE = re.compile(r"\b(?:over[- ]the[- ]shoulder|OTS)\b|过肩", re.I)
OTS_FG_ANCHOR_RE = re.compile(
    r"\b(?:frame\s+edge|foreground|soft\s+focus|edge\s+left|edge\s+right|back\s+of\s+(?:his|her|their|the)\s+(?:head|shoulders?))\b|前景|画边|后脑勺|背影",
    re.I,
)
OTS_BG_SWITCH_RE = re.compile(
    r"\b(?:in\s+focus|beyond\s+(?:him|her|them)|behind\s+(?:him|her|them)|across\s+from|facing\s+camera|in\s+the\s+background)\b|背景|焦点落在|对面|正对镜头",
    re.I,
)
OTS_FACE_CUE_RE = re.compile(
    r"\b(?:glasses|semi-rimless|stunned\s+expression|shocked\s+expression|gaze\s+fixed|eyes\s+fixed|"
    r"face\s+frozen|jaw\s+tight|frowning|smiling|expression)\b"
    r"|眼镜|半框眼镜|惊讶的表情|震惊的表情|表情|眼神|皱眉|微笑|瞳孔",
    re.I,
)

# 11. Silent clip speech/mouth trigger & Audio language directive conflict
AUDIO_LANG_RE = re.compile(r"\baudio\s+language\s*[:=]\s*([A-Za-z][A-Za-z \-/]*)", re.I)
# Note: `no voice-over` / `no vo` only forbids narration, NOT character dialogue!
SILENT_INTENT_RE = re.compile(
    r"\b(?:silent\s+(?:scene|shot|clip)|no\s+dialogue|no\s+speech|no\s+talking|wordless|"
    r"non[\s\-]?dialogue|ambient\s+(?:sound\s+|audio\s+)?only|"
    r"dialogue\s*[:=]\s*(?:none|n/a|null|silent|empty)\b)\b"
    r"|无对白|无台词|纯默片|静默镜头|对白\s*[:：]\s*无",
    re.I,
)
DIALOGUE_NONE_RE = re.compile(r"\bdialogue\s*[:=]\s*(?:none|n/a|null|silent|empty)\b|对白\s*[:：]\s*无", re.I)
DIALOGUE_PRESENT_RE = re.compile(
    r"<d>"
    r"|\b(?:dialogue\s*[:=]\s*(?!none\b|n/a\b|null\b|silent\b|empty\b)\S"
    r"|says?\s*[:=\"“]|asks?\s*[:=\"“]|whispers?\s*[:=\"“]|shouts?\s*[:=\"“]|replies?\s*[:=\"“]"
    r"|voice[\s\-]?over\s*[:=]\s*(?!none\b)\S|VO\s*[:=]\s*(?!none\b)\S|speaks?\s+in\b)"
    r"|(?:低声说|低声道|轻声说|轻声道|开口说|说|问|喊)\s*[:：\"“「]",
    re.I,
)
SILENT_MOUTH_TRIGGER_RE = re.compile(
    r"\b(?:mouth\s+opens?(?:\s+slightly)?|as\s+if\s+(?:about\s+)?to\s+speak|about\s+to\s+(?:speak|say)|"
    r"lips\s+part(?:s|ing)?\s+(?:as\s+if\s+)?to\s+speak)\b|欲言又止|张口欲言|嘴唇微张欲说",
    re.I,
)

# 13. Text-bleed tokens (Unicode-safe ASCII boundaries), implicit-memory backward refs, and camera tripod trap
COLOR_TEMP_RE = re.compile(r"(?<![A-Za-z0-9])([1-9]\d{2,4})\s?K(?![A-Za-z0-9])")
HEX_COLOR_RE = re.compile(
    r"(?<![A-Za-z0-9_#])#(?:[0-9A-Fa-f]{8}|[0-9A-Fa-f]{6}|(?=[0-9A-Fa-f]{3}(?![A-Za-z0-9_]))(?=[0-9]*[A-Fa-f])[0-9A-Fa-f]{3})(?![A-Za-z0-9_])"
)
BRACKET_SET_RE = re.compile(
    r"\((?:[A-Z][A-Za-z']*\s+){1,4}(?:Lane|Market|Street|Room|Interior|Exterior|House|Shop|Studio|Stall|Path|Hallway|Office)\)"
)
IMPLICIT_MEMORY_RE = re.compile(
    r"\b(?:the\s+same\s+(?:trader|vendor|man|woman|person|character|customer|prop|costume|vehicle|room|location)|"
    r"as\s+(?:before|established|previously|earlier)|"
    r"continuing\s+from\s+(?:before|the\s+previous|earlier)|"
    r"still\s+(?:wet|dirty|torn|bleeding|holding|wearing|soaked|muddy)|"
    r"same\s+as\s+(?:above|before|previous)|"
    r"previously\s+(?:seen|shown|established))\b",
    re.I,
)
SAME_SHOT_SPACE_RE = re.compile(
    r"\b(?:both|two|three|all|together|share|sharing|sit(?:s|ting)?|stand(?:s|ing)?)\b[^.\n]{0,40}\bin\s+the\s+same\s+(?:room|location|space)\b",
    re.I,
)
# Camera tripod usage only (excludes props like `picks up a tripod`, `carries a tripod`)
TRIPOD_CAMERA_RE = re.compile(
    r"\b(?:locked[\s\-_]*tripod|static\s+tripod|tripod[\s\-_]*(?:shot|mounted|mount|camera|lock(?:ed)?)|"
    r"(?:camera|shot|filmed|mounted)\s+on\s+(?:a\s+)?tripod)\b",
    re.I,
)
TRIPOD_PROP_RE = re.compile(
    r"\b(?:picks?\s+up|carries?|carrying|holds?|holding|folds?|sets?\s+down|packs?|grabs?|lifts?)\s+(?:a\s+|the\s+|his\s+|her\s+)?tripod\b",
    re.I,
)

# 14. In-shot beat timeline anchors & final-beat overload check
BEAT_ANCHOR_RE = re.compile(
    r"\[\s*(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)\s*s\s*\]"
    r"|(?:^|(?<=[\n\s.,;]))(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)\s*s(?=\s*[:：—\-]|\s)",
    re.I,
)
FINAL_HOLD_CUE_RE = re.compile(
    r"\b(?:hold\s+on|holds?\s+(?:still|steady|the\s+frame)|settle[sd]?|settling|remains?\s+still|freeze[sd]?|"
    r"pause[sd]?|linger[sd]?|resolve[sd]?|fade[sd]?\s+to\s+black|cut\s+to\s+black|reveals?|uncovers?)\b"
    r"|停顿|静止|定格|落定|停留|留白|切黑|显露|露出",
    re.I,
)
FINAL_NEW_ACTION_RE = re.compile(
    r"\b(?:and\s+then|runs?\s+(?:across|through|into)|chases?|fights?|opens?\s+the\s+door\s+and)\b"
    r"|跑进|冲向|追逐|打斗|打开门并|转身冲",
    re.I,
)

# 15. Veo-specific reference count & room-transition heuristics
VEO_REF_UNIFIED_RE = re.compile(
    r"\b(?:reference|ref)\s+image(?:\s*(\d+))?\b"
    r"|\bingredient\s*(\d+)?\b"
    r"|(?<![A-Za-z0-9_])@image(\d+)\b"
    r"|\[\s*ref\s*(\d*)\s*\]"
    r"|(?<!reference\s)(?<!ref\s)\bimage\s*(\d+)\s*[:=]",
    re.I,
)
ENV_TRANSITION_RE = re.compile(
    r"\b(?:walks?|steps?|moves?|enters?)\s+(?:through\s+(?:the\s+)?(?:door|doorway|archway|threshold|gate|corridor|hallway)|"
    r"into\s+(?:the\s+|a\s+|an\s+)?(?:next\s+room|another\s+room|adjacent\s+room|hallway|corridor|kitchen|office|bedroom|lobby|stairwell|elevator|room)|"
    r"out\s+of\s+(?:the\s+)?(?:room|door|doorway|hallway|building|elevator))"
    r"|\bopens?\s+(?:the\s+)?door\s+and\s+(?:enters?|steps?)\b",
    re.I,
)
VAGUE_DEST_RE = re.compile(
    r"\binto\s+the\s+(?:next|other|adjacent)\s+room\b",
    re.I,
)
DEST_ROOM_DESC_RE = re.compile(
    r"\b(?:into\s+(?:a|an|the)\s+(?!(?:next|other|adjacent)\s+room\b)(?:[\w-]+\s+){1,6}(?:room|kitchen|hallway|corridor|office|alley|street|lobby|courtyard|bedroom|studio|stairwell)|"
    r"extend\s+from\s+(?:the\s+)?(?:prior|previous)\s+clip)\b",
    re.I,
)


def strip_negations(text: str) -> str:
    """Remove explicit negative clauses so 'no dance / no floating petals' never false-triggers."""
    return NEG_CLAUSE_RE.sub(" ", text)


def count_in_unit_cuts(text: str) -> int:
    nums = []
    for m in CUT_MARKER_RE.finditer(text):
        n = m.group(1) or m.group(2)
        if n:
            nums.append(int(n))
    return max(nums) if nums else 0


def _clean_dialogue_snippet(raw: str) -> str:
    val = raw.strip()
    val = DIALOGUE_TRAILING_META_RE.sub("", val).strip()
    m_sd = STAGE_DIR_AFTER_PERIOD_RE.search(val)
    if m_sd:
        val = val[: m_sd.start() + 1].strip()
    return val


def _extract_dialogue_lines(text: str) -> list[str]:
    lines: list[str] = []
    for m in DIALOGUE_TAG_RE.finditer(text):
        val = m.group(1).strip()
        if val:
            lines.append(val)
    for m in DIALOGUE_QUOTE_RE.finditer(text):
        val = m.group(1).strip()
        if val:
            lines.append(val)
    for m in DIALOGUE_COLON_INLINE_RE.finditer(text):
        raw_match = m.group(1).strip()
        if raw_match.startswith("<d>"):
            continue
        val = _clean_dialogue_snippet(raw_match)
        if val and not val.lower().startswith("none"):
            lines.append(val)
    for m in ZH_SPEAKER_LINE_RE.finditer(text):
        speaker = m.group(1).strip()
        if speaker in _ZH_META_LABELS:
            continue
        val = _clean_dialogue_snippet(m.group(2))
        if val and val not in {"无", "None", "none"}:
            lines.append(val)
    return lines


def _strip_dialogue_for_visual_scan(text: str) -> str:
    """Remove spoken dialogue text so visual-only scans (e.g. 1000K money) don't false-trigger on speech."""
    out = DIALOGUE_TAG_RE.sub(" ", text)
    out = DIALOGUE_QUOTE_RE.sub(" ", out)
    out = DIALOGUE_COLON_INLINE_RE.sub(lambda m: m.group(0).replace(m.group(1), " "), out)
    return out


def _has_explicit_dialogue(text: str, structured_dialogue: list | None = None) -> bool:
    if structured_dialogue:
        for item in structured_dialogue:
            if isinstance(item, dict) and str(item.get("text") or "").strip():
                return True
            if isinstance(item, str) and item.strip():
                return True
    if DIALOGUE_PRESENT_RE.search(text):
        return True
    for m in ZH_SPEAKER_LINE_RE.finditer(text):
        speaker = m.group(1).strip()
        val = m.group(2).strip()
        if speaker not in _ZH_META_LABELS and val and val.lower() not in {"none", "无"}:
            return True
    return False


def _check_dialogue_punctuation(text: str) -> list[str]:
    warns: list[str] = []
    seen: set[str] = set()
    for line in _extract_dialogue_lines(text):
        if line in seen:
            continue
        seen.add(line)
        if "..." in line or "…" in line:
            warns.append(
                f"对白含句中省略号（`{line[:40]}`），Veo/Omni 易在省略号处直接掐断发声与口型"
                " —— 改用逗号衔接或拆成两句独立指派说话人的短句"
            )
            continue
        stripped = line.strip().strip('"\'“”「」')
        # Protect standard abbreviations (Dr. / Mr. / St. / U.S. / a.m.) before checking mid-sentence periods
        protected = ABBREV_RE.sub(lambda m: m.group(0)[:-1] + "_", stripped)
        if re.search(r"(?<![A-Z0-9])\.\s+[A-Za-z]|。[^\s\"”」]{2,}", protected):
            warns.append(
                f"单句对白内部含句中句号（`{stripped[:40]}`），Veo/Omni 易在首个句号后提前收声断口型"
                " —— 句内停顿改用逗号，或拆成两条独立指派说话人的台词行"
            )
    return warns


def _check_ots_foreground_face(pos: str) -> bool:
    """Detect OTS foreground listener face/glasses pollution while sparing in-focus background speakers."""
    if not OTS_CTX_RE.search(pos):
        return False
    sentences = [s.strip() for s in re.split(r"(?<=[.!?。！？])\s+|\n+", pos) if s.strip()]
    prev_was_fg = False
    for sent in sentences:
        has_fg = bool(OTS_FG_ANCHOR_RE.search(sent))
        if has_fg:
            # Inspect only the foreground portion (stop if sentence switches to in-focus background speaker)
            bg_m = OTS_BG_SWITCH_RE.search(sent)
            fg_part = sent[: bg_m.start()] if bg_m else sent
            if OTS_FACE_CUE_RE.search(fg_part):
                return True
            prev_was_fg = bg_m is None
            continue
        if prev_was_fg and not OTS_BG_SWITCH_RE.search(sent):
            if re.match(r"^(?:his|her|their|他|她)", sent, re.I) and OTS_FACE_CUE_RE.search(sent):
                return True
        prev_was_fg = False
    return False


def _infer_veo_text_ref_count(text: str) -> int:
    """Deduplicated text-based count of Veo reference image mentions (heuristic only)."""
    matches = list(VEO_REF_UNIFIED_RE.finditer(text))
    if not matches:
        return 0
    seen_ids: set[str] = set()
    anonymous_count = 0
    for m in matches:
        num = next((g for g in m.groups() if g), None)
        if num:
            seen_ids.add(num)
        else:
            anonymous_count += 1
    return len(seen_ids) + anonymous_count


def _check_beat_timeline(text: str, duration: float | None) -> tuple[list[str], list[str]]:
    errs: list[str] = []
    warns: list[str] = []
    anchors = list(BEAT_ANCHOR_RE.finditer(text))
    beats: list[tuple[float, float, str]] = []
    for idx, m in enumerate(anchors):
        s_raw = m.group(1) if m.group(1) is not None else m.group(3)
        e_raw = m.group(2) if m.group(2) is not None else m.group(4)
        s, e = float(s_raw), float(e_raw)
        if s > 60 or e > 60:
            continue
        desc_start = m.end()
        desc_end = anchors[idx + 1].start() if idx + 1 < len(anchors) else len(text)
        desc = text[desc_start:desc_end].lstrip(" :：—-").strip()
        # Keep only first line/clause if trailing unrelated paragraphs exist
        desc = desc.splitlines()[0].strip() if desc else ""
        beats.append((s, e, desc))

    if not beats:
        return errs, warns

    # Single-beat invalid intervals (e.g. [6-2s]) MUST also be caught
    for s, e, _ in beats:
        if e <= s:
            errs.append(f"镜内时间码区间非法（{s:g}-{e:g}s，结束须大于开始）")

    if len(beats) < 2:
        return errs, warns

    if beats[0][0] > 0.25:
        warns.append(f"镜内时间码起始于 {beats[0][0]:g}s（0–{beats[0][0]:g}s 存在首段空洞），模型易在开头自由发挥")

    for (s1, e1, _), (s2, e2, _) in zip(beats, beats[1:]):
        if s2 < s1:
            warns.append(f"镜内时间码乱序（{s1:g}-{e1:g}s 后出现 {s2:g}-{e2:g}s）")
        elif s2 > e1 + 1e-6:
            warns.append(f"镜内时间码存在空洞（{e1:g}s → {s2:g}s 未覆盖），模型易在空档自由发挥")
        elif s2 < e1 - 1e-6:
            warns.append(f"镜内时间码存在重叠（{s1:g}-{e1:g}s 与 {s2:g}-{e2:g}s）")

    last_s, last_e, last_desc = beats[-1]
    if duration is not None:
        if last_e > duration + 0.25:
            warns.append(f"镜内时间码末点 {last_e:g}s 超出声明时长 {duration:g}s")
        elif last_e < duration - 1.0:
            warns.append(f"镜内时间码仅覆盖至 {last_e:g}s，距声明时长 {duration:g}s 存在尾段留空")
    if (
        (last_e - last_s) <= 2.0
        and last_desc
        and FINAL_NEW_ACTION_RE.search(last_desc)
        and not FINAL_HOLD_CUE_RE.search(last_desc)
    ):
        warns.append(
            f"末拍（{last_s:g}-{last_e:g}s）开启复合新动作，AI 易因帧数耗尽定格或瞎编尾帧"
            " —— 末 1–2s 建议收束为停留/物理落定（hold / settles）或续接锚"
        )
    return errs, warns


def lint_craft(
    text: str,
    *,
    profile: str = "generic",
    duration: float | None = None,
    has_start_frame: bool = False,
    aspect_ratio: str | None = None,
    mode: str = "",
    resolution: str = "",
    ref_count: int | None = None,
    negative: list[str] | str | None = None,
    dialogue: list | None = None,
) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) for AI video craft, locomotion physics, and platform traps."""
    errors: list[str] = []
    warnings: list[str] = []
    pos = strip_negations(text)
    visual_text = _strip_dialogue_for_visual_scan(text)
    mode_low = (mode or "").strip().lower()

    # 1. Third-person rear-chase running (video-game stuttering locomotion)
    for rx in REAR_CHASE_PATTERNS:
        m = rx.search(pos)
        if m:
            snippet = m.group(0).strip().replace("\n", " ")[:70]
            warnings.append(
                f"命中「第三人称背后追尾跑图」机位（`{snippet}...`），AI 易出现 3D 游戏卡顿/滑步感"
                " —— 改用剪辑省略律：掐掉中间长跑，只拍 0.8–1.5s 斜向/横向擦镜起势 + 直接切入破障落点"
            )
            break

    # 2. Dance-ified martial arts verbs
    if COMBAT_CTX_RE.search(text):
        m = DANCE_VERB_RE.search(pos)
        if m:
            warnings.append(
                f"武侠/动作语境命中舞蹈化软动词（`{m.group(0)}`）"
                " —— 改写中国传统武术低重心实拍原语（deep low bow stance, torso torque, heavy chop, crisp dead-stop）"
            )

    # 3. Unintended xianxia / CG VFX triggers in grounded live-action
    if REALISM_CTX_RE.search(text):
        m = VFX_POLLUTION_RE.search(pos)
        if m:
            warnings.append(
                f"写实实拍语境命中仙侠/CG 特效诱发词（`{m.group(0)}`）"
                " —— 删去花瓣/闪耀/拖尾词，改用纯物理素钢反光与干冷实景"
            )

    # 4. Robotic ping-pong cut density inside <=10s unit
    cut_n = count_in_unit_cuts(text)
    if cut_n >= 4 and (duration is None or duration <= 10.5):
        warnings.append(
            f"单条 ≤10s 内编排 {cut_n} 个切镜（≥4 切）易沦为机械平视正反打（网剧味）"
            " —— 建议压至 2–3 个有叙事动机的电影切镜"
        )

    # 5. Flow / Omni specific profile checks
    if profile == "omni":
        is_vertical = ("9:16" in text) or ((aspect_ratio or "").strip() == "9:16")
        if is_vertical:
            m = LETTERBOX_RE.search(pos)
            if m:
                warnings.append(
                    f"Flow/Omni 竖屏 9:16 命中黑边诱发词（`{m.group(0)}`）"
                    " —— 移除并改用 `Full-frame 9:16 vertical grounded live-action ..., edge to edge, no bars, no border`"
                )
        if NEG_BLOOD_GORE_RE.search(text):
            warnings.append(
                "Flow 风控对负面词中的 `no blood / no gore` 同样触发拦截"
                " —— 彻底删去血腥词，用干净的物理布料与钢刃动作正面描写"
            )
        else:
            m = RAW_VIOLENCE_RE.search(text)
            if m:
                warnings.append(
                    f"命中 Flow 高危风控词（`{m.group(0)}`）"
                    " —— 武侠制敌改写 `blades locked at chest-to-chin height` 并删去血腥词"
                )
        if KISS_RE.search(text) and BED_RE.search(text):
            warnings.append(
                "命中 Flow 亲密戏高危组合（`kiss + bed`）"
                " —— 改用半透红纱剪影与红烛移焦留白（translucent crimson curtains + rack focus to candles）"
            )
        m = AGE_MINOR_RE.search(pos)
        if m:
            warnings.append(
                f"Flow 端人物附近出现易误杀词（`{m.group(0)}`）"
                " —— 需人工确认角色成年设定后再行提交（未成年角色易触发平台审核或强制静音）"
            )

    # 6. Over-acting amplifiers in close-up / facial performance context
    if ACTING_CTX_RE.search(text):
        hits = [m.group(0) for m in OVERACTING_RE.finditer(pos)]
        if hits:
            uniq = ", ".join(dict.fromkeys(hits))
            warnings.append(
                f"微表演/特写语境命中过演放大词（`{uniq}`），易诱发 AI 挤眉瞪眼与舞台剧浮夸反应"
                " —— 改用「90% 静止锚 + 单通道微动 + 克制表演锁」（face/shoulders still, lips staying closed, understated restrained acting）"
            )

    # 7. Floor-object perspective trap (waist-up eye-level framing without full-body/high-angle anchor)
    if FLOOR_OBJ_RE.search(pos) and WAIST_MEDIUM_RE.search(pos) and not GROUNDED_ANGLE_RE.search(pos):
        warnings.append(
            "命中「地面物件 + 平视半身中景」透视冲突，AI 极易凭空捏造齐腰金属台面/台阶"
            " —— 改用能交待连续平齐地面与人物完整下肢鞋履的高俯角/全身广角机位，并显式写 `flat continuous floor, no counter, no pedestal`"
        )

    # 8. Single-shot duration bloat (>=10s with <=1 shot and sparse dialogue risks late-clip hallucination)
    if duration is not None and duration >= 10.0 and cut_n <= 1:
        dlg_chunks = DIALOGUE_TAG_RE.findall(text) + DIALOGUE_QUOTE_RE.findall(text)
        dlg_text = " ".join(dlg_chunks)
        cjk_n = len(CJK_RE.findall(dlg_text))
        en_n = len(re.findall(r"[A-Za-z]+", dlg_text))
        if cjk_n < 18 and en_n < 25:
            warnings.append(
                f"单镜无切镜且对白稀疏却声明 {duration:.1f}s（≥10s），后半段极易触发 AI 僵停、道具瞬移或换脸幻觉"
                " —— 故事片单动作/反应/插入镜优先压至 3–6s（H3 贴 5–6s 下限）；8–12s 仅留给同场多拍调度或连贯对白"
            )

    # 9. First-frame (Frames/i2v) conflicting static framing re-declaration (H3 Ref2VA explicitly exempt)
    is_h3_mode = profile == "h3" or mode_low in {"ref2va", "ref2va_compact", "i2va", "fl2va", "l2va"}
    is_first_frame = has_start_frame or mode_low in {"frames", "i2v", "first-frame", "fl2v"}
    if is_first_frame and not is_h3_mode and cut_n < 2 and profile in {"omni", "veo", "generic"}:
        m_sf = START_FRAME_STATIC_RE.search(pos)
        if m_sf:
            warnings.append(
                f"首帧模式（start_frame/Frames）正文可能重复定义静态景别（`{m_sf.group(0).strip()}`），"
                "若与首帧构图不一致易引发跳切 —— 首帧模式下正文建议只写 t=0 之后的运动与变化，不重述静态机位"
            )

    # 10. OTS foreground listener face pollution
    if _check_ots_foreground_face(pos):
        warnings.append(
            "过肩镜（OTS）前景倾听者出现五官/表情/眼镜描写，视频模型易在画边拧出畸形第二张脸"
            " —— 前景人物仅写背面解剖（back of head, back of shoulders, collar seen from behind, facing away from camera）"
        )

    # 11. Silent clip speech/mouth trigger & Audio language directive conflict (Omni / Veo only)
    has_dialogue = _has_explicit_dialogue(text, dialogue)
    silent_intent = bool(SILENT_INTENT_RE.search(text))
    if profile in {"omni", "veo"}:
        lang_m = AUDIO_LANG_RE.search(text)
        if lang_m:
            if silent_intent and not has_dialogue:
                errors.append(
                    f"静默/无对白镜头设置了 `Audio language: {lang_m.group(1).strip()}` —— 会强迫 Veo/Omni 凭空生成语音，请删掉该行并写 `No dialogue, ambient sound only`"
                )
            elif not has_dialogue:
                warnings.append(
                    f"未识别到明确对白但设置了 `Audio language: {lang_m.group(1).strip()}` —— 若本镜为静默镜请删除该行并写 `No dialogue, ambient sound only`"
                )
        if silent_intent and not has_dialogue and SILENT_MOUTH_TRIGGER_RE.search(pos):
            warnings.append(
                "静默/无对白镜头出现嘴部开启或欲言又止描写（如 `mouth opens / as if to speak`），"
                "极易诱发 Veo/Omni 脑补对白并烧录乱码字幕 —— 静默情绪仅用眼/眉/下颌表达，并保持嘴部闭合"
            )
        if profile == "veo" and not has_dialogue and not silent_intent:
            warnings.append(
                "Veo 3.1 无对白镜头未显式声明静默指令 —— Veo 默认会自行生成英文对白，请补充 `No dialogue, ambient sound and SFX only.`"
            )

    # 12. Dialogue mid-line ellipsis / mid-sentence period lip-sync break (Omni / Veo only)
    if profile in {"omni", "veo"}:
        warnings.extend(_check_dialogue_punctuation(text))

    # 13. Text-bleed tokens (4100K / #RRGGBB / #FAB / bracketed set names), implicit-memory refs & camera tripod trap
    if profile in {"omni", "veo"}:
        for m_kt in COLOR_TEMP_RE.finditer(visual_text):
            k_val = int(m_kt.group(1))
            if 1500 <= k_val <= 20000:
                errors.append(
                    f"视频 Prompt 正文残留色温数值（`{m_kt.group(0)}`），实测易被烧录为画面文字 —— 请翻译为自然光色描述（如 warm tungsten / cool fluorescent）"
                )
                break
        m_hex = HEX_COLOR_RE.search(visual_text)
        if m_hex:
            errors.append(
                f"视频 Prompt 正文残留 Hex 色号（`{m_hex.group(0)}`），易被渲染为画面字符 —— Hex 仅用于 Stage 3 静态生图，视频正文改用自然色名"
            )
        m_bs = BRACKET_SET_RE.search(visual_text)
        if m_bs:
            warnings.append(
                f"正文含括号场景标签（`{m_bs.group(0)}`），易被视频模型误绘为画面角标字幕 —— 请去括号改为自然句子"
            )
        if TRIPOD_CAMERA_RE.search(pos) and not TRIPOD_PROP_RE.search(pos):
            m_tp = TRIPOD_CAMERA_RE.search(pos)
            assert m_tp is not None
            warnings.append(
                f"命中 `{m_tp.group(0)}` 词坑 —— Veo/Omni 常误解为允许移动或直接在画面里画出三脚架，请改写 `static shot, camera completely still`"
            )

    m_mem = IMPLICIT_MEMORY_RE.search(pos)
    if m_mem:
        # Exclude same-shot multi-subject spatial phrasing (`Both brothers sit in the same room.`)
        if not (m_mem.group(0).lower().startswith("the same room") and SAME_SHOT_SPACE_RE.search(pos)):
            warnings.append(
                f"命中跨镜隐式记忆词（`{m_mem.group(0)}`）—— 独立视频生成无跨镜记忆，请直接写出当前可见的完整状态（如 wet dark coat / torn left sleeve）"
            )

    # 14. In-shot beat timeline contiguity & final-beat hold/settle check
    tl_err, tl_warn = _check_beat_timeline(text, duration)
    errors.extend(tl_err)
    warnings.extend(tl_warn)

    # 15. Veo 3.1 profile specifics (discrete 4/6/8s, 8s lock, <=3 refs, destination room on transition)
    if profile == "veo":
        v_err, v_warn = model_specs.validate_shot_spec(
            "veo",
            duration=duration,
            aspect_ratio=aspect_ratio,
            mode=mode,
            resolution=resolution,
            ref_count=ref_count,
        )
        errors.extend(v_err)
        warnings.extend(v_warn)
        # When structural ref_count is not provided, text inference only emits WARN (never hard ERROR)
        if ref_count is None:
            inferred_refs = _infer_veo_text_ref_count(text)
            max_veo_refs = int(model_specs.MODELS["veo"]["max_image_refs"] or 3)
            if inferred_refs > max_veo_refs:
                warnings.append(
                    f"Veo 3.1 GA 正文疑似提及 {inferred_refs} 张参考图（Ingredients 上限 {max_veo_refs} 张，文本推断）—— 请以 manifest.refs 结构化槽位核实，超出部分会被静默忽略"
                )
        if ENV_TRANSITION_RE.search(pos) and (VAGUE_DEST_RE.search(pos) or not DEST_ROOM_DESC_RE.search(pos)):
            warnings.append(
                "Veo 镜内出现穿门/跨空间移动但未明确描述目标房间特征 —— 模型会自行猜错下一个房间，请显式写清目标空间陈设或改用 `Extend from prior clip.`"
            )

    if negative is not None:
        warnings.extend(model_specs.lint_negative_polarity(negative, profile))

    return errors, warnings


def main() -> int:
    ap = argparse.ArgumentParser(description="跨模型 AI 视频工艺、运动物理与 Flow/Veo 防炸片自检")
    ap.add_argument("file", nargs="?", help="prompt 文件；缺省读 stdin")
    ap.add_argument("--profile", choices=["generic", "omni", "veo", "h3"], default="generic")
    ap.add_argument("--seconds", type=float, default=None)
    ap.add_argument("--has-start-frame", action="store_true", help="声明本镜使用 start_frame / Frames 模式")
    ap.add_argument("--aspect-ratio", default=None)
    ap.add_argument("--mode", default="")
    ap.add_argument("--resolution", default="")
    ap.add_argument("--ref-count", type=int, default=None)
    ap.add_argument("--negative", default=None, help="逗号分隔的独立 negativePrompt 字段内容（校验极性）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.file:
        text = pathlib.Path(a.file).read_text(encoding="utf-8", errors="replace")
    elif not sys.stdin.isatty():
        text = sys.stdin.read()
    else:
        ap.print_help()
        return 1
    errs, warns = lint_craft(
        text,
        profile=a.profile,
        duration=a.seconds,
        has_start_frame=a.has_start_frame,
        aspect_ratio=a.aspect_ratio,
        mode=a.mode,
        resolution=a.resolution,
        ref_count=a.ref_count,
        negative=a.negative,
    )
    if a.json:
        print(json.dumps({"errors": errs, "warnings": warns}, ensure_ascii=False, indent=2))
    else:
        for e in errs:
            print(f"[ERROR] {e}")
        for w in warns:
            print(f"[WARN]  {w}")
        if not errs and not warns:
            print("craft_lint 通过（0 error / 0 warn）")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
