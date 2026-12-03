#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""craft_lint.py — 跨模型共享导演工艺、AI 运动物理与 Flow 安全词确定性检查器（零依赖）。

供 `omni_check.py`、`h3_check.py`、`diagnose_prompt.py` 复用，也可独立 CLI 运行：
  python3 scripts/craft_lint.py <prompt.txt> [--profile generic|omni] [--seconds 10] [--json]

覆盖六类实测高频翻车根因（2026-12 实片复盘沉淀）：
  1. AI 运动物理禁区：第三人称背后追尾长距跟跑（3A 游戏跑图卡顿/滑步感）
  2. 武侠/动作舞蹈化：动作语境残留 spinning / twirling / dance / ballet 等软动词
  3. 写实实拍 VFX 污染：petals swirl / blossoms swirl / steel flashing / sparkles 等仙侠拖尾词
  4. 单条 ≤10s 切镜过密：≥4 切易沦为机械正反打（建议每 10s 戏剧单元 2–3 切）
  5. Flow/Omni 端专属雷区（profile="omni"）：9:16 黑边诱发词 + 含否定词在内的高危风控词
  6. 微表演过演放大词：特写/表演语境残留 furrowing hard / snap sharply / eyes widen / startled 等词诱发 AI 挤眉瞪眼
"""
from __future__ import annotations
import argparse, json, pathlib, re, sys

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

# 6. Over-acting amplifier words in close-up / facial micro-acting context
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

# 8. Single-shot duration bloat check (dialogue estimation)
DIALOGUE_TAG_RE = re.compile(r"<d>(?:\s*\[[^\]]+\]\s*)?(.*?)</d>", re.S)
DIALOGUE_QUOTE_RE = re.compile(r"(?:says|asks|whispers|shouts|replies|说|喊|问)\s*[:：]?\s*[\"“「]([^\"”」]{2,})[\"”」]", re.I)
CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")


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


def lint_craft(
    text: str,
    *,
    profile: str = "generic",
    duration: float | None = None,
) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) for AI video craft, locomotion physics, and platform traps."""
    errors: list[str] = []
    warnings: list[str] = []
    pos = strip_negations(text)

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
        if "9:16" in text:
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
                " —— 改写 `adult East Asian ...` 避免触发未成年人/名人策略拦截"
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

    return errors, warnings


def main() -> int:
    ap = argparse.ArgumentParser(description="跨模型 AI 视频工艺、运动物理与 Flow 安全词自检")
    ap.add_argument("file", nargs="?", help="prompt 文件；缺省读 stdin")
    ap.add_argument("--profile", choices=["generic", "omni"], default="generic")
    ap.add_argument("--seconds", type=float, default=None)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.file:
        text = pathlib.Path(a.file).read_text(encoding="utf-8", errors="replace")
    elif not sys.stdin.isatty():
        text = sys.stdin.read()
    else:
        ap.print_help()
        return 1
    errs, warns = lint_craft(text, profile=a.profile, duration=a.seconds)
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
