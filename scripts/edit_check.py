#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""edit_check.py — 短剧分镜序列剪辑文法与戏剧节奏确定性门禁（纯 Python stdlib，零依赖）。

将香港电影动作与情绪剪辑经验下沉为毫秒级脚本校验，覆盖七类高频剪辑与节奏硬伤：
  1. 180° 轴线与视线/运动方向匹配（Eyeline & Screen Direction）：
     - 拦截双人对切中不同主体朝向相同（L+L 或 R+R）造成的跨轴穿帮；
     - 拦截连续运动镜中运动方向突反（L->R 紧接 R->L）且无转向/时间跳跃标记。
  2. 景别阶梯与跳切检测（Shot Scale Progression & Jump Cut）：
     - 拦截连续 ≥3 镜锁死同一景别（建议插入 OTS / Insert / Reaction Shot）；
     - 拦截相邻同主体同景别或 Δ=1 微跳切（无 match_cut / action_overlap / cutaway 标记）。
  3. ASL（平均镜头时长）张力波形校验：
     - 统计镜头时长均值/极差/标准差，拦截 ≥4 镜全程“等长死水”（如 5s+5s+5s+5s）。
  4. AI 安全手柄预算检查（Trim Handles Budget）：
     - 校验 `trim_in` / `trim_out`（或 `trim_hint`）合法性；
     - 提示首尾未预留 ≥0.3s 安全手柄（避开 AI 起幅僵硬/尾帧崩坏），以及强冲击动作重叠镜时长 <3s 风险。
  5. 戏剧动力学与集尾截断检查（可选 `# drama:` 元数据）：
     - 拦截连续 ≥2 镜无 `power_shift` / `info_gap` / `ticking_clock` / `scene_meat` 推进（`WARNING: Pacing Flatline`）；
     - 集尾（`--episode-end` 或声明 `episode_end: true`）校验未完成态悬念截断，拦截“总结升华/情绪落定”软结尾。
  6. 运镜多样性门禁（Camera Grammar Diversity Gate）：
     - 自动识别或读取 `# edit: camera:`（`static` / `push` / `pull` / `rack_focus` / `pan_track` / `multi_cut`）；
     - 拦截连续 ≥2 镜同向直推（`push`）或全片直推占比 `>25%`（≥5 镜时 `>20%`），倒逼交替编排固定机位表演、镜内 2–3 拍切镜、移焦与拉远孤立。
  7. 机械齐切（0 J-Cut / L-Cut）预警（v5.2）：
     - 当 `≥4` 镜且显式标注切镜类型（`≥2` 镜声明 `cut_type`/`cut`）却全程 0 处 `j_cut` / `l_cut` / `audio_pre_lap` / `audio_post_lap` 及正文 J/L-Cut 提示时预警。

用法：
  python3 scripts/edit_check.py <shots.md> [--episode-end] [--strict] [--json]
退出码：0 = 无 error；1 = 存在 error（或 --strict 下存在 warning）。
"""
from __future__ import annotations
import argparse, json, math, pathlib, re, statistics, sys

SHOT_HDR_RE = re.compile(r"^#\s*shot\s+(\d+)\s*/\s*(\d+)\s*\|(.*)$", re.IGNORECASE)
EDIT_LINE_RE = re.compile(r"^#\s*edit\s*[:：]\s*(.*)$", re.IGNORECASE)
DRAMA_LINE_RE = re.compile(r"^#\s*drama\s*[:：]\s*(.*)$", re.IGNORECASE)
TIME_JUMP_RE = re.compile(
    r"(?:^|\|)\s*(?:衔接|transition)\s*[:：]\s*(?:时间跳跃|time jump|time cut)\b",
    re.IGNORECASE,
)
DUR_RE = re.compile(r"\bduration\s*[:：]\s*(\d+(?:\.\d+)?)\s*s?\b", re.IGNORECASE)
TRIM_RANGE_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*[-–~]\s*(\d+(?:\.\d+)?)\s*s?\s*$")

SCALE_ORDER: dict[str, int] = {
    "EWS": 0,
    "ELS": 0,
    "WS": 1,
    "LS": 1,
    "MWS": 2,
    "MS": 3,
    "MCU": 4,
    "CU": 5,
    "ECU": 6,
}
SPECIAL_SCALES = {"OTS", "INSERT", "REACTION", "POV", "TWO-SHOT", "TWOSHOT"}
VALID_SCALES = set(SCALE_ORDER.keys()) | SPECIAL_SCALES

SCALE_TEXT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ECU", re.compile(r"\b(?:extreme\s+close[- ]?up|ECU)\b|大特写|极特写", re.I)),
    ("MCU", re.compile(r"\b(?:medium\s+close[- ]?up|MCU)\b|中近景", re.I)),
    ("CU", re.compile(r"\b(?:close[- ]?up|CU)\b|特写|近景", re.I)),
    ("MWS", re.compile(r"\b(?:medium\s+wide|MWS)\b|中全景", re.I)),
    ("EWS", re.compile(r"\b(?:extreme\s+wide|establishing\s+shot|EWS|ELS)\b|大远景|远景", re.I)),
    ("WS", re.compile(r"\b(?:wide\s+shot|full\s+shot|WS|LS)\b|全景", re.I)),
    ("MS", re.compile(r"\b(?:medium\s+shot|MS)\b|中景", re.I)),
    ("OTS", re.compile(r"\b(?:over[- ]the[- ]shoulder|OTS)\b|过肩", re.I)),
    ("INSERT", re.compile(r"\b(?:insert\s+shot|INSERT)\b|插镜|道具特写", re.I)),
    ("REACTION", re.compile(r"\b(?:reaction\s+shot|REACTION)\b|反应镜|反应特写", re.I)),
)

VALID_CUT_TYPES = {
    "hard_cut", "action_cut", "action_overlap", "match_cut",
    "j_cut", "l_cut", "smash_cut", "cutaway", "time_jump", "dissolve",
}

SOFT_ENDING_RE = re.compile(
    r"(?:总结升华|情绪落定|释怀微笑|圆满收尾|一切归于平静|终于明白|resolved|peaceful\s+closure|happy\s+ending)",
    re.I,
)
INCOMPLETE_CUE_RE = re.compile(
    r"(?:未完成|半句话|推门瞬间|戛然而止|骤停|黑屏断切|🎣|Button|cliffhanger|unanswered|mid-sentence|freezes?\s+before)",
    re.I,
)

CAMERA_MOVE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("multi_cut", re.compile(r"\b(?:2|3)\s+purposeful\s+film\s+cuts\b|\bCut\s+2\b|\[Shot\s+2\]|镜内切镜|双拍切镜|切至反打", re.I)),
    ("rack_focus", re.compile(r"\b(?:rack[- ]?focus|focus\s+pull|focus\s+shifts?)\b|移焦|焦平面切至", re.I)),
    ("pull", re.compile(r"\b(?:pull[- ]?out|pull[- ]?back|dolly[- ]?out|zoom[- ]?out|pulls?\s+(?:slowly\s+)?back)\b|缓拉|拉远", re.I)),
    ("pan_track", re.compile(r"\b(?:slow\s+pan|whip\s+pan|lateral\s+track|tracking\s+shot|panning)\b|横移|摇镜|跟拍", re.I)),
    ("push", re.compile(r"\b(?:push[- ]?in|dolly[- ]?in|zoom[- ]?in|pushes?\s+(?:slowly\s+)?in|creep(?:s|ing)?\s+in)\b|慢推|缓推|直推|推镜头", re.I)),
    ("static", re.compile(r"\b(?:locked[- ]?off|locked\s+static|static\s+(?:frame|shot|camera)|completely\s+static|tripod)\b|固定机位|完全固定|静机位", re.I)),
)

VALID_CAMERA_MOVES = {"static", "push", "pull", "rack_focus", "pan_track", "multi_cut"}


def _norm_camera_move(raw: str | None) -> str | None:
    if not raw:
        return None
    s = raw.strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "static": "static", "locked": "static", "固定": "static", "静机位": "static",
        "push": "push", "push_in": "push", "dolly_in": "push", "推镜": "push", "慢推": "push",
        "pull": "pull", "pull_out": "pull", "pull_back": "pull", "拉远": "pull",
        "rack_focus": "rack_focus", "focus_pull": "rack_focus", "移焦": "rack_focus",
        "pan": "pan_track", "track": "pan_track", "pan_track": "pan_track", "横移": "pan_track", "摇镜": "pan_track",
        "multi_cut": "multi_cut", "2_cut": "multi_cut", "3_cut": "multi_cut", "切镜": "multi_cut",
    }
    val = aliases.get(s, s)
    return val if val in VALID_CAMERA_MOVES else None


def _infer_camera_move_from_body(body: str) -> str | None:
    for move, pat in CAMERA_MOVE_PATTERNS:
        if pat.search(body):
            return move
    return None


def _norm_cut_type(raw: str | None) -> str:
    if not raw:
        return "hard_cut"
    s = raw.strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "硬切": "hard_cut",
        "动作接切": "action_cut",
        "动作重叠": "action_overlap",
        "双拍重叠": "action_overlap",
        "double_take": "action_overlap",
        "匹配剪辑": "match_cut",
        "jcut": "j_cut",
        "j_cut": "j_cut",
        "lcut": "l_cut",
        "l_cut": "l_cut",
        "强切": "smash_cut",
        "插切": "cutaway",
        "时间跳跃": "time_jump",
    }
    return aliases.get(s, s)


def _norm_facing(raw: str | None) -> str | None:
    if not raw:
        return None
    s = raw.strip().upper()
    aliases = {
        "LEFT": "L", "左": "L", "朝左": "L", "向画面左": "L",
        "RIGHT": "R", "右": "R", "朝右": "R", "向画面右": "R",
        "CENTER": "C", "CENTRE": "C", "中": "C", "正面": "C",
    }
    return aliases.get(s, s if s in {"L", "R", "C"} else None)


def _norm_motion_dir(raw: str | None) -> str | None:
    if not raw:
        return None
    s = raw.strip().upper().replace("→", "->").replace(" ", "")
    aliases = {
        "LR": "L->R", "LEFT_TO_RIGHT": "L->R", "左到右": "L->R", "从左到右": "L->R",
        "RL": "R->L", "RIGHT_TO_LEFT": "R->L", "右到左": "R->L", "从右到左": "R->L",
        "IN": "Z-IN", "TOWARD": "Z-IN", "迎面": "Z-IN",
        "OUT": "Z-OUT", "AWAY": "Z-OUT", "背离": "Z-OUT",
        "STATIC": "STATIC", "静止": "STATIC",
    }
    return aliases.get(s, s if s in {"L->R", "R->L", "Z-IN", "Z-OUT", "STATIC"} else None)


def _norm_scale(raw: str | None) -> str | None:
    if not raw:
        return None
    s = raw.strip().upper().replace(" ", "-")
    aliases = {
        "大远景": "EWS", "远景": "EWS", "全景": "WS", "中全景": "MWS",
        "中景": "MS", "中近景": "MCU", "近景": "CU", "特写": "CU",
        "大特写": "ECU", "极特写": "ECU", "过肩": "OTS", "过肩镜": "OTS",
        "插镜": "INSERT", "反应镜": "REACTION", "反应特写": "REACTION",
    }
    val = aliases.get(s, s)
    return val if val in VALID_SCALES else None


def _parse_kv_or_json(raw: str) -> dict:
    s = raw.strip()
    if not s:
        return {}
    if s.startswith("{"):
        obj = json.loads(s)
        if not isinstance(obj, dict):
            raise ValueError("JSON 元数据必须为对象")
        return obj
    result: dict[str, object] = {}
    for part in re.split(r"[|;,]+", s):
        part = part.strip()
        if not part:
            continue
        m = re.match(r"^([A-Za-z0-9_.-]+)\s*[:=：]\s*(.+)$", part)
        if not m:
            continue
        k = m.group(1).strip().lower()
        v_raw = m.group(2).strip()
        if v_raw.lower() in {"true", "yes"}:
            result[k] = True
        elif v_raw.lower() in {"false", "no"}:
            result[k] = False
        else:
            try:
                result[k] = float(v_raw) if "." in v_raw else int(v_raw)
            except ValueError:
                result[k] = v_raw
    return result


def _parse_trim_hint(edit: dict) -> tuple[float | None, float | None, str | None]:
    trim_in = edit.get("trim_in")
    trim_out = edit.get("trim_out")
    if trim_in is not None or trim_out is not None:
        try:
            ti = float(trim_in) if trim_in is not None else 0.0
            to = float(trim_out) if trim_out is not None else None
            return ti, to, None
        except (TypeError, ValueError):
            return None, None, "trim_in / trim_out 必须为数字"
    hint = edit.get("trim_hint") or edit.get("trim")
    if isinstance(hint, str) and hint.strip():
        m = TRIM_RANGE_RE.match(hint)
        if not m:
            return None, None, f"trim_hint 格式无效（期望如 `0.5-3.5`，实际 `{hint}`）"
        return float(m.group(1)), float(m.group(2)), None
    return None, None, None


def _infer_scale_from_body(body: str) -> str | None:
    for scale, pat in SCALE_TEXT_PATTERNS:
        if pat.search(body):
            return scale
    return None


def parse_editorial_shots(text: str) -> list[dict]:
    """解析 shots.md，提取逐镜时长、剪辑图谱元字段与戏剧账本元字段。"""
    shots: list[dict] = []
    cur: dict | None = None

    for raw in text.splitlines():
        line = raw.strip()
        m = SHOT_HDR_RE.match(line)
        if m:
            rest = m.group(3)
            inline_meta = _parse_kv_or_json(rest)
            cur = {
                "n": int(m.group(1)),
                "total": int(m.group(2)),
                "header": line,
                "time_jump": bool(TIME_JUMP_RE.search(rest)),
                "edit": {},
                "drama": {},
                "body_lines": [],
                "parse_errors": [],
            }
            for k in (
                "scale", "facing", "motion_dir", "cut_type", "cut", "trim_hint", "trim",
                "trim_in", "trim_out", "subject", "impact_beat", "overlap_frames",
                "audio_pre_lap", "audio_post_lap", "speed", "axis_reset", "turnaround", "blocking",
                "camera", "camera_move",
            ):
                if k in inline_meta:
                    cur["edit"][k] = inline_meta[k]
            shots.append(cur)
            continue
        if cur is None:
            continue
        if em := EDIT_LINE_RE.match(line):
            try:
                cur["edit"].update(_parse_kv_or_json(em.group(1)))
            except ValueError as exc:
                cur["parse_errors"].append(f"# edit 元数据格式错误: {exc}")
            continue
        if dm := DRAMA_LINE_RE.match(line):
            try:
                cur["drama"].update(_parse_kv_or_json(dm.group(1)))
            except ValueError as exc:
                cur["parse_errors"].append(f"# drama 元数据格式错误: {exc}")
            continue
        cur["body_lines"].append(raw)

    for s in shots:
        body = "\n".join(s["body_lines"]).strip()
        s["body"] = body
        dur_m = DUR_RE.search(body)
        if "duration" in s["edit"] and isinstance(s["edit"]["duration"], (int, float)):
            s["duration"] = float(s["edit"]["duration"])
        elif dur_m:
            s["duration"] = float(dur_m.group(1))
        else:
            s["duration"] = None

        raw_scale = s["edit"].get("scale")
        scale = _norm_scale(str(raw_scale)) if raw_scale is not None else None
        if raw_scale is not None and scale is None:
            s["parse_errors"].append(f"未知景别 scale=`{raw_scale}`")
        s["scale"] = scale or _infer_scale_from_body(body)
        s["scale_explicit"] = scale is not None

        raw_facing = s["edit"].get("facing")
        facing = _norm_facing(str(raw_facing)) if raw_facing is not None else None
        if raw_facing is not None and facing is None:
            s["parse_errors"].append(f"未知朝向 facing=`{raw_facing}`（允许 L/R/C）")
        s["facing"] = facing

        raw_mdir = s["edit"].get("motion_dir")
        mdir = _norm_motion_dir(str(raw_mdir)) if raw_mdir is not None else None
        if raw_mdir is not None and mdir is None:
            s["parse_errors"].append(f"未知运动方向 motion_dir=`{raw_mdir}`（允许 L->R / R->L / Z-IN / Z-OUT / STATIC）")
        s["motion_dir"] = mdir

        raw_cut = s["edit"].get("cut_type") or s["edit"].get("cut")
        s["cut_explicit"] = raw_cut is not None
        s["cut_type"] = _norm_cut_type(str(raw_cut) if raw_cut is not None else None)
        if s["cut_type"] == "time_jump":
            s["time_jump"] = True

        s["subject"] = str(s["edit"].get("subject") or "").strip().lower()
        s["impact_beat"] = bool(s["edit"].get("impact_beat"))
        s["axis_reset"] = bool(s["edit"].get("axis_reset"))
        s["turnaround"] = bool(s["edit"].get("turnaround"))

        ti, to, terr = _parse_trim_hint(s["edit"])
        if terr:
            s["parse_errors"].append(terr)
        s["trim_in"] = ti
        s["trim_out"] = to

        raw_cam = s["edit"].get("camera") or s["edit"].get("camera_move")
        cam = _norm_camera_move(str(raw_cam)) if raw_cam is not None else None
        if raw_cam is not None and cam is None:
            s["parse_errors"].append(f"未知运镜 camera=`{raw_cam}`（允许 static/push/pull/rack_focus/pan_track/multi_cut）")
        s["camera_move"] = cam or _infer_camera_move_from_body(body)

    return shots


def check_editorial(shots: list[dict], *, episode_end: bool = False, advisory_asl: bool = False) -> dict:
    errors: list[str] = []
    warnings: list[str] = []

    if not shots:
        return {
            "errors": ["未解析到任何分镜序列头（`# shot N / total | ...`）"],
            "warnings": [],
            "metrics": {"shots": 0},
        }

    for s in shots:
        for perr in s["parse_errors"]:
            errors.append(f"镜 {s['n']}: {perr}")

    # 1. 180° Axis & Eyeline / Screen Direction Check
    for prev, cur in zip(shots, shots[1:]):
        if cur["time_jump"] or cur["axis_reset"]:
            continue
        # Eyeline check for shot-reverse-shot between two distinct subjects
        pf, cf = prev["facing"], cur["facing"]
        ps, cs = prev["subject"], cur["subject"]
        parallel = cur["edit"].get("blocking") in ("side_by_side", "shared_look")
        if not parallel and pf in {"L", "R"} and cf in {"L", "R"} and ps and cs and ps != cs and pf == cf:
            errors.append(
                f"镜 {prev['n']} → {cur['n']}: 180° 轴线/视线冲突 — 不同主体 `{ps}` 与 `{cs}` 均朝向 `{cf}`"
                "（双人对切应一左一右；若刻意越轴请标注 `axis_reset: true`）"
            )
        # Screen direction reversal in continuous motion
        pm, cm = prev["motion_dir"], cur["motion_dir"]
        if (
            pm in {"L->R", "R->L"}
            and cm in {"L->R", "R->L"}
            and pm != cm
            and not cur["turnaround"]
        ):
            errors.append(
                f"镜 {prev['n']} → {cur['n']}: 运动方向突反（{pm} → {cm}），触发跨轴穿帮"
                "（若人物确已折返请标注 `turnaround: true` 或插入中性过渡镜）"
            )

    # 2. Shot Scale Progression & Jump-Cut Check
    scales = [s["scale"] for s in shots]
    run_len = 1
    for i in range(1, len(shots)):
        prev_s, cur_s = shots[i - 1], shots[i]
        ps_scale, cs_scale = prev_s["scale"], cur_s["scale"]
        if ps_scale and cs_scale and ps_scale == cs_scale:
            run_len += 1
            if run_len == 3:
                warnings.append(
                    f"镜 {shots[i - 2]['n']}–{cur_s['n']}: 连续 ≥3 镜锁死同一景别 `{cs_scale}`（视觉麻木）"
                    " —— 建议插入 OTS（过肩镜）、Insert（道具插镜）或 Reaction（对手反应特写）"
                )
        else:
            run_len = 1

        # Adjacent micro-jump on same subject
        if (
            not cur_s["time_jump"]
            and ps_scale in SCALE_ORDER
            and cs_scale in SCALE_ORDER
            and cur_s["cut_type"] not in {"match_cut", "action_overlap", "cutaway"}
            and prev_s["subject"]
            and cur_s["subject"]
            and prev_s["subject"] == cur_s["subject"]
        ):
            diff = abs(SCALE_ORDER[cs_scale] - SCALE_ORDER[ps_scale])
            if diff <= 1:
                warnings.append(
                    f"镜 {prev_s['n']} → {cur_s['n']}: 同主体 `{cur_s['subject']}` 景别跨度过小"
                    f"（{ps_scale} → {cs_scale}，Δ={diff}），易产生 Jump Cut 跳切感"
                    " —— 拉大景别阶梯（≥2 级）或插入 Reaction/Insert"
                )

    # 3. ASL (Average Shot Length) Tension Waveform Check
    durations = [s["duration"] for s in shots if s["duration"] is not None]
    asl = round(statistics.mean(durations), 2) if durations else None
    dur_std = round(statistics.pstdev(durations), 2) if len(durations) >= 2 else 0.0
    if len(durations) >= 4:
        if asl is not None and asl >= 10.0 and dur_std < 0.6:
            if advisory_asl:
                warnings.append(f"ASL 等长长镜，请复核节奏: {len(durations)} 镜 ASL={asl}s ≥ 10s 且 σ={dur_std}s < 0.6s")
            else:
                errors.append(
                    f"ASL 节奏死水硬阻断（{len(durations)} 镜时长={durations}，ASL={asl}s ≥ 10s 且 σ={dur_std}s < 0.6s）"
                    " —— 严禁全程长镜等长平铺，必须拆分短切并建立变速波形"
                )
        elif dur_std < 0.6:
            warnings.append(
                f"ASL 节奏波形平直（{len(durations)} 镜时长={durations}，ASL={asl}s，σ={dur_std}s < 0.6s）"
                " —— 打破等长死水，采用“蓄力(4–6s) → 碎切(1.2–2.5s) → 留白(1.5s)”动态变速波形"
            )

    # 4. AI Trim Handles Budget Check
    for s in shots:
        dur = s["duration"]
        ti, to = s["trim_in"], s["trim_out"]
        if ti is not None and to is not None:
            if ti < 0 or to <= ti:
                errors.append(f"镜 {s['n']}: 裁切区间非法（trim_in={ti}, trim_out={to}）")
            elif dur is not None and to > dur + 1e-6:
                errors.append(f"镜 {s['n']}: trim_out={to}s 超出生成时长 duration={dur}s")
            elif dur is not None:
                tail_handle = dur - to
                if ti < 0.3 or tail_handle < 0.3:
                    warnings.append(
                        f"镜 {s['n']}: AI 安全手柄不足（head={ti:.2f}s, tail={tail_handle:.2f}s，建议首尾各留 ≥0.3s 避开起幅僵硬/尾帧崩坏）"
                    )
        if (s["impact_beat"] or s["cut_type"] == "action_overlap") and dur is not None and dur < 3.0:
            warnings.append(
                f"镜 {s['n']}: 强冲击/动作重叠镜生成时长仅 {dur}s（<3s），建议申请 4–5s 以便裁取最凌厉的 1.5–2.0s 打击段"
            )

    # 5. Dramatic Ledger Pacing Flatline & Cliffhanger Gate (when # drama: present)
    has_drama_meta = any(bool(s["drama"]) for s in shots)
    if has_drama_meta:
        flat_run = 0
        for s in shots:
            d = s["drama"]
            progressed = any(
                bool(d.get(k))
                for k in ("power_shift", "info_gap", "ticking_clock", "scene_meat")
            )
            if not progressed:
                flat_run += 1
                if flat_run == 2:
                    warnings.append(
                        f"WARNING: Pacing Flatline（节奏平直）— 镜 {s['n'] - 1}–{s['n']} 连续 2 镜未推进"
                        " power_shift / info_gap / ticking_clock / scene_meat（建议删废戏或并入动作转译）"
                    )
            else:
                flat_run = 0

    last_shot = shots[-1]
    check_end = episode_end or bool(last_shot["drama"].get("episode_end"))
    if check_end:
        tail_text = f"{last_shot['header']}\n{last_shot['body']}\n{json.dumps(last_shot['drama'], ensure_ascii=False)}"
        explicit_incomplete = last_shot["drama"].get("incomplete_action")
        if explicit_incomplete is False or SOFT_ENDING_RE.search(tail_text):
            warnings.append(
                f"镜 {last_shot['n']}: 集尾未满足高点截断（Cliffhanger Gate）—— 检测到情绪落定/总结软结尾，应停在未完成动作或未揭晓反应瞬间"
            )
        elif explicit_incomplete is None and not INCOMPLETE_CUE_RE.search(tail_text):
            warnings.append(
                f"镜 {last_shot['n']}: 集尾缺少未完成态/早切标记（如 `incomplete_action: true` / 推门瞬间 / 半句话 / 黑屏断切）"
            )

    # 6. Camera Grammar Diversity Gate (anti-monotonous slow push-in)
    cam_moves = [s.get("camera_move") for s in shots]
    push_count = sum(1 for m in cam_moves if m == "push")
    push_ratio = round(push_count / len(shots), 3) if shots else 0.0
    for prev_s, cur_s in zip(shots, shots[1:]):
        if (
            not cur_s["time_jump"]
            and prev_s.get("camera_move") == "push"
            and cur_s.get("camera_move") == "push"
        ):
            warnings.append(
                f"镜 {prev_s['n']} → {cur_s['n']}: 连续 2 镜同向推镜（push-in），易显机械单调"
                " —— 交替编排固定机位表演（static）、镜内 2–3 拍切镜（multi_cut）、移焦（rack_focus）或拉远孤立（pull）"
            )
    ratio_cap = 0.20 if len(shots) >= 5 else 0.25
    if len(shots) >= 4 and push_count >= 2 and push_ratio > 0.25:
        errors.append(
            f"全片推镜占比过高硬阻断（{push_count}/{len(shots)} = {push_ratio:.0%} > 25%）"
            " —— 严禁将 slow push in 当默认运镜，必须改用固定机位靠表演/光影推进与镜内有动机切镜"
        )
    elif len(shots) >= 4 and push_count >= 2 and push_ratio > ratio_cap:
        warnings.append(
            f"全片推镜占比过高（{push_count}/{len(shots)} = {push_ratio:.0%} > {ratio_cap:.0%}）"
            " —— 严禁将 slow push in 当默认运镜，建议改用固定机位靠表演/光影推进与镜内有动机切镜"
        )

    # 7. Mechanical Hard-Cut / 0 J-Cut & L-Cut Warning (v5.2)
    explicit_cut_count = sum(1 for s in shots if s.get("cut_explicit"))
    jl_cuts = sum(
        1
        for s in shots
        if s["cut_type"] in {"j_cut", "l_cut"}
        or bool((s.get("edit") or {}).get("audio_pre_lap"))
        or bool((s.get("edit") or {}).get("audio_post_lap"))
    )
    has_body_jl = any(
        re.search(r"(?<![A-Za-z0-9])[JL][- ]?Cut(?![A-Za-z0-9])|声音先入|声画错位", s.get("body", ""), re.I)
        for s in shots
    )
    if len(shots) >= 4 and explicit_cut_count >= 2 and jl_cuts == 0 and not has_body_jl:
        warnings.append(
            f"全片 {len(shots)} 镜均采用机械齐切（0 处 J-Cut / L-Cut）"
            " —— 建议至少在 1–2 处关键转折预留 1–3s J-Cut（先声夺人）或 L-Cut（台词/环境音延展覆盖静默反应镜）"
        )

    return {
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "shots": len(shots),
            "scales_found": sorted({sc for sc in scales if sc}),
            "asl_s": asl,
            "duration_std_s": dur_std,
            "has_drama_meta": has_drama_meta,
            "impact_beats": sum(1 for s in shots if s["impact_beat"] or s["cut_type"] == "action_overlap"),
            "jl_cuts": jl_cuts,
            "camera_moves": sorted({m for m in cam_moves if m}),
            "push_ratio": push_ratio,
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="短剧分镜序列剪辑文法与戏剧节奏确定性门禁")
    ap.add_argument("file", nargs="?", help="含逐镜序列头的 shots.md 文件（缺省读 stdin）")
    ap.add_argument("--episode-end", action="store_true", help="强制对最后一镜启用集尾高点截断（Cliffhanger Gate）校验")
    ap.add_argument("--legacy-asl", action="store_true", help="按旧版拦截连续等长长镜")
    ap.add_argument("--strict", action="store_true", help="将 warning 也视为非零退出码")
    ap.add_argument("--json", action="store_true", help="机器可读 JSON 输出")
    args = ap.parse_args()

    if args.file:
        text = pathlib.Path(args.file).read_text(encoding="utf-8", errors="replace")
    elif not sys.stdin.isatty():
        text = sys.stdin.read()
    else:
        ap.print_help()
        return 1

    shots = parse_editorial_shots(text)
    res = check_editorial(shots, episode_end=args.episode_end, advisory_asl=not args.legacy_asl)

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        m = res["metrics"]
        print(
            f"edit_check 解析 {m.get('shots', 0)} 镜 | ASL={m.get('asl_s')}s (σ={m.get('duration_std_s')}s) | "
            f"景别={m.get('scales_found')} | J/L-Cut={m.get('jl_cuts', 0)} | 冲击拍={m.get('impact_beats', 0)}"
        )
        for e in res["errors"]:
            print(f"  [ERROR] {e}")
        for w in res["warnings"]:
            print(f"  [WARN]  {w}")
        if not res["errors"] and not res["warnings"]:
            print("  轴线视线、景别阶梯、ASL 节奏波形与安全手柄校验全部通过。")

    if res["errors"] or (args.strict and res["warnings"]):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
