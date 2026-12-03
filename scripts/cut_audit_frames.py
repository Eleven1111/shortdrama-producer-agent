#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cut_audit_frames.py — 两段式精准 Seek 高清切点对照抽帧工具（零三方依赖）。

专治 24fps 视频抽帧“前置快速 -ss 贴切点四舍五入落进同一关键帧”的假对齐陷阱，
为独立多模态审片（Gemini Neon 等）产出高分辨率切点前后帧 PNG（可选 Pillow 拼图）。

用法：
  python3 scripts/cut_audit_frames.py <video.mp4> --cuts 10.125,20.25,30.375 --out-dir ./audit_frames
  python3 scripts/cut_audit_frames.py <video.mp4> --edl edl.json --out-dir ./audit_frames --delta 0.12
"""
from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import subprocess
import sys
from typing import List, Tuple


def two_stage_seek_args(target_sec: float, pre_margin: float = 1.0) -> Tuple[float, float]:
    """Return (coarse_ss, fine_ss) for accurate two-stage ffmpeg seeking."""
    t = max(0.0, float(target_sec))
    coarse = max(0.0, t - pre_margin)
    fine = t - coarse
    return round(coarse, 6), round(fine, 6)


def probe_duration(video: pathlib.Path) -> float:
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(video),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(proc.stdout.strip())


def extract_frame(video: pathlib.Path, target_sec: float, out_png: pathlib.Path) -> None:
    coarse, fine = two_stage_seek_args(target_sec)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-ss",
        f"{coarse:.6f}",
        "-i",
        str(video),
        "-ss",
        f"{fine:.6f}",
        "-frames:v",
        "1",
        str(out_png),
    ]
    subprocess.run(cmd, check=True)


def parse_cuts_from_edl(edl_path: pathlib.Path) -> List[float]:
    """Compute cumulative cut boundaries from an EDL JSON list of {start, end} or {duration}."""
    raw = json.loads(edl_path.read_text(encoding="utf-8"))
    items = raw.get("segments", raw) if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        raise ValueError("EDL JSON must be a list or an object containing 'segments'")
    cuts: List[float] = []
    acc = 0.0
    for idx, seg in enumerate(items):
        if "duration" in seg:
            dur = float(seg["duration"])
        elif "start" in seg and "end" in seg:
            dur = float(seg["end"]) - float(seg["start"])
        else:
            raise ValueError(f"EDL item #{idx} missing duration or start/end")
        acc += max(0.0, dur)
        if idx < len(items) - 1:
            cuts.append(round(acc, 4))
    return cuts


def build_side_by_side(before_png: pathlib.Path, after_png: pathlib.Path, pair_png: pathlib.Path) -> bool:
    """Optionally stitch before/after PNGs side-by-side if Pillow is installed."""
    try:
        from PIL import Image  # type: ignore
    except ImportError:
        return False
    im_a = Image.open(before_png)
    im_b = Image.open(after_png)
    w = im_a.width + im_b.width + 8
    h = max(im_a.height, im_b.height)
    canvas = Image.new("RGB", (w, h), (20, 20, 20))
    canvas.paste(im_a, (0, 0))
    canvas.paste(im_b, (im_a.width + 8, 0))
    canvas.save(pair_png)
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="两段式精准 Seek 高清切点前后帧提取工具")
    ap.add_argument("video", help="待审视频路径（.mp4/.mov）")
    ap.add_argument("--cuts", help="逗号分隔的切点秒数，例如 10.125,20.25,30.375")
    ap.add_argument("--edl", help="EDL JSON 文件路径（自动累加 start/end 或 duration 计算切点）")
    ap.add_argument("--out-dir", required=True, help="高分辨率切点 PNG 输出目录")
    ap.add_argument("--delta", type=float, default=0.12, help="切点前后偏移秒数（默认 0.12s，约 3 帧@24fps）")
    ap.add_argument("--no-pair", action="store_true", help="跳过左右拼接对照图")
    args = ap.parse_args()

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        print("[FAIL] 需要本机安装 ffmpeg 与 ffprobe", file=sys.stderr)
        return 2

    video = pathlib.Path(args.video).expanduser().resolve()
    if not video.is_file():
        print(f"[FAIL] 视频文件不存在: {video}", file=sys.stderr)
        return 2

    cuts: List[float] = []
    if args.cuts:
        cuts.extend(float(x.strip()) for x in args.cuts.split(",") if x.strip())
    if args.edl:
        cuts.extend(parse_cuts_from_edl(pathlib.Path(args.edl).expanduser().resolve()))
    cuts = sorted(set(cuts))
    if not cuts:
        print("[FAIL] 请通过 --cuts 或 --edl 提供至少一个切点时间", file=sys.stderr)
        return 2

    dur = probe_duration(video)
    out_dir = pathlib.Path(args.out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = []

    for idx, c in enumerate(cuts, 1):
        t_before = max(0.0, min(dur - 0.05, c - args.delta))
        t_after = max(0.0, min(dur - 0.05, c + args.delta))
        f_before = out_dir / f"cut_{idx:02d}_before_{t_before:.2f}s.png"
        f_after = out_dir / f"cut_{idx:02d}_after_{t_after:.2f}s.png"
        extract_frame(video, t_before, f_before)
        extract_frame(video, t_after, f_after)
        pair_path = None
        if not args.no_pair:
            cand = out_dir / f"cut_{idx:02d}_pair_{c:.2f}s.png"
            if build_side_by_side(f_before, f_after, cand):
                pair_path = str(cand)
        manifest.append(
            {
                "cut_index": idx,
                "cut_sec": c,
                "before_sec": round(t_before, 4),
                "after_sec": round(t_after, 4),
                "before_png": str(f_before),
                "after_png": str(f_after),
                "pair_png": pair_path,
            }
        )

    idx_path = out_dir / "cut_audit_index.json"
    idx_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[OK] 已提取 {len(cuts)} 处切点高清前后帧 -> {out_dir}（索引：{idx_path.name}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
