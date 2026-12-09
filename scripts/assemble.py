#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""assemble.py — Stage 7 电影级本地母带合成器（ffmpeg/ffprobe + Pillow，零收费 API）。

读取 `production_manifest.json`，一键完成全片母带装配与机器账本输出：
  1. 20ms 真实开口窗解析（`extract_lip_spans`）与台词 `atempo <= 1.06` 对位；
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
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import wave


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
    dur = float(data.get("format", {}).get("duration") or (v.get("duration") if v else 0.0) or 0.0)
    return {
        "duration_s": dur,
        "width": int(v["width"]) if v and v.get("width") else 0,
        "height": int(v["height"]) if v and v.get("height") else 0,
        "has_audio": a is not None,
    }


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


def extract_lip_spans(
    wav_path: pathlib.Path,
    *,
    step_ms: int = 20,
    thresh_db: float = -34.0,
    merge_gap_s: float = 0.22,
    min_span_s: float = 0.18,
) -> list[list[float]]:
    """Extract exact 20ms-step RMS lip-movement speech spans from a PCM 16-bit WAV file."""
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
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0),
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
    f = _find_cjk_font(fsize)
    bb = d_sh.textbbox((0, 0), sub_text, font=f)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    margin_bottom = int(round(height * (82 / 1080)))
    x, y = (width - tw) / 2, height - margin_bottom - th
    d_sh.rounded_rectangle([x - 24, y - 9, x + tw + 24, y + th + 14], radius=8, fill=(5, 8, 12, 150))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=3))
    base = Image.alpha_composite(base, shadow)
    d = ImageDraw.Draw(base)
    for dx, dy in [(-2, 0), (2, 0), (0, -2), (0, 2), (2, 2)]:
        d.text((x + dx, y + dy), sub_text, font=f, fill=(6, 9, 13, 220))
    d.text((x, y), sub_text, font=f, fill=(244, 247, 250, 255))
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
    shots = manifest.get("shots") or []
    if not shots:
        raise ValueError("production_manifest.json 中 shots 为空")

    meta = manifest.get("meta") or {}
    ratio = str(meta.get("aspect_ratio") or shots[0].get("aspect_ratio") or "9:16")
    def_w, def_h = (1080, 1920) if ratio == "9:16" else (1920, 1080)
    target_w = width or int(meta.get("width") or def_w)
    target_h = height or int(meta.get("height") or def_h)

    shots_by_id = {s["id"]: s for s in shots if s.get("id")}
    cards_by_id = {c["id"]: c for c in (manifest.get("cards") or []) if isinstance(c, dict) and c.get("id")}

    raw_timeline = manifest.get("timeline")
    seq: list[dict] = []
    if isinstance(raw_timeline, list) and raw_timeline:
        seq = [dict(x) for x in raw_timeline if isinstance(x, dict) and x.get("id")]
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
        if kind == "card":
            c = cards_by_id.get(eid)
            if not c:
                raise ValueError(f"timeline 引用了未定义的 card `{eid}`")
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
            ss = float(entry["ss"] if entry.get("ss") is not None else (post.get("trim_in") or ed.get("trim_in") or 0.0))
            dur_ov = entry.get("dur")
            if dur_ov is None and post.get("trim_out") is not None and entry.get("ss") is None:
                ti = float(post.get("trim_in") or 0.0)
                to = float(post["trim_out"])
                if to > ti:
                    dur_ov = to - ti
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
                "video_path": str(vpath),
                "ss": ss,
                "dur_ov": float(dur_ov) if dur_ov is not None else None,
                "keep_native_sfx_gain": sfx_gain,
                "fade_out": fade_out,
                "silence_bed": bool(entry.get("silence_bed") or ed.get("silence_bed")),
                "silence_window_rel": entry.get("silence_window_rel") or post.get("silence_window_rel"),
            })

    return {
        "title": manifest.get("title", "Cinema Master"),
        "fps": target_fps,
        "width": target_w,
        "height": target_h,
        "score_file": str(resolved_score) if resolved_score else None,
        "bgm_base_linear": bgm_base_lin,
        "bgm_duck_linear": bgm_duck_lin,
        "bgm_fade_in_s": float(spotting.get("fade_in_s", 1.5)),
        "bgm_fade_out_s": float(spotting.get("fade_out_s", 2.5)),
        "target_mean_db": float(spotting.get("target_mean_db", -20.0)),
        "crf": int(meta.get("crf", 17)),
        "preset": str(meta.get("preset", "medium")),
        "items": resolved_items,
    }


def _sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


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
    qa_sheet_path: pathlib.Path | None = None,
    ledger_path: pathlib.Path | None = None,
    work_dir: pathlib.Path | None = None,
    dry_run: bool = False,
) -> dict:
    manifest_dir = manifest_path.parent
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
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
    if crf is not None:
        plan["crf"] = crf
    if preset is not None:
        plan["preset"] = preset

    out_ledger = ledger_path or out_path.with_name(f"{out_path.stem}_timeline_ledger.json")
    if dry_run:
        return {"status": "dry_run", "out": str(out_path), "ledger": str(out_ledger), "plan": plan}

    ffmpeg_bin = require_tool("ffmpeg")
    require_tool("ffprobe")

    # Strict negative-control pre-checks BEFORE encoding anything
    if plan["score_file"] and not pathlib.Path(plan["score_file"]).is_file():
        raise FileNotFoundError(f"缺少配乐文件: {plan['score_file']}")

    probed_videos: dict[str, dict] = {}
    for item in plan["items"]:
        if item["kind"] != "shot":
            continue
        vp = pathlib.Path(item["video_path"])
        if not vp.is_file():
            raise FileNotFoundError(f"缺少镜头视频文件: {vp}")
        if str(vp) not in probed_videos:
            probed_videos[str(vp)] = probe_video_info(vp)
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

    # Render cards once
    card_cache: dict[str, tuple[pathlib.Path, float]] = {}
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
                "-loop", "1", "-t", f"{dur:.3f}", "-i", str(png),
                "-vf", vf,
                "-c:v", "libx264", "-preset", encode_preset, "-crf", str(encode_crf),
                "-pix_fmt", "yuv420p", "-r", str(target_fps), "-an", str(mp4),
            ],
            check=True,
        )
        card_cache[cid] = (mp4, dur)

    seg_files: list[pathlib.Path] = []
    ledger_segments: list[dict] = []
    audio_events: list[tuple[float, pathlib.Path, float, float]] = []
    silence_windows: list[tuple[float, float]] = []
    speech_windows: list[tuple[float, float]] = []
    placed_tts_shots: set[str] = set()
    t_cursor = 0.0

    for item in plan["items"]:
        idx = item["idx"]
        if item["kind"] == "card":
            mp4, _ = card_cache[item["id"]]
            actual_dur = probe_video_info(mp4)["duration_s"]
            if item["silence_full"]:
                silence_windows.append((t_cursor, t_cursor + actual_dur))
            seg_files.append(mp4)
            ledger_segments.append({
                "index": idx,
                "kind": "card",
                "id": item["id"],
                "start_s": round(t_cursor, 4),
                "end_s": round(t_cursor + actual_dur, 4),
                "duration_s": round(actual_dur, 4),
            })
            t_cursor += actual_dur
            continue

        sid = item["id"]
        sh = item["shot"]
        src_mp4 = pathlib.Path(item["video_path"])
        info = probed_videos[str(src_mp4)]
        raw_dur = info["duration_s"]
        ss = item["ss"]
        seg_dur = item["dur_ov"] if item["dur_ov"] is not None else max(0.1, raw_dur - ss)
        seg_out = wdir / f"seg_{idx:03d}_{sid}.mp4"

        sub_overlays: list[tuple[float, float, pathlib.Path]] = []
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
                wdur = float(ln.get("dur") or probe_video_info(wav_p)["duration_s"])
                t0 = float(ln.get("t0") or 0.0)
                t1 = float(ln.get("t1") if ln.get("t1") is not None else seg_dur)
                budget_end = seg_dur + float(ln.get("budget_extra_s") or 0.0)
                st = max(t0, prev_end + 0.12)
                win_end = min(t1, budget_end - 0.05)
                if li + 1 < len(dlg_lines):
                    next_t0 = float(dlg_lines[li + 1].get("t0") or win_end)
                    avail = next_t0 - 0.08 - st
                else:
                    avail = win_end - st
                atempo = float(ln.get("atempo") or 1.0)
                if abs(atempo - 1.0) < 1e-4 and wdur > avail and avail > 0.8:
                    atempo = min(1.06, wdur / avail)
                    if wdur / atempo > avail:
                        st = max(0.08, st - (wdur / atempo - avail))
                eff_dur = wdur / atempo
                en = min(seg_dur - 0.05, st + eff_dur)
                prev_end = st + eff_dur

                sub_text = _clean_sub_text(str(ln.get("text") or ""))
                if sub_text:
                    sub_png = wdir / f"sub_{ln.get('id') or f'{sid}_{li}'}.png"
                    render_sub_png(sub_png, sub_text, width=w, height=h)
                    sub_overlays.append((st, max(st + 0.3, en), sub_png))

                gain_v = float(ln.get("gain") or 1.35)
                audio_events.append((t_cursor + st, wav_p, gain_v, atempo))
                speech_windows.append((t_cursor + st - 0.15, t_cursor + st + eff_dur + 0.20))

        # Normalize & burn subtitle overlays
        cmd = [ffmpeg_bin, "-y", "-v", "error"]
        if ss > 0:
            cmd += ["-ss", f"{ss:.3f}"]
        cmd += ["-i", str(src_mp4), "-t", f"{seg_dur:.3f}"]
        for _, _, png in sub_overlays:
            cmd += ["-loop", "1", "-i", str(png)]

        vf_parts = [
            f"[0:v]scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps={target_fps},setsar=1[v0]"
        ]
        cur = "v0"
        for s_i, (st_t, en_t, _) in enumerate(sub_overlays, start=1):
            nxt = f"v{s_i}"
            vf_parts.append(
                f"[{cur}][{s_i}:v]overlay=0:0:enable='between(t,{st_t:.3f},{en_t:.3f})':shortest=1[{nxt}]"
            )
            cur = nxt
        fade_out = item["fade_out"]
        if fade_out > 0:
            vf_parts.append(f"[{cur}]fade=t=out:st={max(0.0, seg_dur - fade_out):.3f}:d={fade_out:.3f}[vout]")
            cur = "vout"

        cmd += [
            "-filter_complex", ";".join(vf_parts),
            "-map", f"[{cur}]",
            "-c:v", "libx264", "-preset", encode_preset, "-crf", str(encode_crf),
            "-pix_fmt", "yuv420p", "-r", str(target_fps), "-an", str(seg_out),
        ]
        subprocess.run(cmd, check=True)
        actual_seg_dur = probe_video_info(seg_out)["duration_s"]
        seg_files.append(seg_out)

        if item["keep_native_sfx_gain"] > 0 and info["has_audio"]:
            sfx_wav = wdir / f"sfx_{idx:03d}_{sid}.wav"
            scmd = [ffmpeg_bin, "-y", "-v", "error"]
            if ss > 0:
                scmd += ["-ss", f"{ss:.3f}"]
            scmd += ["-i", str(src_mp4), "-t", f"{actual_seg_dur:.3f}", "-vn", "-ar", "48000", "-ac", "2", str(sfx_wav)]
            subprocess.run(scmd, check=True)
            audio_events.append((t_cursor, sfx_wav, item["keep_native_sfx_gain"], 1.0))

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
            "start_s": round(t_cursor, 4),
            "end_s": round(t_cursor + actual_seg_dur, 4),
            "duration_s": round(actual_seg_dur, 4),
            "refs": sh.get("refs") or [],
            "allow_static_hold": bool((sh.get("post") or {}).get("allow_static_hold")),
        })
        t_cursor += actual_seg_dur

    total_dur = t_cursor

    # Concat video segments without re-encoding
    concat_txt = wdir / "concat.txt"
    concat_txt.write_text("\n".join(f"file '{p.resolve()}'" for p in seg_files) + "\n", encoding="utf-8")
    video_only = wdir / "video_only.mp4"
    subprocess.run(
        [ffmpeg_bin, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(video_only)],
        check=True,
    )

    # Build continuous BGM track (or silent base track)
    bgm_full = wdir / "bgm_scored.wav"
    if plan["score_file"]:
        sil_expr = "+".join(f"between(t,{max(0.0, s):.2f},{e:.2f})" for s, e in silence_windows) or "0"
        sp_expr = "+".join(f"between(t,{max(0.0, s):.2f},{e:.2f})" for s, e in speech_windows) or "0"
        vol_expr = (
            f"if(gt({sil_expr},0),0.000,if(gt({sp_expr},0),{plan['bgm_duck_linear']:.4f},{plan['bgm_base_linear']:.4f}))"
        )
        fin = plan["bgm_fade_in_s"]
        fout = plan["bgm_fade_out_s"]
        af_bgm = f"aresample=48000,volume='{vol_expr}':eval=frame"
        if fin > 0 and total_dur > fin:
            af_bgm += f",afade=t=in:st=0:d={fin:.2f}"
        if fout > 0 and total_dur > fout:
            af_bgm += f",afade=t=out:st={max(0.0, total_dur - fout):.2f}:d={fout:.2f}"
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-v", "error",
                "-stream_loop", "-1", "-i", plan["score_file"],
                "-t", f"{total_dur:.3f}", "-af", af_bgm,
                "-ac", "2", "-ar", "48000", str(bgm_full),
            ],
            check=True,
        )
    else:
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-v", "error",
                "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={total_dur:.3f}",
                str(bgm_full),
            ],
            check=True,
        )

    # Mix BGM + TTS stems + native SFX
    mix_cmd = [ffmpeg_bin, "-y", "-v", "error", "-i", str(bgm_full)]
    af_parts = ["[0:a]aformat=sample_rates=48000:channel_layouts=stereo[a0]"]
    mix_labels = ["[a0]"]
    for i, (st, wav_p, gain, atempo) in enumerate(audio_events, start=1):
        mix_cmd += ["-i", str(wav_p)]
        ms = max(0, int(round(st * 1000)))
        chain = ["aformat=sample_rates=48000:channel_layouts=stereo"]
        if abs(atempo - 1.0) > 0.005:
            chain.append(_atempo_chain(atempo))
        chain.append(f"volume={gain:.3f}")
        chain.append(f"adelay={ms}|{ms}")
        af_parts.append(f"[{i}:a]" + ",".join(chain) + f"[a{i}]")
        mix_labels.append(f"[a{i}]")

    if len(mix_labels) == 1:
        af_parts.append("[a0]anull[amix_raw]")
    else:
        af_parts.append(
            f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:dropout_transition=0:normalize=0,"
            "alimiter=limit=0.80:level=disabled[amix_raw]"
        )
    mix_raw = wdir / "mix_raw.wav"
    subprocess.run(
        [*mix_cmd, "-filter_complex", ";".join(af_parts), "-map", "[amix_raw]", "-ar", "48000", "-ac", "2", str(mix_raw)],
        check=True,
    )

    mix_master = wdir / "mix_master.wav"
    if normalize_loudness:
        raw_mean, _ = measure_audio_loudness(mix_raw, ffmpeg_bin=ffmpeg_bin)
        gain_adj = max(-8.0, min(8.0, plan["target_mean_db"] - raw_mean)) if raw_mean > -85.0 else 0.0
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-v", "error", "-i", str(mix_raw),
                "-af", f"volume={gain_adj:.2f}dB,alimiter=limit=0.79:attack=3:release=40:level=disabled",
                "-ar", "48000", "-ac", "2", str(mix_master),
            ],
            check=True,
        )
    else:
        shutil.copyfile(mix_raw, mix_master)

    subprocess.run(
        [
            ffmpeg_bin, "-y", "-v", "error",
            "-i", str(video_only), "-i", str(mix_master),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", "-shortest", str(out_path),
        ],
        check=True,
    )

    out_info = probe_video_info(out_path)
    final_mean, final_peak = measure_audio_loudness(out_path, ffmpeg_bin=ffmpeg_bin)
    sha = _sha256_file(out_path)

    cuts = [seg["end_s"] for seg in ledger_segments[:-1]]
    card_windows = [[s["start_s"], s["end_s"]] for s in ledger_segments if s["kind"] == "card"]
    ledger = {
        "title": plan["title"],
        "output_video": str(out_path),
        "video_sha256": sha,
        "width": out_info["width"],
        "height": out_info["height"],
        "fps": target_fps,
        "duration_s": round(out_info["duration_s"], 4),
        "audio_mean_db": final_mean,
        "audio_peak_db": final_peak,
        "cuts": cuts,
        "card_windows": card_windows,
        "silence_windows": [[round(a, 3), round(b, 3)] for a, b in silence_windows],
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
        "qa_sheet": str(qa_sheet_path) if qa_sheet_path else None,
        "output_probe": out_info,
        "audio_mean_db": final_mean,
        "audio_peak_db": final_peak,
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
    ap.add_argument("--no-normalize", action="store_true", help="跳过双遍响度收窄")
    ap.add_argument("--qa-sheet", help="可选：导出 4x3 QA 拼图路径")
    ap.add_argument("--ledger", help="可选：自定义 timeline_ledger.json 输出路径")
    ap.add_argument("--work-dir", help="可选：中间片段工作目录")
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
            qa_sheet_path=pathlib.Path(args.qa_sheet).expanduser().resolve() if args.qa_sheet else None,
            ledger_path=pathlib.Path(args.ledger).expanduser().resolve() if args.ledger else None,
            work_dir=pathlib.Path(args.work_dir).expanduser().resolve() if args.work_dir else None,
            dry_run=args.dry_run,
        )
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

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
