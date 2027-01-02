#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""assemble.py — Stage 7 电影级本地母带合成器（ffmpeg/ffprobe + Pillow，零收费 API）。

读取 `production_manifest.json`，一键完成全片母带装配与机器账本输出：
  1. 20ms WAV 音量活动窗估计（`extract_lip_spans`）与台词 `atempo <= 1.06` 对位；
  2. 原生 SFX 保留、J/L-Cut 跨镜延展（`budget_extra_s`）、BGM 动态压低（`-7 dB` 档）与绝对静音真空窗；
  3. Pillow 高清字幕条 + 极简纯黑呼吸转场卡 / 片头片尾卡（零 `ffmpeg drawtext` 依赖）；
  4. 严格 CFR 24fps、零黑边缩放、48kHz 立体声双遍响度收窄（`mean ≈ -20 dB`, `peak <= -1.5 dBFS`）；
  5. 机器实测输出 `timeline_ledger.json`（含 `ffprobe` 累加时间线、切点数组、SHA256 与响度指标）。

用法：
  python3 scripts/assemble.py production_manifest.json --out final.mp4 --dry-run
  python3 scripts/assemble.py production_manifest.json --out final.mp4 --qa-sheet qa/qa_sheet.jpg
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import warnings as pywarnings
import wave

if __package__:
    from . import common_io, continuity_contract
else:
    import common_io
    import continuity_contract


def require_tool(name: str) -> str:
    p = shutil.which(name)
    if not p:
        raise RuntimeError(f"缺少依赖命令 `{name}`，请确认已安装并在 PATH 中")
    return p


def probe_video_info(video_path: pathlib.Path) -> dict:
    ffprobe = require_tool("ffprobe")
    proc = subprocess.run(
        [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(video_path)],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe 失败 ({video_path}): {proc.stderr.strip()}")
    data = json.loads(proc.stdout)
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    # AAC padding can make a container longer than its picture.
    dur = float((v or a or {}).get("duration") or data.get("format", {}).get("duration") or 0.0)
    return {
        "duration_s": dur,
        "frame_count": int((v or {}).get("nb_frames") or 0),
        "width": int(v["width"]) if v and v.get("width") else 0,
        "height": int(v["height"]) if v and v.get("height") else 0,
        "has_audio": a is not None,
    }


def _encoded_frames(path: pathlib.Path) -> int:
    # These are our own CFR MP4 files. Missing nb_frames means the edit is
    # empty or unusable. Never silently switch back to container seconds.
    count = probe_video_info(path)["frame_count"]
    if count <= 0:
        raise ValueError(f"{path}: 未输出有效视频帧，请检查裁剪范围")
    return count


def measure_audio_loudness(media_path: pathlib.Path, ffmpeg_bin: str = "ffmpeg") -> tuple[float, float]:
    proc = subprocess.run(
        [ffmpeg_bin, "-i", str(media_path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    )
    mean_m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", proc.stderr)
    max_m = re.search(r"max_volume:\s*([-\d.]+)\s*dB", proc.stderr)
    mean_db = float(mean_m.group(1)) if mean_m else -91.0
    max_db = float(max_m.group(1)) if max_m else -91.0
    return mean_db, max_db


def measure_ebu_r128(media_path: pathlib.Path, ffmpeg_bin: str = "ffmpeg") -> dict:
    """用 FFmpeg 原生 loudnorm 测量 EBU R128 积分响度 (LUFS)、真峰值 (dBTP) 与动态范围 (LRA)。"""
    proc = subprocess.run(
        [
            ffmpeg_bin, "-hide_banner", "-nostats", "-i", str(media_path),
            "-af", "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json",
            "-f", "null", "-",
        ],
        capture_output=True, text=True, check=False,
    )
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", proc.stderr, re.DOTALL)
    if not m:
        return {"lufs": None, "true_peak_dbtp": None, "lra_lu": None}
    try:
        data = json.loads(m.group(0))
        def _num(val: object) -> float | None:
            try:
                f = float(val)
                return round(f, 2) if math.isfinite(f) else None
            except (TypeError, ValueError):
                return None
        return {
            "lufs": _num(data.get("input_i")),
            "true_peak_dbtp": _num(data.get("input_tp")),
            "lra_lu": _num(data.get("input_lra")),
        }
    except ValueError:
        return {"lufs": None, "true_peak_dbtp": None, "lra_lu": None}


def _merge_windows(windows: list[tuple[float, float]], gap_s: float = 0.05) -> list[tuple[float, float]]:
    valid = sorted((max(0.0, float(a)), float(b)) for a, b in windows if float(b) > float(a))
    merged: list[list[float]] = []
    for a, b in valid:
        if merged and a <= merged[-1][1] + gap_s:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [(a, b) for a, b in merged]


def _smooth_window_env_expr(windows: list[tuple[float, float]], pre_s: float, post_s: float) -> str:
    """构造无阶跃咔哒声的 FFmpeg 分段线性包络表达式（0 → 1 平滑斜坡）。"""
    merged = _merge_windows(windows, gap_s=max(0.02, pre_s + post_s))
    if not merged:
        return "0"
    pre = max(0.005, float(pre_s))
    post = max(0.005, float(post_s))
    terms: list[str] = []
    for a, b in merged:
        r_in = f"clip((t-{a - pre:.3f})/{pre:.3f},0,1)"
        r_out = f"clip(({b + post:.3f}-t)/{post:.3f},0,1)"
        terms.append(f"min({r_in},{r_out})")
    joined = "+".join(terms)
    return joined if len(terms) == 1 else f"min(1,{joined})"


def build_smooth_bgm_volume_expr(
    base_linear: float,
    duck_linear: float,
    speech_windows: list[tuple[float, float]],
    silence_windows: list[tuple[float, float]],
    *,
    pre_ramp_s: float = 0.20,
    post_ramp_s: float = 0.30,
    silence_ramp_s: float = 0.015,
) -> str:
    """平滑心理声学闪避 + 15ms 防咔哒静音真空窗表达式（替代 0ms 硬阶跃）。"""
    sp_env = _smooth_window_env_expr(speech_windows, pre_ramp_s, post_ramp_s)
    sil_env = _smooth_window_env_expr(silence_windows, silence_ramp_s, silence_ramp_s)
    delta = base_linear - duck_linear
    if sp_env == "0":
        ducked = f"{base_linear:.4f}"
    else:
        ducked = f"({base_linear:.4f}-({delta:.4f})*{sp_env})"
    if sil_env == "0":
        return ducked
    return f"({ducked}*(1-{sil_env}))"


def extract_lip_spans(
    wav_path: pathlib.Path,
    *,
    step_ms: int = 20,
    thresh_db: float = -34.0,
    merge_gap_s: float = 0.22,
    min_span_s: float = 0.18,
) -> list[list[float]]:
    """Estimate RMS activity from PCM 16-bit WAV audio. This cannot observe mouth motion."""
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        nframes = wf.getnframes()
        nch = wf.getnchannels()
        raw = wf.readframes(nframes)
    total_samples = len(raw) // 2
    samples = struct.unpack(f"<{total_samples}h", raw)
    if nch > 1:
        samples = samples[::nch]

    step = max(1, int(sr * step_ms / 1000))
    thresh_amp = 32768.0 * (10.0 ** (thresh_db / 20.0))
    active: list[list[float]] = []
    for i in range(0, len(samples), step):
        chunk = samples[i : i + step]
        if not chunk:
            continue
        rms = (sum(x * x for x in chunk) / len(chunk)) ** 0.5
        if rms >= thresh_amp:
            t0 = i / sr
            t1 = (i + len(chunk)) / sr
            if active and (t0 - active[-1][1]) <= merge_gap_s:
                active[-1][1] = t1
            else:
                active.append([t0, t1])
    return [[round(a, 2), round(b, 2)] for a, b in active if (b - a) >= min_span_s]


def _find_cjk_font(size: int, light: bool = False):
    from PIL import ImageFont  # type: ignore

    candidates = [
        ("/System/Library/Fonts/PingFang.ttc", 1 if light else 2),
        ("/System/Library/Fonts/PingFang.ttc", 0),
        ("/System/Library/Fonts/STHeiti Light.ttc" if light else "/System/Library/Fonts/STHeiti Medium.ttc", 0),
        ("/System/Library/Fonts/Hiragino Sans GB.ttc", 0),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),

    ]
    for path, idx in candidates:
        if pathlib.Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size, index=idx)
            except Exception:
                try:
                    return ImageFont.truetype(path, size=size)
                except Exception:
                    pass
    pywarnings.warn("未找到中文字体，字幕或字卡可能出现方框，请安装 Noto Sans CJK", RuntimeWarning)
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size=size)
    except OSError:
        return ImageFont.load_default()


def render_breath_card(
    out_png: pathlib.Path,
    text: str,
    *,
    width: int = 1920,
    height: int = 1080,
    font_size: int = 34,
    tracking: int = 14,
) -> None:
    from PIL import Image, ImageDraw  # type: ignore

    img = Image.new("RGB", (width, height), (6, 9, 13))
    draw = ImageDraw.Draw(img)
    font = _find_cjk_font(font_size, light=True)
    glyphs = list(text) or [" "]
    widths = [draw.textbbox((0, 0), ch, font=font)[2] - draw.textbbox((0, 0), ch, font=font)[0] for ch in glyphs]
    max_h = max(draw.textbbox((0, 0), ch, font=font)[3] - draw.textbbox((0, 0), ch, font=font)[1] for ch in glyphs)
    total_w = sum(widths) + tracking * max(0, len(glyphs) - 1)
    x = (width - total_w) / 2
    y = (height - max_h) / 2 - 4
    for ch, gw in zip(glyphs, widths):
        draw.text((x, y), ch, font=font, fill=(214, 224, 234))
        x += gw + tracking
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png)


def render_title_card(
    out_png: pathlib.Path,
    main_text: str,
    sub_text: str = "",
    *,
    width: int = 1920,
    height: int = 1080,
    main_size: int = 62,
    sub_size: int = 26,
) -> None:
    from PIL import Image, ImageDraw  # type: ignore

    img = Image.new("RGB", (width, height), (6, 9, 13))
    draw = ImageDraw.Draw(img)
    fm = _find_cjk_font(main_size)
    mb = draw.textbbox((0, 0), main_text, font=fm)
    mw, mh = mb[2] - mb[0], mb[3] - mb[1]
    if sub_text:
        fs = _find_cjk_font(sub_size)
        sb = draw.textbbox((0, 0), sub_text, font=fs)
        sw = sb[2] - sb[0]
        draw.text(((width - mw) / 2, height / 2 - mh - 18), main_text, font=fm, fill=(230, 238, 246))
        draw.line([(width / 2 - 140, height / 2 + 4), (width / 2 + 140, height / 2 + 4)], fill=(217, 43, 58), width=2)
        draw.text(((width - sw) / 2, height / 2 + 24), sub_text, font=fs, fill=(154, 174, 194))
    else:
        draw.text(((width - mw) / 2, (height - mh) / 2), main_text, font=fm, fill=(216, 226, 236))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png)


def render_sub_png(
    out_png: pathlib.Path,
    sub_text: str,
    *,
    width: int = 1920,
    height: int = 1080,
    font_size: int | None = None,
) -> None:
    from PIL import Image, ImageDraw, ImageFilter  # type: ignore

    fsize = font_size or max(28, int(round(height * (40 / 1080))))
    base = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d_sh = ImageDraw.Draw(shadow)
    # Measure actual glyphs, including mixed CJK/Latin lines and manual breaks.
    for size in range(fsize, 0, -1):
        f = _find_cjk_font(size)
        lines = []
        for paragraph in sub_text.split("\n"):
            line = ""
            for char in paragraph:
                if line and d_sh.textlength(line + char, font=f) > width * .9:
                    lines.append(line)
                    line = ""
                line += char
            lines.append(line)
        caption = "\n".join(lines)
        bb = d_sh.multiline_textbbox((0, 0), caption, font=f, align="center")
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        if tw <= width * .9 and th <= height * .8:
            break
    else:
        raise ValueError("字幕无法容纳，请拆分对白")
    margin_bottom = int(round(height * (82 / 1080)))
    x, y = (width - tw) / 2, height - margin_bottom - th
    d_sh.rounded_rectangle([x - 24, y - 9, x + tw + 24, y + th + 14], radius=8, fill=(5, 8, 12, 150))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=3))
    base = Image.alpha_composite(base, shadow)
    d = ImageDraw.Draw(base)
    if len(lines) > 1 or size != fsize:
        x, y = x - bb[0], y - bb[1]
    for dx, dy in [(-2, 0), (2, 0), (0, -2), (0, 2), (2, 2)]:
        d.text((x + dx, y + dy), caption, font=f, align="center", fill=(6, 9, 13, 220))
    d.text((x, y), caption, font=f, align="center", fill=(244, 247, 250, 255))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    base.save(out_png)


def _resolve_ai_disclosure(
    manifest: dict,
    *,
    ai_disclosure_label: str | None = None,
    ai_disclosure_meta: bool = False,
) -> dict | None:
    raw = (manifest.get("compliance") or {}).get("ai_disclosure")
    cfg = raw if isinstance(raw, dict) else {}
    enabled = bool(cfg.get("enabled", False))
    position = str(cfg.get("position") or "top-right").strip().lower()
    if position not in ("top-right", "bottom-right", "top-left", "bottom-left"):
        raise ValueError(f"compliance.ai_disclosure.position 不支持: {position!r}")
    explicit_label = str(cfg.get("explicit_label") or "").strip()
    implicit_metadata = bool(cfg.get("implicit_metadata", True)) if enabled else False
    duration_s = float(cfg["duration_s"]) if cfg.get("duration_s") is not None else None
    font_size_px = int(cfg["font_size_px"]) if cfg.get("font_size_px") is not None else None

    if ai_disclosure_label is not None:
        lbl = ai_disclosure_label.strip()
        if not lbl:
            raise ValueError("--ai-disclosure-label 不能为空")
        enabled = True
        explicit_label = lbl
        implicit_metadata = True
    elif ai_disclosure_meta:
        enabled = True
        implicit_metadata = True
        if not cfg.get("enabled"):
            explicit_label = ""

    if not enabled:
        return None
    meta_label = explicit_label or "AI生成内容"
    out = {
        "enabled": True,
        "explicit_label": explicit_label,
        "implicit_metadata": implicit_metadata,
        "meta_label": meta_label,
        "position": position,
    }
    if duration_s is not None:
        out["duration_s"] = duration_s
    if font_size_px is not None:
        out["font_size_px"] = font_size_px
    return out


def render_ai_disclosure_badge(
    out_png: pathlib.Path,
    label: str,
    *,
    width: int = 1920,
    height: int = 1080,
    position: str = "top-right",
    font_size_px: int | None = None,
) -> None:
    """Render a compliant corner AI-content disclosure badge PNG (GB 45438-2025: >=5% short side)."""
    from PIL import Image, ImageDraw  # type: ignore

    base = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(base)
    margin = max(4, int(round(min(width, height) * 0.028)))
    max_text_w = max(16, width - margin * 2 - 12)
    min_gb_px = max(10, int(round(min(width, height) * 0.05)))
    fsize = font_size_px if font_size_px is not None else min_gb_px
    for size in range(fsize, 7, -1):
        font = _find_cjk_font(size)
        bb = draw.textbbox((0, 0), label, font=font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        if tw <= max_text_w:
            fsize = size
            break
    else:
        font = _find_cjk_font(8)
        bb = draw.textbbox((0, 0), label, font=font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]

    if fsize < min_gb_px:
        import sys as _sys
        print(f"[WARN] AI disclosure badge font shrunk to {fsize}px (< {min_gb_px}px GB 45438-2025 5% short-side floor) to fit label width", file=_sys.stderr)
    pad_x = max(5, int(round(fsize * 0.55)))
    pad_y = max(3, int(round(fsize * 0.30)))
    bw = tw + pad_x * 2
    bh = th + pad_y * 2
    x = margin if "left" in position else max(0, width - margin - bw)
    y = margin if "top" in position else max(0, height - margin - bh)
    radius = max(3, min(8, bh // 3))
    draw.rounded_rectangle([x, y, x + bw, y + bh], radius=radius, fill=(8, 12, 18, 145))
    draw.text((x + pad_x - bb[0], y + pad_y - bb[1]), label, font=font, fill=(242, 245, 248, 215))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    base.save(out_png)


def _resolve_path(raw: str | None, base_dir: pathlib.Path) -> pathlib.Path | None:
    if not raw:
        return None
    p = pathlib.Path(raw)
    return p if p.is_absolute() else (base_dir / p)


def _clean_sub_text(t: str) -> str:
    return t.replace(" AI ", "AI").replace(" CEO ", "CEO").strip()


def _atempo_chain(speed: float) -> str:
    if abs(speed - 1.0) < 1e-3:
        return "anull"
    parts: list[str] = []
    rem = speed
    while rem > 2.0:
        parts.append("atempo=2.0")
        rem /= 2.0
    while rem < 0.5:
        parts.append("atempo=0.5")
        rem /= 0.5
    parts.append(f"atempo={rem:.4f}")
    return ",".join(parts)


def build_cinema_plan(
    manifest: dict,
    manifest_dir: pathlib.Path,
    *,
    videos_dir: pathlib.Path | None = None,
    sound_bed_path: pathlib.Path | None = None,
    bed_db: float | None = None,
    fps: int | None = None,
    width: int | None = None,
    height: int | None = None,
) -> dict:
    """Build deterministic cinema assembly plan (Timeline + Audio Events + Silence/Speech Windows)."""
    target_fps = fps or int(manifest.get("fps") or 24)
    if target_fps <= 0:
        raise ValueError("fps 必须大于零")
    shots = manifest.get("shots") or []
    if not shots:
        raise ValueError("production_manifest.json 中 shots 为空")

    meta = manifest.get("meta") or {}
    ratio = str(meta.get("aspect_ratio") or shots[0].get("aspect_ratio") or "9:16")
    def_w, def_h = (1080, 1920) if ratio == "9:16" else (1920, 1080)
    target_w = width or int(meta.get("width") or def_w)
    target_h = height or int(meta.get("height") or def_h)

    errors, _ = continuity_contract.check_contract(manifest)
    if errors:
        raise ValueError("\n".join(errors))
    shots_by_id = {s["id"]: s for s in shots if s.get("id")}
    cards_by_id = {c["id"]: c for c in (manifest.get("cards") or []) if isinstance(c, dict) and c.get("id")}

    if len(shots_by_id) != len(shots):
        raise ValueError("素材 id 缺失或重复，复用镜头请通过 timeline 声明")
    raw_timeline = manifest.get("timeline")
    seq: list[dict] = []
    if isinstance(raw_timeline, list) and raw_timeline:
        if any(not isinstance(x, dict) or not x.get("id") for x in raw_timeline):
            raise ValueError("timeline 存在无效条目或缺少 id")
        seq = raw_timeline
    else:
        for s in shots:
            ed = s.get("editorial") or {}
            if ed.get("interstitial_before"):
                cid = f"card_pre_{s['id']}"
                cards_by_id[cid] = {
                    "id": cid,
                    "kind": "breath",
                    "text": str(ed["interstitial_before"]),
                    "duration_s": 1.0,
                    "fade_s": 0.25,
                }
                seq.append({"kind": "card", "id": cid})
            seq.append({"kind": "shot", "id": s["id"]})

    spotting = manifest.get("audio_spotting") or {}
    sound_bed_meta = manifest.get("sound_bed") or {}
    resolved_score = sound_bed_path
    if resolved_score is None:
        raw_score = spotting.get("score_file") or sound_bed_meta.get("file")
        resolved_score = _resolve_path(raw_score, manifest_dir)

    if bed_db is not None:
        bgm_base_lin = round(10.0 ** (bed_db / 20.0), 4)
        bgm_duck_lin = round(bgm_base_lin * (10.0 ** (-7.0 / 20.0)), 4)
    elif spotting.get("bgm_base_linear") is not None:
        bgm_base_lin = float(spotting["bgm_base_linear"])
        bgm_duck_lin = float(spotting.get("bgm_duck_linear") or (bgm_base_lin * 0.37))
    else:
        db = float(spotting.get("bed_db") or sound_bed_meta.get("gain_db") or -22.0)
        bgm_base_lin = round(10.0 ** (db / 20.0), 4)
        duck_db = float(spotting.get("speech_duck_db") or -7.0)
        bgm_duck_lin = round(bgm_base_lin * (10.0 ** (duck_db / 20.0)), 4)

    resolved_items: list[dict] = []
    for idx, entry in enumerate(seq):
        kind = entry.get("kind", "shot")
        eid = entry["id"]
        if kind not in ("card", "shot"):
            raise ValueError(f"timeline 类型不支持 {kind}")
        if kind == "card":
            c = cards_by_id.get(eid)
            if not c:
                raise ValueError(f"timeline 引用了未定义的 card `{eid}`")
            if "dur" in entry:
                raise ValueError(f"{eid}: 字卡时长请在 cards 中声明 duration_s")
            dur = float(c.get("duration_s", 1.0))
            if not math.isfinite(dur) or round(dur * target_fps) < 1:
                raise ValueError(f"{eid}: 转场卡时长不足一帧")
            resolved_items.append({
                "idx": idx,
                "kind": "card",
                "id": eid,
                "card": c,
                "silence_full": bool(entry.get("silence_full") or c.get("silence_full")),
            })
        else:
            sh = shots_by_id.get(eid)
            if not sh:
                raise ValueError(f"timeline 引用了未定义的 shot `{eid}`")
            if videos_dir:
                vpath = videos_dir / f"{eid}.mp4"
            else:
                vpath = _resolve_path(sh.get("video_file") or f"videos/{eid}.mp4", manifest_dir)
            ed = sh.get("editorial") or {}
            post = sh.get("post") or {}
            trim_in = post.get("trim_in") if post.get("trim_in") is not None else ed.get("trim_in")
            ss = float(entry["ss"] if entry.get("ss") is not None else (trim_in or 0.0))
            trim_out = post.get("trim_out") if post.get("trim_out") is not None else ed.get("trim_out")
            dur_ov = entry.get("dur")
            if dur_ov is None and trim_out is not None and entry.get("ss") is None:
                dur_ov = float(trim_out) - ss
            if not math.isfinite(ss) or ss < 0:
                raise ValueError(f"{eid}: 剪辑入点无效 {ss}")
            if dur_ov is not None:
                dur_ov = float(dur_ov)
                if not math.isfinite(dur_ov) or round(dur_ov * target_fps) < 1:
                    raise ValueError(f"{eid}: 剪辑范围为空或不足一帧 (ss={ss}, dur={dur_ov})")
            sfx_gain = float(
                entry["keep_native_sfx_gain"]
                if entry.get("keep_native_sfx_gain") is not None
                else (post.get("keep_native_sfx_gain") or 0.0)
            )
            fade_out = float(entry["fade_out"] if entry.get("fade_out") is not None else (post.get("fade_out") or 0.0))
            resolved_items.append({
                "idx": idx,
                "kind": "shot",
                "id": eid,
                "shot": sh,
                "contract": entry.get("continuity", post.get("continuity", {})),
                "screen_boxes": entry.get("screen_boxes", post.get("screen_boxes", {})),
                "video_path": str(vpath),
                "ss": ss,
                "dur_ov": dur_ov,
                "keep_native_sfx_gain": sfx_gain,
                "fade_out": fade_out,
                "silence_bed": bool(entry.get("silence_bed") or ed.get("silence_bed")),
                "silence_window_rel": entry.get("silence_window_rel") or post.get("silence_window_rel"),
            })

    score_cues: list[dict] = []
    for ci, raw_cue in enumerate(spotting.get("cues") or []):
        if not isinstance(raw_cue, dict) or not raw_cue.get("file"):
            continue
        c_path = _resolve_path(str(raw_cue["file"]), manifest_dir)
        start_s = float(raw_cue.get("start_s", 0.0))
        end_s = float(raw_cue["end_s"]) if raw_cue.get("end_s") is not None else None
        if not math.isfinite(start_s) or start_s < 0.0:
            raise ValueError(f"audio_spotting.cues[{ci}]: start_s 无效 ({start_s})")
        if end_s is not None and (not math.isfinite(end_s) or end_s <= start_s):
            raise ValueError(f"audio_spotting.cues[{ci}]: end_s ({end_s}) 必须大于 start_s ({start_s})")
        gain_db = float(raw_cue.get("gain_db", spotting.get("bed_db", -20.0)))
        score_cues.append({
            "id": str(raw_cue.get("id") or f"M{ci + 1}"),
            "file": str(c_path) if c_path else None,
            "start_s": start_s,
            "end_s": end_s,
            "gain_linear": round(10.0 ** (gain_db / 20.0), 4),
            "fade_in_s": max(0.0, float(raw_cue.get("fade_in_s", 0.6))),
            "fade_out_s": max(0.0, float(raw_cue.get("fade_out_s", 1.2))),
            "loop": bool(raw_cue.get("loop", False)),
        })

    sfx_cues: list[dict] = []
    for si, raw_sfx in enumerate(spotting.get("sfx_cues") or []):
        if not isinstance(raw_sfx, dict) or not raw_sfx.get("file"):
            continue
        s_path = _resolve_path(str(raw_sfx["file"]), manifest_dir)
        hit_s = float(raw_sfx.get("hit_s", 0.0))
        peak_offset_s = max(0.0, float(raw_sfx.get("peak_offset_s", 0.0)))
        if not math.isfinite(hit_s) or hit_s < 0.0:
            raise ValueError(f"audio_spotting.sfx_cues[{si}]: hit_s 无效 ({hit_s})")
        gain_db = float(raw_sfx.get("gain_db", -3.0))
        sfx_cues.append({
            "id": str(raw_sfx.get("id") or f"sfx_{si + 1:02d}"),
            "file": str(s_path) if s_path else None,
            "hit_s": hit_s,
            "peak_offset_s": peak_offset_s,
            "onset_s": max(0.0, hit_s - peak_offset_s),
            "gain_linear": round(10.0 ** (gain_db / 20.0), 4),
        })

    return {
        "title": manifest.get("title", "Cinema Master"),
        "fps": target_fps,
        "width": target_w,
        "height": target_h,
        "score_file": str(resolved_score) if resolved_score else None,
        "score_cues": score_cues,
        "sfx_cues": sfx_cues,
        "bgm_base_linear": bgm_base_lin,
        "bgm_duck_linear": bgm_duck_lin,
        "duck_pre_s": max(0.02, float(spotting.get("duck_pre_s", 0.20))),
        "duck_post_s": max(0.02, float(spotting.get("duck_post_s", 0.30))),
        "dialogue_eq": bool(spotting.get("dialogue_eq", True)),
        "bgm_fade_in_s": float(spotting.get("fade_in_s", 1.5)),
        "bgm_fade_out_s": float(spotting.get("fade_out_s", 2.5)),
        "target_mean_db": float(spotting.get("target_mean_db", -20.0)),
        "crf": int(meta.get("crf", 17)),
        "preset": str(meta.get("preset", "medium")),
        "items": resolved_items,
    }


def planned_duration(item: dict, fps: int) -> float:
    """Same selection and frame rounding for preflight and preview."""
    if item["kind"] == "card":
        seconds = float(item["card"].get("duration_s", 1.0))
    else:
        source = float(item["shot"].get("duration", 4))
        seconds = item["dur_ov"] if item["dur_ov"] is not None else source - item["ss"]
        if item["ss"] + seconds > source + .001:
            raise ValueError(f"{item['id']}: 预定剪辑范围越界")
        continuity_contract.screen_cues(item["contract"], item["screen_boxes"], round(seconds * fps))
    frames = round(seconds * fps)
    if frames < 1:
        raise ValueError(f"{item['id']}: 预定时长不足一帧")
    return frames / fps


def _screen_plate(path, text, box, width, height):
    from PIL import Image, ImageDraw

    x, y, w, h = (round(v*size) for v, size in zip(box, (width, height, width, height)))
    plate = Image.new("RGBA", (width, height))
    draw = ImageDraw.Draw(plate)
    font = _find_cjk_font(max(10, round(h*.65)))
    left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
    if right-left > w or bottom-top > h:
        raise ValueError(f"屏显 {text!r} 超出指定区域，请扩大 screen_boxes")
    draw.rectangle((x, y, x+w-1, y+h-1), fill=(9, 18, 24, 255))
    draw.text((x+(w-right-left)/2, y+(h-bottom-top)/2), text, font=font, fill="white")
    plate.save(path)


_sha256_file = common_io.sha256_file


def assemble_film(
    manifest_path: pathlib.Path,
    out_path: pathlib.Path,
    *,
    videos_dir: pathlib.Path | None = None,
    sound_bed_path: pathlib.Path | None = None,
    bed_db: float | None = None,
    fps: int | None = None,
    width: int | None = None,
    height: int | None = None,
    crf: int | None = None,
    preset: str | None = None,
    normalize_loudness: bool = True,
    audio_laps: bool = False,
    action_overlap: bool = False,
    use_manifest_lufs: bool = False,
    target_lufs: float | None = None,
    qa_sheet_path: pathlib.Path | None = None,
    ledger_path: pathlib.Path | None = None,
    work_dir: pathlib.Path | None = None,
    export_score_stem: pathlib.Path | None = None,
    ai_disclosure_label: str | None = None,
    ai_disclosure_meta: bool = False,
    dry_run: bool = False,
) -> dict:
    manifest_dir = manifest_path.parent
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    disclosure = _resolve_ai_disclosure(
        manifest,
        ai_disclosure_label=ai_disclosure_label,
        ai_disclosure_meta=ai_disclosure_meta,
    )
    plan = build_cinema_plan(
        manifest,
        manifest_dir,
        videos_dir=videos_dir,
        sound_bed_path=sound_bed_path,
        bed_db=bed_db,
        fps=fps,
        width=width,
        height=height,
    )
    if action_overlap:
        for idx, item in enumerate(plan["items"]):
            if item["kind"] != "shot":
                continue
            count = (item["shot"].get("editorial") or {}).get("overlap_frames", 0)
            if type(count) is not int or count < 0:
                raise ValueError("overlap_frames 必须为非负整数")
            if not count:
                continue
            shift = count / plan["fps"]
            if not idx or plan["items"][idx-1]["kind"] != "shot" or shift > item["ss"] + .0005:
                raise ValueError(f"{item['id']}: overlap_frames 需要相邻前镜和足够的片头余量")
            item["ss"] = max(0, item["ss"] - shift)
            if item["dur_ov"] is not None:
                item["dur_ov"] += shift
            item["overlap_frames"] = count
    if use_manifest_lufs and target_lufs is None:
        target_lufs = (manifest.get("audio_spotting") or {}).get("target_lufs")
        if type(target_lufs) not in (int, float):
            raise ValueError("audio_spotting.target_lufs 必须为数字")
    if target_lufs is not None:
        if not normalize_loudness or not -70 <= target_lufs <= -5:
            raise ValueError("--target-lufs 必须在 -70 到 -5 之间且不能与 --no-normalize 并用")
        plan["target_lufs"] = target_lufs
    if audio_laps:
        plan["audio_laps"] = True
    if crf is not None:
        plan["crf"] = crf
    if preset is not None:
        plan["preset"] = preset

    if disclosure is not None:
        plan["ai_disclosure"] = disclosure

    out_ledger = ledger_path or out_path.with_name(f"{out_path.stem}_timeline_ledger.json")
    if dry_run:
        return {"status": "dry_run", "out": str(out_path), "ledger": str(out_ledger), "plan": plan}

    ffmpeg_bin = require_tool("ffmpeg")
    require_tool("ffprobe")

    # Strict negative-control pre-checks BEFORE encoding anything
    if plan["score_file"] and not pathlib.Path(plan["score_file"]).is_file():
        raise FileNotFoundError(f"缺少配乐文件: {plan['score_file']}")
    for cue in plan.get("score_cues") or []:
        if not cue.get("file") or not pathlib.Path(cue["file"]).is_file():
            raise FileNotFoundError(f"缺少分幕配乐 Cue 文件 ({cue.get('id')}): {cue.get('file')}")
    for scue in plan.get("sfx_cues") or []:
        if not scue.get("file") or not pathlib.Path(scue["file"]).is_file():
            raise FileNotFoundError(f"缺少 Spot SFX 文件 ({scue.get('id')}): {scue.get('file')}")

    probed_videos: dict[str, dict] = {}
    for item in plan["items"]:
        if item["kind"] != "shot":
            continue
        vp = pathlib.Path(item["video_path"])
        if not vp.is_file():
            raise FileNotFoundError(f"缺少镜头视频文件: {vp}")
        if str(vp) not in probed_videos:
            probed_videos[str(vp)] = probe_video_info(vp)
        info = probed_videos[str(vp)]
        source_len = info["duration_s"]
        end = item["ss"] + item["dur_ov"] if item["dur_ov"] is not None else source_len
        # Allow the millisecond rounding used by compile_manifest.
        if not info["width"] or end > source_len + 0.001 or round((source_len - item["ss"]) * plan["fps"]) < 1:
            raise ValueError(f"{item['id']}: 剪辑越界或无画面 [{item['ss']}, {end})，源视频 {source_len}s")
        for d in item["shot"].get("dialogue") or []:
            w_raw = d.get("wav")
            if w_raw:
                wp = _resolve_path(w_raw, manifest_dir)
                if not wp or not wp.is_file():
                    raise FileNotFoundError(f"缺少配音干声文件: {w_raw}")

    wdir = work_dir or (out_path.parent / f".assemble_{out_path.stem}_work")
    wdir.mkdir(parents=True, exist_ok=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    w, h, target_fps = plan["width"], plan["height"], plan["fps"]
    encode_crf, encode_preset = plan["crf"], plan["preset"]

    # Bound post-laps at the picture end before extracting the audio.
    total_frames = sum(
        round(target_fps * (float(it["card"].get("duration_s", 1)) if it["kind"] == "card"
                            else it["dur_ov"] or (probed_videos[it["video_path"]]["duration_s"] - it["ss"])))
        for it in plan["items"]
    )

    # Render cards once
    card_cache: dict[str, tuple[pathlib.Path, int]] = {}
    for item in plan["items"]:
        if item["kind"] != "card":
            continue
        cid = item["id"]
        if cid in card_cache:
            continue
        c = item["card"]
        dur = float(c.get("duration_s") or 1.0)
        png = wdir / f"card_{cid}.png"
        mp4 = wdir / f"card_{cid}.mp4"
        if c.get("kind", "breath") == "title":
            fade = float(c.get("fade_s") or 0.45)
            render_title_card(
                png,
                str(c.get("text") or cid),
                str(c.get("sub_text") or ""),
                width=w, height=h,
                main_size=int(c.get("font_size") or 62),
                sub_size=int(c.get("sub_size") or 26),
            )
        else:
            fade = float(c.get("fade_s") or 0.25)
            render_breath_card(
                png,
                str(c.get("text") or cid),
                width=w, height=h,
                font_size=int(c.get("font_size") or 34),
                tracking=int(c.get("tracking") or 14),
            )
        vf = (
            f"fade=t=in:st=0:d={fade:.2f},fade=t=out:st={max(0.0, dur - fade):.2f}:d={fade:.2f}"
            if fade > 0 else "null"
        )
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-v", "error",
                "-loop", "1", "-framerate", str(target_fps), "-i", str(png),
                "-vf", vf, "-frames:v", str(round(dur * target_fps)),
                "-c:v", "libx264", "-preset", encode_preset, "-crf", str(encode_crf),
                "-pix_fmt", "yuv420p", "-r", str(target_fps), "-an", str(mp4),
            ],
            check=True,
        )
        card_cache[cid] = (mp4, _encoded_frames(mp4))

    seg_files: list[pathlib.Path] = []
    ledger_segments: list[dict] = []
    audio_events: list[tuple[float, pathlib.Path, float, float]] = []
    silence_windows: list[tuple[float, float]] = []
    speech_windows: list[tuple[float, float]] = []
    placed_tts_shots: set[str] = set()
    # Absolute end frame and image for a line continuing into a reaction shot.
    carry = None
    frame_cursor = 0
    warnings: list[str] = []
    if target_lufs is None and (manifest.get("audio_spotting") or {}).get("target_lufs") is not None:
        warnings.append("未启用清单响度目标，请用 --target-lufs 显式指定目标值")

    for item in plan["items"]:
        t_cursor = frame_cursor / target_fps
        idx = item["idx"]
        if item["kind"] == "card":
            if carry:
                warnings.append(f"{item['id']}: 字卡打断跨镜字幕，请复核对白与字卡顺序")
                carry = None
            mp4, frames = card_cache[item["id"]]
            actual_dur = frames / target_fps
            if item["silence_full"]:
                silence_windows.append((t_cursor, t_cursor + actual_dur))
            seg_files.append(mp4)
            ledger_segments.append({
                "index": idx,
                "kind": "card",
                "id": item["id"],
                "start_frame": frame_cursor,
                "end_frame": frame_cursor + frames,
                "start_s": round(t_cursor, 4),
                "end_s": round(t_cursor + actual_dur, 4),
                "duration_s": round(actual_dur, 4),
            })
            frame_cursor += frames
            continue

        sid = item["id"]
        sh = item["shot"]
        src_mp4 = pathlib.Path(item["video_path"])
        info = probed_videos[str(src_mp4)]
        raw_dur = info["duration_s"]
        ss = item["ss"]
        requested = item["dur_ov"] if item["dur_ov"] is not None else raw_dur - ss
        target_frames = round(requested * target_fps)
        seg_dur = target_frames / target_fps
        dialogue_windows: list[dict] = []
        if item["keep_native_sfx_gain"] > 0 and not info["has_audio"]:
            warnings.append(f"{sid}: 请求保留原声但输入没有音频轨")
        if float((sh.get("editorial") or {}).get("speed", 1)) != 1:
            warnings.append(f"{sid}: assemble 不执行变速，请先处理素材并确认对白时序")
        seg_out = wdir / f"seg_{idx:03d}_{sid}.mp4"

        sub_overlays: list[tuple[int, int, pathlib.Path]] = []
        cues = continuity_contract.screen_cues(item["contract"], item["screen_boxes"], target_frames)
        for number, (first, stop, value, box) in enumerate(cues):
            plate = wdir / f"screen_{idx}_{number}.png"
            _screen_plate(plate, value, box, w, h)
            sub_overlays.append((first, stop, plate))
        carried_frames = 0
        if carry:
            stop, plate = carry
            carried_frames = min(stop - frame_cursor, target_frames)
            sub_overlays.append((0, carried_frames, plate))
            if stop <= frame_cursor + target_frames:
                carry = None
        dlg_lines = sh.get("dialogue") or []
        if dlg_lines and sid not in placed_tts_shots:
            placed_tts_shots.add(sid)
            prev_end = 0.0
            for li, ln in enumerate(dlg_lines):
                wav_raw = ln.get("wav")
                if not wav_raw:
                    continue
                wav_p = _resolve_path(wav_raw, manifest_dir)
                assert wav_p is not None
                wdur = probe_video_info(wav_p)["duration_s"]
                line_id = ln.get("id") or f"{sid}_{li}"
                t0 = float(ln.get("t0") or 0.0)
                t1 = float(ln.get("t1") if ln.get("t1") is not None else seg_dur)
                budget_end = seg_dur + float(ln.get("budget_extra_s") or 0.0)
                st = max(t0, prev_end + 0.12 if prev_end else 0.0)
                win_end = min(t1, budget_end - 0.05)
                if li + 1 < len(dlg_lines):
                    next_t0 = float(dlg_lines[li + 1].get("t0") or win_end)
                    avail = next_t0 - 0.08 - st
                else:
                    avail = win_end - st
                atempo = float(ln.get("atempo", 1.0))
                if not math.isfinite(atempo) or atempo <= 0 or not math.isfinite(budget_end) or budget_end < seg_dur:
                    raise ValueError(f"{sid}/{line_id}: atempo 或 budget_extra_s 无效")
                if abs(atempo - 1.0) < 1e-4 and wdur > avail and avail > 0.8:
                    atempo = min(1.06, wdur / avail)
                    if wdur / atempo > avail:
                        st = max(prev_end + 0.08, st - (wdur / atempo - avail))
                atempo = round(atempo, 4) if abs(atempo - 1.0) > 0.005 else 1.0
                eff_dur = wdur / atempo
                prev_end = st + eff_dur
                if st >= seg_dur or prev_end > budget_end + 0.001:
                    raise ValueError(f"{sid}/{line_id}: 配音超出剪辑窗口，请调整段内 t0/t1 或显式声明 budget_extra_s")
                dialogue_windows.append({
                    "id": line_id, "start_s": round(t_cursor + st, 6), "end_s": round(t_cursor + prev_end, 6),
                    "wav": str(wav_p.resolve()), "atempo": atempo,
                })

                sub_text = _clean_sub_text(str(ln.get("text") or ""))
                if sub_text:
                    sub_png = wdir / f"sub_{idx}_{li}.png"
                    render_sub_png(sub_png, sub_text, width=w, height=h)
                    start_frame = min(target_frames - 1, round(st * target_fps))
                    end_frame = max(start_frame + 1, round(prev_end * target_fps))
                    if start_frame < carried_frames:
                        raise ValueError(f"{sid}/{line_id}: 字幕与上镜延续的对白重叠")
                    sub_overlays.append((start_frame, min(target_frames, end_frame), sub_png))
                    if end_frame > target_frames:
                        carry = (frame_cursor + end_frame, sub_png)

                gain_v = float(ln.get("gain") or 1.35)
                audio_events.append((t_cursor + st, wav_p, gain_v, atempo))
                speech_windows.append((t_cursor + st - 0.15, t_cursor + st + eff_dur + 0.20))

        # Normalize & burn subtitle overlays
        cmd = [ffmpeg_bin, "-y", "-v", "error"]
        if ss > 0:
            cmd += ["-ss", f"{ss:.6f}"]
        cmd += ["-i", str(src_mp4)]
        for _, _, png in sub_overlays:
            cmd += ["-loop", "1", "-framerate", str(target_fps), "-i", str(png)]

        vf_parts = [
            f"[0:v]scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps={target_fps},setsar=1[v0]"
        ]
        cur = "v0"
        for s_i, (st_t, en_t, _) in enumerate(sub_overlays, start=1):
            nxt = f"v{s_i}"
            vf_parts.append(
                f"[{cur}][{s_i}:v]overlay=0:0:enable='between(n,{st_t},{en_t - 1})':shortest=1[{nxt}]"
            )
            cur = nxt
        fade_out = item["fade_out"]
        if fade_out > 0:
            vf_parts.append(f"[{cur}]fade=t=out:st={max(0.0, seg_dur - fade_out):.3f}:d={fade_out:.3f}[vout]")
            cur = "vout"

        cmd += [
            "-filter_complex", ";".join(vf_parts),
            "-map", f"[{cur}]", "-frames:v", str(target_frames),
            "-c:v", "libx264", "-preset", encode_preset, "-crf", str(encode_crf),
            "-pix_fmt", "yuv420p", "-r", str(target_fps), "-an", str(seg_out),
        ]
        subprocess.run(cmd, check=True)
        frames = _encoded_frames(seg_out)
        actual_seg_dur = frames / target_fps
        if frames != target_frames:
            raise ValueError(f"{sid}: 预期输出 {target_frames} 帧，实得 {frames} 帧，请核对源视频和裁剪范围")
        seg_files.append(seg_out)

        sfx_wav = None
        pre = post_lap = 0.0
        ed = sh.get("editorial") or {}
        laps = [ed.get(k) or 0 for k in ("audio_pre_lap_s", "audio_post_lap_s")]
        if info["has_audio"] and item["keep_native_sfx_gain"] <= 0:
            warnings.append(f"{sid}: 原声已静音，保留原声需设置 keep_native_sfx_gain > 0")
        if ed.get("overlap_frames") and not action_overlap:
            warnings.append(f"{sid}: overlap_frames 仅用于剪辑备注，未执行画面重叠")
        if any(laps):
            if not audio_laps:
                warnings.append(f"{sid}: 未应用 J/L-Cut，请启用 --audio-laps")
            elif not info["has_audio"] or item["keep_native_sfx_gain"] <= 0:
                warnings.append(f"{sid}: 无可用原声，无法应用 J/L-Cut")
            else:
                before, after = map(float, laps)
                if not all(math.isfinite(v) and v >= 0 for v in (before, after)):
                    raise ValueError(f"{sid}: J/L-Cut 时长必须为有限非负数")
                pre = min(before, ss, t_cursor)
                post_lap = min(after, max(0, raw_dur - ss - actual_seg_dur),
                               max(0, (total_frames - frame_cursor - frames) / target_fps))
                if pre + .001 < before or post_lap + .001 < after:
                    warnings.append(f"{sid}: J/L-Cut 已按素材和时间线边界缩短")
        if item["keep_native_sfx_gain"] > 0 and info["has_audio"]:
            sfx_wav = wdir / f"sfx_{idx:03d}_{sid}.wav"
            scmd = [ffmpeg_bin, "-y", "-v", "error"]
            if ss > pre:
                scmd += ["-ss", f"{ss - pre:.6f}"]
            scmd += ["-i", str(src_mp4), "-t", f"{actual_seg_dur + pre + post_lap:.6f}", "-vn", "-ar", "48000", "-ac", "2", str(sfx_wav)]
            subprocess.run(scmd, check=True)
            audio_events.append((t_cursor - pre, sfx_wav, item["keep_native_sfx_gain"], 1.0))

        sw_rel = item.get("silence_window_rel")
        if isinstance(sw_rel, (list, tuple)) and len(sw_rel) == 2:
            w0 = float(sw_rel[0])
            w1 = float(sw_rel[1]) if sw_rel[1] is not None else actual_seg_dur
            silence_windows.append((t_cursor + w0, t_cursor + w1))
        elif item["silence_bed"]:
            silence_windows.append((t_cursor - 0.15, t_cursor + actual_seg_dur + 0.10))

        ledger_segments.append({
            "index": idx,
            "kind": "shot",
            "id": sid,
            "start_frame": frame_cursor,
            "end_frame": frame_cursor + frames,
            "source_in_s": ss,
            **({"overlap_frames": item["overlap_frames"]} if "overlap_frames" in item else {}),
            "source_duration_s": raw_dur,
            "keep_native_sfx_gain": item["keep_native_sfx_gain"] if sfx_wav else 0,
            "native_audio_file": str(sfx_wav.resolve()) if sfx_wav else None,
            **({"audio_pre_lap_s": pre, "audio_post_lap_s": post_lap,
                "native_audio_start_s": t_cursor - pre if sfx_wav else None} if audio_laps else {}),
            "dialogue_windows": dialogue_windows,
            "start_s": round(t_cursor, 4),
            "end_s": round(t_cursor + actual_seg_dur, 4),
            "duration_s": round(actual_seg_dur, 4),
            "refs": sh.get("refs") or [],
            "allow_static_hold": (sh.get("post") or {}).get("allow_static_hold"),
        })
        frame_cursor += frames

    total_dur = frame_cursor / target_fps
    for segment in ledger_segments:
        for cue in segment.get("dialogue_windows", []):
            if cue["end_s"] > total_dur + 0.001:
                raise ValueError(f"{cue['id']}: 跨镜配音超出片尾")

    # Concat video segments without re-encoding
    concat_txt = wdir / "concat.txt"
    # Override container duration so each subsequent segment starts at the
    # measured frame boundary, even when source metadata uses milliseconds.
    concat_txt.write_text("".join(
        f"file '{p.resolve()}'\nduration {(seg['end_frame'] - seg['start_frame']) / target_fps:.6f}\n"
        for p, seg in zip(seg_files, ledger_segments)
    ), encoding="utf-8")
    video_only = wdir / "video_only.mp4"
    subprocess.run(
        [ffmpeg_bin, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(video_only)],
        check=True,
    )
    mux_video = video_only
    if disclosure and disclosure["explicit_label"]:
        badge_png = wdir / "ai_disclosure_badge.png"
        render_ai_disclosure_badge(
            badge_png,
            disclosure["explicit_label"],
            width=w,
            height=h,
            position=disclosure["position"],
            font_size_px=disclosure.get("font_size_px"),
        )
        video_badged = wdir / "video_only_disclosed.mp4"
        disc_dur = disclosure.get("duration_s")
        if disc_dur is not None and disc_dur < total_dur:
            ov_filter = f"[0:v][1:v]overlay=0:0:enable='between(t,0,{disc_dur:.3f})':shortest=1[vout]"
        else:
            ov_filter = "[0:v][1:v]overlay=0:0:shortest=1[vout]"
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-v", "error",
                "-i", str(video_only),
                "-loop", "1", "-framerate", str(target_fps), "-i", str(badge_png),
                "-filter_complex", ov_filter,
                "-map", "[vout]", "-frames:v", str(frame_cursor),
                "-c:v", "libx264", "-preset", encode_preset, "-crf", str(encode_crf),
                "-pix_fmt", "yuv420p", "-r", str(target_fps), "-an", str(video_badged),
            ],
            check=True,
        )
        mux_video = video_badged

    # Build continuous BGM track (multi-cue spotting, single-file fallback, or silent base track)
    bgm_full = wdir / "bgm_scored.wav"
    eq_chain = "highpass=f=32,equalizer=f=2600:t=q:w=1.1:g=-3.0" if (plan["dialogue_eq"] and speech_windows) else "highpass=f=32"
    if plan["score_cues"]:
        # Render multi-cue score bed on exact 48 kHz sample grid before applying smooth ducking & EQ
        cues_raw = wdir / "bgm_cues_raw.wav"
        cue_cmd = [
            ffmpeg_bin, "-y", "-v", "error",
            "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={total_dur:.6f}",
        ]
        cue_parts = ["[0:a]aformat=sample_rates=48000:channel_layouts=stereo[c0]"]
        cue_labels = ["[c0]"]
        for ci, cue in enumerate(plan["score_cues"], start=1):
            c_start = cue["start_s"]
            c_end = cue["end_s"] if cue["end_s"] is not None else total_dur
            c_dur = max(0.05, min(total_dur, c_end) - c_start)
            if c_start >= total_dur:
                continue
            if cue["loop"]:
                cue_cmd += ["-stream_loop", "-1"]
            cue_cmd += ["-i", cue["file"]]
            c_chain = [
                "aformat=sample_rates=48000:channel_layouts=stereo",
                f"atrim=0:{c_dur:.6f}",
                "asetpts=PTS-STARTPTS",
                f"volume={cue['gain_linear']:.4f}",
            ]
            if cue["fade_in_s"] > 0 and c_dur > cue["fade_in_s"]:
                c_chain.append(f"afade=t=in:st=0:d={cue['fade_in_s']:.3f}")
            if cue["fade_out_s"] > 0 and c_dur > cue["fade_out_s"]:
                c_chain.append(f"afade=t=out:st={max(0.0, c_dur - cue['fade_out_s']):.3f}:d={cue['fade_out_s']:.3f}")
            delay_samps = max(0, round(c_start * 48000))
            if delay_samps > 0:
                c_chain.append(f"adelay={delay_samps}S|{delay_samps}S")
            cue_parts.append(f"[{ci}:a]" + ",".join(c_chain) + f"[c{ci}]")
            cue_labels.append(f"[c{ci}]")
        if len(cue_labels) == 1:
            cue_parts.append("[c0]anull[cues_out]")
        else:
            cue_parts.append(
                f"{''.join(cue_labels)}amix=inputs={len(cue_labels)}:duration=first:dropout_transition=0:normalize=0[cues_out]"
            )
        subprocess.run(
            [*cue_cmd, "-filter_complex", ";".join(cue_parts), "-map", "[cues_out]", "-ar", "48000", "-ac", "2", str(cues_raw)],
            check=True,
        )
        duck_ratio = (plan["bgm_duck_linear"] / plan["bgm_base_linear"]) if plan["bgm_base_linear"] > 1e-6 else 0.4467
        vol_expr = build_smooth_bgm_volume_expr(
            1.0,
            duck_ratio,
            speech_windows,
            silence_windows,
            pre_ramp_s=plan["duck_pre_s"],
            post_ramp_s=plan["duck_post_s"],
        )
        af_bgm = f"aresample=48000,{eq_chain},volume='{vol_expr}':eval=frame"
        subprocess.run(
            [ffmpeg_bin, "-y", "-v", "error", "-i", str(cues_raw), "-t", f"{total_dur:.6f}", "-af", af_bgm, "-ac", "2", "-ar", "48000", str(bgm_full)],
            check=True,
        )
    elif plan["score_file"]:
        vol_expr = build_smooth_bgm_volume_expr(
            plan["bgm_base_linear"],
            plan["bgm_duck_linear"],
            speech_windows,
            silence_windows,
            pre_ramp_s=plan["duck_pre_s"],
            post_ramp_s=plan["duck_post_s"],
        )
        fin = plan["bgm_fade_in_s"]
        fout = plan["bgm_fade_out_s"]
        af_bgm = f"aresample=48000,{eq_chain},volume='{vol_expr}':eval=frame"
        if fin > 0 and total_dur > fin:
            af_bgm += f",afade=t=in:st=0:d={fin:.2f}"
        if fout > 0 and total_dur > fout:
            af_bgm += f",afade=t=out:st={max(0.0, total_dur - fout):.2f}:d={fout:.2f}"
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-v", "error",
                "-stream_loop", "-1", "-i", plan["score_file"],
                "-t", f"{total_dur:.6f}", "-af", af_bgm,
                "-ac", "2", "-ar", "48000", str(bgm_full),
            ],
            check=True,
        )
    else:
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-v", "error",
                "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={total_dur:.6f}",
                str(bgm_full),
            ],
            check=True,
        )

    if export_score_stem:
        export_score_stem.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(bgm_full, export_score_stem)

    # Append synchronized Spot SFX cues (onset = max(0, hit_s - peak_offset_s))
    for scue in plan.get("sfx_cues") or []:
        if scue.get("file"):
            audio_events.append((scue["onset_s"], pathlib.Path(scue["file"]), scue["gain_linear"], 1.0))

    # Mix BGM + TTS stems + native SFX
    mix_cmd = [ffmpeg_bin, "-y", "-v", "error", "-i", str(bgm_full)]
    af_parts = ["[0:a]aformat=sample_rates=48000:channel_layouts=stereo[a0]"]
    mix_labels = ["[a0]"]
    for i, (st, wav_p, gain, atempo) in enumerate(audio_events, start=1):
        mix_cmd += ["-i", str(wav_p)]
        delay_samples = max(0, round(st * 48000))
        chain = ["aformat=sample_rates=48000:channel_layouts=stereo"]
        if abs(atempo - 1.0) > 0.005:
            chain.append(_atempo_chain(atempo))
        chain.append(f"volume={gain:.3f}")
        chain.append(f"adelay={delay_samples}S|{delay_samples}S")
        af_parts.append(f"[{i}:a]" + ",".join(chain) + f"[a{i}]")
        mix_labels.append(f"[a{i}]")

    if len(mix_labels) == 1:
        af_parts.append("[a0]anull[amix_raw]")
    else:
        af_parts.append(
            f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:dropout_transition=0:normalize=0,"
            "alimiter=limit=0.80:level=disabled:latency=1[amix_raw]"
        )
    mix_raw = wdir / "mix_raw.wav"
    subprocess.run(
        [*mix_cmd, "-filter_complex", ";".join(af_parts), "-map", "[amix_raw]", "-ar", "48000", "-ac", "2", str(mix_raw)],
        check=True,
    )

    mix_master = wdir / "mix_master.wav"
    if target_lufs is not None:
        norm = f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11"
        measurement = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-nostats", "-i", str(mix_raw), "-af",
             norm + ":print_format=json", "-f", "null", "-"],
            capture_output=True, text=True, check=True)
        match = re.search(r'\{[^{}]*"input_i"[^{}]*\}', measurement.stderr)
        if not match:
            raise ValueError("无法测量 EBU R128 响度")
        stats = json.loads(match.group())
        keys = {"measured_I": "input_i", "measured_LRA": "input_lra", "measured_TP": "input_tp",
                "measured_thresh": "input_thresh", "offset": "target_offset"}
        if all(math.isfinite(float(stats[k])) for k in keys.values()):
            params = ":".join(f"{option}={stats[k]}" for option, k in keys.items())
            subprocess.run([ffmpeg_bin, "-y", "-v", "error", "-i", str(mix_raw),
                            "-af", f"{norm}:{params}:linear=true", "-ar", "48000", "-ac", "2",
                            str(mix_master)], check=True)
        else:
            warnings.append("静音或音频过短，未执行 LUFS 归一化")
            shutil.copyfile(mix_raw, mix_master)
    elif normalize_loudness:
        raw_mean, _ = measure_audio_loudness(mix_raw, ffmpeg_bin=ffmpeg_bin)
        gain_adj = max(-8.0, min(8.0, plan["target_mean_db"] - raw_mean)) if raw_mean > -85.0 else 0.0
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-v", "error", "-i", str(mix_raw),
                "-af", f"volume={gain_adj:.2f}dB,alimiter=limit=0.79:attack=3:release=40:level=disabled:latency=1",
                "-ar", "48000", "-ac", "2", str(mix_master),
            ],
            check=True,
        )
    else:
        shutil.copyfile(mix_raw, mix_master)

    mux_cmd = [
        ffmpeg_bin, "-y", "-v", "error",
        "-i", str(mux_video), "-i", str(mix_master),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
    ]
    movflags = "+faststart"
    if disclosure and disclosure["implicit_metadata"]:
        meta_payload = json.dumps(
            {
                "aigc": True,
                "label": disclosure["meta_label"],
                "explicit_label": disclosure["explicit_label"],
                "generator": "shortdrama-producer",
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        mux_cmd += [
            "-metadata", f"comment=AIGC: {disclosure['meta_label']}",
            "-metadata", f"aigc_disclosure={meta_payload}",
        ]
        movflags = "+use_metadata_tags+faststart"
    mux_cmd += ["-movflags", movflags, str(out_path)]
    subprocess.run(mux_cmd, check=True)

    out_info = probe_video_info(out_path)
    if out_info["frame_count"] != frame_cursor:
        raise ValueError(f"终版视频帧数 {out_info['frame_count']} 与时间线 {frame_cursor} 不符")
    final_mean, final_peak = measure_audio_loudness(out_path, ffmpeg_bin=ffmpeg_bin)
    ebu = measure_ebu_r128(out_path, ffmpeg_bin=ffmpeg_bin)
    if target_lufs is not None and ebu["lufs"] is not None:
        if abs(ebu["lufs"] - target_lufs) > 1 or (ebu["true_peak_dbtp"] is not None and ebu["true_peak_dbtp"] > -1.5):
            warnings.append(f"成片响度或真峰值未达标，请复核 {ebu}")
    sha = _sha256_file(out_path)

    cuts = [seg["end_s"] for seg in ledger_segments[:-1]]
    card_windows = [[s["start_s"], s["end_s"]] for s in ledger_segments if s["kind"] == "card"]
    ledger = {
        "title": plan["title"],
        "output_video": str(out_path),
        "video_sha256": sha,
        "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "frame_count": frame_cursor,
        "dialogue_timing": "scheduled",
        "warnings": warnings,
        "width": out_info["width"],
        "height": out_info["height"],
        "fps": target_fps,
        "duration_s": round(out_info["duration_s"], 4),
        "audio_mean_db": final_mean,
        "audio_peak_db": final_peak,
        **({"target_lufs": target_lufs} if target_lufs is not None else {}),
        "audio_lufs": ebu["lufs"],
        "audio_true_peak_dbtp": ebu["true_peak_dbtp"],
        "audio_lra_lu": ebu["lra_lu"],
        "score_cues_count": len(plan["score_cues"]),
        "sfx_cues_count": len(plan["sfx_cues"]),
        "score_stem_file": str(export_score_stem) if export_score_stem else None,
        "cuts": cuts,
        "card_windows": card_windows,
        "silence_windows": [[round(a, 3), round(b, 3)] for a, b in silence_windows],
        **({"ai_disclosure": {
            "enabled": True,
            "explicit_label": disclosure["explicit_label"],
            "implicit_metadata": disclosure["implicit_metadata"],
            "position": disclosure["position"],
        }} if disclosure else {}),
        "segments": ledger_segments,
    }
    out_ledger.parent.mkdir(parents=True, exist_ok=True)
    out_ledger.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if qa_sheet_path:
        qa_sheet_path.parent.mkdir(parents=True, exist_ok=True)
        step = max(1.0, out_info["duration_s"] / 12.0)
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-v", "error", "-i", str(out_path),
                "-vf", f"fps=1/{step:.3f},scale=480:-1,tile=4x3",
                "-frames:v", "1", str(qa_sheet_path),
            ],
            check=True,
        )

    return {
        "status": "ok",
        "out": str(out_path),
        "ledger": str(out_ledger),
        "warnings": warnings,
        "qa_sheet": str(qa_sheet_path) if qa_sheet_path else None,
        "output_probe": out_info,
        "audio_mean_db": final_mean,
        "audio_peak_db": final_peak,
        **({"target_lufs": target_lufs} if target_lufs is not None else {}),
        "audio_lufs": ebu["lufs"],
        "audio_true_peak_dbtp": ebu["true_peak_dbtp"],
        "audio_lra_lu": ebu["lra_lu"],
        "score_stem": str(export_score_stem) if export_score_stem else None,
        "video_sha256": sha,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Stage 7 电影级本地母带合成器")
    ap.add_argument("manifest", help="production_manifest.json 路径")
    ap.add_argument("--out", required=True, help="成片 .mp4 输出路径")
    ap.add_argument("--videos-dir", help="可选：覆盖镜头目录")
    ap.add_argument("--sound-bed", help="可选：覆盖配乐/声景 .wav 路径")
    ap.add_argument("--bed-db", type=float, default=None)
    ap.add_argument("--fps", type=int, default=None)
    ap.add_argument("--width", type=int, default=None)
    ap.add_argument("--height", type=int, default=None)
    ap.add_argument("--crf", type=int, default=None)
    ap.add_argument("--preset", default=None)
    ap.add_argument("--action-overlap", action="store_true", help="按 overlap_frames 回溯下一镜入点，保留出点")
    ap.add_argument("--use-manifest-lufs", action="store_true", help="读取 audio_spotting.target_lufs")
    ap.add_argument("--audio-laps", action="store_true", help="按 editorial 的 audio_pre_lap_s/audio_post_lap_s 延展保留的原声")
    ap.add_argument("--target-lufs", type=float, help="启用 EBU R128 双遍归一化，例如 -16 LUFS，真峰值目标 -1.5 dBTP")
    ap.add_argument("--no-normalize", action="store_true", help="跳过双遍响度收窄")
    ap.add_argument("--qa-sheet", help="可选：导出 4x3 QA 拼图路径")
    ap.add_argument("--ledger", help="可选：自定义 timeline_ledger.json 输出路径")
    ap.add_argument("--work-dir", help="可选：中间片段工作目录")
    ap.add_argument("--export-score-stem", help="可选：额外导出独立配乐分轨 WAV（供 Stage 8 独立听审）")
    ap.add_argument("--ai-disclosure-label", default=None, help="启用 AI 生成内容显式角标与隐式元数据标识")
    ap.add_argument("--ai-disclosure-meta", action="store_true", help="仅启用 AI 生成内容隐式元数据标识（默认标签 AI生成内容）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    try:
        res = assemble_film(
            pathlib.Path(args.manifest).expanduser().resolve(),
            pathlib.Path(args.out).expanduser().resolve(),
            videos_dir=pathlib.Path(args.videos_dir).expanduser().resolve() if args.videos_dir else None,
            sound_bed_path=pathlib.Path(args.sound_bed).expanduser().resolve() if args.sound_bed else None,
            bed_db=args.bed_db,
            fps=args.fps,
            width=args.width,
            height=args.height,
            crf=args.crf,
            preset=args.preset,
            normalize_loudness=not args.no_normalize,
            target_lufs=args.target_lufs,
            audio_laps=args.audio_laps, action_overlap=args.action_overlap,
            use_manifest_lufs=args.use_manifest_lufs,
            qa_sheet_path=pathlib.Path(args.qa_sheet).expanduser().resolve() if args.qa_sheet else None,
            ledger_path=pathlib.Path(args.ledger).expanduser().resolve() if args.ledger else None,
            work_dir=pathlib.Path(args.work_dir).expanduser().resolve() if args.work_dir else None,
            export_score_stem=pathlib.Path(args.export_score_stem).expanduser().resolve() if args.export_score_stem else None,
            ai_disclosure_label=args.ai_disclosure_label,
            ai_disclosure_meta=args.ai_disclosure_meta,
            dry_run=args.dry_run,
        )
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    for warning in res.get("warnings", []):
        print(f"[WARN] {warning}", file=sys.stderr)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif res["status"] == "dry_run":
        p = res["plan"]
        print(f"assemble [dry_run]: {len(p['items'])} items | {p['width']}x{p['height']}@{p['fps']}fps | crf={p['crf']}")
    else:
        op = res["output_probe"]
        print(
            f"assemble [ok]: {op['width']}x{op['height']} | {op['duration_s']:.2f}s | "
            f"mean={res['audio_mean_db']:.2f} dB peak={res['audio_peak_db']:.2f} dBFS | sha={res['video_sha256'][:12]}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
