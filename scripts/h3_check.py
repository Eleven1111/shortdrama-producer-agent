#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""h3_check.py — MiniMax H3 方言交付前的确定性自检（零依赖）。

把 `references/model-adaptation.md` §8.1–§8.4 的检查项落成机器判据。工艺层（运动配方 / 表演时序 /
光影语法）不在这里查 —— 这里只查**方言**：MiniMax H3（Base 与 Ref2VA）独有的规矩。

用法：
  python3 h3_check.py <文件>                       # 自动识别 Ref2VA / Base / 紧凑 Ref2VA
  python3 h3_check.py <文件> --mode ref2va         # 强制按官方六段 Ref2VA 校验
  python3 h3_check.py <文件> --mode fl2va -s 10    # 强制按 FL2VA + 10s 校验
  python3 h3_check.py <文件> --json
  cat prompt.txt | python3 h3_check.py

分条方式：文件里出现 `# shot N` / `===== SHOT N` / 单独一行 `---` 即视为新的一条 prompt；
都没有就把整份文件当一条。退出码：0 = 通过；1 = 有 error。

判据来源（对应 §8.4）：
  [E] 焦距/角度/光圈数值未删            —— 能力轴 8：多模型不认 mm / ° / f/N
  [E] 正文非英文（<d> 外大量 CJK 文本） —— H3 要求英文正文，仅对白/画面文字保留原语言
  [E] 对白缺少 <d>[Language] ...</d>    —— 或缺少说话人 ID (S1)
  [E] 旁白缺少闭嘴锁                    —— 须写 says in an off-screen voiceover + lips remain closed
  [E] [Shot 1] 带时间戳 / [Shot 2+] 缺时间戳或未递增 / 越界
  [E] 结构缺段或顺序错误                —— Ref2VA 六段 / Base 三段 / I2VA·FL2VA·L2VA 首行对齐句
  [E] 显式声明时长超出 5-15s            —— H3 单次原生区间 5-15s
  [W] 对白超预算（>~4-5 字/秒）         —— 过长易导致句尾糊或截断
  [W] Ref2VA 词数过短(<120)或过长(>700) —— 甜点 300-500 英文词
  [W] 缺纯净画面正向锁 / 残留 Negative prompt 块 / 残留 hard cut
"""
from __future__ import annotations
import argparse, json, pathlib, re, sys

_SCRIPTS_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)
import craft_lint  # noqa: E402
import model_specs  # noqa: E402

SPLIT = re.compile(r"^(?:#\s*shot\b.*|={3,}\s*SHOT\b.*|-{3,})\s*$", re.I | re.M)

NUMERIC_OPTICS = [
    (
        re.compile(r"\b\d+(?:\.\d+)?\s?mm\b(?!\s+(?:cel[- ]?)?(?:film|celluloid|stock|print|imax)\b)", re.I),
        "焦距数值（mm）",
    ),
    (re.compile(r"\d+(?:\.\d+)?\s?°"), "角度数值（°）"),
    (re.compile(r"\bf/\d(?:\.\d+)?\b", re.I), "光圈数值（f/N）"),
]

REF2VA_SECTIONS = [
    "subject_definitions",
    "summary",
    "retention_analysis",
    "detailed_description",
    "overall_soundscape",
    "non_diegetic_music",
]
BASE_SECTIONS = [
    "integrated_multimodal_description",
    "overall_soundscape",
    "non_diegetic_music",
]

TASK_PREFIX = re.compile(
    r"\[(?:reference generation|keyframe completion|video editing|"
    r"video continuation|audio reuse|audio reference)"
    r"(?:\s*\+\s*(?:reference generation|keyframe completion|video editing|"
    r"video continuation|audio reuse|audio reference))*\]",
    re.I,
)
RETENTION_MARKERS = re.compile(
    r"\b(?:fully_preserved|partially_preserved|attribute_transfer|"
    r"weak_reference|fully_copy|partially_copy|reference)\b"
)

D_BLOCK = re.compile(r"<d>(.*?)</d>", re.S)
D_LANG = re.compile(r"^\s*\[([A-Za-z][A-Za-z0-9 _-]{1,24})\]\s*(.+)$", re.S)
SPEAKER_ID = re.compile(r"\(S\d+(?:\s*,\s*S\d+)*\)")
QUOTED_DIALOGUE = re.compile(
    r"\b(?:says|asks|whispers|shouts|replies|greets\s+\w+)\s*[:,-]?\s*[\"“][^\"”]{2,}[\"”]",
    re.I,
)
VOICEOVER_MENTION = re.compile(r"\bvoice[- ]?over\b|off-screen voice", re.I)
VOICEOVER_EXACT = re.compile(r"says in an off-screen voiceover", re.I)
LIPS_CLOSED = re.compile(r"lips\s+remain\s+(?:completely\s+)?closed", re.I)

SHOT_TAG = re.compile(r"\[Shot\s+(\d+)\]([^\n\[]*)", re.I)
SHOT_TIME = re.compile(r"\bAt\s+(\d{2}):(\d{2})\.(\d{3})\b")
DURATION_DECL = re.compile(r"\bduration\s*:\s*(\d+(?:\.\d+)?)\s*s(?:ec(?:ond)?s?)?\b", re.I)
HARD_CUT = re.compile(r"\bhard cut\b", re.I)
NEG_BLOCK = re.compile(r"^\s*negative\s+prompt\s*:", re.I | re.M)
CLEAN_FRAME = re.compile(
    r"no\s+(?:on-screen\s+)?text|no\s+subtitles|no\s+captions|no\s+watermark|clean\s+frame",
    re.I,
)
CJK_CHAR = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")
ENG_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")

I2VA_HEAD = re.compile(r"at\s+0\.00\s+seconds\s+into\s+the\s+target\s+video.*<Picture\s+1>", re.I)
FL2VA_HEAD = re.compile(
    r"Picture\s+1.*0\.00-second\s+mark.*Picture\s+2.*(\d+\.\d{2})-second\s+mark", re.I
)
L2VA_HEAD = re.compile(r"<Picture\s+1>.*(\d+\.\d{2})-second\s+mark", re.I)


def split_prompts(text: str) -> list[str]:
    parts = [p.strip() for p in SPLIT.split(text)]
    parts = [p for p in parts if p and len(p) > 40]
    return parts or ([text.strip()] if text.strip() else [])


def detect_mode(text: str, forced: str) -> str:
    if forced != "auto":
        return forced
    if re.search(r"(?m)^\s*(?:subject_definitions|retention_analysis|detailed_description)\s*:", text):
        return "ref2va"
    if re.search(r"(?m)^\s*integrated_multimodal_description\s*:", text):
        if FL2VA_HEAD.search(text):
            return "fl2va"
        if I2VA_HEAD.search(text):
            return "i2va"
        if L2VA_HEAD.search(text):
            return "l2va"
        return "base"
    if re.search(r"<(?:Subject|Picture|Video|Audio)\s+\d+>", text):
        return "ref2va_compact"
    return "base"


def check_sections(text: str, expected: list[str], mode_label: str, err: list[str], ok: list[str]) -> None:
    positions = []
    missing = []
    for name in expected:
        m = re.search(rf"(?m)^\s*{re.escape(name)}\s*:", text)
        if not m:
            missing.append(name)
        else:
            positions.append((m.start(), name))
    if missing:
        err.append(f"{mode_label} 缺少必填字段：{', '.join(missing)}")
    else:
        ordered = [name for _, name in sorted(positions)]
        if ordered != expected:
            err.append(f"{mode_label} 字段顺序不符（应为 {' → '.join(expected)}）")
        else:
            ok.append(f"{mode_label} 字段齐全且顺序正确")


def check_dialogue(text: str, seconds: float | None, err: list[str], warn: list[str], ok: list[str]) -> None:
    blocks = D_BLOCK.findall(text)
    if blocks:
        if not SPEAKER_ID.search(text):
            err.append("使用了 <d>...</d> 对白但缺少说话人 ID（如 `(S1)`）")
        total_cjk = 0
        total_en = 0
        for raw in blocks:
            m = D_LANG.match(raw)
            if not m:
                err.append(f"<d> 标签缺少 `[Language]` 前缀：`{raw.strip()[:36]}` —— 应为 `<d>[Chinese] ...</d>`")
                continue
            spoken = m.group(2).strip()
            if (spoken.startswith('"') and spoken.endswith('"')) or (spoken.startswith("“") and spoken.endswith("”")):
                warn.append("<d> 对白内带多余引号 —— H3 不需要对白引号")
            cjk = len(CJK_CHAR.findall(spoken))
            total_cjk += cjk
            if cjk == 0:
                total_en += len(ENG_WORD.findall(spoken))
        budget_s = seconds if seconds is not None else 15.0
        if total_cjk > budget_s * 5.2:
            warn.append(f"对白共 {total_cjk} 个中日韩字符，超过 {budget_s:.0f}s 推荐上限（~4–5 字/秒），句尾易糊或截断")
        elif total_en > budget_s * 3.5:
            warn.append(f"英文对白共 {total_en} 词，超过 {budget_s:.0f}s 推荐语速，句尾易糊或截断")
        else:
            ok.append(f"对白标签与语速预算正常（{len(blocks)} 段）")
    elif QUOTED_DIALOGUE.search(text):
        m = QUOTED_DIALOGUE.search(text)
        err.append(f"检测到未转换的引号对白（`{m.group(0)[:40]}`）—— H3 须改写为 `(S1) says: <d>[Language] 原文</d>`")

    if VOICEOVER_MENTION.search(text):
        if not VOICEOVER_EXACT.search(text) or not LIPS_CLOSED.search(text):
            err.append("旁白未按规范写齐：`says in an off-screen voiceover` + `while his/her lips remain completely closed`")
        else:
            ok.append("旁白闭嘴锁规范")


def check_shots(text: str, seconds: float | None, err: list[str], warn: list[str], ok: list[str]) -> None:
    shots = list(SHOT_TAG.finditer(text))
    if not shots:
        return
    prev_t = -1.0
    had_err = False
    for m in shots:
        num = int(m.group(1))
        tail = m.group(2)
        tm = SHOT_TIME.search(tail[:80])
        if num == 1:
            if tm:
                err.append("[Shot 1] 不应写时间戳 —— 仅后续切镜 [Shot 2+] 写 `At MM:SS.mmm`")
                had_err = True
        else:
            if not tm:
                err.append(f"[Shot {num}] 缺少切镜时间戳（格式：`[Shot {num}] At MM:SS.mmm, the camera cuts to...`）")
                had_err = True
            else:
                t = int(tm.group(1)) * 60 + int(tm.group(2)) + int(tm.group(3)) / 1000.0
                if t <= prev_t:
                    err.append(f"[Shot {num}] 时间戳 {t:.3f}s 未严格递增（上一镜 {prev_t:.3f}s）")
                    had_err = True
                if seconds is not None and t >= seconds:
                    err.append(f"[Shot {num}] 切镜时间 {t:.3f}s ≥ 总时长 {seconds:.2f}s")
                    had_err = True
                prev_t = t
    if not had_err:
        ok.append(f"镜头标签与切镜时间戳合法（{len(shots)} 镜）")


def check_one(text: str, forced_mode: str = "auto", seconds: float | None = None, *, run_craft: bool = True):
    err, warn, ok = [], [], []
    mode = detect_mode(text, forced_mode)

    # 1. Optical numeric ban (Axis 8)
    optics_bad = False
    for rx, label in NUMERIC_OPTICS:
        m = rx.search(text)
        if m:
            err.append(f"{label}未删：`{m.group(0)}` —— 跨模型红线，改写为景别/景深效果")
            optics_bad = True
    if not optics_bad:
        ok.append("参数数值已清")

    # 2. English body check (excluding <d>...</d> and quoted in-frame text)
    stripped = D_BLOCK.sub(" ", text)
    stripped = re.sub(r"[\"“][^\"”]{1,40}[\"”]", " ", stripped)
    cjk_outside = CJK_CHAR.findall(stripped)
    if len(cjk_outside) >= 8:
        err.append(f"<d> 标签外检测到 {len(cjk_outside)} 个中日韩字符 —— H3 要求英文正文，仅对白/歌词进 `<d>[Language] ...</d>`")
    else:
        ok.append("正文英文规范")

    # 3. Mode structure checks
    if mode == "ref2va":
        check_sections(text, REF2VA_SECTIONS, "Ref2VA", err, ok)
        if not TASK_PREFIX.search(text):
            warn.append("`summary` 缺少官方任务类型前缀（如 `[reference generation]` / `[keyframe completion]`）")
        if not RETENTION_MARKERS.search(text):
            warn.append("`retention_analysis` 缺少官方保留级别词（`fully_preserved` / `partially_preserved` / `reference` 等）")
    elif mode == "ref2va_compact":
        warn.append("当前为单段紧凑 Ref2VA（简单单镜 ComfyUI 可用；多镜/多资产建议改用官方六段结构）")
    else:
        check_sections(text, BASE_SECTIONS, mode.upper(), err, ok)
        first_line = text.splitlines()[0] if text.splitlines() else ""
        if mode == "i2va" and not I2VA_HEAD.search(first_line):
            err.append("I2VA 首行缺少官方帧对齐句：`For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.`")
        elif mode == "fl2va" and not FL2VA_HEAD.search(first_line):
            err.append("FL2VA 首行缺少官方首尾帧对齐句（须含 `Picture 1 ... 0.00-second mark` 与 `Picture 2 ... S.SS-second mark`）")
        elif mode == "l2va" and not L2VA_HEAD.search(first_line):
            err.append("L2VA 首行缺少官方末帧对齐句（须含 `<Picture 1> ... S.SS-second mark`）")

    # 4. Duration bounds (single source: model_specs.MODELS["h3"])
    h3_spec = model_specs.MODELS["h3"]
    h3_lo, h3_hi = float(h3_spec["min_dur"]), float(h3_spec["max_dur"])
    dm = DURATION_DECL.search(text)
    decl_s = float(dm.group(1)) if dm else None
    eff_s = seconds if seconds is not None else decl_s
    if decl_s is not None and not (h3_lo <= decl_s <= h3_hi):
        err.append(f"显式声明时长 {decl_s:.1f}s 超出 MiniMax H3 原生区间 {h3_lo:g}–{h3_hi:g}s")
    if seconds is not None and not (h3_lo <= seconds <= h3_hi):
        err.append(f"指定时长 {seconds:.1f}s 超出 MiniMax H3 原生区间 {h3_lo:g}–{h3_hi:g}s")

    # 5. Dialogue, voiceover, and shots
    check_dialogue(text, eff_s, err, warn, ok)
    check_shots(text, eff_s, err, warn, ok)

    # 6. Word count & hygiene warnings
    word_count = len(ENG_WORD.findall(stripped))
    if mode in ("ref2va", "ref2va_compact"):
        if word_count < 120:
            warn.append(f"Ref2VA 正文仅 {word_count} 英文词（甜点 300–500 词），过短易丢失参考图细节")
        elif word_count > 700:
            warn.append(f"Ref2VA 正文 {word_count} 英文词偏长（甜点 300–500 词），过长易引入细节矛盾")
        else:
            ok.append(f"Ref2VA 词数 {word_count} 在合理区间")

    if HARD_CUT.search(text):
        warn.append("残留 Seedance 写法 `hard cut` —— H3 切镜应写 `[Shot N] At MM:SS.mmm, the camera cuts to...`")
    if NEG_BLOCK.search(text):
        warn.append("包含独立 `Negative prompt:` 块 —— ComfyUI PRISM 工作流无独立负面框，请转为正文正面锁")
    if not CLEAN_FRAME.search(text):
        warn.append("未显式写纯净画面锁（`no text, subtitles, or watermarks` / `clean frame`）")
    else:
        ok.append("纯净画面锁已声明")

    if run_craft:
        c_err, c_warn = craft_lint.lint_craft(text, profile="h3", duration=eff_s, mode=mode)
        err.extend(c_err)
        warn.extend(c_warn)

    return mode, err, warn, ok


def main() -> int:
    ap = argparse.ArgumentParser(description="MiniMax H3 方言自检（交付前跑一遍）")
    ap.add_argument("file", nargs="?", help="含 1..N 条 prompt 的文件；缺省读 stdin")
    ap.add_argument("--mode", choices=["auto", "ref2va", "base", "i2va", "fl2va", "l2va"], default="auto",
                    help="校验模式（默认 auto 自动识别）")
    ap.add_argument("-s", "--seconds", type=float, default=None, help="目标视频时长（5-15s），用于校对白预算与切镜越界")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    a = ap.parse_args()

    if a.file:
        text = pathlib.Path(a.file).read_text(encoding="utf-8", errors="replace")
    elif not sys.stdin.isatty():
        text = sys.stdin.read()
    else:
        print(__doc__)
        return 1

    prompts = split_prompts(text)
    if not prompts:
        print("空输入")
        return 1

    report, total_e = [], 0
    for i, p in enumerate(prompts, 1):
        mode, err, warn, ok = check_one(p, a.mode, a.seconds)
        total_e += len(err)
        report.append({"n": i, "mode": mode, "errors": err, "warnings": warn, "passed": ok})

    if a.json:
        print(json.dumps({"prompts": len(prompts), "errors": total_e, "report": report},
                         ensure_ascii=False, indent=2))
        return 1 if total_e else 0

    print(f"解析到 {len(prompts)} 条 prompt\n")
    for r in report:
        head = r["errors"][0][:46] if r["errors"] else (r["warnings"][0][:46] if r["warnings"] else "通过")
        print(f"-- prompt {r['n']} [{r['mode']}] · {len(r['errors'])} error / {len(r['warnings'])} warn · {head}")
        for e in r["errors"]:
            print(f"   [ERROR] {e}")
        for w in r["warnings"]:
            print(f"   [WARN]  {w}")
        print()
    if not total_e:
        print("MiniMax H3 方言自检通过：数值已清、英文正文合规、对白标签与镜头结构合法。")
    return 1 if total_e else 0


if __name__ == "__main__":
    sys.exit(main())
