#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""voice_cast_check.py — 多角色配音「一角一音色」与口型窗确定性门禁（零依赖）。

用法：
  python3 scripts/voice_cast_check.py <voice_manifest.json> [--strict] [--require-asr] [--allow-emotion-variants] [--json]

支持两种常见配音清单 JSON 结构：
  1. 顶层数组: [{"id": "s04_1", "character": "老陈", "voice_id": "male-qn-jingying", "pitch": 0, "emotion": "calm", "speed": 1.0, ...}, ...]
  2. 顶层对象: {"lines": [...]} 或 {"items": [...]} 或 {"segments": [...]}（可选附带 "cast": {...}）

拦截五大配音串戏/音画失步失效模态：
  1. 跨角色共用音色（ERROR）：不同角色共用同一 voice_id（禁止靠 pitch 变调冒充另一角色）
  2. 同角色声线漂移（ERROR）：同一角色（含 _VO / _OS 旁白与画内对白）跨镜更换 voice_id 或出现非零 pitch 偏移
  3. 同角色情绪跳切（CLI 默认 WARN，可用 --lock-emotion 恢复 ERROR）：同一角色跨镜在多个不兼容 emotion 间跳变导致串戏
  4. 语速/压速超限（ERROR/WARN）：speed > 1.12 或 atempo > 1.06 / < 0.90（会挤扁中文介音/破坏音色）
  5. 开口窗超窗与 ASR 闭环缺失（WARN/ERROR）：duration 超出 window_dur / lip_span_dur 容差，或 --require-asr 时存在未过 ASR 条目
"""
from __future__ import annotations
import argparse, json, pathlib, re, sys
from collections import defaultdict

SUFFIX_STRIP_RE = re.compile(
    r"(?:_VO|_OS|_OFF|_INTERNAL|_MONO|_NARR|_CALL|_PHONE|_VIDEO|_MIC|（旁白）|\(VO\)|\(OS\))$",
    re.I,
)

MAX_SPEED = 1.12
MIN_ATEMPO = 0.90
MAX_ATEMPO = 1.06
WINDOW_OVERFLOW_TOLERANCE_S = 0.15


def normalize_role(raw: str) -> str:
    """Normalize role alias so `CHEN_VO` and `CHEN` map to the same base character."""
    name = (raw or "").strip()
    if not name:
        return ""
    return SUFFIX_STRIP_RE.sub("", name).strip()


def _extract_lines(payload: object) -> list[dict]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("lines", "items", "segments", "stems", "entries"):
            val = payload.get(key)
            if isinstance(val, list):
                return [item for item in val if isinstance(item, dict)]
    return []


def check_voice_manifest(
    payload: object,
    *,
    require_asr: bool = False,
    allow_emotion_variants: bool = False,
) -> dict:
    """Validate voice manifest dict/list and return structured errors, warnings, metrics."""
    errors: list[str] = []
    warnings: list[str] = []

    lines = _extract_lines(payload)
    if not lines:
        errors.append("配音清单为空或未包含有效条目（需顶层数组或 `lines` / `items` / `segments` 列表）")
        return {
            "errors": errors,
            "warnings": warnings,
            "metrics": {"total_lines": 0, "characters": 0, "unique_voices": 0},
        }

    voice_to_roles: dict[str, set[str]] = defaultdict(set)
    role_to_voices: dict[str, set[str]] = defaultdict(set)
    role_to_pitches: dict[str, set[float]] = defaultdict(set)
    role_to_emotions: dict[str, set[str]] = defaultdict(set)
    missing_voice_ids: list[str] = []
    nonzero_pitch_items: list[str] = []
    speed_violations: list[str] = []
    atempo_violations: list[str] = []
    window_overflows: list[str] = []
    asr_failures: list[str] = []

    for idx, item in enumerate(lines):
        lid = str(item.get("id") or item.get("shot") or f"line_{idx + 1}")
        raw_role = str(
            item.get("base_character")
            or item.get("character")
            or item.get("role")
            or item.get("speaker")
            or item.get("spk")
            or ""
        ).strip()
        role = normalize_role(raw_role)
        voice_id = str(item.get("voice_id") or item.get("voice") or "").strip()

        if not role:
            errors.append(f"[{lid}] 缺少角色字段（`character` / `speaker` / `role`）")
            continue
        if not voice_id:
            missing_voice_ids.append(f"{lid}({role})")
            continue

        voice_to_roles[voice_id].add(role)
        role_to_voices[role].add(voice_id)

        if "pitch" in item and item["pitch"] is not None:
            try:
                pitch = float(item["pitch"])
            except (TypeError, ValueError):
                errors.append(f"[{lid}] 非法 pitch 值: {item['pitch']!r}")
                pitch = 0.0
            role_to_pitches[role].add(pitch)
            if abs(pitch) > 1e-6:
                nonzero_pitch_items.append(f"{lid}({role}: pitch={pitch:g})")

        emotion = str(item.get("emotion") or "").strip().lower()
        if emotion:
            role_to_emotions[role].add(emotion)

        if "speed" in item and item["speed"] is not None:
            try:
                spd = float(item["speed"])
                if spd > MAX_SPEED + 1e-6:
                    speed_violations.append(f"{lid}({role}: speed={spd:.2f})")
            except (TypeError, ValueError):
                errors.append(f"[{lid}] 非法 speed 值: {item['speed']!r}")

        if "atempo" in item and item["atempo"] is not None:
            try:
                at = float(item["atempo"])
                if at > MAX_ATEMPO + 1e-6 or at < MIN_ATEMPO - 1e-6:
                    atempo_violations.append(f"{lid}({role}: atempo={at:.3f})")
            except (TypeError, ValueError):
                errors.append(f"[{lid}] 非法 atempo 值: {item['atempo']!r}")

        dur = item.get("duration") or item.get("dur")
        win = item.get("window_dur") or item.get("lip_span_dur") or item.get("max_dur")
        if win is None and item.get("t0") is not None and item.get("t1") is not None:
            try:
                win = float(item["t1"]) - float(item["t0"])
            except (TypeError, ValueError):
                win = None
        if dur is not None and win is not None:
            try:
                dur_f, win_f = float(dur), float(win)
                if dur_f > win_f + WINDOW_OVERFLOW_TOLERANCE_S:
                    window_overflows.append(f"{lid}({dur_f:.2f}s > 窗 {win_f:.2f}s)")
            except (TypeError, ValueError):
                pass

        if require_asr:
            asr_ok = item.get("asr_ok")
            asr_pass = item.get("asr_pass")
            asr_text = item.get("asr") or item.get("asr_text")
            if asr_ok is False or asr_pass is False or (asr_ok is None and asr_pass is None and not asr_text):
                asr_failures.append(lid)

    if missing_voice_ids:
        errors.append(f"存在未绑定 `voice_id` 的台词: {', '.join(missing_voice_ids[:6])}")

    # 1. Cross-character shared voice_id (HARD ERROR)
    for vid, roles in sorted(voice_to_roles.items()):
        if len(roles) > 1:
            errors.append(
                f"违反「一角一音色」：不同角色共用同一 voice_id `{vid}` -> {sorted(roles)}（严禁靠 pitch 变调冒充另一角色）"
            )

    # 2. Same character switching voice_id (HARD ERROR — covers VO vs on-screen mismatch)
    for role, vids in sorted(role_to_voices.items()):
        if len(vids) > 1:
            errors.append(
                f"角色 `{role}` 跨镜/画内外切换了多个 voice_id: {sorted(vids)}（同一角色含旁白必须锁死唯一音色）"
            )

    # 3. Non-zero pitch or cross-shot pitch drift (HARD ERROR)
    for role, pitches in sorted(role_to_pitches.items()):
        if len(pitches) > 1:
            errors.append(
                f"角色 `{role}` 跨镜变调（pitch={sorted(pitches)}），会导致声线串戏 —— 全片必须锁死 `pitch=0`"
            )
    if nonzero_pitch_items:
        errors.append(
            f"检测到非零 pitch 偏移（{', '.join(nonzero_pitch_items[:6])}）—— 为保声线真实与防串戏，请统一锁死 `pitch=0`"
        )

    # 4. Cross-shot emotion jumping
    for role, emotions in sorted(role_to_emotions.items()):
        if len(emotions) > 1:
            msg = (
                f"角色 `{role}` 跨镜跳切多个情绪预设（{sorted(emotions)}），易诱发 AI TTS 声线漂移 —— 请试听音色是否保持一致"
            )
            if allow_emotion_variants:
                warnings.append(msg)
            else:
                errors.append(msg)

    # 5. Speed / atempo limits
    if speed_violations:
        errors.append(
            f"语速超出上限 {MAX_SPEED}（{', '.join(speed_violations[:6])}）—— 压缩台词字数而非强行加速"
        )
    if atempo_violations:
        errors.append(
            f"后期 `atempo` 超出安全区间 [{MIN_ATEMPO}, {MAX_ATEMPO}]（{', '.join(atempo_violations[:6])}）—— 会挤扁中文介音"
        )

    # 6. Lip-sync window overflow
    if window_overflows:
        warnings.append(
            f"台词时长超出实测开口窗 >{WINDOW_OVERFLOW_TOLERANCE_S}s（{', '.join(window_overflows[:6])}）—— 检查是否需精简字数或借静默尾窗"
        )

    # 7. ASR gate
    if asr_failures:
        errors.append(
            f"以下条目未通过/缺少 ASR 核验记录: {', '.join(asr_failures[:8])}"
        )

    return {
        "errors": errors,
        "warnings": warnings,
        "metrics": {
            "total_lines": len(lines),
            "characters": len(role_to_voices),
            "unique_voices": len(voice_to_roles),
            "role_voice_map": {r: sorted(vs)[0] for r, vs in sorted(role_to_voices.items()) if vs},
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="多角色配音「一角一音色」与口型窗确定性门禁")
    ap.add_argument("file", nargs="?", help="voice_manifest.json 路径；缺省读 stdin")
    ap.add_argument("--strict", action="store_true", help="将 warning 也视为非零退出码")
    ap.add_argument("--require-asr", action="store_true", help="强制每条干声均含通过的 ASR 核验记录")
    ap.add_argument("--allow-emotion-variants", action="store_true", help="允许同角色多情绪预设（降级为 warning）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--lock-emotion", action="store_true", help="按旧版阻断多情绪预设")
    a = ap.parse_args()

    try:
        if a.file:
            raw = pathlib.Path(a.file).read_text(encoding="utf-8")
        elif not sys.stdin.isatty():
            raw = sys.stdin.read()
        else:
            ap.print_help()
            return 1
        payload = json.loads(raw)
    except Exception as exc:
        print(f"[ERROR] 无法解析 JSON 清单: {exc}", file=sys.stderr)
        return 1

    res = check_voice_manifest(
        payload,
        require_asr=a.require_asr,
        allow_emotion_variants=a.allow_emotion_variants or not a.lock_emotion,
    )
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
                f"voice_cast_check 通过（{m['total_lines']} 条干声 | "
                f"{m['characters']} 角 / {m['unique_voices']} 唯一音色 | pitch=0 & 声线锁死）"
            )
    if res["errors"] or (a.strict and res["warnings"]):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
