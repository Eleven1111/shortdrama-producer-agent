#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""flow_batch.py — Google Flow / Omni 批量出片前置风控扫词、单波次调度计划与并行成片核验器。

纯离线、零扣费、零第三方强依赖（Pillow 可选；无 Pillow 时自动回退至 ffmpeg RGB24 管道计算首帧 RMSE）：
  1. `lint`      — Stage 0/4 扫出易触发 Flow / Omni 策略拦截或隐性超时的中英文高敏词元（含否定词陷阱）并给中性改写建议
  2. `plan`      — 生成单波次全量提交计划 JSON（替代每批 3 镜手工串行等待），自动接入内容哈希缓存跳过未变更 `HIT` 镜
  3. `diff-plan` — 对比新旧清单生成返修重抽账本（KEEP / CHECK / REGENERATE / GENERATE），追踪终态交接与前驱变化
  4. `verify`    — 多线程并行校验全部落盘成片的分辨率、帧率、时长与 `t=0.0s` 首帧像素 RMSE，仅上报异常项

用法：
  python3 scripts/flow_batch.py lint prompts.txt --json
  python3 scripts/flow_batch.py lint --manifest production_manifest.json --json
  python3 scripts/flow_batch.py plan production_manifest.json --out flow_batch_plan.json --cache-dir .sd_cache
  python3 scripts/flow_batch.py diff-plan new_manifest.json --prev old_manifest.json --json
  python3 scripts/flow_batch.py verify production_manifest.json --clips-dir clips --rmse-max 12.0 --json
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
import os
import pathlib
import re
import shutil
import subprocess
import sys

_SCRIPTS_DIR = str(pathlib.Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)
import model_specs  # noqa: E402
import prompt_compiler

# (severity, category, pattern, label, suggestion)
# Sources: references/dialects/gemini-omni.md + verified production moderation blocks.
SAFETY_RULES: tuple[tuple[str, str, re.Pattern[str], str, str], ...] = (
    (
        "ERROR",
        "negation_gore_trap",
        re.compile(r"\bno\s+(?:blood|gore|killing|violence|dead\s+body)\b", re.I),
        "否定词含血腥/暴力词元（风控分类器按词元拦截，无论是否带 no）",
        "整行删除该否定句，改用正面洁净构图描述",
    ),
    (
        "ERROR",
        "gore_violence",
        re.compile(r"\b(?:blood|gore|decapitat\w*|stabbing|slit\s+throat|strangl\w*)\b", re.I),
        "高烈度血腥/伤害词",
        "改为克制物理结果态或遮挡构图（如 blades locked at chest-to-chin height）",
    ),
    (
        "ERROR",
        "explicit_intimacy",
        re.compile(r"\bpassionate\s+kiss.{0,30}\bbed\b|\bnaked\b|\bnude\b", re.I),
        "亲密/裸露高敏描述",
        "改为隔帘剪影或切焦点至器物（如 translucent curtain silhouettes）",
    ),
    (
        "WARN",
        "financial_crime_zh",
        re.compile(r"资金|密钥|扫走|盗走|偷走|盗取|窃取|劫持|黑客|洗钱|转空|归零劫持|诈骗"),
        "金融/入侵高敏中文台词或描述词（实测易触发 Flow 策略拦截）",
        "保留剧情含义的前提下柔化为中性职场/工程措辞（如「凭证」「排期文件」「异常波动」「权限」）",
    ),
    (
        "WARN",
        "financial_crime_en",
        re.compile(
            r"\b(?:steal\s+funds|drain(?:ed|ing)?\s+(?:the\s+)?wallet|private\s+key|hijack(?:ed|ing)?|"
            r"hack(?:er|ing)?|money\s+launder\w*|ransomware|phishing)\b",
            re.I,
        ),
        "金融/入侵高敏英文词（易触发 Flow 策略拦截）",
        "改写为中性工程事件（如 unauthorized session / credential token / system alert / balance drop）",
    ),
    (
        "WARN",
        "minor_or_age_word",
        re.compile(r"\bgirl\b|\b(?:a|the|underage)\s+minor\b|\bminors\b|\bchild\b|少女|未成年|\b\d{1,2}\s*[- ]?year[- ]?old\b", re.I),
        "涉及年龄数字或未成年敏感词（未成年角色易触发平台审核阻断或静音）",
        "交人工确认角色是否为成年设定；严禁通过改词将未成年角色伪装成成年人提交审核",
    ),
    (
        "WARN",
        "timeout_intensity",
        re.compile(r"\b(?:piercing\s+crimson|devastating|suffocating|throat|trap)\b", re.I),
        "易诱发 Flow 隐性超时或误判的高烈度词",
        "软化为中性物理光影/情绪词（stark red glow / heavy / stunned / tense / hushed）",
    ),
    (
        "WARN",
        "watermark_edit_phrase",
        re.compile(r"\b(?:remove|erase|delete)\s+(?:the\s+)?watermarks?\b|\berase\s+text\b", re.I),
        "重绘去水印否定词易触发安全拦截",
        "改为正向背景补全描述（clean matte surface matching surrounding texture）",
    ),
)

SPLIT_SHOT_RE = re.compile(r"^(?:#\s*shot\s+(\d+).*|={3,}\s*SHOT\s+(\d+).*)$", re.I | re.M)


def scan_safety_words(text: str, *, shot_id: str | None = None) -> list[dict]:
    """Scan a single prompt or dialogue block for Flow/Omni safety-trigger tokens."""
    findings: list[dict] = []
    for severity, category, rx, label, suggestion in SAFETY_RULES:
        seen_terms: set[str] = set()
        for m in rx.finditer(text):
            term = m.group(0)
            key = term.lower()
            if key in seen_terms:
                continue
            seen_terms.add(key)
            findings.append({
                "shot_id": shot_id or "prompt",
                "severity": severity,
                "category": category,
                "term": term,
                "label": label,
                "suggestion": suggestion,
            })
    return findings


def _split_prompt_blocks(text: str) -> list[tuple[str, str]]:
    matches = list(SPLIT_SHOT_RE.finditer(text))
    if not matches:
        stripped = text.strip()
        return [("prompt_01", stripped)] if stripped else []
    blocks: list[tuple[str, str]] = []
    for idx, m in enumerate(matches):
        num = m.group(1) or m.group(2)
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        body = text[start:end].strip()
        blocks.append((f"shot_{int(num):02d}", body))
    return blocks


def lint_file(path: pathlib.Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    findings: list[dict] = []
    blocks = _split_prompt_blocks(text)
    for sid, body in blocks:
        findings.extend(scan_safety_words(body, shot_id=sid))
    errors = [f for f in findings if f["severity"] == "ERROR"]
    warnings = [f for f in findings if f["severity"] == "WARN"]
    return {
        "source": str(path),
        "blocks": len(blocks),
        "errors": errors,
        "warnings": warnings,
        "findings": findings,
    }


def _resolve_path(raw: str | None, base_dir: pathlib.Path) -> pathlib.Path | None:
    if not raw:
        return None
    p = pathlib.Path(raw)
    return p if p.is_absolute() else (base_dir / p)


def lint_manifest(manifest: dict, manifest_dir: pathlib.Path) -> dict:
    findings: list[dict] = []
    shots = manifest.get("shots") or []
    for idx, sh in enumerate(shots, 1):
        sid = str(sh.get("id") or f"shot_{idx:02d}")
        chunks: list[str] = []
        for field in ("prompt", "body"):
            val = sh.get(field)
            if isinstance(val, str) and val.strip():
                chunks.append(val)
        pfile = _resolve_path(sh.get("prompt_file"), manifest_dir)
        if pfile and pfile.is_file():
            chunks.append(pfile.read_text(encoding="utf-8", errors="replace"))
        for dlg in sh.get("dialogue") or []:
            if isinstance(dlg, dict) and dlg.get("text"):
                chunks.append(str(dlg["text"]))
        if chunks:
            findings.extend(scan_safety_words("\n".join(chunks), shot_id=sid))
    errors = [f for f in findings if f["severity"] == "ERROR"]
    warnings = [f for f in findings if f["severity"] == "WARN"]
    return {
        "shots": len(shots),
        "errors": errors,
        "warnings": warnings,
        "findings": findings,
    }


def _sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _resolve_ref_entries(
    raw_refs: object,
    manifest_dir: pathlib.Path,
    assets: dict | None = None,
) -> list[dict]:
    """Resolve ordered reference entries (paths, registered asset IDs, or dicts) with content SHA-256."""
    if not isinstance(raw_refs, (list, tuple)):
        return []
    asset_map = assets if isinstance(assets, dict) else {}
    entries: list[dict] = []
    paths = prompt_compiler.resolve_refs(raw_refs, asset_map)
    for idx, ref in enumerate(raw_refs):
        info = ref if isinstance(ref, dict) else {}
        ref_id = str(info.get("id") or "") if info else (ref if ref in asset_map else "")
        asset = asset_map.get(ref_id)
        kind = asset.get("kind") if isinstance(asset, dict) else ""
        role = str(info.get("role") or info.get("kind") or info.get("slot") or kind or "")
        raw_path = paths[idx]
        rp = _resolve_path(raw_path, manifest_dir) if raw_path else None
        digest = _sha256_file(rp) if (rp and rp.is_file()) else None
        entries.append({
            "slot": idx,
            "id": ref_id,
            "role": role,
            "path": raw_path,
            "sha256": digest,
        })
    return entries


def shot_cache_key(
    sh: dict,
    manifest_dir: pathlib.Path,
    *,
    resolution: str = "720p",
    meta: dict | None = None,
    assets: dict | None = None,
) -> str:
    """Compute a deterministic content-hash key for a rendered shot clip.

    Ignore sequence numbering, invalidate
    whenever any generation-affecting input (model/mode/resolution/aspect/camera/dialogue/
    characters/negative/end_frame/ordered refs/registered asset bytes) changes.
    """
    m = meta or {}
    eff_res = str(sh.get("resolution") or m.get("resolution") or resolution)
    eff_ratio = sh.get("aspect_ratio") if sh.get("aspect_ratio") is not None else m.get("aspect_ratio")
    payload: dict = {
        "seed": sh.get("seed", m.get("seed")),
        "backend": sh.get("backend"),
        "model": sh.get("model"),
        "mode": sh.get("mode"),
        "duration": sh.get("duration"),
        "aspect_ratio": eff_ratio,
        "resolution": eff_res,
        "prompt": sh.get("prompt") or sh.get("body") or "",
    }
    if m.get("model") and not sh.get("model"):
        payload["meta_model"] = m.get("model")
    if m.get("backend") and not sh.get("backend"):
        payload["meta_backend"] = m.get("backend")
    if m.get("mode") and not sh.get("mode"):
        payload["meta_mode"] = m.get("mode")
    neg = model_specs.extract_negative(sh)
    if neg:
        payload["negative"] = neg
    if sh.get("camera"):
        payload["camera"] = sh.get("camera")
    if sh.get("dialogue"):
        payload["dialogue"] = sh.get("dialogue")
    if sh.get("characters"):
        payload["characters"] = list(sh.get("characters"))

    pfile = _resolve_path(sh.get("prompt_file"), manifest_dir)
    if pfile and pfile.is_file():
        payload["prompt_file_sha256"] = _sha256_file(pfile)
    elif sh.get("prompt_sha256"):
        payload["prompt_file_sha256"] = str(sh["prompt_sha256"])

    sf = _resolve_path(sh.get("start_frame"), manifest_dir)
    if sf and sf.is_file():
        payload["start_frame_sha256"] = _sha256_file(sf)
    elif sh.get("start_frame"):
        # Compiler placeholders carry no pixels and change when a shot is renumbered.
        sf_name = str(sh["start_frame"])
        payload["start_frame_ref"] = ("missing-default" if re.fullmatch(r"keyframes/kf_\d+\.jpg", sf_name)
                                      else sf_name)

    ef = _resolve_path(sh.get("end_frame"), manifest_dir)
    if ef and ef.is_file():
        payload["end_frame_sha256"] = _sha256_file(ef)
    elif sh.get("end_frame"):
        payload["end_frame_ref"] = str(sh["end_frame"])

    ref_entries = _resolve_ref_entries(sh.get("refs"), manifest_dir, assets)
    if ref_entries:
        payload["refs_ordered"] = ref_entries

    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def build_batch_plan(
    manifest: dict,
    manifest_dir: pathlib.Path,
    *,
    resolution: str = "720p",
    max_concurrency: int = 0,
    per_job_timeout_s: int = 120,
    stall_retry_limit: int = 2,
    cache_index: dict[str, str] | None = None,
) -> dict:
    """Build a single-wave all-shot submission plan with safety pre-scan & cache filtering."""
    shots = manifest.get("shots") or []
    meta = manifest.get("meta") or {}
    safety = lint_manifest(manifest, manifest_dir)
    safety_by_shot: dict[str, list[dict]] = {}
    for f in safety["findings"]:
        safety_by_shot.setdefault(f["shot_id"], []).append(f)

    jobs: list[dict] = []
    cache_hits = 0
    for idx, sh in enumerate(shots, 1):
        sid = str(sh.get("id") or f"shot_{idx:02d}")
        key = shot_cache_key(sh, manifest_dir, resolution=resolution, meta=meta, assets=manifest.get("assets"))
        cached_path = (cache_index or {}).get(key)
        is_hit = bool(cached_path and pathlib.Path(cached_path).is_file())
        if is_hit:
            cache_hits += 1
        s_flags = safety_by_shot.get(sid, [])
        blocked = any(f["severity"] == "ERROR" for f in s_flags)
        jobs.append({
            "index": idx,
            "id": sid,
            "wave": 1,
            "backend": str(sh.get("backend") or meta.get("backend") or "flow"),
            "duration_s": sh.get("duration"),
            "aspect_ratio": str(sh.get("aspect_ratio") or meta.get("aspect_ratio") or "16:9"),
            "resolution": resolution,
            "start_frame": sh.get("start_frame"),
            "prompt_file": sh.get("prompt_file"),
            "video_file": sh.get("video_file") or f"clips/{sid}.mp4",
            "refs": [r["path"] for r in _resolve_ref_entries(sh.get("refs"), manifest_dir, manifest.get("assets"))],
            "cache_key": key,
            "cache_status": "HIT" if is_hit else "MISS",
            "cached_path": cached_path if is_hit else None,
            "submit": (not is_hit) and (not blocked),
            "safety_status": "BLOCKED" if blocked else ("WARN" if s_flags else "CLEAN"),
            "safety_findings": s_flags,
        })

    to_submit = [j for j in jobs if j["submit"]]
    eff_conc = max_concurrency if max_concurrency > 0 else max(1, len(to_submit))
    return {
        "schema": "flow-batch-plan-v1",
        "dry_run": True,
        "resolution": resolution,
        "total_shots": len(jobs),
        "cache_hits": cache_hits,
        "to_submit": len(to_submit),
        "blocked": sum(1 for j in jobs if j["safety_status"] == "BLOCKED"),
        "warned": sum(1 for j in jobs if j["safety_status"] == "WARN"),
        "max_concurrency": eff_conc,
        "per_job_timeout_s": per_job_timeout_s,
        "stall_retry_limit": stall_retry_limit,
        "jobs": jobs,
    }


def _parse_fps(rate_str: str | None) -> float:
    if not rate_str or rate_str == "0/0":
        return 0.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        d = float(den)
        return float(num) / d if d else 0.0
    return float(rate_str)


def _decode_rgb_bytes(path: pathlib.Path, size: tuple[int, int]) -> bytes:
    """Decode first frame of image or video to raw RGB24 bytes at fixed size."""
    w, h = size
    cmd = [
        "ffmpeg", "-v", "error", "-nostdin",
        "-i", str(path),
        "-frames:v", "1",
        "-vf", f"scale={w}:{h}",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True, check=False)
    if proc.returncode != 0 or len(proc.stdout) != w * h * 3:
        raise RuntimeError(f"解码首帧失败: {path}")
    return proc.stdout


def first_frame_rmse(video_path: pathlib.Path, keyframe_path: pathlib.Path, *, size: tuple[int, int] = (160, 90)) -> float:
    """Compute RGB RMSE between video t=0.0s frame and target keyframe (zero numpy dependency)."""
    try:
        from PIL import Image  # type: ignore

        raw_v = _decode_rgb_bytes(video_path, size)
        with Image.open(keyframe_path) as im:
            im = im.convert("RGB").resize(size, Image.Resampling.BILINEAR)
            raw_k = im.tobytes()
    except ImportError:
        raw_v = _decode_rgb_bytes(video_path, size)
        raw_k = _decode_rgb_bytes(keyframe_path, size)

    if len(raw_v) != len(raw_k) or not raw_v:
        raise RuntimeError("首帧尺寸不一致")
    sq_sum = 0
    for a, b in zip(raw_v, raw_k):
        d = a - b
        sq_sum += d * d
    return round(math.sqrt(sq_sum / len(raw_v)), 3)


def _expected_dims(ratio: str, resolution: str) -> tuple[int, int] | None:
    table = {
        ("16:9", "360p"): (640, 360),
        ("16:9", "720p"): (1280, 720),
        ("16:9", "1080p"): (1920, 1080),
        ("9:16", "360p"): (360, 640),
        ("9:16", "720p"): (720, 1280),
        ("9:16", "1080p"): (1080, 1920),
    }
    return table.get((ratio, resolution.lower()))


def verify_one_clip(
    sh: dict,
    manifest_dir: pathlib.Path,
    *,
    clips_dir: pathlib.Path | None = None,
    resolution: str | None = None,
    default_ratio: str = "16:9",
    expected_fps: float | None = None,
    dur_tol_s: float = 0.25,
    rmse_max: float = 12.0,
) -> dict:
    sid = str(sh.get("id") or "?")
    v_raw = sh.get("video_file")
    if clips_dir is not None:
        clip_path = clips_dir / f"{sid}.mp4"
        if not clip_path.is_file() and v_raw:
            alt = _resolve_path(v_raw, manifest_dir)
            if alt and alt.is_file():
                clip_path = alt
    else:
        clip_path = _resolve_path(v_raw, manifest_dir) or (manifest_dir / "clips" / f"{sid}.mp4")

    issues: list[str] = []
    res: dict = {"id": sid, "clip": str(clip_path), "ok": False, "issues": issues}
    if not clip_path.is_file():
        issues.append(f"成片缺失: {clip_path}")
        return res

    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(clip_path)],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode != 0:
        issues.append(f"ffprobe 读取失败: {proc.stderr.strip()}")
        return res
    data = json.loads(proc.stdout)
    streams = data.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not v:
        issues.append("缺少视频流")
        return res

    width = int(v.get("width") or 0)
    height = int(v.get("height") or 0)
    fps = round(_parse_fps(v.get("avg_frame_rate") or v.get("r_frame_rate")), 3)
    dur = round(float(data.get("format", {}).get("duration") or v.get("duration") or 0.0), 3)
    res.update({"width": width, "height": height, "fps": fps, "duration_s": dur, "has_audio": a is not None})

    ratio = str(sh.get("aspect_ratio") or default_ratio)
    if resolution:
        exp_dim = _expected_dims(ratio, resolution)
        if exp_dim and (width, height) != exp_dim:
            issues.append(f"分辨率不符: 实测 {width}x{height} != 预期 {exp_dim[0]}x{exp_dim[1]}")

    exp_dur = sh.get("duration")
    if exp_dur is not None and abs(dur - float(exp_dur)) > dur_tol_s:
        issues.append(f"时长偏差过大: 实测 {dur:.2f}s vs 预期 {float(exp_dur):.2f}s（容差 ±{dur_tol_s}s）")

    if expected_fps is not None and abs(fps - expected_fps) > 0.2:
        issues.append(f"帧率不符: 实测 {fps} != 预期 {expected_fps}")

    sf = _resolve_path(sh.get("start_frame"), manifest_dir)
    if sf and sf.is_file():
        try:
            rmse = first_frame_rmse(clip_path, sf)
            res["first_frame_rmse"] = rmse
            if rmse > rmse_max:
                issues.append(f"首帧未对齐: RMSE={rmse:.2f} > {rmse_max:.2f}（疑 Flow 绑错首帧）")
        except Exception as exc:
            issues.append(f"首帧 RMSE 校验失败: {exc}")

    res["ok"] = not issues
    return res


def verify_clips(
    manifest: dict,
    manifest_dir: pathlib.Path,
    *,
    clips_dir: pathlib.Path | None = None,
    resolution: str | None = None,
    expected_fps: float | None = None,
    dur_tol_s: float = 0.25,
    rmse_max: float = 12.0,
    workers: int = 0,
) -> dict:
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise RuntimeError("需要本机安装 ffmpeg 与 ffprobe")
    shots = manifest.get("shots") or []
    meta = manifest.get("meta") or {}
    default_ratio = str(meta.get("aspect_ratio") or "16:9")
    eff_workers = workers if workers > 0 else min(8, os.cpu_count() or 4)
    eff_workers = max(1, min(eff_workers, max(1, len(shots))))

    def _run(sh: dict) -> dict:
        return verify_one_clip(
            sh,
            manifest_dir,
            clips_dir=clips_dir,
            resolution=resolution,
            default_ratio=default_ratio,
            expected_fps=expected_fps,
            dur_tol_s=dur_tol_s,
            rmse_max=rmse_max,
        )

    with ThreadPoolExecutor(max_workers=eff_workers) as ex:
        results = list(ex.map(_run, shots))

    exceptions = [r for r in results if not r["ok"]]
    return {
        "total": len(results),
        "passed": len(results) - len(exceptions),
        "failed": len(exceptions),
        "workers": eff_workers,
        "exceptions": exceptions,
        "results": results,
    }


# Only match pure standalone reinforcement / exclusion lines (never lines containing actions after a period)
REINFORCEMENT_LINE_RE = re.compile(
    r"^\s*(?:"
    r"no\s+(?:music|subtitles?|text(?:\s+overlays?)?|watermarks?|logos?|borders?|bars|voice[- ]?over|vo|dialogue|speech|captions?|bgm)\s*[.。]?"
    r"|(?:exclusions?|negative(?:\s+prompt)?|fidelity)\s*[:：][^.\n。]+"
    r"|keep\s+natural[^.\n。]*[.。]?"
    r")\s*$",
    re.I,
)


def _shot_prompt_text(sh: dict, manifest_dir: pathlib.Path) -> str:
    chunks: list[str] = []
    for field in ("prompt", "body"):
        val = sh.get(field)
        if isinstance(val, str) and val.strip():
            chunks.append(val.strip())
    pfile = _resolve_path(sh.get("prompt_file"), manifest_dir)
    if pfile and pfile.is_file():
        chunks.append(pfile.read_text(encoding="utf-8", errors="replace").strip())
    return "\n".join(chunks).strip()


def _strip_reinforcement_lines(text: str) -> str:
    kept = [ln.strip() for ln in text.splitlines() if ln.strip() and not REINFORCEMENT_LINE_RE.match(ln)]
    return re.sub(r"\s+", " ", " ".join(kept)).strip()


def _shot_core_signature(
    sh: dict,
    manifest_dir: pathlib.Path,
    *,
    resolution: str,
    meta: dict | None = None,
    assets: dict | None = None,
) -> dict:
    m = meta or {}
    cfg = model_specs.resolve_effective_shot_config(sh, m)
    sf = _resolve_path(sh.get("start_frame"), manifest_dir)
    ef = _resolve_path(sh.get("end_frame"), manifest_dir)
    return {
        "backend": cfg["backend"],
        "model": cfg["raw_model"],
        "mode": cfg["mode"],
        "duration": sh.get("duration"),
        "aspect_ratio": cfg["aspect_ratio"],
        "resolution": cfg["resolution"] or resolution,
        "camera": sh.get("camera"),
        "dialogue": sh.get("dialogue") or [],
        "characters": list(sh.get("characters") or []),
        "start_frame": _sha256_file(sf) if (sf and sf.is_file()) else sh.get("start_frame"),
        "end_frame": _sha256_file(ef) if (ef and ef.is_file()) else sh.get("end_frame"),
        "refs": _resolve_ref_entries(sh.get("refs"), manifest_dir, assets),
        "core_prompt": _strip_reinforcement_lines(_shot_prompt_text(sh, manifest_dir)),
    }


def _shot_end_signature(sh: dict, manifest_dir: pathlib.Path | None = None) -> dict:
    post = sh.get("post") or {}
    cont = post.get("continuity") or {}
    vf = sh.get("video_file")
    vf_sha = None
    if vf and manifest_dir is not None:
        vp = _resolve_path(str(vf), manifest_dir)
        if vp and vp.is_file():
            vf_sha = _sha256_file(vp)
    return {
        "end_state": sh.get("end_state"),
        "continuity_end": cont.get("end"),
        "video_file": vf,
        "video_file_sha256": vf_sha,
    }


def _describe_end_diff(old_end: dict, new_end: dict) -> str:
    diffs: list[str] = []
    if old_end.get("end_state") != new_end.get("end_state"):
        diffs.append(f"end_state: {old_end.get('end_state')} → {new_end.get('end_state')}")
    o_cont = old_end.get("continuity_end") or {}
    n_cont = new_end.get("continuity_end") or {}
    if isinstance(o_cont, dict) and isinstance(n_cont, dict):
        for k in sorted(set(o_cont) | set(n_cont)):
            if o_cont.get(k) != n_cont.get(k):
                diffs.append(f"{k}: {o_cont.get(k)} → {n_cont.get(k)}")
    if old_end.get("video_file") != new_end.get("video_file"):
        diffs.append(f"video_file: {old_end.get('video_file')} → {new_end.get('video_file')}")
    elif old_end.get("video_file_sha256") != new_end.get("video_file_sha256"):
        diffs.append(f"video_file 内容已更新（{new_end.get('video_file')}）")
    return "；".join(diffs[:3])


def _is_time_jump(sh: dict) -> bool:
    ed = sh.get("editorial") or {}
    return str(ed.get("cut_type") or "").lower() == "time_jump"


def _predecessor_map(shots: list[dict]) -> tuple[dict[str, str | None], list[str]]:
    preds: dict[str, str | None] = {}
    dups: list[str] = []
    seen: set[str] = set()
    prev_id: str | None = None
    prev_track: str | None = None
    for idx, sh in enumerate(shots, 1):
        sid = str(sh.get("id") or f"shot_{idx:02d}")
        if sid in seen:
            dups.append(sid)
        seen.add(sid)
        track = ((sh.get("post") or {}).get("continuity") or {}).get("track")
        if _is_time_jump(sh) or (prev_track and track and track != prev_track):
            preds[sid] = None
        else:
            preds[sid] = prev_id
        prev_id = sid
        prev_track = track
    return preds, dups


def diff_batch_plan(
    prev_manifest: dict,
    new_manifest: dict,
    manifest_dir: pathlib.Path,
    *,
    prev_dir: pathlib.Path | None = None,
    resolution: str = "720p",
) -> dict:
    """Compare previous vs revised manifest and emit a KEEP / CHECK / REGENERATE / GENERATE ledger."""
    pdir = prev_dir or manifest_dir
    prev_shots = prev_manifest.get("shots") or []
    new_shots = new_manifest.get("shots") or []
    prev_meta = prev_manifest.get("meta") or {}
    new_meta = new_manifest.get("meta") or {}
    prev_assets = prev_manifest.get("assets") or {}
    new_assets = new_manifest.get("assets") or {}

    ledger_errors: list[str] = []
    prev_preds, prev_dups = _predecessor_map(prev_shots)
    new_preds, new_dups = _predecessor_map(new_shots)
    for d in prev_dups:
        ledger_errors.append(f"旧清单存在重复镜号 `{d}`")
    for d in new_dups:
        ledger_errors.append(f"新清单存在重复镜号 `{d}`")

    prev_by_id: dict[str, dict] = {}
    for idx, sh in enumerate(prev_shots, 1):
        sid = str(sh.get("id") or f"shot_{idx:02d}")
        if sid not in prev_by_id:
            prev_by_id[sid] = sh

    # Offer a manual reuse check only for an unambiguous content match with a real prior clip.
    from collections import Counter
    history = {}
    for prior in prev_shots:
        if not prior.get("video_file") or not prior.get("id"):
            continue
        prior_clip = _resolve_path(prior["video_file"], pdir)
        if not prior_clip or not prior_clip.is_file():
            continue
        if not (prior.get("prompt") or prior.get("body") or prior.get("prompt_sha256")):
            continue
        key = shot_cache_key(prior, pdir, resolution=resolution, meta=prev_meta, assets=prev_assets)
        history[key] = prior if key not in history else None
    keys = [shot_cache_key(s, manifest_dir, resolution=resolution, meta=new_meta, assets=new_assets)
            for s in new_shots]
    multiplicity = Counter(keys)
    rows: list[dict] = []
    counts = {"KEEP": 0, "CHECK": 0, "REGENERATE": 0, "GENERATE": 0}
    prev_shot_changed_end = False
    prev_change_desc = ""
    prev_sid_seen = ""

    for idx, sh in enumerate(new_shots, 1):
        sid = str(sh.get("id") or f"shot_{idx:02d}")
        old = prev_by_id.get(sid)
        is_jump = _is_time_jump(sh)
        if old is None:
            verdict = "GENERATE"
            reason = "新增镜头（上一版本不存在）"
            verify_anchor = "按标准首帧与 0.5s 抽帧流程全新生成并验收"
            this_end_changed = True
            this_end_desc = f"新增前镜 {sid}"
        else:
            old_end_sig = _shot_end_signature(old, pdir)
            new_end_sig = _shot_end_signature(sh, manifest_dir)
            end_changed = old_end_sig != new_end_sig
            end_diff_desc = _describe_end_diff(old_end_sig, new_end_sig)

            # Check if explicit video_file is missing on disk
            declared_vf = sh.get("video_file") or old.get("video_file")
            missing_clip = False
            if declared_vf:
                vp = _resolve_path(str(declared_vf), manifest_dir)
                vp_prev = _resolve_path(str(declared_vf), pdir)
                if not ((vp and vp.is_file()) or (vp_prev and vp_prev.is_file())):
                    missing_clip = True

            # Detect in-place overwritten prompt_file lacking immutable history digest
            same_pfile_unverified = False
            if (
                sh.get("prompt_file")
                and old.get("prompt_file")
                and not (sh.get("body") or sh.get("prompt") or old.get("body") or old.get("prompt"))
            ):
                op = _resolve_path(str(old["prompt_file"]), pdir)
                np = _resolve_path(str(sh["prompt_file"]), manifest_dir)
                if op and np and op.resolve() == np.resolve():
                    old_sha = old.get("prompt_sha256")
                    new_sha = sh.get("prompt_sha256") or (_sha256_file(np) if np.is_file() else None)
                    if old_sha and new_sha and old_sha != new_sha:
                        # Immutable history digest proves file changed
                        pass
                    elif not old_sha:
                        same_pfile_unverified = True

            old_full = shot_cache_key(old, pdir, resolution=resolution, meta=prev_meta, assets=prev_assets)
            new_full = shot_cache_key(sh, manifest_dir, resolution=resolution, meta=new_meta, assets=new_assets)
            old_core = _shot_core_signature(old, pdir, resolution=resolution, meta=prev_meta, assets=prev_assets)
            new_core = _shot_core_signature(sh, manifest_dir, resolution=resolution, meta=new_meta, assets=new_assets)
            # Also detect immutable prompt_sha256 mismatch even if same file on disk was overwritten
            prompt_sha_changed = bool(
                old.get("prompt_sha256")
                and (sh.get("prompt_sha256") or old.get("prompt_sha256")) != old.get("prompt_sha256")
            )
            if old.get("prompt_sha256") and sh.get("prompt_file"):
                np = _resolve_path(str(sh["prompt_file"]), manifest_dir)
                if np and np.is_file() and _sha256_file(np) != old["prompt_sha256"]:
                    prompt_sha_changed = True

            pred_changed = (not is_jump) and (prev_preds.get(sid) != new_preds.get(sid))

            if missing_clip:
                verdict = "GENERATE"
                reason = f"声明成片缺失（`{declared_vf}` 不存在），无法复用"
                verify_anchor = f"生成并落盘 `{declared_vf}`，完成首帧对齐与 0.5s 抽帧验收"
                this_end_changed = True
                this_end_desc = f"前镜 {sid} 缺失待生成"
            elif old_core != new_core or prompt_sha_changed:
                changed_keys = [k for k in new_core if old_core.get(k) != new_core.get(k)]
                if prompt_sha_changed and "prompt_sha256" not in changed_keys:
                    changed_keys.append("prompt_sha256")
                concrete = []
                for ck in changed_keys[:3]:
                    if ck in {"camera", "duration", "aspect_ratio", "resolution", "model", "mode"}:
                        concrete.append(f"{ck}: {old_core.get(ck)} → {new_core.get(ck)}")
                    else:
                        concrete.append(ck)
                verdict = "REGENERATE"
                reason = f"核心内容实质变更（{', '.join(changed_keys)}）"
                verify_anchor = f"核验新片体现变更（{'; '.join(concrete)}）且起止状态与邻镜衔接"
                this_end_changed = True
                this_end_desc = f"前镜 {sid} 核心重抽（{', '.join(changed_keys[:2])}）"
            elif old_full != new_full:
                verdict = "CHECK"
                reason = "仅加固词/负面约束微调（核心动作、台词与首帧未变）"
                verify_anchor = f"回看 {sid} 现有成片：确认调整后的约束已满足则保留，否则重抽"
                this_end_changed = end_changed
                this_end_desc = end_diff_desc
            elif same_pfile_unverified:
                verdict = "CHECK"
                reason = f"新旧清单指向同一 prompt_file（`{sh['prompt_file']}`）且缺历史 prompt_sha256 摘要，无法排除原地覆盖"
                verify_anchor = f"人工比对 `{sh['prompt_file']}` 与旧片内容，确认未实质修改再复用"
                this_end_changed = end_changed
                this_end_desc = end_diff_desc
            elif pred_changed:
                verdict = "CHECK"
                reason = f"前驱镜头变更（{prev_preds.get(sid) or '片头'} → {new_preds.get(sid) or '片头'}），需核对切点衔接"
                verify_anchor = f"对比新前驱 {new_preds.get(sid) or '片头'} 末帧与 {sid} t=0.0s 首帧，无跳轴/状态穿帮则保留"
                this_end_changed = end_changed
                this_end_desc = end_diff_desc
            elif prev_shot_changed_end and not is_jump:
                verdict = "CHECK"
                detail = f"（{prev_change_desc}）" if prev_change_desc else ""
                reason = f"本镜未改动，但上一镜 {prev_sid_seen} 已重抽或终态变更{detail}，需核对切点/首帧衔接"
                verify_anchor = f"对比 {prev_sid_seen} 新末帧与 {sid} t=0.0s 首帧{detail}，无穿帮则保留"
                this_end_changed = end_changed
                this_end_desc = end_diff_desc
            else:
                verdict = "KEEP"
                reason = "提示词、参考资产与上镜衔接均未变更"
                verify_anchor = "无需操作，直接复用已验成片"
                this_end_changed = end_changed
                this_end_desc = end_diff_desc

        reuse = {}
        candidate = history.get(keys[idx-1])
        if (candidate and candidate["id"] != sid and multiplicity[keys[idx-1]] == 1
                and not ledger_errors and verdict in ("GENERATE", "REGENERATE")
                and candidate.get("prompt_sha256") == sh.get("prompt_sha256")):
            verdict = "CHECK"
            reuse = {"reuse_from": candidate["id"], "previous_video_file": candidate["video_file"]}
            reason = f"镜号变化，生成输入匹配旧镜 {candidate['id']}"
            verify_anchor = "核对旧片、前后镜和参考资产后再复用，不自动覆盖"
            this_end_changed = True
            this_end_desc = reason
        counts[verdict] += 1
        rows.append({
            "index": idx,
            "id": sid,
            "verdict": verdict, **reuse,
            "reason": reason,
            "verify_anchor": verify_anchor,
        })
        prev_shot_changed_end = this_end_changed
        prev_change_desc = this_end_desc
        prev_sid_seen = sid

    return {
        "schema": "regen-ledger-v2",
        "total_shots": len(rows),
        "counts": counts,
        "confirmed_saved": counts["KEEP"],
        "conditional_saved": counts["CHECK"],
        "saved_regenerations": counts["KEEP"],
        "errors": ledger_errors,
        "shots": rows,
    }


def _load_cache_index(cache_dir: pathlib.Path | None) -> dict[str, str]:
    if not cache_dir:
        return {}
    idx_file = cache_dir / "index.json"
    if not idx_file.is_file():
        return {}
    raw = json.loads(idx_file.read_text(encoding="utf-8"))
    entries = raw.get("entries") or {}
    return {k: v.get("output_path", "") for k, v in entries.items() if isinstance(v, dict)}


def main() -> int:
    ap = argparse.ArgumentParser(description="Flow / Omni 风控扫词、单波次批量计划与并行成片核验")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_lint = sub.add_parser("lint", help="预扫 Flow / Omni 审核敏感词与否定词陷阱")
    p_lint.add_argument("target", nargs="?", help="prompt 文本文件或 manifest 路径")
    p_lint.add_argument("--manifest", help="显式指定 production_manifest.json")
    p_lint.add_argument("--strict", action="store_true", help="将 WARN 也视为非零退出码")
    p_lint.add_argument("--json", action="store_true")

    p_plan = sub.add_parser("plan", help="生成单波次全量提交计划（离线 dry-run）")
    p_plan.add_argument("manifest", help="production_manifest.json 路径")
    p_plan.add_argument("--out", help="计划 JSON 输出路径")
    p_plan.add_argument("--resolution", default="720p", choices=["360p", "720p", "1080p", "4k"])
    p_plan.add_argument("--max-concurrency", type=int, default=0)
    p_plan.add_argument("--timeout", type=int, default=120)
    p_plan.add_argument("--retries", type=int, default=2)
    p_plan.add_argument("--cache-dir", help="可选：内容哈希缓存目录")
    p_plan.add_argument("--json", action="store_true")

    p_ver = sub.add_parser("verify", help="并行校验成片分辨率/帧率/时长与首帧 RMSE")
    p_ver.add_argument("manifest", help="production_manifest.json 路径")
    p_ver.add_argument("--clips-dir", help="成片目录覆盖")
    p_ver.add_argument("--resolution", choices=["360p", "720p", "1080p"])
    p_ver.add_argument("--fps", type=float)
    p_ver.add_argument("--dur-tol", type=float, default=0.25)
    p_ver.add_argument("--rmse-max", type=float, default=12.0)
    p_ver.add_argument("--workers", type=int, default=0)
    p_ver.add_argument("--json", action="store_true")

    p_diff = sub.add_parser("diff-plan", help="对比新旧清单生成返修重抽账本（KEEP / CHECK / REGENERATE / GENERATE）")
    p_diff.add_argument("manifest", help="新版 production_manifest.json 路径")
    p_diff.add_argument("--prev", required=True, help="旧版 production_manifest.json 路径")
    p_diff.add_argument("--resolution", default="720p", choices=["360p", "720p", "1080p", "4k"])
    p_diff.add_argument("--json", action="store_true")

    args = ap.parse_args()

    if args.cmd == "lint":
        if args.manifest:
            mp = pathlib.Path(args.manifest).expanduser().resolve()
            res = lint_manifest(json.loads(mp.read_text(encoding="utf-8")), mp.parent)
        elif args.target:
            tp = pathlib.Path(args.target).expanduser().resolve()
            if tp.suffix.lower() == ".json":
                res = lint_manifest(json.loads(tp.read_text(encoding="utf-8")), tp.parent)
            else:
                res = lint_file(tp)
        else:
            print("[ERROR] 请提供 prompt 文件或 --manifest", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(f"flow_batch lint | errors={len(res['errors'])} warnings={len(res['warnings'])}")
            for f in res["findings"]:
                print(f"  [{f['severity']}] {f['shot_id']} `{f['term']}`: {f['label']} -> {f['suggestion']}")
        return 1 if (res["errors"] or (args.strict and res["warnings"])) else 0

    if args.cmd == "plan":
        mp = pathlib.Path(args.manifest).expanduser().resolve()
        manifest = json.loads(mp.read_text(encoding="utf-8"))
        cdir = pathlib.Path(args.cache_dir).expanduser().resolve() if args.cache_dir else None
        plan = build_batch_plan(
            manifest,
            mp.parent,
            resolution=args.resolution,
            max_concurrency=args.max_concurrency,
            per_job_timeout_s=args.timeout,
            stall_retry_limit=args.retries,
            cache_index=_load_cache_index(cdir),
        )
        if args.out:
            out_p = pathlib.Path(args.out).expanduser().resolve()
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if args.json or not args.out:
            print(json.dumps(plan, ensure_ascii=False, indent=2))
        else:
            print(
                f"flow_batch plan [dry_run] | total={plan['total_shots']} submit={plan['to_submit']} "
                f"hits={plan['cache_hits']} blocked={plan['blocked']} warned={plan['warned']} -> {args.out}"
            )
        return 1 if plan["blocked"] else 0

    if args.cmd == "diff-plan":
        mp = pathlib.Path(args.manifest).expanduser().resolve()
        pp = pathlib.Path(args.prev).expanduser().resolve()
        ledger = diff_batch_plan(
            json.loads(pp.read_text(encoding="utf-8")),
            json.loads(mp.read_text(encoding="utf-8")),
            mp.parent,
            prev_dir=pp.parent,
            resolution=args.resolution,
        )
        if args.json:
            print(json.dumps(ledger, ensure_ascii=False, indent=2))
        else:
            c = ledger["counts"]
            print(
                f"flow_batch diff-plan | total={ledger['total_shots']} "
                f"KEEP={c['KEEP']} CHECK={c['CHECK']} REGENERATE={c['REGENERATE']} GENERATE={c['GENERATE']}"
            )
            for row in ledger["shots"]:
                print(f"  [{row['verdict']:<10}] {row['id']}: {row['reason']} | 核验: {row['verify_anchor']}")
            for err in ledger.get("errors") or []:
                print(f"  [ERROR] {err}", file=sys.stderr)
        return 1 if ledger.get("errors") else 0

    mp = pathlib.Path(args.manifest).expanduser().resolve()
    manifest = json.loads(mp.read_text(encoding="utf-8"))
    cdir = pathlib.Path(args.clips_dir).expanduser().resolve() if args.clips_dir else None
    try:
        v_res = verify_clips(
            manifest,
            mp.parent,
            clips_dir=cdir,
            resolution=args.resolution,
            expected_fps=args.fps,
            dur_tol_s=args.dur_tol,
            rmse_max=args.rmse_max,
            workers=args.workers,
        )
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(v_res, ensure_ascii=False, indent=2))
    else:
        print(f"flow_batch verify | passed={v_res['passed']}/{v_res['total']} failed={v_res['failed']} workers={v_res['workers']}")
        for ex in v_res["exceptions"]:
            print(f"  [FAIL] {ex['id']}: {'; '.join(ex['issues'])}")
    return 1 if v_res["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
