#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""omni_check.py — Gemini Omni 方言交付前的确定性自检（零依赖，默认对齐 Omni 1.2 Flash）。

判据来源（对齐 `references/dialects/gemini-omni.md`）：
  [E] 焦距/角度/光圈数值未删        —— 能力轴 8：多模型不认 mm / ° / f/N
  [E] 画幅非法                      —— Omni 1.2 仅 16:9 / 9:16（1.1 兼容 1:1）；21:9 不存在
  [E] 未声明单场景                  —— 必须声明 single continuous shot / no scene cuts
  [E] 单次生成里写了 hard cut       —— 镜内不切；跨镜转场必须在生成之间做
  [E] 单次时长或时间码越界          —— Omni 1.2 默认 3–15s（fl2v/extend 为 3–10s）；1.1 为 ≤10s
  [E] 跨镜接续用自然语言祈使句      —— 独立生成之间无效，须换末帧锚或 previous-interaction-id
  [E] 帧内文字与 No text overlays 互斥
  [W] 负面清单超过 3 行 / 对白带引号 / 相对 seed 说法（1.2 不强制正文写 360p 与绝对 seed，走 API 参数）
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
    (re.compile(r"\b\d+(?:\.\d+)?\s?mm\b", re.I), "焦距数值（mm）"),
    (re.compile(r"\d+(?:\.\d+)?\s?°"), "角度数值（°）"),
    (re.compile(r"\bf/\d(?:\.\d+)?\b", re.I), "光圈数值（f/N）"),
]
_OMNI_SPEC = model_specs.MODELS["omni"]
VERSION_SPECS = {
    "1.2-flash": {
        "ratios": _OMNI_SPEC["aspects"],
        "default_dur": (int(_OMNI_SPEC["min_dur"]), int(_OMNI_SPEC["max_dur"])),
        "constrained_dur": (int(_OMNI_SPEC["min_dur"]), int(_OMNI_SPEC["constrained_max_dur"])),
    },
    "1.1": {"ratios": ("16:9", "9:16", "1:1"), "default_dur": (None, 10), "constrained_dur": (None, 10)},
}
SINGLE_SCENE = re.compile(r"single continuous shot|no scene cuts|one unbroken scene", re.I)
UNIFIED_UNIT = re.compile(
    r"one unified .{0,80}(?:scene|courtyard|corridor|chamber|unit)|unified .{0,40}scene containing [23]\b",
    re.I,
)
HARD_CUT = re.compile(r"\bhard cut\b", re.I)
TIMECODE = re.compile(r"\[(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s*s\]")
DURATION = re.compile(r"duration:\s*(\d+(?:\.\d+)?)", re.I)
SEED_ABS = re.compile(r"\bseed\s*[:=]?\s*(\d{3,})", re.I)
SEED_REL = re.compile(r"same seed|seed as the others?|the same seed|identical seed", re.I)
NEG_LINE = re.compile(r"^No\s+[A-Z].*\.\s*$", re.M)
NO_TEXT_OVERLAY = re.compile(r"no text overlays|no text overlay", re.I)
WANTS_TEXT = re.compile(
    r"\blegible\b|\breads\s+[\"“]|sign reading|lettering visible|"
    r"visible text|renders the words|the words .{0,20}read",
    re.I,
)
REL_CONTINUITY = re.compile(
    r"must match shot\s*\d|same as shot\s*\d|identical to shot\s*\d|"
    r"matches shot\s*\d|repeats the .{0,30}of shot\s*\d|"
    r"the colour must match|in the same acoustic space as shot",
    re.I,
)
END_FRAME_ANCHOR = re.compile(
    r"final frame of the (?:previous|preceding) shot|image_\d+\.png is the final frame|previous[-_ ]interaction[-_ ]id",
    re.I,
)
PREVIEW_360 = re.compile(r"360p", re.I)
DIALOGUE_COLON = re.compile(r"says\s*:", re.I)
QUOTED_DIALOGUE = re.compile(r"\bsays\s*[\"“]|\basks\s*[\"“]|[\"“][^\"”]{3,}[\"”]\s*(?:says|asks)")


def split_prompts(text: str) -> list[str]:
    parts = [p.strip() for p in SPLIT.split(text)]
    return [p for p in parts if p]


def check_one(text: str, version: str = "1.2-flash", mode: str = "default", *, run_craft: bool = True):
    err, warn, ok = [], [], []
    spec = VERSION_SPECS[version]
    ratios = spec["ratios"]

    optics_hit = False
    for rx, label in NUMERIC_OPTICS:
        m = rx.search(text)
        if m:
            optics_hit = True
            err.append(f"{label}未删：`{m.group(0)}` —— 能力轴 8，多模型不认数值，改写空间效果")
    if not optics_hit:
        ok.append("参数数值已清")

    if "21:9" in text or "2.39" in text:
        err.append(f"画幅 21:9 在 Omni {version} 不存在 —— 改成 {' / '.join(ratios)}")
    if version == "1.2-flash" and re.search(r"\b1:1\b", text):
        err.append("Omni 1.2 Flash API 仅支持 16:9 / 9:16，不支持 1:1")
    if any(r in text for r in ratios):
        ok.append(f"画幅在 Omni {version} 支持集合内")
    elif version == "1.1":
        warn.append(f"正文没声明画幅（{' / '.join(ratios)}）")

    cut_n = craft_lint.count_in_unit_cuts(text)
    if SINGLE_SCENE.search(text):
        ok.append("单场景强制已声明")
    elif UNIFIED_UNIT.search(text) and 2 <= cut_n <= 3:
        ok.append(f"统一戏剧单元内 {cut_n} 镜电影切镜已声明")
    else:
        err.append(
            "未声明单场景或统一戏剧单元 —— 单拍/口播写 `single continuous shot / no scene cuts`；"
            "剧情单元写 `One unified ... scene containing 2–3 cuts` 并标 `Cut 1..3`"
        )

    if HARD_CUT.search(text):
        err.append("单次生成里写了裸 `hard cut` —— 改为带叙事动机的 `Cut 1..3`（2–3 拍）或单场景推进")

    d = DURATION.search(text)
    tc = [float(b) for _, b in TIMECODE.findall(text)]
    durations = tc + ([float(d.group(1))] if d else [])
    minimum, maximum = spec["constrained_dur"] if mode in ("fl2v", "extend") else spec["default_dur"]
    if durations:
        span = max(durations)
        declared = float(d.group(1)) if d else span
        if span > maximum or (minimum is not None and declared < minimum):
            limit = f"{minimum}–{maximum}s" if minimum is not None else f"≤{maximum}s"
            err.append(f"单次生成时长或时间码不符合 Omni {version}（{mode}）的 {limit} 范围")
        else:
            ok.append(f"单次时长符合 Omni {version}（{mode}）上限")

    if REL_CONTINUITY.search(text):
        m = REL_CONTINUITY.search(text)
        err.append(f"跨镜接续用了自然语言祈使句（`{m.group(0)}`）—— 改用末帧资产锚或 `--previous-interaction-id`")
    if END_FRAME_ANCHOR.search(text):
        ok.append("跨镜接续走资产锚或会话 ID")

    if NO_TEXT_OVERLAY.search(text) and WANTS_TEXT.search(text):
        err.append("帧内可读文字与 `No text overlays` 互斥 —— 改用范围化正向锁")

    if version == "1.1":
        if not PREVIEW_360.search(text):
            warn.append("Omni 1.1 正文未写 360p 预览")
        else:
            ok.append("360p 预览已写")

    if SEED_REL.search(text):
        warn.append("出现相对 seed 说法（`same seed`）—— 独立会话中无效，请移除或交由 API 参数")
    elif version == "1.1" and not SEED_ABS.search(text):
        warn.append("Omni 1.1 未写绝对 seed")

    negs = NEG_LINE.findall(text)
    if len(negs) > 3:
        warn.append(f"负面清单 {len(negs)} 行 > 3 —— Omni 负面极简，其余转正面锁")
    elif negs:
        ok.append(f"负面 {len(negs)} 行（极简）")

    if QUOTED_DIALOGUE.search(text) and not DIALOGUE_COLON.search(text):
        warn.append("对白疑似带引号 —— Omni 用冒号引出：`A woman says: My name is Clara.`")

    if run_craft:
        eff_dur = max(durations) if durations else None
        c_err, c_warn = craft_lint.lint_craft(
            text,
            profile="omni",
            duration=eff_dur,
            has_start_frame=(mode in ("fl2v", "extend")),
            mode=mode,
        )
        err.extend(c_err)
        warn.extend(c_warn)

    return err, warn, ok


def main() -> int:
    ap = argparse.ArgumentParser(description="Gemini Omni 方言自检（默认对齐 1.2-flash）")
    ap.add_argument("file", nargs="?", help="含 1..N 条 prompt 的文件；缺省读 stdin")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    ap.add_argument("--version", choices=list(VERSION_SPECS), default="1.2-flash",
                    help="目标模型版本（默认 1.2-flash）")
    ap.add_argument("--mode", choices=["default", "fl2v", "extend"], default="default",
                    help="生成模式：default(3-15s) / fl2v(3-10s) / extend(3-10s)")
    a = ap.parse_args()
    if a.file:
        text = pathlib.Path(a.file).read_text(encoding="utf-8", errors="replace")
    elif not sys.stdin.isatty():
        text = sys.stdin.read()
    else:
        ap.print_help()
        return 1
    prompts = split_prompts(text)
    if not prompts:
        print("空输入")
        return 1

    report, total_e = [], 0
    for i, p in enumerate(prompts, 1):
        err, warn, ok = check_one(p, a.version, a.mode)
        total_e += len(err)
        report.append({"n": i, "errors": err, "warnings": warn, "passed": ok})

    if a.json:
        print(json.dumps({"prompts": len(prompts), "version": a.version, "mode": a.mode,
                          "errors": total_e, "report": report}, ensure_ascii=False, indent=2))
        return 1 if total_e else 0

    print(f"解析到 {len(prompts)} 条 prompt（Omni {a.version} / {a.mode}）\n")
    for r in report:
        head = r["errors"][0][:46] if r["errors"] else (r["warnings"][0][:46] if r["warnings"] else "通过")
        print(f"-- prompt {r['n']} · {len(r['errors'])} error / {len(r['warnings'])} warn · {head}")
        for e in r["errors"]:
            print(f"   [ERROR] {e}")
        for w in r["warnings"]:
            print(f"   [WARN]  {w}")
        print()
    if not total_e:
        print(f"Omni {a.version} 方言自检通过")
    return 1 if total_e else 0


if __name__ == "__main__":
    sys.exit(main())
