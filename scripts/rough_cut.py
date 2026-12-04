#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rough_cut.py — 本地零依赖短剧粗剪拼片器（基于 ffmpeg / ffprobe，纯 Python stdlib）。

读取 `compile_manifest.py` 产出的 `production_manifest.json` 与本地各镜视频，
按剪辑文法图谱（Editorial Shot Graph）一键装配粗剪样片：
  1. 裁头去尾（`trim_in` / `trim_out`）：避开 AI 视频首尾废帧；
  2. 动作重叠剪辑（`overlap_frames`）：对强冲击双机位按帧回溯微偏移；
  3. 变速控制（`speed`）：支持高潮升格/降格（`setpts` + `atempo` 链）；
  4. J-Cut / L-Cut 声画错位（`audio_pre_lap_s` / `audio_post_lap_s`）：用连续听觉流跨镜桥接，掩盖 AI 跨镜画风微漂移；
  5. 全局环境底噪铺底（`--sound-bed`）：循环并压低至 `--bed-db`（默认 -22dB）全程不中断粘合；
  6. 静音红线与母带限幅（`editorial.silence_bed` / `--normalize-loudness` / `--qa-sheet`）：自动在 `[POST-EDIT REDLINE]` 静音段将底噪/配乐压至 0.0，支持 `-2.0 dB` 峰值限幅与 9 帧（3×3）QA 抽检拼图导出。

用法：
  python3 scripts/rough_cut.py dist/demo/production_manifest.json --out dist/demo/rough_cut.mp4 --dry-run
  python3 scripts/rough_cut.py dist/demo/production_manifest.json --videos-dir dist/demo/videos --sound-bed room_tone.wav --out dist/demo/rough_cut.mp4
"""
from __future__ import annotations
import argparse, json, pathlib, shutil, subprocess, sys


def require_tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"缺少依赖命令 `{name}`，请先安装 ffmpeg/ffprobe 并确保其在 PATH 中")
    return path


def _probe_stream_info(video_path: pathlib.Path) -> dict:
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
        "width": int(v["width"]) if v and v.get("width") else 1080,
        "height": int(v["height"]) if v and v.get("height") else 1920,
        "has_audio": a is not None,
    }


def _atempo_chain(speed: float) -> str:
    """ffmpeg atempo 单级范围为 [0.5, 2.0]，超出时自动级联。"""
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


def build_assembly_plan(
    manifest: dict,
    manifest_dir: pathlib.Path,
    videos_dir: pathlib.Path | None = None,
    sound_bed_path: pathlib.Path | None = None,
    bed_db: float | None = None,
    fps: int | None = None,
    width: int | None = None,
    height: int | None = None,
) -> dict:
    """生成确定性的粗剪时间线计划与 ffmpeg filter_complex，不执行渲染。"""
    target_fps = fps or int(manifest.get("fps") or 24)
    shots = manifest.get("shots") or []
    if not shots:
        raise ValueError("production_manifest.json 不含任何镜头（shots 为空）")

    first_ratio = shots[0].get("aspect_ratio", "9:16")
    default_w, default_h = (1080, 1920) if first_ratio == "9:16" else (1920, 1080)
    target_w = width or default_w
    target_h = height or default_h

    entries: list[dict] = []
    v_cursor = 0.0

    for idx, s in enumerate(shots):
        sid = s.get("id") or f"shot_{idx + 1:02d}"
        if videos_dir:
            vpath = videos_dir / f"{sid}.mp4"
        else:
            rel = s.get("video_file") or f"videos/{sid}.mp4"
            vpath = manifest_dir / rel

        ed = s.get("editorial") or {}
        raw_dur = float(s.get("duration") or 5.0)
        trim_in = float(ed.get("trim_in") or 0.0)
        trim_out = float(ed.get("trim_out") or raw_dur)
        if trim_out <= trim_in:
            trim_in, trim_out = 0.0, raw_dur
        speed = float(ed.get("speed") or 1.0)
        if speed <= 0:
            speed = 1.0

        # Action overlap shifts source in-point slightly earlier if trim_in allows, reinforcing the double-take hit
        overlap_frames = int(ed.get("overlap_frames") or 0)
        overlap_s = overlap_frames / target_fps if overlap_frames > 0 else 0.0
        adj_trim_in = max(0.0, trim_in - overlap_s)
        v_dur = round((trim_out - adj_trim_in) / speed, 4)

        pre_lap = max(0.0, float(ed.get("audio_pre_lap_s") or 0.0))
        post_lap = max(0.0, float(ed.get("audio_post_lap_s") or 0.0))

        # Audio source window extends earlier for J-Cut (pre_lap) and later for L-Cut (post_lap) within source bounds
        a_in = max(0.0, adj_trim_in - pre_lap)
        a_out = min(raw_dur, trim_out + post_lap)
        a_timeline_start = max(0.0, v_cursor - (adj_trim_in - a_in) / speed)

        entries.append({
            "id": sid,
            "path": str(vpath),
            "v_trim_in": round(adj_trim_in, 4),
            "v_trim_out": round(trim_out, 4),
            "v_timeline_start": round(v_cursor, 4),
            "v_duration": v_dur,
            "a_trim_in": round(a_in, 4),
            "a_trim_out": round(a_out, 4),
            "a_timeline_start": round(a_timeline_start, 4),
            "speed": round(speed, 4),
            "cut_type": ed.get("cut_type") or "hard_cut",
            "overlap_frames": overlap_frames,
            "audio_pre_lap_s": pre_lap,
            "audio_post_lap_s": post_lap,
            "silence_bed": bool(ed.get("silence_bed")),
            "interstitial_before": ed.get("interstitial_before"),
        })
        v_cursor += v_dur

    total_duration = round(v_cursor, 4)
    silence_windows = [
        [c["v_timeline_start"], round(c["v_timeline_start"] + c["v_duration"], 4)]
        for c in entries
        if c["silence_bed"]
    ]
    resolved_bed = sound_bed_path
    if resolved_bed is None and isinstance(manifest.get("sound_bed"), dict):
        bed_rel = manifest["sound_bed"].get("file")
        if bed_rel:
            resolved_bed = manifest_dir / bed_rel
    bed_gain_db = bed_db if bed_db is not None else float(
        (manifest.get("sound_bed") or {}).get("gain_db", -22.0)
    )

    return {
        "title": manifest.get("title", "Rough Cut"),
        "fps": target_fps,
        "width": target_w,
        "height": target_h,
        "total_duration_s": total_duration,
        "sound_bed": str(resolved_bed) if resolved_bed else None,
        "sound_bed_db": bed_gain_db,
        "silence_windows": silence_windows,
        "clips": entries,
    }


def build_ffmpeg_command(
    plan: dict,
    out_path: pathlib.Path,
    clip_has_audio: list[bool],
    ffmpeg_bin: str = "ffmpeg",
    normalize_loudness: bool = False,
) -> list[str]:
    cmd = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error"]
    clips = plan["clips"]
    w, h, fps = plan["width"], plan["height"], plan["fps"]
    total_dur = plan["total_duration_s"]

    for c in clips:
        cmd += ["-i", c["path"]]

    bed_input_idx = None
    if plan["sound_bed"]:
        bed_input_idx = len(clips)
        cmd += ["-stream_loop", "-1", "-i", plan["sound_bed"]]

    filters: list[str] = []
    v_labels: list[str] = []
    a_labels: list[str] = []

    for i, c in enumerate(clips):
        pts_factor = 1.0 / c["speed"]
        v_chain = (
            f"[{i}:v]trim=start={c['v_trim_in']}:end={c['v_trim_out']},"
            f"setpts=({pts_factor:.6f})*(PTS-STARTPTS),"
            f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps={fps},format=yuv420p[v{i}]"
        )
        filters.append(v_chain)
        v_labels.append(f"[v{i}]")

        if clip_has_audio[i]:
            delay_ms = int(round(c["a_timeline_start"] * 1000))
            atempo = _atempo_chain(c["speed"])
            a_chain = (
                f"[{i}:a]atrim=start={c['a_trim_in']}:end={c['a_trim_out']},"
                f"asetpts=PTS-STARTPTS,{atempo},"
                f"aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
                f"adelay={delay_ms}|{delay_ms}[a{i}]"
            )
            filters.append(a_chain)
            a_labels.append(f"[a{i}]")

    # Concatenate normalized video streams
    filters.append(f"{''.join(v_labels)}concat=n={len(clips)}:v=1:a=0[vout]")

    # Optional global continuous room-tone sound bed (with automatic silence_bed redline cutouts)
    if bed_input_idx is not None:
        bed_db = plan["sound_bed_db"]
        bed_chain = (
            f"[{bed_input_idx}:a]atrim=start=0:end={total_dur},asetpts=PTS-STARTPTS,"
            f"aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"volume={bed_db}dB"
        )
        sil_wins = plan.get("silence_windows") or []
        if sil_wins:
            sil_expr = "+".join(f"between(t,{w0:.3f},{w1:.3f})" for w0, w1 in sil_wins)
            bed_chain += f",volume='if(gt({sil_expr},0),0.0,1.0)':eval=frame"
        filters.append(f"{bed_chain}[abed]")
        a_labels.append("[abed]")

    post_audio = ",alimiter=limit=-2.0dB:level=false" if normalize_loudness else ""
    if not a_labels:
        filters.append(
            f"anullsrc=r=48000:cl=stereo,atrim=0:{total_dur}[aout]"
        )
    elif len(a_labels) == 1:
        filters.append(f"{a_labels[0]}apad=whole_dur={total_dur},atrim=0:{total_dur}{post_audio}[aout]")
    else:
        filters.append(
            f"{''.join(a_labels)}amix=inputs={len(a_labels)}:duration=longest:normalize=0,"
            f"apad=whole_dur={total_dur},atrim=0:{total_dur}{post_audio}[aout]"
        )

    cmd += [
        "-filter_complex", ";".join(filters),
        "-map", "[vout]",
        "-map", "[aout]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart",
        str(out_path),
    ]
    return cmd


def _render_qa_sheet(video_path: pathlib.Path, qa_out: pathlib.Path, duration_s: float, ffmpeg_bin: str = "ffmpeg") -> None:
    """Zero-dep 3x3 (9-frame) QA contact sheet via pure ffmpeg tile filter."""
    qa_out.parent.mkdir(parents=True, exist_ok=True)
    fps_val = 9.0 / max(duration_s, 1.0)
    cmd = [
        ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(video_path),
        "-vf", f"fps={fps_val:.5f},scale=640:-1,tile=3x3",
        "-frames:v", "1",
        str(qa_out),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"QA 拼图导出失败: {proc.stderr.strip()}")


def assemble_rough_cut(
    manifest_path: pathlib.Path,
    out_path: pathlib.Path,
    *,
    videos_dir: pathlib.Path | None = None,
    sound_bed_path: pathlib.Path | None = None,
    bed_db: float | None = None,
    fps: int | None = None,
    width: int | None = None,
    height: int | None = None,
    normalize_loudness: bool = False,
    qa_sheet_path: pathlib.Path | None = None,
    dry_run: bool = False,
) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    plan = build_assembly_plan(
        manifest,
        manifest_path.parent,
        videos_dir=videos_dir,
        sound_bed_path=sound_bed_path,
        bed_db=bed_db,
        fps=fps,
        width=width,
        height=height,
    )

    if dry_run:
        cmd = build_ffmpeg_command(
            plan, out_path, [True] * len(plan["clips"]), normalize_loudness=normalize_loudness
        )
        return {"status": "dry_run", "out": str(out_path), "plan": plan, "ffmpeg_cmd": cmd}

    ffmpeg_bin = require_tool("ffmpeg")
    clip_has_audio: list[bool] = []
    for c in plan["clips"]:
        p = pathlib.Path(c["path"])
        if not p.is_file():
            raise FileNotFoundError(f"缺少镜头视频文件: {p}")
        info = _probe_stream_info(p)
        # Clamp trim bounds to actual rendered pixel duration
        actual_dur = info["duration_s"]
        if actual_dur > 0:
            c["v_trim_out"] = min(c["v_trim_out"], actual_dur)
            c["a_trim_out"] = min(c["a_trim_out"], actual_dur)
            if c["v_trim_in"] >= c["v_trim_out"]:
                c["v_trim_in"] = 0.0
                c["v_trim_out"] = actual_dur
        clip_has_audio.append(info["has_audio"])

    if plan["sound_bed"] and not pathlib.Path(plan["sound_bed"]).is_file():
        raise FileNotFoundError(f"缺少全局声景文件: {plan['sound_bed']}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_ffmpeg_command(
        plan, out_path, clip_has_audio, ffmpeg_bin=ffmpeg_bin, normalize_loudness=normalize_loudness
    )
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not out_path.is_file():
        raise RuntimeError(f"ffmpeg 粗剪拼片失败: {proc.stderr.strip()}")

    out_probe = _probe_stream_info(out_path)
    result = {
        "status": "ok",
        "out": str(out_path),
        "plan": plan,
        "output_probe": out_probe,
    }
    if qa_sheet_path:
        _render_qa_sheet(out_path, qa_sheet_path, out_probe["duration_s"], ffmpeg_bin=ffmpeg_bin)
        result["qa_sheet"] = str(qa_sheet_path)
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description="按 production_manifest.json 剪辑图谱一键拼出本地粗剪样片（ffmpeg）")
    ap.add_argument("manifest", help="compile_manifest.py 生成的 production_manifest.json 路径")
    ap.add_argument("--out", required=True, help="粗剪输出视频路径（如 dist/demo/rough_cut.mp4）")
    ap.add_argument("--videos-dir", help="可选：覆盖镜头 mp4 所在目录（默认读 manifest 内相对路径）")
    ap.add_argument("--sound-bed", help="可选：全局持续环境底噪音频文件（.wav/.mp3/.m4a）")
    ap.add_argument("--bed-db", type=float, default=None, help="全局声景音量增益 dB（默认 -22）")
    ap.add_argument("--fps", type=int, default=None, help="覆盖输出帧率（默认读 manifest）")
    ap.add_argument("--width", type=int, default=None, help="覆盖输出宽度")
    ap.add_argument("--height", type=int, default=None, help="覆盖输出高度")
    ap.add_argument("--normalize-loudness", action="store_true", help="启用 -2.0 dB 峰值限幅（alimiter）防爆音削波")
    ap.add_argument("--qa-sheet", help="可选：导出 3×3（9 帧）QA 抽检拼图路径（如 qa/rough_cut_qa.jpg）")
    ap.add_argument("--dry-run", action="store_true", help="仅生成剪辑时间线与 ffmpeg 命令计划，不执行渲染")
    ap.add_argument("--json", action="store_true", help="机器可读 JSON 输出")
    args = ap.parse_args()

    try:
        res = assemble_rough_cut(
            pathlib.Path(args.manifest),
            pathlib.Path(args.out),
            videos_dir=pathlib.Path(args.videos_dir) if args.videos_dir else None,
            sound_bed_path=pathlib.Path(args.sound_bed) if args.sound_bed else None,
            bed_db=args.bed_db,
            fps=args.fps,
            width=args.width,
            height=args.height,
            normalize_loudness=args.normalize_loudness,
            qa_sheet_path=pathlib.Path(args.qa_sheet) if args.qa_sheet else None,
            dry_run=args.dry_run,
        )
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        p = res["plan"]
        print(
            f"rough_cut [{res['status']}]: {len(p['clips'])} clips | "
            f"{p['width']}x{p['height']}@{p['fps']}fps | cut={p['total_duration_s']}s -> {res['out']}"
        )
        if p["sound_bed"]:
            print(f"  sound_bed: {p['sound_bed']} ({p['sound_bed_db']} dB)")
        if "output_probe" in res:
            op = res["output_probe"]
            print(f"  verified output: {op['width']}x{op['height']} | {op['duration_s']:.2f}s | audio={op['has_audio']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
