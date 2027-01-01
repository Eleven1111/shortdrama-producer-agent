#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""score_spotting.py — Stage 3/4/7 电影级点乐表与切点节奏拟合编译器（零第三方依赖）。

从 `production_manifest.json`（及可选 `timeline_ledger.json`）确定性计算：
  1. 0.01 BPM 梳状滤波切点节奏拟合（基于圆相位平均，排除转场字卡与静帧引入）；
  2. 对白密集度与开放气口地图（标出 ≥1.2s 无对白窗口，供主旋律/乐句呼吸进场）；
  3. 第一性原理配乐原型路由与 FlowMusic/Lyria 安全纯声学提示词（零作曲家姓名红线拦截）；
  4. Spot SFX 感知峰值前移调度表（onset_s = max(0, hit_s - peak_offset_s)）。

用法：
  python3 scripts/score_spotting.py production_manifest.json --out score_spotting.json
  python3 scripts/score_spotting.py production_manifest.json --ledger final_timeline_ledger.json --archetype degrading_pulse
"""
from __future__ import annotations

import argparse
import json
import math
import random
import pathlib
import re
import sys

if __package__:
    from . import assemble
else:
    import assemble

COMPOSER_FORBIDDEN_RE = re.compile(
    r"\b("
    r"hans\s+zimmer|zimmer|trent\s+reznor|atticus\s+ross|reznor|ryuichi\s+sakamoto|sakamoto|"
    r"joe\s+hisaishi|hisaishi|max\s+richter|ludwig\s+g[oö]ransson|goransson|"
    r"john\s+williams|ennio\s+morricone|morricone|j[oó]hann\s+j[oó]hannsson|"
    r"thomas\s+newman|alexandre\s+desplat|ramin\s+djawadi|howard\s+shore|"
    r"interstellar|inception|dune|social\s+network|spirited\s+away|merry\s+christmas\s+mr\s+lawrence"
    r")\b|汉斯[·\s]*季默|久石让|坂本龙一|特伦特[·\s]*雷诺|阿提克斯[·\s]*罗斯|马克斯[·\s]*里希特|路德维希[·\s]*戈兰松",
    re.IGNORECASE,
)

ARCHETYPES: dict[str, dict] = {
    "additive_ostinato": {
        "label": "催眠叠层压迫 (Additive Ostinato Pressure)",
        "bpm_range": [68, 90],
        "default_bpm": 78,
        "meter": "4/4",
        "dialogue_duck_db": -8.0,
        "prompt_template": (
            "dark minimalist cinematic score, {bpm} BPM, low pulsing cello ostinato over deep sub-bass drone, "
            "gradual orchestral brass and resonant low percussion layering every 8 bars, "
            "tense unresolved minor harmony, wide dark hall reverb, instrumental only, no vocals"
        ),
    },
    "intimate_negative_space": {
        "label": "留白与贴耳 (Intimate Negative Space)",
        "bpm_range": [52, 68],
        "default_bpm": 58,
        "meter": "rubato",
        "dialogue_duck_db": -6.5,
        "prompt_template": (
            "intimate close-mic felt piano solo, sparse slow {bpm} BPM rubato, "
            "long silent pauses between delicate incomplete minor seventh phrases, "
            "subtle warm room tone and soft low cello sustain underneath, muted highs, "
            "melancholic understated, instrumental only, no vocals"
        ),
    },
    "degrading_pulse": {
        "label": "劣化机械脉冲 (Degrading Mechanical Pulse)",
        "bpm_range": [76, 98],
        "default_bpm": 86,
        "meter": "4/4",
        "dialogue_duck_db": -7.5,
        "prompt_template": (
            "cold suspenseful minimalist underscore, precise mechanical {bpm} BPM muted analog synth pulse, "
            "slightly detuned warm piano motif gradually darkening through low-pass filter, "
            "subtle electrical hum and dry industrial clicks, sustained uneasy tension without climax, "
            "instrumental only, no vocals"
        ),
    },
    "lyrical_handoff": {
        "label": "旋律动机接力 (Lyrical Motif Handoff)",
        "bpm_range": [72, 104],
        "default_bpm": 84,
        "meter": "4/4",
        "dialogue_duck_db": -7.0,
        "prompt_template": (
            "warm expressive chamber orchestral score, {bpm} BPM, clear lyrical piano motif handing off "
            "to gentle woodwinds and warm legato strings, natural breathing rests, "
            "single emotional swell near three quarters then returning to solo piano, "
            "organic acoustic hall, instrumental only, no vocals"
        ),
    },
    "accumulating_suspension": {
        "label": "悬置下行弦乐 (Accumulating Harmonic Suspension)",
        "bpm_range": [60, 76],
        "default_bpm": 66,
        "meter": "4/4",
        "dialogue_duck_db": -7.5,
        "prompt_template": (
            "poignant minimalist string ensemble, {bpm} BPM, slow descending cello bassline "
            "with accumulating viola and violin harmonic suspensions, rich dark timbre, "
            "restrained sorrowful momentum, intimate concert hall decay, instrumental only, no vocals"
        ),
    },
    "kinetic_displaced": {
        "label": "错拍动能推进 (Displaced Kinetic Percussion)",
        "bpm_range": [108, 132],
        "default_bpm": 118,
        "meter": "4/4",
        "dialogue_duck_db": -8.5,
        "prompt_template": (
            "kinetic high-tension thriller cue, {bpm} BPM, urgent staccato bowed strings with "
            "syncopated dry percussion hits and deep resonant drum accents, tight rhythmic drive, "
            "crisp sudden stop ending, modern film mix, instrumental only, no vocals"
        ),
    },
}


def find_forbidden_composer_names(text: str) -> list[str]:
    """检测提示词或配乐说明中是否泄漏真实作曲家或电影名（Flow/Lyria 风控红线）。"""
    if not text:
        return []
    return sorted({m.group(0).strip() for m in COMPOSER_FORBIDDEN_RE.finditer(text)})


def fit_cut_tempo_candidates(
    event_times: list[float],
    *,
    bpm_lo: float = 60.0,
    bpm_hi: float = 140.0,
    top_k: int = 3,
) -> list[dict]:
    """纯标准库 0.01 BPM 梳状滤波节奏拟合（基于切点/重拍时间戳的圆相位对齐）。"""
    pts = sorted(t for t in event_times if math.isfinite(t) and t > 0.0)
    if len(pts) < 3:
        return []

    n = float(len(pts))
    coarse: list[tuple[float, float]] = []
    steps = int(round((bpm_hi - bpm_lo) / 0.25)) + 1
    for i in range(steps):
        bpm = bpm_lo + i * 0.25
        beat = 60.0 / bpm
        two_pi_over_beat = 2.0 * math.pi / beat
        c_sum = sum(math.cos(two_pi_over_beat * t) for t in pts)
        s_sum = sum(math.sin(two_pi_over_beat * t) for t in pts)
        r_val = math.hypot(c_sum / n, s_sum / n)
        coarse.append((r_val, bpm))
    coarse.sort(key=lambda x: x[0], reverse=True)

    picked: list[dict] = []
    for _, b0 in coarse:
        if any(abs(b0 - p["bpm"]) < 4.0 for p in picked):
            continue
        best: dict | None = None
        lo = max(bpm_lo, b0 - 0.35)
        hi = min(bpm_hi, b0 + 0.35)
        fine_steps = int(round((hi - lo) / 0.01)) + 1
        for j in range(fine_steps):
            bpm = lo + j * 0.01
            beat = 60.0 / bpm
            two_pi_over_beat = 2.0 * math.pi / beat
            c_sum = sum(math.cos(two_pi_over_beat * t) for t in pts)
            s_sum = sum(math.sin(two_pi_over_beat * t) for t in pts)
            phi = math.atan2(s_sum / n, c_sum / n)
            t0 = (phi / (2.0 * math.pi)) * beat
            if t0 < 0.0:
                t0 += beat
            mean_err = sum(abs(((t - t0 + 0.5 * beat) % beat) - 0.5 * beat) for t in pts) / n
            mean_ms = mean_err * 1000.0
            if best is None or mean_ms < best["mean_error_ms"]:
                r_fine = math.hypot(c_sum / n, s_sum / n)
                best = {
                    "bpm": round(bpm, 2),
                    "t0_s": round(t0, 4),
                    "mean_error_ms": round(mean_ms, 2),
                    "coherence": round(r_fine, 4),
                }
        if best is not None:
            picked.append(best)
        if len(picked) >= top_k:
            break
    return picked


def random_cut_p(events, best, trials=99):
    """Compare the same tempo search against uniform cuts of equal count and span."""
    points = sorted(t for t in events if math.isfinite(t) and t > 0)
    if len(points) < 5 or points[0] == points[-1]:
        return 1.0
    rng = random.Random(71)
    wins = 0
    for _ in range(trials):
        sample = [points[0], points[-1]] + [
            rng.uniform(points[0], points[-1]) for _ in points[2:]]
        control = fit_cut_tempo_candidates(sample, top_k=1)[0]
        wins += control["mean_error_ms"] <= best["mean_error_ms"]
    return (wins + 1) / (trials + 1)


def compute_dialogue_pockets(
    speech_windows: list[tuple[float, float]],
    total_dur_s: float,
    *,
    min_pocket_s: float = 1.2,
) -> dict:
    """计算对白占用率与可进主旋律的开放气口（≥ min_pocket_s 无对白窗口）。"""
    if total_dur_s <= 0.0:
        return {"speech_ratio": 0.0, "speech_s": 0.0, "open_pockets": []}

    clamped = sorted(
        (max(0.0, min(total_dur_s, a)), max(0.0, min(total_dur_s, b)))
        for a, b in speech_windows
        if b > a
    )
    merged: list[list[float]] = []
    for a, b in clamped:
        if merged and a <= merged[-1][1] + 0.05:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])

    speech_s = sum(b - a for a, b in merged)
    pockets: list[dict] = []
    cursor = 0.0
    for a, b in merged:
        if a - cursor >= min_pocket_s:
            pockets.append({"start_s": round(cursor, 3), "end_s": round(a, 3), "duration_s": round(a - cursor, 3)})
        cursor = max(cursor, b)
    if total_dur_s - cursor >= min_pocket_s:
        pockets.append({"start_s": round(cursor, 3), "end_s": round(total_dur_s, 3), "duration_s": round(total_dur_s - cursor, 3)})

    return {
        "speech_ratio": round(speech_s / total_dur_s, 4),
        "speech_s": round(speech_s, 3),
        "merged_speech": [[round(a, 3), round(b, 3)] for a, b in merged],
        "open_pockets": pockets,
    }


def schedule_sfx_cues(sfx_cues: list[dict], total_dur_s: float) -> tuple[list[dict], list[str]]:
    """按感知峰值前移律计算 Spot SFX 的实际起点（onset_s = max(0, hit_s - peak_offset_s)）。"""
    scheduled: list[dict] = []
    warnings: list[str] = []
    for idx, cue in enumerate(sfx_cues):
        if not isinstance(cue, dict):
            continue
        cid = str(cue.get("id") or f"sfx_{idx + 1:02d}")
        hit_s = float(cue.get("hit_s", 0.0))
        peak_offset_s = float(cue.get("peak_offset_s", 0.0))
        if peak_offset_s < 0.0:
            warnings.append(f"{cid}: peak_offset_s={peak_offset_s} 为负，已归零处理")
            peak_offset_s = 0.0
        raw_onset = hit_s - peak_offset_s
        if raw_onset < 0.0:
            warnings.append(f"{cid}: hit_s({hit_s:.3f}) - peak_offset_s({peak_offset_s:.3f}) < 0，起音已截断至 0.0s")
        onset_s = max(0.0, raw_onset)
        if total_dur_s > 0.0 and hit_s > total_dur_s + 0.05:
            warnings.append(f"{cid}: hit_s({hit_s:.3f}s) 超出全片时长 {total_dur_s:.3f}s")
        scheduled.append({
            "id": cid,
            "file": cue.get("file"),
            "hit_s": round(hit_s, 4),
            "peak_offset_s": round(peak_offset_s, 4),
            "onset_s": round(onset_s, 4),
            "gain_db": float(cue.get("gain_db", -3.0)),
        })
    return scheduled, warnings


def recommend_archetype(
    *,
    genre_hint: str,
    cut_rate: float,
    speech_ratio: float,
    explicit: str | None = None,
) -> str:
    """基于戏剧类型、剪辑密度与对白占比，路由至六大第一性原理配乐原型之一。"""
    if explicit and explicit in ARCHETYPES:
        return explicit
    g = (genre_hint or "").lower()
    if any(k in g for k in ("action", "动作", "警匪", "反转", "kinetic", "chase", "追逐")):
        return "kinetic_displaced"
    if any(k in g for k in ("suspense", "thriller", "悬疑", "科技", "犯罪", "黑客", "商战", "noir")):
        return "degrading_pulse"
    if any(k in g for k in ("epic", "sci-fi", "科幻", "史诗", "倒计时", "末日")):
        return "additive_ostinato"
    if any(k in g for k in ("tragedy", "悲剧", "宿命", "失落", "沉思")):
        return "accumulating_suspension"
    if any(k in g for k in ("animation", "动画", "治愈", "成长", "温情", "情感")):
        return "lyrical_handoff"
    if cut_rate >= 0.45:
        return "kinetic_displaced"
    if speech_ratio >= 0.45:
        return "intimate_negative_space"
    return "degrading_pulse"


def build_spotting_sheet(
    manifest: dict,
    manifest_dir: pathlib.Path,
    *,
    ledger: dict | None = None,
    explicit_archetype: str | None = None,
) -> dict:
    """从 production_manifest.json（及可选 timeline_ledger.json）生成确定性点乐表。"""
    plan = assemble.build_cinema_plan(manifest, manifest_dir)
    fps = plan["fps"]

    cuts: list[float] = []
    impact_beats: list[float] = []
    silence_windows: list[tuple[float, float]] = []
    speech_windows: list[tuple[float, float]] = []

    if ledger and isinstance(ledger.get("segments"), list):
        total_dur_s = float(ledger.get("duration_s") or 0.0)
        shots_by_id = {s["id"]: s for s in (manifest.get("shots") or []) if s.get("id")}
        for seg in ledger["segments"]:
            kind = seg.get("kind")
            t0 = float(seg.get("start_s", 0.0))
            t1 = float(seg.get("end_s", 0.0))
            if kind == "shot":
                if t0 > 0.0:
                    cuts.append(t0)
                sh = shots_by_id.get(seg.get("id") or "") or {}
                if (sh.get("editorial") or {}).get("impact_beat"):
                    impact_beats.append(t0)
                for dw in seg.get("dialogue_windows") or []:
                    speech_windows.append((float(dw["start_s"]), float(dw["end_s"])))
        for sw in ledger.get("silence_windows") or []:
            if isinstance(sw, (list, tuple)) and len(sw) == 2:
                silence_windows.append((float(sw[0]), float(sw[1])))
    else:
        cursor = 0.0
        for item in plan["items"]:
            dur = assemble.planned_duration(item, fps)
            if item["kind"] == "card":
                if item.get("silence_full"):
                    silence_windows.append((cursor, cursor + dur))
            else:
                if cursor > 0.0:
                    cuts.append(cursor)
                sh = item["shot"]
                if (sh.get("editorial") or {}).get("impact_beat"):
                    impact_beats.append(cursor)
                if item.get("silence_bed"):
                    silence_windows.append((cursor, cursor + dur))
                sw_rel = item.get("silence_window_rel")
                if isinstance(sw_rel, (list, tuple)) and len(sw_rel) == 2:
                    w0 = float(sw_rel[0])
                    w1 = float(sw_rel[1]) if sw_rel[1] is not None else dur
                    silence_windows.append((cursor + w0, cursor + w1))
                for ln in sh.get("dialogue") or []:
                    t0 = float(ln.get("t0") or 0.0)
                    t1 = float(ln.get("t1") if ln.get("t1") is not None else dur)
                    if t1 > t0:
                        speech_windows.append((cursor + t0, cursor + t1))
            cursor += dur
        total_dur_s = round(cursor, 4)

    fit_events = impact_beats if len(impact_beats) >= 3 else cuts
    tempo_cands = fit_cut_tempo_candidates(fit_events)
    p_random = random_cut_p(fit_events, tempo_cands[0]) if tempo_cands else None
    pockets = compute_dialogue_pockets(speech_windows, total_dur_s)

    meta = manifest.get("meta") or {}
    spotting_cfg = manifest.get("audio_spotting") or {}
    genre_hint = " ".join(
        str(x) for x in (meta.get("genre"), meta.get("style"), manifest.get("title"), spotting_cfg.get("mood")) if x
    )
    cut_rate = len(cuts) / max(1.0, total_dur_s)
    arch_id = recommend_archetype(
        genre_hint=genre_hint,
        cut_rate=cut_rate,
        speech_ratio=pockets["speech_ratio"],
        explicit=explicit_archetype or spotting_cfg.get("archetype"),
    )
    arch = ARCHETYPES[arch_id]

    # Choose target BPM: prefer top comb-filter candidate if coherent and inside reasonable window
    chosen_bpm = arch["default_bpm"]
    tempo_mode = "archetype_default"
    if arch["meter"] == "rubato":
        tempo_mode = "rubato_free"
    elif tempo_cands and p_random <= .05 and tempo_cands[0]["mean_error_ms"] <= 75.0:
        cand_bpm = tempo_cands[0]["bpm"]
        lo, hi = arch["bpm_range"]
        if lo <= cand_bpm <= hi:
            chosen_bpm = round(cand_bpm)
            tempo_mode = "cut_aligned"
        elif lo <= cand_bpm * 0.5 <= hi:
            chosen_bpm = round(cand_bpm * 0.5)
            tempo_mode = "cut_aligned_half_time"
        elif lo <= cand_bpm * 2.0 <= hi:
            chosen_bpm = round(cand_bpm * 2.0)
            tempo_mode = "cut_aligned_double_time"

    flow_prompt = arch["prompt_template"].format(bpm=chosen_bpm)
    leaked_names = find_forbidden_composer_names(flow_prompt)

    sfx_sched, sfx_warnings = schedule_sfx_cues(spotting_cfg.get("sfx_cues") or [], total_dur_s)

    return {
        "title": manifest.get("title", "Untitled"),
        "duration_s": round(total_dur_s, 4),
        "random_cut_p": p_random,
        "cut_count": len(cuts),
        "cut_rate_per_s": round(cut_rate, 3),
        "cuts_s": [round(t, 4) for t in cuts],
        "impact_beats_s": [round(t, 4) for t in impact_beats],
        "silence_windows_s": [[round(a, 3), round(b, 3)] for a, b in silence_windows],
        "tempo_candidates": tempo_cands,
        "recommended_bpm": chosen_bpm,
        "tempo_mode": tempo_mode,
        "dialogue_map": pockets,
        "archetype": {
            "id": arch_id,
            "label": arch["label"],
            "meter": arch["meter"],
            "recommended_duck_db": arch["dialogue_duck_db"],
            "flowmusic_prompt": flow_prompt,
            "composer_guard_clean": len(leaked_names) == 0,
        },
        "sfx_schedule": sfx_sched,
        "warnings": sfx_warnings,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="电影级点乐表与切点节奏拟合编译器")
    ap.add_argument("manifest", help="production_manifest.json 路径")
    ap.add_argument("--ledger", help="可选：实测 timeline_ledger.json 路径")
    ap.add_argument("--archetype", choices=sorted(ARCHETYPES.keys()), help="可选：显式指定第一性原理配乐原型")
    ap.add_argument("--out", help="可选：输出 score_spotting.json 路径")
    args = ap.parse_args()

    mpath = pathlib.Path(args.manifest).expanduser().resolve()
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    ledger = None
    if args.ledger:
        lpath = pathlib.Path(args.ledger).expanduser().resolve()
        ledger = json.loads(lpath.read_text(encoding="utf-8"))

    sheet = build_spotting_sheet(manifest, mpath.parent, ledger=ledger, explicit_archetype=args.archetype)
    payload = json.dumps(sheet, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        out_p = pathlib.Path(args.out).expanduser().resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(payload, encoding="utf-8")
        print(
            f"score_spotting [ok]: archetype={sheet['archetype']['id']} | "
            f"bpm={sheet['recommended_bpm']} ({sheet['tempo_mode']}) | "
            f"pockets={len(sheet['dialogue_map']['open_pockets'])} | out={out_p}"
        )
    else:
        print(payload, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
