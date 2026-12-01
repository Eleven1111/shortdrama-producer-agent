#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""frame_handoff.py — 本地零 token 视频视觉接力与音画探针（ffmpeg / ffprobe）。

兑现「已接受实拍像素覆盖计划态」纪律：
  1. 用 ffprobe 读取实出视频的真实时长、分辨率、画幅、FPS 与音轨信息；
  2. 用 ffmpeg 抽取真实末帧 PNG（可选首帧 PNG），供下一镜 I2V 锚定或模型 Read 目验；
  3. 用 volumedetect 检测静默/死音轨（max_volume < -60dB）或削波风险（≥ -0.2dB）。

用法：
  python3 scripts/frame_handoff.py <clip.mp4>
  python3 scripts/frame_handoff.py <clip.mp4> --out-end shot01_end.png --out-start shot01_start.png --json
"""
from __future__ import annotations
import argparse, json, pathlib, re, shutil, subprocess, sys

MAX_VOL_RE = re.compile(r"max_volume:\s*([-\d.]+)\s*dB")
MEAN_VOL_RE = re.compile(r"mean_volume:\s*([-\d.]+)\s*dB")


def require_tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"缺少依赖命令 `{name}`，请先安装 ffmpeg/ffprobe 并确保其在 PATH 中")
    return path


def probe_video(video_path: pathlib.Path) -> dict:
    ffprobe = require_tool("ffprobe")
    proc = subprocess.run(
        [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(video_path)],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe 失败: {proc.stderr.strip()}")
    data = json.loads(proc.stdout)
    streams = data.get("streams", [])
    vstream = next((s for s in streams if s.get("codec_type") == "video"), None)
    astream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not vstream:
        raise RuntimeError(f"未检测到视频流: {video_path}")

    duration = float(data.get("format", {}).get("duration") or vstream.get("duration") or 0.0)
    fps_raw = vstream.get("avg_frame_rate") or vstream.get("r_frame_rate") or "0/1"
    num, _, den = fps_raw.partition("/")
    fps = round(float(num) / float(den), 3) if den and float(den) != 0 else 0.0
    width = int(vstream.get("width", 0))
    height = int(vstream.get("height", 0))

    return {
        "file": str(video_path),
        "duration_s": round(duration, 3),
        "width": width,
        "height": height,
        "fps": fps,
        "video_codec": vstream.get("codec_name"),
        "has_audio": astream is not None,
        "audio_codec": astream.get("codec_name") if astream else None,
        "audio_sample_rate": int(astream["sample_rate"]) if astream and astream.get("sample_rate") else None,
    }


def detect_audio_levels(video_path: pathlib.Path) -> dict:
    ffmpeg = require_tool("ffmpeg")
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(video_path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, check=False,
    )
    max_m = MAX_VOL_RE.search(proc.stderr)
    mean_m = MEAN_VOL_RE.search(proc.stderr)
    max_db = float(max_m.group(1)) if max_m else None
    mean_db = float(mean_m.group(1)) if mean_m else None
    flags = []
    if max_db is not None and max_db < -60.0:
        flags.append("audio_effectively_silent")
    if max_db is not None and max_db >= -0.2:
        flags.append("audio_clipping_risk")
    return {"max_volume_db": max_db, "mean_volume_db": mean_db, "flags": flags}


def extract_frame(video_path: pathlib.Path, out_path: pathlib.Path, mode: str) -> pathlib.Path:
    ffmpeg = require_tool("ffmpeg")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if mode == "start":
        cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(video_path),
               "-frames:v", "1", str(out_path)]
    else:
        cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-sseof", "-0.15",
               "-i", str(video_path), "-update", "1", "-frames:v", "1", str(out_path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not out_path.is_file() or out_path.stat().st_size == 0:
        # 极短视频回退：解码取最后一帧
        fallback = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(video_path),
                    "-frames:v", "1", str(out_path)]
        proc2 = subprocess.run(fallback, capture_output=True, text=True, check=False)
        if proc2.returncode != 0 or not out_path.is_file():
            raise RuntimeError(f"抽帧失败({mode}): {proc.stderr.strip() or proc2.stderr.strip()}")
    return out_path


def run_handoff(
    video_path: pathlib.Path,
    out_end: pathlib.Path | None = None,
    out_start: pathlib.Path | None = None,
    skip_extract: bool = False,
) -> dict:
    if not video_path.is_file():
        raise FileNotFoundError(f"视频文件不存在: {video_path}")
    info = probe_video(video_path)
    audio_info = detect_audio_levels(video_path) if info["has_audio"] else {"max_volume_db": None, "mean_volume_db": None, "flags": ["no_audio_stream"]}

    end_png = None
    start_png = None
    if not skip_extract:
        target_end = out_end or video_path.with_name(f"{video_path.stem}_end.png")
        end_png = str(extract_frame(video_path, target_end, "end"))
        if out_start:
            start_png = str(extract_frame(video_path, out_start, "start"))

    return {
        "probe": info,
        "audio": audio_info,
        "extracted": {"end_frame": end_png, "start_frame": start_png},
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="抽取视频真实首/末帧并执行 ffprobe 音画体检")
    ap.add_argument("video", help="输入视频路径（.mp4/.mov 等）")
    ap.add_argument("--out-end", help="末帧 PNG 输出路径（默认 <stem>_end.png）")
    ap.add_argument("--out-start", help="可选：同时抽取首帧 PNG 路径")
    ap.add_argument("--probe-only", action="store_true", help="仅做 ffprobe/音量体检，不抽帧")
    ap.add_argument("--json", action="store_true", help="机器可读 JSON 输出")
    args = ap.parse_args()

    try:
        res = run_handoff(
            pathlib.Path(args.video),
            out_end=pathlib.Path(args.out_end) if args.out_end else None,
            out_start=pathlib.Path(args.out_start) if args.out_start else None,
            skip_extract=args.probe_only,
        )
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        p = res["probe"]
        a = res["audio"]
        print(f"Video: {p['width']}x{p['height']} @ {p['fps']}fps | {p['duration_s']}s | audio={p['has_audio']} (max={a['max_volume_db']}dB)")
        if a["flags"]:
            print(f"Audio flags: {', '.join(a['flags'])}")
        if res["extracted"]["end_frame"]:
            print(f"End frame:   {res['extracted']['end_frame']}")
        if res["extracted"]["start_frame"]:
            print(f"Start frame: {res['extracted']['start_frame']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
