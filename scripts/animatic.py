#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""animatic.py — Stage 4 零视频算力动态分镜预演合成器（ffmpeg + Pillow，零第三方强依赖）。

用首帧图（或自动线框文字底板）、字卡、已就位配音干声与配乐，5 秒内在本地合成可盲审节奏的
`animatic.mp4` 与 `<stem>_timeline.json`，在零视频 GPU 阶段拦截站桩构图、台词超窗与节奏平直。

用法：
  python3 scripts/animatic.py production_manifest.json --out animatic.mp4
  python3 scripts/animatic.py production_manifest.json --out animatic.mp4 --dry-run
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import pathlib
import shutil
import subprocess
import sys

if __package__:
    from . import assemble
else:
    import assemble

_VT_AVAILABLE: dict[str, bool] = {}


def _detect_videotoolbox(ffmpeg_bin: str) -> bool:
    """Probe once whether h264_videotoolbox actually encodes on this host (CI/Linux safe fallback)."""
    cached = _VT_AVAILABLE.get(ffmpeg_bin)
    if cached is not None:
        return cached
    ok = False
    if sys.platform == "darwin":
        proc = subprocess.run(
            [
                ffmpeg_bin, "-v", "error", "-nostdin",
                "-f", "lavfi", "-i", "color=c=black:s=64x64:d=0.1:r=24",
                "-frames:v", "1", "-c:v", "h264_videotoolbox",
                "-pix_fmt", "yuv420p", "-f", "null", "-",
            ],
            capture_output=True, check=False,
        )
        ok = proc.returncode == 0
    _VT_AVAILABLE[ffmpeg_bin] = ok
    return ok


def resolve_video_encoder(ffmpeg_bin: str, mode: str = "auto") -> list[str]:
    """Return ffmpeg video encoder args for intermediate animatic renders (never alters assemble.py master)."""
    if mode == "libx264":
        return ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "24"]
    if mode == "videotoolbox":
        return ["-c:v", "h264_videotoolbox", "-b:v", "1800k", "-allow_sw", "1"]
    if _detect_videotoolbox(ffmpeg_bin):
        return ["-c:v", "h264_videotoolbox", "-b:v", "1800k"]
    return ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "24"]


def _find_font(size: int, light: bool = False):
    from PIL import ImageFont  # type: ignore

    candidates = [
        ("/System/Library/Fonts/PingFang.ttc", 1 if light else 2),
        ("/System/Library/Fonts/PingFang.ttc", 0),
        ("/System/Library/Fonts/Hiragino Sans GB.ttc", 0),
        ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0),
    ]
    for fp, idx in candidates:
        if pathlib.Path(fp).is_file():
            try:
                return ImageFont.truetype(fp, size=size, index=idx)
            except Exception:
                try:
                    return ImageFont.truetype(fp, size=size)
                except Exception:
                    pass
    return ImageFont.load_default()


def _resolve_path(raw: str | None, base_dir: pathlib.Path) -> pathlib.Path | None:
    if not raw:
        return None
    p = pathlib.Path(raw)
    return p if p.is_absolute() else (base_dir / p)


def _render_slide_png(
    out_png: pathlib.Path,
    *,
    width: int,
    height: int,
    label: str,
    title: str,
    subtitle: str = "",
    bg_image: pathlib.Path | None = None,
    is_card: bool = False,
) -> bool:
    try:
        from PIL import Image, ImageDraw, ImageOps  # type: ignore
    except ImportError:
        return False

    if bg_image and bg_image.is_file() and not is_card:
        canvas = Image.new("RGB", (width, height), (8, 11, 16))
        with Image.open(bg_image) as im:
            im = im.convert("RGB")
            fitted = ImageOps.contain(im, (width, height))
            canvas.paste(fitted, ((width - fitted.width) // 2, (height - fitted.height) // 2))
    else:
        canvas = Image.new("RGB", (width, height), (10, 14, 20) if is_card else (22, 26, 34))

    draw = ImageDraw.Draw(canvas)
    f_small = _find_font(max(16, int(height * 0.026)), light=False)
    f_main = _find_font(max(22, int(height * 0.042)), light=True)

    if is_card:
        bb = draw.textbbox((0, 0), title, font=f_main)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        draw.text(((width - tw) / 2, (height - th) / 2 - 12), title, font=f_main, fill=(228, 235, 242))
        if subtitle:
            sb = draw.textbbox((0, 0), subtitle, font=f_small)
            sw = sb[2] - sb[0]
            draw.text(((width - sw) / 2, (height + th) / 2 + 12), subtitle, font=f_small, fill=(154, 174, 194))
    else:
        # Slate badge top-left
        draw.rectangle([16, 16, min(width - 16, 16 + len(label) * 14 + 32), 54], fill=(10, 14, 20))
        draw.text((28, 22), label, font=f_small, fill=(140, 200, 255))
        if not (bg_image and bg_image.is_file()):
            # Show body/note preview in center when start_frame not rendered yet
            lines = [title[i : i + 36] for i in range(0, min(len(title), 144), 36)] or [label]
            y = height * 0.34
            for ln in lines:
                bb = draw.textbbox((0, 0), ln, font=f_small)
                draw.text(((width - (bb[2] - bb[0])) / 2, y), ln, font=f_small, fill=(210, 220, 232))
                y += 34
        if subtitle:
            sb = draw.textbbox((0, 0), subtitle[:48], font=f_small)
            sw, sh = sb[2] - sb[0], sb[3] - sb[1]
            sx, sy = (width - sw) / 2, height - 48 - sh
            draw.rectangle([sx - 16, sy - 6, sx + sw + 16, sy + sh + 8], fill=(8, 10, 14))
            draw.text((sx, sy), subtitle[:48], font=f_small, fill=(245, 248, 252))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png)
    return True


def build_animatic_plan(
    manifest: dict,
    manifest_dir: pathlib.Path,
    *,
    fps: int | None = None,
    width: int | None = None,
    height: int | None = None,
) -> dict:
    fps = fps or int(manifest.get("fps") or 24)
    shots = manifest.get("shots") or []
    if not shots:
        raise ValueError("production_manifest.json 中 shots 为空")

    meta = manifest.get("meta") or {}
    ratio = str(meta.get("aspect_ratio") or shots[0].get("aspect_ratio") or "9:16")
    default_w, default_h = (720, 1280) if ratio == "9:16" else (1280, 720)
    w = width or default_w
    h = height or default_h

    seq = assemble.build_cinema_plan(manifest, manifest_dir, fps=fps)["items"]
    segments: list[dict] = []
    audio_events: list[dict] = []
    t_cursor = 0.0
    placed_dlg_shots: set[str] = set()

    for idx, entry in enumerate(seq):
        kind = entry.get("kind", "shot")
        eid = entry["id"]
        if kind == "card":
            c = entry["card"]
            dur = assemble.planned_duration(entry, fps)
            segments.append({
                "index": idx,
                "kind": "card",
                "id": eid,
                "start_s": round(t_cursor, 4),
                "end_s": round(t_cursor + dur, 4),
                "duration_s": round(dur, 4),
                "label": f"CARD {eid}",
                "title": str(c.get("text") or eid),
                "subtitle": str(c.get("sub_text") or ""),
                "bg_image": None,
            })
            t_cursor += dur
            continue

        sh = entry["shot"]
        ed = sh.get("editorial") or {}
        dur = assemble.planned_duration(entry, fps)
        sf_path = _resolve_path(sh.get("start_frame"), manifest_dir)
        dlg_list = sh.get("dialogue") or []
        sub_preview = " / ".join(str(d.get("text") or "") for d in dlg_list if d.get("text"))
        cam = sh.get("camera") or ed.get("camera_move") or "static"

        if eid not in placed_dlg_shots:
            placed_dlg_shots.add(eid)
            for d in dlg_list:
                wpath = _resolve_path(d.get("wav"), manifest_dir)
                if wpath and wpath.is_file():
                    t0 = float(d.get("t0") or 0.0)
                    audio_events.append({
                        "start_s": round(t_cursor + t0, 4),
                        "wav": str(wpath),
                    })

        segments.append({
            "index": idx,
            "kind": "shot",
            "id": eid,
            "start_s": round(t_cursor, 4),
            "end_s": round(t_cursor + dur, 4),
            "duration_s": round(dur, 4),
            "label": f"{eid} | {dur:.1f}s | {cam}",
            "title": str(sh.get("body") or eid)[:160],
            "subtitle": sub_preview,
            "bg_image": str(sf_path) if sf_path else None,
        })
        t_cursor += dur

    spotting = manifest.get("audio_spotting") or {}
    sound_bed = manifest.get("sound_bed") or {}
    score_path = _resolve_path(spotting.get("score_file") or sound_bed.get("file"), manifest_dir)

    return {
        "title": manifest.get("title", "Animatic"),
        "fps": fps,
        "width": w,
        "height": h,
        "total_duration_s": round(t_cursor, 4),
        "score_file": str(score_path) if (score_path and score_path.is_file()) else None,
        "segments": segments,
        "audio_events": audio_events,
    }


def render_animatic(
    manifest_path: pathlib.Path,
    out_path: pathlib.Path,
    *,
    fps: int | None = None,
    width: int | None = None,
    height: int | None = None,
    work_dir: pathlib.Path | None = None,
    dry_run: bool = False,
    encoder: str = "auto",
    workers: int = 0,
) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    plan = build_animatic_plan(manifest, manifest_path.parent, fps=fps, width=width, height=height)
    ledger_path = out_path.with_name(f"{out_path.stem}_timeline.json")

    if dry_run:
        return {"status": "dry_run", "out": str(out_path), "timeline_json": str(ledger_path), "plan": plan}

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("缺少依赖命令 `ffmpeg`")

    wdir = work_dir or (out_path.parent / f".animatic_{out_path.stem}_work")
    wdir.mkdir(parents=True, exist_ok=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    enc_args = resolve_video_encoder(ffmpeg_bin, encoder)
    eff_workers = workers if workers > 0 else min(8, os.cpu_count() or 4)
    eff_workers = max(1, min(eff_workers, max(1, len(plan["segments"]))))

    def _render_seg(seg: dict) -> pathlib.Path:
        png = wdir / f"seg_{seg['index']:03d}_{seg['id']}.png"
        mp4 = wdir / f"seg_{seg['index']:03d}_{seg['id']}.mp4"
        bg = pathlib.Path(seg["bg_image"]) if seg["bg_image"] else None
        rendered = _render_slide_png(
            png,
            width=plan["width"],
            height=plan["height"],
            label=seg["label"],
            title=seg["title"],
            subtitle=seg["subtitle"],
            bg_image=bg,
            is_card=(seg["kind"] == "card"),
        )
        if rendered:
            cmd = [
                ffmpeg_bin, "-y", "-v", "error",
                "-loop", "1", "-framerate", str(plan["fps"]), "-i", str(png),
                "-frames:v", str(round(seg["duration_s"] * plan["fps"])),
                *enc_args,
                "-pix_fmt", "yuv420p", "-r", str(plan["fps"]), "-an", str(mp4),
            ]
        else:
            col = "0x0A0E14" if seg["kind"] == "card" else "0x1E2430"
            cmd = [
                ffmpeg_bin, "-y", "-v", "error",
                "-f", "lavfi", "-i", f"color=c={col}:s={plan['width']}x{plan['height']}:d={seg['duration_s']:.3f}:r={plan['fps']}",
                *enc_args,
                "-pix_fmt", "yuv420p", "-an", str(mp4),
            ]
        subprocess.run(cmd, check=True)
        return mp4

    if eff_workers > 1:
        with ThreadPoolExecutor(max_workers=eff_workers) as ex:
            seg_mp4s = list(ex.map(_render_seg, plan["segments"]))
    else:
        seg_mp4s = [_render_seg(s) for s in plan["segments"]]

    concat_txt = wdir / "concat.txt"
    concat_txt.write_text("\n".join(f"file '{p.resolve()}'" for p in seg_mp4s) + "\n", encoding="utf-8")
    v_only = wdir / "video_only.mp4"
    subprocess.run(
        [ffmpeg_bin, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(v_only)],
        check=True,
    )

    total_dur = plan["total_duration_s"]
    mix_inputs = [ffmpeg_bin, "-y", "-v", "error", "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={total_dur:.3f}"]
    af = ["[0:a]aformat=sample_rates=48000:channel_layouts=stereo[abase]"]
    labels = ["[abase]"]
    idx = 1
    if plan["score_file"]:
        mix_inputs += ["-stream_loop", "-1", "-i", plan["score_file"]]
        af.append(f"[{idx}:a]atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,volume=0.18,aformat=sample_rates=48000:channel_layouts=stereo[abgm]")
        labels.append("[abgm]")
        idx += 1
    for ev in plan["audio_events"]:
        mix_inputs += ["-i", ev["wav"]]
        ms = int(round(ev["start_s"] * 1000))
        af.append(f"[{idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,adelay={ms}|{ms}[av{idx}]")
        labels.append(f"[av{idx}]")
        idx += 1

    a_out = wdir / "audio.wav"
    if len(labels) == 1:
        af_str = ";".join(af) + ";[abase]anull[aout]"
    else:
        af_str = ";".join(af) + f";{''.join(labels)}amix=inputs={len(labels)}:duration=first:normalize=0[aout]"
    subprocess.run([*mix_inputs, "-filter_complex", af_str, "-map", "[aout]", "-ar", "48000", "-ac", "2", str(a_out)], check=True)

    subprocess.run(
        [
            ffmpeg_bin, "-y", "-v", "error",
            "-i", str(v_only), "-i", str(a_out),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart", str(out_path),
        ],
        check=True,
    )

    ledger_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "status": "ok",
        "out": str(out_path),
        "timeline_json": str(ledger_path),
        "encoder": enc_args[1],
        "workers": eff_workers,
        "plan": plan,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Stage 4 零视频算力动态分镜预演合成器")
    ap.add_argument("manifest", help="production_manifest.json 路径")
    ap.add_argument("--out", required=True, help="输出 animatic.mp4 路径")
    ap.add_argument("--fps", type=int)
    ap.add_argument("--width", type=int, default=None)
    ap.add_argument("--height", type=int, default=None)
    ap.add_argument("--work-dir", help="中间临时工作目录")
    ap.add_argument("--encoder", choices=["auto", "videotoolbox", "libx264"], default="auto",
                    help="预演中间编码器（auto 在 macOS 优先 h264_videotoolbox，否则回退 libx264）")
    ap.add_argument("--workers", type=int, default=0, help="并行渲染片段线程数（0=自动，1=串行）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    try:
        res = render_animatic(
            pathlib.Path(args.manifest).expanduser().resolve(),
            pathlib.Path(args.out).expanduser().resolve(),
            fps=args.fps,
            width=args.width,
            height=args.height,
            work_dir=pathlib.Path(args.work_dir).expanduser().resolve() if args.work_dir else None,
            dry_run=args.dry_run,
            encoder=args.encoder,
            workers=args.workers,
        )
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        p = res["plan"]
        print(f"animatic [{res['status']}]: {len(p['segments'])} segs | {p['width']}x{p['height']}@{p['fps']}fps | {p['total_duration_s']}s -> {res['out']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
