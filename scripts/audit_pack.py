#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""audit_pack.py — Stage 8 对抗式独立盲审证据包生成器（ffmpeg/ffprobe + Pillow）。

为无上下文独立审片子代理一次性产出高信噪比证据包：
  1. `physical_probes.json` — 确定性物理探针（SHA256 / CFR·VFR / 音画尾差 / 响度与削波 / cropdetect 黑边 /
     freezedetect >2s 静帧 / blackdetect 闪黑 / voice_cast_check / 实验性周期循环候选）
  2. 实体聚类高清横排对比图 — 按 `manifest.shots[].refs` 自动分组产出 `qa_char_*.png` / `qa_prop_*.png` /
     `qa_loc_*.png`（含 `[REF]` 参考图首格）及全片卡+镜汇总 `qa_all_shots_hd.png`
  3. 两段式精准 Seek 切点对照图 — 复用 `cut_audit_frames.py` 在 `cuts/` 输出切点前后 HD 对照图
  4. `blind_audit_prompt.md` & `audit_verdict_template.json` — 对抗式 §5 C1–C5 盲审指令与裁决模板

用法：
  python3 scripts/audit_pack.py final.mp4 --out-dir audit_pack --manifest production_manifest.json --ledger final_timeline_ledger.json
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import pathlib
import re
import shutil
import statistics
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import assemble
import audit_evidence
import dialogue_sync
import cut_audit_frames  # noqa: E402
import voice_cast_check  # noqa: E402


def _sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_fps(rate_str: str | None) -> float:
    if not rate_str or rate_str == "0/0":
        return 0.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        d = float(den)
        return float(num) / d if d else 0.0
    return float(rate_str)


def _probe_media(video_path: pathlib.Path) -> dict:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(video_path)],
        capture_output=True, text=True, check=True,
    )
    data = json.loads(proc.stdout)
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt_dur = float(data.get("format", {}).get("duration") or 0.0)
    v_dur = float(v.get("duration") or fmt_dur) if v else 0.0
    a_dur = float(a.get("duration") or fmt_dur) if a else 0.0
    fps_r = _parse_fps(v.get("r_frame_rate")) if v else 0.0
    fps_avg = _parse_fps(v.get("avg_frame_rate")) if v else 0.0
    return {
        "duration_s": round(fmt_dur or v_dur, 4),
        "video_duration_s": round(v_dur, 4),
        "audio_duration_s": round(a_dur, 4),
        "has_video": v is not None,
        "has_audio": a is not None,
        "width": int(v.get("width") or 0) if v else 0,
        "height": int(v.get("height") or 0) if v else 0,
        "fps_r": round(fps_r, 3),
        "fps_avg": round(fps_avg, 3),
        "vfr_detected": bool(v and abs(fps_r - fps_avg) > 0.15),
        "av_skew_ms": round(abs(v_dur - a_dur) * 1000.0, 1) if (v and a) else None,
    }


def _probe_loudness(video_path: pathlib.Path) -> dict:
    proc = subprocess.run(
        ["ffmpeg", "-i", str(video_path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, check=False,
    )
    mean_m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", proc.stderr)
    max_m = re.search(r"max_volume:\s*([-\d.]+)\s*dB", proc.stderr)
    mean_db = float(mean_m.group(1)) if mean_m else -91.0
    max_db = float(max_m.group(1)) if max_m else -91.0

    ebu = assemble.measure_ebu_r128(video_path)
    mono_proc = subprocess.run(
        ["ffmpeg", "-i", str(video_path), "-af", "pan=mono|c0=0.5*c0+0.5*c1,volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, check=False,
    )
    mono_m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", mono_proc.stderr)
    mono_mean_db = float(mono_m.group(1)) if mono_m else None
    mono_fold_db = round(mono_mean_db - mean_db, 2) if (mono_mean_db is not None and mean_db > -80.0) else None

    tp = ebu["true_peak_dbtp"]
    return {
        "mean_db": mean_db,
        "max_db": max_db,
        "lufs": ebu["lufs"],
        "true_peak_dbtp": tp,
        "lra_lu": ebu["lra_lu"],
        "mono_fold_db": mono_fold_db,
        "clipping_detected": max_db > -0.8,
        "true_peak_exceeded": bool(tp is not None and tp > -1.0),
        "mono_phase_loss": bool(mono_fold_db is not None and mono_fold_db < -4.5),
        "silent_master": mean_db < -42.0,
        "too_quiet": -42.0 <= mean_db < -28.0,
    }


def _in_any_window(t: float, windows: list[tuple[float, float]], margin: float = 0.0) -> bool:
    return any((w0 - margin) <= t <= (w1 + margin) for w0, w1 in windows)


def _probe_cropdetect(video_path: pathlib.Path, sample_times: list[float], width: int, height: int) -> dict:
    crops: list[tuple[int, int]] = []
    for t in sample_times:
        coarse, fine = cut_audit_frames.two_stage_seek_args(t)
        proc = subprocess.run(
            [
                "ffmpeg", "-y", "-ss", f"{coarse:.4f}", "-i", str(video_path),
                "-ss", f"{fine:.4f}", "-frames:v", "1", "-vf", "cropdetect=18:2:0",
                "-f", "null", "-",
            ],
            capture_output=True, text=True, check=False,
        )
        matches = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", proc.stderr)
        if matches:
            cw, ch, _, _ = (int(x) for x in matches[-1])
            if cw > 32 and ch > 32:
                crops.append((cw, ch))
    if not crops or width <= 0 or height <= 0:
        return {"letterbox_detected": False, "samples": 0, "median_crop": None}

    med_w = statistics.median(c[0] for c in crops)
    med_h = statistics.median(c[1] for c in crops)
    w_loss = 1.0 - (med_w / width)
    h_loss = 1.0 - (med_h / height)
    frac_cropped = sum(1 for cw, ch in crops if cw < width * 0.96 or ch < height * 0.96) / len(crops)
    detected = (w_loss > 0.04 or h_loss > 0.04) and frac_cropped >= 0.5
    return {
        "letterbox_detected": bool(detected),
        "samples": len(crops),
        "median_crop": [int(med_w), int(med_h)],
        "frame_size": [width, height],
        "fraction_cropped": round(frac_cropped, 3),
    }


def _probe_freezes(
    video_path: pathlib.Path,
    total_dur: float,
    card_windows: list[tuple[float, float]],
    allowed_hold_windows: list[tuple[float, float]],
) -> list[dict]:
    proc = subprocess.run(
        ["ffmpeg", "-i", str(video_path), "-vf", "freezedetect=n=-60dB:d=2.0", "-f", "null", "-"],
        capture_output=True, text=True, check=False,
    )
    events: list[dict] = []
    cur_start: float | None = None
    for line in proc.stderr.splitlines():
        m_s = re.search(r"freeze_start:\s*([\d.]+)", line)
        if m_s:
            cur_start = float(m_s.group(1))
        m_d = re.search(r"freeze_duration:\s*([\d.]+)", line)
        if m_d and cur_start is not None:
            dur = float(m_d.group(1))
            s0, end = cur_start, cur_start + dur
            mid = (s0 + end) / 2.0
            cur_start = None
            if _in_any_window(mid, card_windows, margin=0.35) or _in_any_window(mid, allowed_hold_windows, margin=0.1):
                continue
            events.append({"start_s": round(s0, 3), "end_s": round(end, 3), "duration_s": round(dur, 3)})
    if cur_start is not None and (total_dur - cur_start) >= 2.0:
        s0, end = cur_start, total_dur
        mid = (s0 + end) / 2.0
        if not (_in_any_window(mid, card_windows, margin=0.35) or _in_any_window(mid, allowed_hold_windows, margin=0.1)):
            events.append({"start_s": round(s0, 3), "end_s": round(end, 3), "duration_s": round(end - s0, 3)})
    return events


def _probe_black_flashes(
    video_path: pathlib.Path,
    total_dur: float,
    card_windows: list[tuple[float, float]],
) -> list[dict]:
    proc = subprocess.run(
        ["ffmpeg", "-i", str(video_path), "-vf", "blackdetect=d=0.04:pic_th=0.98:pix_th=0.04", "-f", "null", "-"],
        capture_output=True, text=True, check=False,
    )
    events: list[dict] = []
    for line in proc.stderr.splitlines():
        m = re.search(r"black_start:([\d.]+)\s+black_end:([\d.]+)\s+black_duration:([\d.]+)", line)
        if not m:
            continue
        b0, b1, bd = float(m.group(1)), float(m.group(2)), float(m.group(3))
        mid = (b0 + b1) / 2.0
        # Exclude declared card windows and video start/end fade edges
        if b0 < 0.75 or b1 > (total_dur - 0.85):
            continue
        if _in_any_window(mid, card_windows, margin=0.55):
            continue
        events.append({"start_s": round(b0, 3), "end_s": round(b1, 3), "duration_s": round(bd, 3)})
    return events


def _probe_audio_silence_dropouts(
    video_path: pathlib.Path,
    total_dur: float,
    card_windows: list[tuple[float, float]],
    declared_silence_windows: list[tuple[float, float]],
) -> list[dict]:
    proc = subprocess.run(
        ["ffmpeg", "-i", str(video_path), "-af", "silencedetect=noise=-50dB:d=1.8", "-f", "null", "-"],
        capture_output=True, text=True, check=False,
    )
    dropouts: list[dict] = []
    cur_start: float | None = None
    for line in proc.stderr.splitlines():
        m_s = re.search(r"silence_start:\s*([\d.]+)", line)
        if m_s:
            cur_start = float(m_s.group(1))
        m_e = re.search(r"silence_end:\s*([\d.]+)\s*\|\s*silence_duration:\s*([\d.]+)", line)
        if m_e and cur_start is not None:
            s0 = cur_start
            s1 = float(m_e.group(1))
            sd = float(m_e.group(2))
            cur_start = None
            mid = (s0 + s1) / 2.0
            if s0 < 0.5 or s1 > (total_dur - 0.8):
                continue
            if _in_any_window(mid, card_windows, margin=0.4) or _in_any_window(mid, declared_silence_windows, margin=0.6):
                continue
            dropouts.append({"start_s": round(s0, 3), "end_s": round(s1, 3), "duration_s": round(sd, 3)})
    return dropouts


def _build_grid_sheet(tiles: list[tuple[str, pathlib.Path]], out_png: pathlib.Path, tile_w: int = 560, cols: int = 4) -> str | None:
    if not tiles:
        return None
    try:
        from PIL import Image, ImageDraw, ImageFont  # type: ignore
    except ImportError:
        return None

    opened: list[tuple[str, Image.Image]] = []
    max_th = 0
    for label, p in tiles:
        if not p.is_file():
            continue
        im = Image.open(p).convert("RGB")
        ratio = tile_w / max(1, im.width)
        th = int(round(im.height * ratio))
        resized = im.resize((tile_w, th), Image.Resampling.LANCZOS)
        max_th = max(max_th, th)
        opened.append((label, resized))
    if not opened:
        return None

    ncols = min(cols, len(opened))
    nrows = (len(opened) + ncols - 1) // ncols
    hdr_h = 34
    pad = 12
    cell_w = tile_w + pad
    cell_h = max_th + hdr_h + pad
    canvas = Image.new("RGB", (ncols * cell_w + pad, nrows * cell_h + pad), (18, 22, 28))
    draw = ImageDraw.Draw(canvas)
    try:
        font = ImageFont.truetype("/System/Library/Fonts/PingFang.ttc", size=20)
    except Exception:
        try:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", size=18)
        except Exception:
            font = ImageFont.load_default()

    for idx, (label, im) in enumerate(opened):
        r, c = divmod(idx, ncols)
        x0 = pad + c * cell_w
        y0 = pad + r * cell_h
        draw.rectangle([x0, y0, x0 + tile_w, y0 + hdr_h], fill=(32, 38, 48))
        draw.text((x0 + 8, y0 + 5), label[:42], font=font, fill=(235, 242, 250))
        canvas.paste(im, (x0, y0 + hdr_h))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png)
    return str(out_png)


_AD_HOLD_ROLES = {"end_card", "packshot", "cta_card", "落版"}


def _segments_from_inputs(
    video_dur: float,
    manifest: dict | None,
    ledger: dict | None,
) -> tuple[list[dict], list[float], list[tuple[float, float]], list[tuple[float, float]], list[tuple[float, float]]]:
    content_type = str(
        ((manifest or {}).get("meta") or {}).get("content_type")
        or (manifest or {}).get("content_type")
        or "drama"
    ).strip().lower()
    shot_meta_by_id = {
        str(sh.get("id")): sh
        for sh in ((manifest or {}).get("shots") or [])
        if isinstance(sh, dict) and sh.get("id")
    }

    def _collect_hold_wins(segs: list[dict]) -> list[tuple[float, float]]:
        wins: list[tuple[float, float]] = []
        last_idx = len(segs) - 1
        for idx, s in enumerate(segs):
            sid = str(s.get("id") or "")
            sh = shot_meta_by_id.get(sid) or {}
            post = sh.get("post") if isinstance(sh.get("post"), dict) else {}
            role = str(s.get("role") or sh.get("role") or post.get("role") or "").strip().lower()
            explicit_flag = s.get("allow_static_hold")
            if explicit_flag is None:
                explicit_flag = post.get("allow_static_hold")
            if explicit_flag is False:
                continue
            is_declared = bool(explicit_flag)
            is_ad_role = content_type in {"ad", "branded_drama"} and role in _AD_HOLD_ROLES
            seg_dur = float(s.get("duration_s", float(s["end_s"]) - float(s["start_s"])))
            is_ad_tail = (
                content_type in {"ad", "branded_drama"}
                and idx == last_idx
                and s.get("kind", "shot") == "shot"
                and seg_dur <= 4.0
            )
            if is_declared or is_ad_role or is_ad_tail:
                wins.append((float(s["start_s"]), float(s["end_s"])))
        return wins

    if ledger and isinstance(ledger.get("segments"), list) and ledger["segments"]:
        segs = ledger["segments"]
        cuts = [float(c) for c in (ledger.get("cuts") or [])]
        card_wins = [(float(a), float(b)) for a, b in (ledger.get("card_windows") or [])]
        sil_wins = [(float(a), float(b)) for a, b in (ledger.get("silence_windows") or [])]
        hold_wins = _collect_hold_wins(segs)
        return segs, cuts, card_wins, sil_wins, hold_wins

    segs: list[dict] = []
    cuts: list[float] = []
    card_wins = []
    if manifest and isinstance(manifest.get("shots"), list) and manifest["shots"]:
        t = 0.0
        for idx, sh in enumerate(manifest["shots"]):
            ed = sh.get("editorial") or {}
            post = sh.get("post") or {}
            dur = float(ed.get("effective_duration_s") or sh.get("duration") or 4.0)
            seg = {
                "index": idx,
                "kind": "shot",
                "id": sh.get("id") or f"shot_{idx + 1:02d}",
                "start_s": round(t, 4),
                "end_s": round(t + dur, 4),
                "duration_s": round(dur, 4),
                "refs": sh.get("refs") or [],
                "allow_static_hold": post.get("allow_static_hold"),
                "role": sh.get("role") or post.get("role"),
            }
            segs.append(seg)
            t += dur
            if idx < len(manifest["shots"]) - 1:
                cuts.append(round(t, 4))
        return segs, cuts, card_wins, [], _collect_hold_wins(segs)

    # Fallback: 8 uniform time buckets
    n = 8
    step = video_dur / n
    for idx in range(n):
        segs.append({
            "index": idx,
            "kind": "shot",
            "id": f"seg_{idx + 1:02d}",
            "start_s": round(idx * step, 3),
            "end_s": round((idx + 1) * step, 3),
            "duration_s": round(step, 3),
            "refs": [],
        })
        if idx < n - 1:
            cuts.append(round((idx + 1) * step, 3))
    return segs, cuts, [], [], []


def generate_audit_pack(
    video_path: pathlib.Path,
    out_dir: pathlib.Path,
    *,
    manifest_path: pathlib.Path | None = None,
    ledger_path: pathlib.Path | None = None,
    extra_cuts: list[float] | None = None,
    delta: float = 0.12,
    workers: int = 0,
    shadow_media: bool = False,
    lip_plan: pathlib.Path | None = None,
) -> dict:
    if not video_path.is_file():
        raise FileNotFoundError(f"待审视频不存在: {video_path}")
    for path in (manifest_path, ledger_path):
        if path is not None and not path.is_file():
            raise FileNotFoundError(path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path and manifest_path.is_file() else None
    manifest_dir = manifest_path.parent if manifest_path else video_path.parent
    ledger = json.loads(ledger_path.read_text(encoding="utf-8")) if ledger_path and ledger_path.is_file() else None

    sha = _sha256_file(video_path)
    if ledger_path and (not ledger or ledger.get("video_sha256") != sha or not ledger.get("segments")):
        raise ValueError("时间轴缺失或成片 SHA256 不符，不可复用旧审片数据")
    if ledger and manifest_path and ledger.get("manifest_sha256"):
        if ledger["manifest_sha256"] != _sha256_file(manifest_path):
            raise ValueError("合成清单 SHA256 与时间轴不符")
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise RuntimeError("需要本机安装 ffmpeg 与 ffprobe")

    out_dir.mkdir(parents=True, exist_ok=True)
    frames_dir = out_dir / "frames"
    cuts_dir = out_dir / "cuts"
    frames_dir.mkdir(exist_ok=True)
    cuts_dir.mkdir(exist_ok=True)
    eff_workers = workers if workers > 0 else min(8, os.cpu_count() or 4)
    eff_workers = max(1, eff_workers)

    # Probe media first (needed for duration/fps validation); run loudness concurrently with segment prep
    media = _probe_media(video_path)
    segs, cuts, card_wins, sil_wins, hold_wins = _segments_from_inputs(media["duration_s"], manifest, ledger)
    if ledger and "frame_count" in ledger:
        cursor = 0
        for idx, seg in enumerate(segs):
            if seg["index"] != idx or seg["start_frame"] != cursor or seg["end_frame"] <= cursor:
                raise ValueError("时间轴帧区间不连续")
            cursor = seg["end_frame"]
        if (cursor != ledger["frame_count"] or abs(media["fps_avg"] - ledger["fps"]) > .001
                or round(media["video_duration_s"] * ledger["fps"]) != cursor):
            raise ValueError("时间轴帧数或帧率与成片不一致")
    if extra_cuts:
        cuts = sorted(set(cuts + extra_cuts))

    # Build deterministic mid-frame job list (order preserved)
    frame_jobs: list[tuple[dict, str, float, pathlib.Path]] = []
    sample_midpoints: list[float] = []
    for s in segs:
        sid = s["id"]
        s0, s1 = float(s["start_s"]), float(s["end_s"])
        if s1 > media["duration_s"]:
            s1 = media["duration_s"]
        if s1 <= s0:
            continue
        mid = max(0.05, min(media["duration_s"] - 0.05, (s0 + s1) / 2.0))
        f_png = frames_dir / f"{s['index']:03d}_{sid}_{mid:.2f}s.png"
        frame_jobs.append((s, sid, mid, f_png))
        if s.get("kind", "shot") == "shot":
            sample_midpoints.append(mid)

    def _extract_mid(job: tuple[dict, str, float, pathlib.Path]) -> tuple[str, str, pathlib.Path]:
        _, sid, mid, f_png = job
        cut_audit_frames.extract_frame(video_path, mid, f_png)
        return sid, f"{sid} @{mid:.2f}s", f_png

    # Run independent FFmpeg probes + frame extractions concurrently (identical outputs)
    with ThreadPoolExecutor(max_workers=eff_workers) as ex:
        fut_loud = ex.submit(_probe_loudness, video_path)
        fut_crop = ex.submit(_probe_cropdetect, video_path, sample_midpoints[:10], media["width"], media["height"])
        fut_frz = ex.submit(_probe_freezes, video_path, media["duration_s"], card_wins, hold_wins)
        fut_blk = ex.submit(_probe_black_flashes, video_path, media["duration_s"], card_wins)
        fut_aud = ex.submit(_probe_audio_silence_dropouts, video_path, media["duration_s"], card_wins, sil_wins)
        frame_results = list(ex.map(_extract_mid, frame_jobs))
        loudness = fut_loud.result()
        crop_probe = fut_crop.result()
        freezes = fut_frz.result()
        black_flashes = fut_blk.result()
        audio_dropouts = fut_aud.result()

    seg_frames: dict[str, list[tuple[str, pathlib.Path]]] = {}
    all_tiles: list[tuple[str, pathlib.Path]] = []
    for sid, label, f_png in frame_results:
        all_tiles.append((label, f_png))
        seg_frames.setdefault(sid, []).append((label, f_png))

    # Voice cast probe if manifest carries voice data
    voice_report = None
    if manifest and (manifest.get("cast") or any(sh.get("dialogue") for sh in manifest.get("shots") or [])):
        import preflight
        vitems = preflight._flatten_voice_entries(manifest)
        if vitems:
            voice_report = voice_cast_check.check_voice_manifest({"lines": vitems}, require_asr=False)

    auto_flags: list[dict] = []
    if media["vfr_detected"]:
        auto_flags.append({"severity": "CRITICAL", "code": "VFR_DETECTED", "detail": f"fps_r={media['fps_r']} vs fps_avg={media['fps_avg']}"})
    if media["av_skew_ms"] is not None and media["av_skew_ms"] > 20.0:
        auto_flags.append({"severity": "CRITICAL", "code": "AV_SKEW", "detail": f"av_skew_ms={media['av_skew_ms']}"})
    if loudness["clipping_detected"]:
        auto_flags.append({"severity": "CRITICAL", "code": "AUDIO_CLIPPING", "detail": f"max_db={loudness['max_db']} > -0.8 dBFS"})
    if loudness.get("true_peak_exceeded"):
        tp_val = loudness["true_peak_dbtp"]
        sev = "CRITICAL" if tp_val > -0.5 else "WARN"
        auto_flags.append({"severity": sev, "code": "TRUE_PEAK_EXCEEDED", "detail": f"true_peak={tp_val} dBTP > -1.0 dBTP"})
    if loudness.get("mono_phase_loss"):
        auto_flags.append({"severity": "WARN", "code": "MONO_PHASE_LOSS", "detail": f"mono_fold_db={loudness['mono_fold_db']} dB < -4.5 dB（手机单声道外放存在相位抵消风险）"})
    if loudness["silent_master"] and not (manifest or {}).get("meta", {}).get("intentional_silence"):
        auto_flags.append({"severity": "CRITICAL", "code": "SILENT_MASTER", "detail": f"mean_db={loudness['mean_db']}"})
    if crop_probe["letterbox_detected"]:
        auto_flags.append({"severity": "CRITICAL", "code": "LETTERBOX_BARS", "detail": f"median_crop={crop_probe['median_crop']} vs {crop_probe['frame_size']}"})
    for fr in freezes:
        sev = "CRITICAL" if fr["duration_s"] >= 2.3 else "WARN"
        auto_flags.append({"severity": sev, "code": "FREEZE_HOLD", "detail": f"{fr['start_s']}–{fr['end_s']}s ({fr['duration_s']}s)"})
    for bf in black_flashes:
        code = "BLACK_FLASH" if bf["duration_s"] <= 0.6 else "UNINTENDED_BLACKOUT"
        auto_flags.append({"severity": "CRITICAL", "code": code, "detail": f"{bf['start_s']}–{bf['end_s']}s ({bf['duration_s']}s)"})
    for ad in audio_dropouts:
        auto_flags.append({"severity": "CRITICAL", "code": "UNEXPLAINED_AUDIO_DROPOUT", "detail": f"{ad['start_s']}–{ad['end_s']}s ({ad['duration_s']}s)"})
    if voice_report and voice_report["errors"]:
        for ve in voice_report["errors"]:
            auto_flags.append({"severity": "CRITICAL", "code": "VOICE_CAST_ERROR", "detail": ve})

    cut_review = audit_evidence.review_cut(manifest or {}, segs, media["fps_avg"])
    # Keep internal changes visible even if the middle frame is flawless.
    for check in cut_review["state_checks"]:
        seg = segs[check["index"]]
        if "start_frame" not in seg:
            continue
        frames = seg["end_frame"] - seg["start_frame"]
        if frames < 1:
            raise ValueError("时间轴片段不足一帧")
        count = min(frames, 24, max(3, round(seg["duration_s"] * 4)))
        samples = sorted({round(i * (frames-1) / max(1, count-1)) for i in range(count)})
        select = "+".join(f"eq(n,{i})" for i in samples)
        path = out_dir / f"motion_{check['index']:03d}.jpg"
        start = seg["start_frame"] / ledger["fps"]
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.8f}", "-i", str(video_path),
                        "-vf", f"select='{select}',scale=400:-2,tile=4x{(count+3)//4}:nb_frames={count}",
                        "-frames:v", "1", "-q:v", "2", str(path)], check=True)
        check["strip"] = path.name
        check["frames"] = [seg["start_frame"] + i for i in samples]
    for message in (ledger or {}).get("warnings", []):
        auto_flags.append({"severity": "WARN", "code": "ASSEMBLY", "detail": message})
    sync = dialogue_sync.check_sync(video_path, segs)
    for row in sync:
        if row["status"] == "inconclusive":
            auto_flags.append({"severity": "WARN", "code": "SYNC_UNCERTAIN", "detail": str(row)})
        elif abs(row["offset_ms"]) > 120:
            auto_flags.append({"severity": "CRITICAL", "code": "DIALOGUE_DRIFT", "detail": str(row)})
    if cut_review["reconsider_full_takes"]:
        auto_flags.append({"severity": "WARN", "code": "WHOLE_TAKES", "detail": "逐段复核入出点和保留理由"})
    for miss in cut_review["timing_misses"]:
        auto_flags.append({"severity": "WARN", "code": "CUT_TARGET", "detail": str(miss)})

    # Entity-grouped HD comparison matrices
    matrices: list[str] = []
    all_grid = _build_grid_sheet(all_tiles, out_dir / "qa_all_shots_hd.png", tile_w=560, cols=4)
    if all_grid:
        matrices.append(all_grid)

    assets = (manifest or {}).get("assets") or {}
    refs_map: dict[str, list[tuple[str, pathlib.Path]]] = {}
    shots_refs_src = manifest.get("shots") if manifest else segs
    for s in shots_refs_src or []:
        sid = s.get("id")
        if sid not in seg_frames:
            continue
        for ref_id in s.get("refs") or []:
            refs_map.setdefault(str(ref_id), []).extend(seg_frames[sid])

    for ref_id, tiles in sorted(refs_map.items()):
        # Deduplicate while preserving order
        seen_p: set[pathlib.Path] = set()
        uniq_tiles: list[tuple[str, pathlib.Path]] = []
        acfg = assets.get(ref_id) if isinstance(assets.get(ref_id), dict) else {}
        ref_path_raw = acfg.get("path") if acfg else None
        if ref_path_raw:
            rp = pathlib.Path(ref_path_raw)
            if not rp.is_absolute():
                rp = manifest_dir / rp
            if rp.is_file():
                uniq_tiles.append((f"[REF] {ref_id}", rp))
        for lbl, fp in tiles:
            if fp not in seen_p:
                seen_p.add(fp)
                uniq_tiles.append((lbl, fp))
        kind = str((acfg or {}).get("kind") or "ent").lower()
        prefix = {"character": "char", "char": "char", "prop": "prop", "location": "loc", "loc": "loc"}.get(kind, "ent")
        safe_id = re.sub(r"[^A-Za-z0-9_-]+", "_", ref_id)
        out_m = _build_grid_sheet(uniq_tiles, out_dir / f"qa_{prefix}_{safe_id}.png", tile_w=560, cols=4)
        if out_m:
            matrices.append(out_m)

    # Extract high-res two-stage cut pairs (parallelized, order preserved)
    cut_jobs: list[tuple[int, float]] = [
        (idx, c) for idx, c in enumerate(cuts, 1)
        if not (c <= 0.05 or c >= media["duration_s"] - 0.05)
    ]

    def _build_cut(job: tuple[int, float]) -> dict:
        idx, c = job
        t_b = max(0.0, min(media["duration_s"] - 0.05, c - delta))
        t_a = max(0.0, min(media["duration_s"] - 0.05, c + delta))
        fb = cuts_dir / f"cut_{idx:02d}_before_{t_b:.2f}s.png"
        fa = cuts_dir / f"cut_{idx:02d}_after_{t_a:.2f}s.png"
        cut_audit_frames.extract_frame(video_path, t_b, fb)
        cut_audit_frames.extract_frame(video_path, t_a, fa)
        pair_p = cuts_dir / f"cut_{idx:02d}_pair_{c:.2f}s.png"
        ok_pair = cut_audit_frames.build_side_by_side(fb, fa, pair_p)
        return {
            "cut_index": idx,
            "cut_sec": c,
            "before_png": str(fb),
            "after_png": str(fa),
            "pair_png": str(pair_p) if ok_pair else None,
        }

    if cut_jobs and eff_workers > 1:
        with ThreadPoolExecutor(max_workers=min(eff_workers, len(cut_jobs))) as ex:
            cut_manifest = list(ex.map(_build_cut, cut_jobs))
    else:
        cut_manifest = [_build_cut(j) for j in cut_jobs]
    (cuts_dir / "cut_audit_index.json").write_text(json.dumps(cut_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    content_type = str(
        ((manifest or {}).get("meta") or {}).get("content_type")
        or (manifest or {}).get("content_type")
        or "drama"
    ).strip().lower()
    probes = {
        "video": str(video_path),
        "video_sha256": sha,
        "content_type": content_type,
        "media": media,
        "ledger_verified": bool(ledger and manifest and ledger.get("manifest_sha256") and ledger.get("frame_count")),
        "manifest_hash": audit_evidence.manifest_hash(manifest),
        "cut_review": cut_review,
        "dialogue_sync": sync,
        "loudness": loudness,
        "cropdetect": crop_probe,
        "freezes_over_2s": freezes,
        "black_flashes": black_flashes,
        "audio_dropouts": audio_dropouts,
        "voice_cast_report": voice_report,
        "experimental_loop_check": {"experimental": True, "status": "skipped_default"},
        "auto_flags": auto_flags,
        "matrices": matrices,
        "cut_pairs_count": len(cut_manifest),
    }
    if lip_plan is not None:
        import realistic_lips
        probes["realistic_lips"] = realistic_lips.measure(video_path, lip_plan, media)
        for row in probes["realistic_lips"]:
            if row["status"] in ("drift", "inconclusive"):
                drift = row["status"] == "drift"
                auto_flags.append({"severity": "CRITICAL" if drift else "WARN",
                                   "code": "LIP_DRIFT" if drift else "LIP_UNCERTAIN",
                                   "detail": f"{row['role']} @{row['start_s']}s " +
                                   (f"{row['drift_ms']} ms" if drift else row['reason'])})
    if shadow_media:
        import media_judge
        probes["media_judge"] = media_judge.measure(video_path, manifest or {}, segs, manifest_dir)
    (out_dir / "physical_probes.json").write_text(json.dumps(probes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    verdict_tpl = audit_evidence.verdict_template(probes, out_dir / "physical_probes.json")
    (out_dir / "audit_verdict_template.json").write_text(
        json.dumps(verdict_tpl, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    prompt_md = f"""# 对抗式独立多模态盲审任务（§5 C1–C5 Defect Hunter）

你是一位**与作者完全隔离的冷酷成片质量审计员**。你的职责不是夸赞“整体不错”，而是**找齐所有破坏观众沉浸感的技术硬伤、跨镜穿帮与封装缺陷**——放过任意 CRITICAL 缺陷即视为审片失职。

## 第一遍只给终版视频
先独立通看，不读剧本、分镜或作者解释。用 viewer 复述因果、人物做的选择与后果，指出最难理解或最有力的瞬间。非剧情作品描述意图和观看体验。记录后才打开证据包。

## 必查证据清单（全部逐张读图核验）
1. 物理探针：`physical_probes.json`（先逐条核对 `auto_flags`、`loudness`、`cropdetect`、`freezes_over_2s`、`black_flashes`、`audio_dropouts`）
2. 全片字卡与逐镜高清总览：`qa_all_shots_hd.png`（逐张细看人物、场景、**字卡日历时间算术**、有无角落半透明新闻/PPT角标、有无黑边）
3. 实体聚类高清横排对比图：`qa_char_*.png` / `qa_prop_*.png` / `qa_loc_*.png`（横向对比同一角色五官/发型/眼镜/服饰、核心道具外形状态是否在跨镜中发生漂移或换脸）
4. 高清切点对照图：`cuts/cut_*_pair_*.png`（核对硬切前后是否突然变人物、换场景逻辑断裂或画面闪黑）

## C1–C5 对抗核查项
- **C1 技术与响度**：严禁 VFR、黑边信箱、削波爆音（`max_db > -0.8 dBFS`）、无故静音黑洞、`>2.0s` 无信息静帧、意外闪黑帧（`0.04–0.6s`）。
- **C2 跨镜实体一致性**：同角色跨镜换脸/换人/眼镜服饰突跳；核心道具（药瓶/手机/U盘/刀剑）形态或状态跨镜跳变。
- **C3 剧作时间线与声线**：字卡相对日期与绝对月份日历算术矛盾（如 `10.29` 的“四个月前”写成“五月”）；台词串戏、字幕错别字。
- **C4 音画与切点**：音画尾差超限、切点突兀穿帮、说话时闭嘴或闭嘴时张嘴。
- **C5 画面洁净度**：剧情/动画片画面角落禁止出现新闻式半透明角标框/色条或 AI 水印/乱码。

## 第二遍逐项填写 evidence，使用片中 MM:SS 和独立观察
- editing 核对节奏、无新增信息的重复解释、决定发生时是否看见反应。cut_decisions 对照 cut_review.decisions 和 timing_misses，说明为何保留整段或偏离计划，不能机械切短。
- continuity 核对同一时空回切时的站位、姿态和物件归属。逐条 state_序号 回看对应片段，逐帧查交互和数值变化。expected 是声明，须对照画面、台词和字卡。
- sound 复听终版混音，逐条 native_序号 单听 cut_review.native_audio 的 file 再听同位置混音，检查残留语音、串音与重复拟音。识别无结果也要听。
- lips_N 在对应角色窗口核对发音、停顿、微笑、遮挡与跟踪身份，记录 MM:SS 和具体观察。相对漂移为正表示声音滞后。dialogue_sync 逐条复核配音样本与字幕、可见口型。偏差只度量配音与排程，inconclusive 必须人工复听。picture 检查构图、遮挡和画面缺陷。
- **效果终审项**：剧情必填 `story_causal_recall`（因果复述）、`story_dropoff`（想停位置与原因）、`story_payoff`（欠账兑现）；品牌短剧另须填 `ad_brand_attribution`（品牌归因）；广告必填 `ad_brand_attribution`（遮尾品牌归因）、`ad_claim_visual_proof`（主张视觉实证）；氛围片必填 `mood_experience`（观看体验）。禁用“看着还行”等敷衍评语。
- 无法确认时保留 PENDING。CRITICAL 必须修复后重跑。只有独立审片完成才填写 independent_auditor=true。核实 teardown 中 active_gpu_sessions 和 active_autopilot_jobs 的实数。

## 裁决输出格式（写入 `audit_verdict.json`）
严格填写 `audit_verdict_template.json` 中的字段，保留 `video_sha256: "{sha}"` 和探针摘要，与 physical_probes.json 同目录保存；若发现任意 CRITICAL 缺陷，`verdict` 必须为 `"FAIL"` 且给出 `repair_tier`（`tier1_local` 零算力修补 vs `tier2_targeted_reroll` 仅重抽 1–3 条崩坏镜）。
"""
    (out_dir / "blind_audit_prompt.md").write_text(prompt_md, encoding="utf-8")

    return {
        "status": "ok",
        "out_dir": str(out_dir),
        "video_sha256": sha,
        "auto_flags": auto_flags,
        "matrices": matrices,
        "cut_pairs_count": len(cut_manifest),
        **({"realistic_lips": [{k: v for k, v in row.items() if k != "track"}
                                for row in probes["realistic_lips"]]} if lip_plan is not None else {}),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Stage 8 对抗式独立盲审证据包生成器")
    ap.add_argument("video", help="待审成片 .mp4 路径")
    ap.add_argument("--out-dir", required=True, help="审片证据包输出目录")
    ap.add_argument("--manifest", help="可选：production_manifest.json 路径（用于实体聚类与配音检查）")
    ap.add_argument("--ledger", help="可选：timeline_ledger.json 路径（提供机器精确分段与切点）")
    ap.add_argument("--cuts", help="可选：额外逗号分隔切点秒数")
    ap.add_argument("--delta", type=float, default=0.12)
    ap.add_argument("--realistic-lips", type=pathlib.Path, help="写实角色口型窗口 JSON，使用本地 Vision")
    ap.add_argument("--shadow-media", action="store_true", help="附加本地观察性视听检测")
    ap.add_argument("--workers", type=int, default=0, help="并行抽帧与探针线程数（0=自动，1=串行）")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    extra_cuts = [float(x.strip()) for x in args.cuts.split(",") if x.strip()] if args.cuts else None
    try:
        res = generate_audit_pack(
            pathlib.Path(args.video).expanduser().resolve(),
            pathlib.Path(args.out_dir).expanduser().resolve(),
            manifest_path=pathlib.Path(args.manifest).expanduser().resolve() if args.manifest else None,
            ledger_path=pathlib.Path(args.ledger).expanduser().resolve() if args.ledger else None,
            extra_cuts=extra_cuts,
            delta=args.delta,
            workers=args.workers, shadow_media=args.shadow_media, lip_plan=args.realistic_lips,
        )
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(
            f"audit_pack [ok] -> {res['out_dir']} | matrices={len(res['matrices'])} | "
            f"cuts={res['cut_pairs_count']} | auto_flags={len(res['auto_flags'])}"
        )
        for fl in res["auto_flags"]:
            print(f"  [{fl['severity']}] {fl['code']}: {fl['detail']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
