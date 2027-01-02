#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pipeline.py — shortdrama-producer 统一阶段编排器、前置关键帧盲审、分场并行审片与内容哈希缓存。

目标：在不改变任何现有门禁标准、成片母带质量或技能语义的前提下，减少模型往返轮次、
将静态实体缺陷拦截前移到出片前、并把可并行的探测与审片任务一次性打包。

子命令：
  probe                  并行探测代理链路（含 TUN Fake-IP 检测）、工具可用性、可选 Colab 与 Flow 敏感词
  contact-sheet          将多张关键帧/素材拼成带标签拼版总览图（减少逐张 read_file 回合）
  keyframe-audit         Stage 4.5 出片前关键帧实体一致性盲审包（提前拦截 C2/C3/C5 缺陷）
  keyframe-verdict-check 校验关键帧盲审裁决（independent_auditor / PASS / 0 CRITICAL / keyframes_sha256）
  scene-audit            将 Stage 8 audit_pack 按场次切分为可并行盲审分片
  scene-merge            合并分场盲审裁决并立即执行 Stage 9 格式预校验
  verdict-check          审片员交回前自检 audit_verdict.json（避免因缺 MM:SS 或字段被打回）
  cache                  内容哈希增量缓存（plan / get / put / stats）
  run --stage N          聚合执行单阶段全部确定性检查，一次性返回所有违规项 JSON

用法示例：
  python3 scripts/pipeline.py probe --manifest production_manifest.json --json
  python3 scripts/pipeline.py keyframe-audit production_manifest.json --out-dir keyframe_audit
  python3 scripts/pipeline.py run --stage 4 --manifest production_manifest.json --json
  python3 scripts/pipeline.py verdict-check audit_pack/audit_verdict.json --video final.mp4 --manifest production_manifest.json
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
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import animatic  # noqa: E402
import audit_evidence  # noqa: E402
import audit_pack  # noqa: E402
import common_io  # noqa: E402
import continuity_check  # noqa: E402
import craft_lint  # noqa: E402
import diagnose_prompt  # noqa: E402
import flow_batch  # noqa: E402
import h3_check  # noqa: E402
import model_specs  # noqa: E402
import omni_check  # noqa: E402
import preflight  # noqa: E402
import prep_script_review  # noqa: E402
import rulebook  # noqa: E402
import stage_state  # noqa: E402

DEFAULT_PROBE_HOSTS = ("oauth2.googleapis.com", "daily-cloudcode-pa.googleapis.com")
FAKE_IP_PREFIX = "198.18."
VERSION = json.loads((HERE.parent / "manifest.json").read_text(encoding="utf-8"))["version"]


_sha256_file = common_io.sha256_file
_resolve_path = common_io.resolve_path
_extract_assets_flat = common_io.extract_assets_flat


def _probe_host_curl(host: str, *, bypass_proxy: bool, timeout_s: int = 5) -> dict:
    curl = shutil.which("curl")
    if not curl:
        return {"host": host, "mode": "direct" if bypass_proxy else "proxy", "ok": False, "error": "missing curl"}
    cmd = [
        curl, "-sS",
        "--connect-timeout", str(min(3, timeout_s)),
        "--max-time", str(timeout_s),
        "-o", "/dev/null",
        "-w", "%{http_code}|%{time_total}|%{remote_ip}",
    ]
    if bypass_proxy:
        cmd += ["--noproxy", "*"]
    cmd.append(f"https://{host}/")
    t0 = time.monotonic()
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=timeout_s + 2)
    elapsed_ms = round((time.monotonic() - t0) * 1000.0, 1)
    if proc.returncode != 0:
        return {
            "host": host,
            "mode": "direct" if bypass_proxy else "proxy",
            "ok": False,
            "elapsed_ms": elapsed_ms,
            "error": proc.stderr.strip()[:200],
        }
    parts = proc.stdout.strip().split("|")
    code = int(parts[0]) if parts and parts[0].isdigit() else 0
    remote_ip = parts[2] if len(parts) > 2 else ""
    return {
        "host": host,
        "mode": "direct" if bypass_proxy else "proxy",
        "ok": 100 <= code < 500,
        "http_code": code,
        "elapsed_ms": elapsed_ms,
        "remote_ip": remote_ip,
        "fake_ip_tun": remote_ip.startswith(FAKE_IP_PREFIX),
    }


def _probe_colab(timeout_s: int = 15) -> dict:
    colab = shutil.which("colab")
    if not colab:
        return {"available": False, "reason": "colab CLI not found"}
    try:
        proc = subprocess.run(
            [colab, "usage"],
            capture_output=True, text=True, check=False, timeout=timeout_s,
        )
        return {
            "available": True,
            "ok": proc.returncode == 0,
            "exit_code": proc.returncode,
            "summary": (proc.stdout or proc.stderr).strip()[:400],
        }
    except subprocess.TimeoutExpired:
        return {"available": True, "ok": False, "error": f"colab usage timed out after {timeout_s}s"}


def run_probe(
    *,
    hosts: tuple[str, ...] = DEFAULT_PROBE_HOSTS,
    timeout_s: int = 5,
    skip_network: bool = False,
    probe_colab: bool = False,
    manifest_path: pathlib.Path | None = None,
    prompts_path: pathlib.Path | None = None,
) -> dict:
    tools = {name: bool(shutil.which(name)) for name in ("python3", "ffmpeg", "ffprobe", "curl", "colab")}
    proxy_env = {k: os.environ.get(k) for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY") if os.environ.get(k)}

    net_results: list[dict] = []
    colab_res: dict | None = None
    safety_res: dict | None = None

    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = []
        if not skip_network:
            for host in hosts:
                futs.append(("net", ex.submit(_probe_host_curl, host, bypass_proxy=False, timeout_s=timeout_s)))
                futs.append(("net", ex.submit(_probe_host_curl, host, bypass_proxy=True, timeout_s=timeout_s)))
        colab_fut = ex.submit(_probe_colab, max(5, timeout_s * 3)) if probe_colab else None
        safety_fut = None
        if manifest_path and manifest_path.is_file():
            mp = manifest_path.resolve()
            safety_fut = ex.submit(flow_batch.lint_manifest, json.loads(mp.read_text(encoding="utf-8")), mp.parent)
        elif prompts_path and prompts_path.is_file():
            safety_fut = ex.submit(flow_batch.lint_file, prompts_path.resolve())

        for tag, f in futs:
            if tag == "net":
                net_results.append(f.result())
        if colab_fut:
            colab_res = colab_fut.result()
        if safety_fut:
            safety_res = safety_fut.result()

    advice: list[str] = []
    tun_active = any(r.get("fake_ip_tun") for r in net_results)
    proxy_broken = any(r["mode"] == "proxy" and not r["ok"] for r in net_results)
    if tun_active:
        advice.append(
            "检测到 Clash TUN Fake-IP（198.18.x.x）：直连实则经由 TUN；长 SSE 任务可按需在单命令中加 "
            "NO_PROXY=googleapis.com,oauth2.googleapis.com 跳过本地 7897 代理套接字（切勿盲改全局，以免关闭 TUN 后断连）。"
        )
    if proxy_broken:
        advice.append("代理链路探测失败：建议切换稳定节点或启用 120s 心跳超时重连，避免长时静默挂起。")

    return {
        "tools": tools,
        "proxy_env_keys": sorted(proxy_env.keys()),
        "network": net_results,
        "tun_fake_ip_detected": tun_active,
        "stall_watchdog_recommended_s": 120,
        "colab": colab_res,
        "flow_safety": safety_res,
        "advice": advice,
        "recommended_model_tier": "fast",
    }


def build_contact_sheets(
    tiles: list[tuple[str, pathlib.Path]],
    out_dir: pathlib.Path,
    *,
    prefix: str = "sheet",
    tile_w: int = 560,
    cols: int = 4,
    max_tiles_per_sheet: int = 16,
) -> list[str]:
    """Chunk labeled image tiles into compact readable grid sheets."""
    out_dir.mkdir(parents=True, exist_ok=True)
    valid = [(lbl, p) for lbl, p in tiles if p.is_file()]
    if not valid:
        return []
    sheets: list[str] = []
    chunk_sz = max(1, max_tiles_per_sheet)
    for i in range(0, len(valid), chunk_sz):
        chunk = valid[i : i + chunk_sz]
        idx = (i // chunk_sz) + 1
        name = f"{prefix}.png" if len(valid) <= chunk_sz else f"{prefix}_{idx:02d}.png"
        out_png = audit_pack._build_grid_sheet(chunk, out_dir / name, tile_w=tile_w, cols=cols)
        if out_png:
            sheets.append(out_png)
    return sheets


def compute_keyframes_digest(manifest: dict, manifest_dir: pathlib.Path) -> str:
    h = hashlib.sha256()
    for sh in manifest.get("shots") or []:
        sid = str(sh.get("id") or "")
        sf = _resolve_path(sh.get("start_frame"), manifest_dir)
        fhash = _sha256_file(sf) if (sf and sf.is_file()) else "MISSING"
        h.update(f"{sid}:{fhash}\n".encode("utf-8"))
    return h.hexdigest()


def generate_keyframe_audit_pack(
    manifest_path: pathlib.Path,
    out_dir: pathlib.Path,
    *,
    tile_w: int = 560,
    cols: int = 4,
) -> dict:
    """Stage 4.5: Build pre-video keyframe entity-consistency blind audit pack."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_dir = manifest_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    shots = manifest.get("shots") or []
    missing_kfs: list[str] = []
    all_tiles: list[tuple[str, pathlib.Path]] = []
    shot_kf_map: dict[str, tuple[str, pathlib.Path]] = {}
    for idx, sh in enumerate(shots, 1):
        sid = str(sh.get("id") or f"shot_{idx:02d}")
        sf = _resolve_path(sh.get("start_frame"), manifest_dir)
        if not sf or not sf.is_file():
            missing_kfs.append(f"{sid}:{sh.get('start_frame') or ''}")
            continue
        sc = sh.get("scene") or (sh.get("drama") or {}).get("scene") or ""
        lbl = f"{sid} ({sc})" if sc else sid
        pair = (lbl, sf)
        all_tiles.append(pair)
        shot_kf_map[sid] = pair

    flat_frames, unreadable = [], []
    for sid, (_, path) in shot_kf_map.items():
        try:
            from PIL import Image
            with Image.open(path) as image:
                if all(hi-lo <= 2 for lo,hi in image.convert("RGB").getextrema()):
                    flat_frames.append(sid)
        except (OSError, ImportError):
            unreadable.append(sid)
    sheets = build_contact_sheets(all_tiles, out_dir, prefix="kf_all_overview", tile_w=tile_w, cols=cols, max_tiles_per_sheet=16)

    # Asset reference sheet (supports nested or flat manifest.assets)
    flat_assets = _extract_assets_flat(manifest)
    asset_lookup = {aid: (kind, _resolve_path(rel, manifest_dir)) for aid, kind, rel in flat_assets}
    entity_sheets: list[str] = []
    ref_tiles: list[tuple[str, pathlib.Path]] = []
    for aid, kind, rel in flat_assets:
        rp = _resolve_path(rel, manifest_dir)
        if rp and rp.is_file():
            ref_tiles.append((f"[{kind.upper()}] {aid}", rp))
    if ref_tiles:
        entity_sheets.extend(
            build_contact_sheets(ref_tiles, out_dir, prefix="kf_refs_ssot", tile_w=tile_w, cols=cols, max_tiles_per_sheet=16)
        )

    # Per-referenced-entity matrices (only when shots reference registered asset IDs)
    refs_grouped: dict[str, list[tuple[str, pathlib.Path]]] = {}
    for sh in shots:
        sid = str(sh.get("id") or "")
        if sid not in shot_kf_map:
            continue
        for ref_id in sh.get("refs") or []:
            key = str(ref_id)
            if key in asset_lookup:
                refs_grouped.setdefault(key, []).append(shot_kf_map[sid])
    for ref_id, tiles in sorted(refs_grouped.items()):
        kind, rp = asset_lookup[ref_id]
        merged: list[tuple[str, pathlib.Path]] = []
        if rp and rp.is_file():
            merged.append((f"[REF] {ref_id}", rp))
        seen: set[pathlib.Path] = set()
        for lbl, fp in tiles:
            if fp not in seen:
                seen.add(fp)
                merged.append((lbl, fp))
        safe = re.sub(r"[^A-Za-z0-9_-]+", "_", ref_id)
        entity_sheets.extend(build_contact_sheets(merged, out_dir, prefix=f"kf_{kind}_{safe}", tile_w=tile_w, cols=cols, max_tiles_per_sheet=16))

    cal_errors = preflight.check_calendar_anchors(manifest.get("timeline_anchors") or [])
    safety = flow_batch.lint_manifest(manifest, manifest_dir)
    kf_sha = compute_keyframes_digest(manifest, manifest_dir)

    (out_dir / "kf_calendar_check.json").write_text(
        json.dumps({"errors": cal_errors, "cards": manifest.get("cards") or []}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out_dir / "kf_safety_scan.json").write_text(
        json.dumps(safety, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    verdict_tpl = {
        "policy": "keyframe-audit-v1",
        "keyframes_sha256": kf_sha,
        "independent_auditor": False,
        "verdict": "PENDING",
        "critical_count": 0,
        "video_render_blocked": True,
        "checks": {
            "character_consistency": "",
            "prop_and_set_continuity": "",
            "day_night_and_lighting": "",
            "calendar_arithmetic": "",
            "text_logo_and_cleanliness": "",
        },
        "defects": [],
    }
    (out_dir / "keyframe_audit_verdict_template.json").write_text(
        json.dumps(verdict_tpl, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    prompt_md = f"""# Stage 4.5 出片前关键帧实体一致性盲审（Pre-Video Defect Interceptor）

你是一名独立审片员。**在花时间与积分生成任何视频前**，先在静态关键帧阶段拦下全部跨镜实体硬伤（把 Stage 8 的 C2/C3/C5 检查前移，一次返工零视频成本）。

## 必读拼版图
- 全片关键帧总览：`{'`, `'.join(pathlib.Path(s).name for s in sheets) or '(无)'}`
- 资产母板总览：`{'`, `'.join(pathlib.Path(s).name for s in entity_sheets) or '(无)'}`
- 日历与字卡核对：`kf_calendar_check.json`（自动报错：{len(cal_errors)}）
- Flow 敏感词预扫：`kf_safety_scan.json`（ERROR={len(safety['errors'])}, WARN={len(safety['warnings'])}）

## 对抗核查清单（命中任一硬伤即判 FAIL，阻断视频渲染）
1. **character_consistency**：同角色五官、发型、眼镜框型与服饰跨镜是否一致（禁换脸/丢眼镜/错袖口）。
2. **prop_and_set_continuity**：关键道具（笔记本品牌标/贴纸/咖啡杯盖颜色/印章/键盘键帽有无双 ENTER 等错字）与空间桌面材质（木桌 vs 黑亮会议桌）跨镜是否统一。
3. **day_night_and_lighting**：时间锚点与窗外昼夜/室内色温是否一致（如 `02:17` 不得出现白天窗光）。
4. **calendar_arithmetic**：所有字卡与对白中的相对/绝对日期闭环（如 `10.29 02:17` 后的早晨说“昨晚”必须为同日 `10.29 07:40`）。
5. **text_logo_and_cleanliness**：无水印/无意外品牌徽标/无半透明新闻角标/无明显乱码文字。

填写同目录 `keyframe_audit_verdict.json`（保留 `keyframes_sha256: "{kf_sha}"`；全部确认无 CRITICAL 后设 `independent_auditor: true`, `verdict: "PASS"`, `video_render_blocked: false`）。
"""
    (out_dir / "keyframe_audit_prompt.md").write_text(prompt_md, encoding="utf-8")

    return {
        "status": "ok",
        "out_dir": str(out_dir),
        "keyframes_sha256": kf_sha,
        "total_shots": len(shots),
        "found_keyframes": len(all_tiles),
        "missing_keyframes": missing_kfs,
        "flat_keyframes": flat_frames, "unchecked_keyframes": unreadable,
        "overview_sheets": sheets,
        "entity_sheets": entity_sheets,
        "calendar_errors": cal_errors,
        "safety_errors": len(safety["errors"]),
        "safety_warnings": len(safety["warnings"]),
        "recommended_model_tier": "reasoning",
    }


def check_keyframe_verdict(manifest_path: pathlib.Path, verdict_path: pathlib.Path) -> dict:
    errors: list[str] = []
    if not verdict_path.is_file():
        return {"ok": False, "errors": [f"关键帧盲审裁决不存在: {verdict_path}"]}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    verdict = json.loads(verdict_path.read_text(encoding="utf-8"))
    actual_sha = compute_keyframes_digest(manifest, manifest_path.parent)
    if verdict.get("independent_auditor") is not True:
        errors.append("keyframe_audit_verdict.json 缺少 independent_auditor: true")
    if str(verdict.get("verdict") or "").upper() != "PASS":
        errors.append(f"关键帧盲审未通过（verdict={verdict.get('verdict')!r}），阻断视频批量生成")
    if verdict.get("video_render_blocked") is True:
        errors.append("video_render_blocked 仍为 true，不可启动批量渲染")
    crit = int(verdict.get("critical_count") or 0)
    list_crit = sum(
        1 for d in (verdict.get("defects") or [])
        if isinstance(d, dict) and str(d.get("severity") or "").upper() == "CRITICAL"
    )
    if crit != 0 or list_crit != 0:
        errors.append(f"关键帧盲审存在未清零 CRITICAL 缺陷（count={crit}, list={list_crit}）")
    if str(verdict.get("keyframes_sha256") or "") != actual_sha:
        errors.append("keyframes_sha256 与当前关键帧文件不匹配（重绘后须复审）")
    checks = verdict.get("checks") or {}
    for k in ("character_consistency", "prop_and_set_continuity", "day_night_and_lighting", "calendar_arithmetic", "text_logo_and_cleanliness"):
        if not isinstance(checks.get(k), str) or len(checks[k].strip()) < 4:
            errors.append(f"关键帧盲审缺少具体核验说明: checks.{k}")
    return {"ok": not errors, "keyframes_sha256": actual_sha, "errors": errors}


def _group_segments_into_scenes(manifest: dict | None, segments: list[dict], max_shards: int = 4) -> list[list[dict]]:
    """Split timeline segments into contiguous scene shards without dropping any segment."""
    if not segments:
        return []
    shot_scene: dict[str, str] = {}
    for sh in (manifest or {}).get("shots") or []:
        sid = str(sh.get("id") or "")
        sc = sh.get("scene") or (sh.get("drama") or {}).get("scene")
        if sid and sc is not None and str(sc).strip():
            shot_scene[sid] = str(sc).strip()

    # Strategy 1: explicit scene labels on shots
    if shot_scene:
        groups: list[list[dict]] = []
        cur_sc = None
        for seg in segments:
            sc = shot_scene.get(str(seg.get("id") or ""), cur_sc or "scene_0")
            if not groups or sc != cur_sc:
                groups.append([seg])
                cur_sc = sc
            else:
                groups[-1].append(seg)
        return groups

    # Strategy 2: split on interstitial cards (natural act boundaries)
    if any(s.get("kind") == "card" for s in segments):
        groups = []
        cur: list[dict] = []
        for seg in segments:
            if seg.get("kind") == "card" and cur:
                groups.append(cur)
                cur = [seg]
            else:
                cur.append(seg)
        if cur:
            groups.append(cur)
        if len(groups) >= 2:
            return groups

    # Strategy 3: balanced contiguous shards
    n = max(1, min(max_shards, len(segments)))
    sz = (len(segments) + n - 1) // n
    return [segments[i : i + sz] for i in range(0, len(segments), sz)]


def shard_audit_pack(
    audit_dir: pathlib.Path,
    *,
    manifest_path: pathlib.Path | None = None,
    ledger_path: pathlib.Path | None = None,
    max_shards: int = 4,
) -> dict:
    """Split a Stage 8 audit_pack into parallel scene-auditor shards."""
    probes_path = audit_dir / "physical_probes.json"
    if not probes_path.is_file():
        raise FileNotFoundError(f"缺少 physical_probes.json: {probes_path}")
    probes = json.loads(probes_path.read_text(encoding="utf-8"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if (manifest_path and manifest_path.is_file()) else None
    ledger = json.loads(ledger_path.read_text(encoding="utf-8")) if (ledger_path and ledger_path.is_file()) else None

    if ledger and isinstance(ledger.get("segments"), list):
        segs = ledger["segments"]
    else:
        segs = (probes.get("cut_review") or {}).get("decisions") or []

    groups = _group_segments_into_scenes(manifest, segs, max_shards=max_shards)
    req_keys = audit_evidence.required_checks(probes)
    shards_dir = audit_dir / "scene_shards"
    shards_dir.mkdir(parents=True, exist_ok=True)
    probes_sha = _sha256_file(probes_path)

    assigned_global = ["viewer", "editing", "continuity", "sound", "picture"]
    for ek in ("story_causal_recall", "story_dropoff", "story_payoff", "ad_brand_attribution", "ad_claim_visual_proof", "mood_experience"):
        if ek in req_keys:
            assigned_global.append(ek)
    if "cut_decisions" in req_keys:
        assigned_global.append("cut_decisions")
    if "dialogue_sync" in req_keys:
        assigned_global.append("dialogue_sync")
    if "media_judge" in req_keys:
        assigned_global.append("media_judge")

    shard_entries: list[dict] = []
    for s_idx, grp in enumerate(groups, 1):
        sdir = shards_dir / f"shard_{s_idx:02d}"
        sdir.mkdir(parents=True, exist_ok=True)
        seg_indices = {s["index"] for s in grp if "index" in s}
        shard_keys: list[str] = []
        if s_idx == 1:
            shard_keys.extend(assigned_global)
        for k in req_keys:
            if k.startswith(("native_", "state_")):
                try:
                    ki = int(k.split("_", 1)[1])
                except ValueError:
                    continue
                if ki in seg_indices:
                    shard_keys.append(k)
        t_start = min((float(s.get("start_s", 0.0)) for s in grp), default=0.0)
        t_end = max((float(s.get("end_s", float(s.get("start_s", 0.0)) + float(s.get("duration_s", 0.0)))) for s in grp), default=0.0)
        shard_entries.append({
            "shard_index": s_idx,
            "dir": sdir,
            "t_start": t_start,
            "t_end": t_end,
            "time_window_s": [round(t_start, 2), round(t_end, 2)],
            "segment_indices": sorted(seg_indices),
            "required_keys": shard_keys,
        })

    if shard_entries:
        lips_rows = probes.get("realistic_lips") if isinstance(probes.get("realistic_lips"), list) else []
        n_shards = len(shard_entries)
        for k in req_keys:
            if not k.startswith("lips_"):
                continue
            target_idx = 0
            if n_shards > 1:
                try:
                    li = int(k.split("_", 1)[1])
                    lip_start = float(lips_rows[li]["start_s"]) if 0 <= li < len(lips_rows) and isinstance(lips_rows[li], dict) else None
                except (ValueError, KeyError, TypeError):
                    lip_start = None
                if lip_start is not None:
                    for idx_s, ent in enumerate(shard_entries):
                        upper_match = lip_start <= ent["t_end"] if idx_s == n_shards - 1 else lip_start < ent["t_end"]
                        if ent["t_start"] <= lip_start and upper_match:
                            target_idx = idx_s
                            break
            if k not in shard_entries[target_idx]["required_keys"]:
                shard_entries[target_idx]["required_keys"].append(k)

        assigned_all = {k for ent in shard_entries for k in ent["required_keys"]}
        for k in req_keys:
            if k not in assigned_all:
                shard_entries[0]["required_keys"].append(k)
                assigned_all.add(k)

    shards_info: list[dict] = []
    for ent in shard_entries:
        s_idx = ent["shard_index"]
        sdir = ent["dir"]
        t_start, t_end = ent["t_start"], ent["t_end"]
        shard_keys = ent["required_keys"]
        tpl = {
            "shard_index": s_idx,
            "video_sha256": probes["video_sha256"],
            "probes_sha256": probes_sha,
            "independent_auditor": False,
            "verdict": "PENDING",
            "critical_count": 0,
            "repair_tier": "none",
            "time_window_s": ent["time_window_s"],
            "segment_indices": ent["segment_indices"],
            "evidence": {k: "" for k in shard_keys},
            "defects": [],
        }
        (sdir / "verdict_template.json").write_text(json.dumps(tpl, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        mmss_hint = f"{int(t_start // 60):02d}:{int(t_start % 60):02d}–{int(t_end // 60):02d}:{int(t_end % 60):02d}"
        prompt = (
            f"# Stage 8 分场并行盲审分片 {s_idx}/{len(shard_entries)}（{mmss_hint}）\n\n"
            f"- 仅重点审查片段索引：{ent['segment_indices']}（全局项仅在 shard_01 填写）\n"
            f"- 必填 evidence 键（每项必须含片中 `MM:SS` 时间戳与具体观察，不得重复复制）：{shard_keys}\n"
            f"- 交回前运行 `python3 scripts/pipeline.py verdict-check` 预检，避免缺时间戳返工。\n"
        )
        (sdir / "prompt.md").write_text(prompt, encoding="utf-8")
        shards_info.append({
            "shard_index": s_idx,
            "dir": str(sdir),
            "time_window_s": ent["time_window_s"],
            "segment_indices": ent["segment_indices"],
            "required_keys": shard_keys,
        })

    index_obj = {
        "video_sha256": probes["video_sha256"],
        "probes_sha256": probes_sha,
        "shard_count": len(shards_info),
        "shards": shards_info,
    }
    (shards_dir / "shards_index.json").write_text(json.dumps(index_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return index_obj


def merge_scene_verdicts(
    shard_paths: list[pathlib.Path],
    audit_dir: pathlib.Path,
    out_path: pathlib.Path,
    *,
    video_path: pathlib.Path | None = None,
    manifest_path: pathlib.Path | None = None,
    teardown: dict | None = None,
    review_key: pathlib.Path | None = None,
    signature: pathlib.Path | None = None,
    require_signed_review: bool = False,
    allow_legacy_verdict: bool = False,
) -> dict:
    probes_path = audit_dir / "physical_probes.json"
    probes = json.loads(probes_path.read_text(encoding="utf-8"))
    probes_sha = _sha256_file(probes_path)
    tier_rank = {"none": 0, "tier1_local": 1, "tier2_targeted_reroll": 2}

    merged_ev: dict[str, str] = {}
    defects: list[dict] = []
    seen_defects: set[str] = set()
    all_indep = True
    worst_verdict = "PASS"
    worst_tier = "none"
    crit_total = 0

    for sp in shard_paths:
        data = json.loads(sp.read_text(encoding="utf-8"))
        if data.get("probes_sha256") != probes_sha:
            raise ValueError(f"分片探针 SHA256 不一致: {sp}")
        if data.get("video_sha256") != probes["video_sha256"]:
            raise ValueError(f"分片成片 SHA256 不一致: {sp}")
        if data.get("independent_auditor") is not True:
            all_indep = False
        v = str(data.get("verdict") or "PENDING").upper()
        if v == "FAIL":
            worst_verdict = "FAIL"
        elif v != "PASS" and worst_verdict != "FAIL":
            worst_verdict = "PENDING"
        crit_total += int(data.get("critical_count") or 0)
        t = str(data.get("repair_tier") or "none")
        if tier_rank.get(t, 0) > tier_rank.get(worst_tier, 0):
            worst_tier = t
        for k, val in (data.get("evidence") or {}).items():
            if isinstance(val, str) and val.strip():
                merged_ev[k] = val.strip()
        for d in data.get("defects") or []:
            sig = json.dumps(d, sort_keys=True, ensure_ascii=False)
            if sig not in seen_defects:
                seen_defects.add(sig)
                defects.append(d)

    merged = {
        "video_sha256": probes["video_sha256"],
        "audit_policy": "evidence-v1",
        "probes_sha256": probes_sha,
        "independent_auditor": all_indep,
        "verdict": worst_verdict,
        "critical_count": max(
            crit_total,
            sum(1 for d in defects if isinstance(d, dict) and str(d.get("severity") or "").upper() == "CRITICAL"),
        ),
        "evidence": merged_ev,
        "repair_tier": worst_tier,
        "defects": defects,
    }
    if teardown is not None:
        merged["teardown"] = teardown
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    check = check_verdict_self(
        out_path,
        video_path=video_path,
        manifest_path=manifest_path,
        review_key=review_key,
        signature=signature,
        require_signed_review=require_signed_review,
        allow_legacy_verdict=allow_legacy_verdict,
    )
    return {"merged_path": str(out_path), "verdict": merged["verdict"], "check": check}


def check_verdict_self(
    verdict_path: pathlib.Path,
    *,
    video_path: pathlib.Path | None = None,
    manifest_path: pathlib.Path | None = None,
    review_key=None, signature=None, require_signed_review=False,
    allow_legacy_verdict: bool = False,
) -> dict:
    """Fast deterministic schema & MM:SS self-check before a blind auditor hands back verdict."""
    if not verdict_path.is_file():
        return {"ok": False, "errors": [f"裁决文件不存在: {verdict_path}"]}
    verdict = json.loads(verdict_path.read_text(encoding="utf-8"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if (manifest_path and manifest_path.is_file()) else None
    sha = _sha256_file(video_path) if (video_path and video_path.is_file()) else str(verdict.get("video_sha256") or "")

    errors: list[str] = []
    if verdict_path.parent.joinpath("physical_probes.json").is_file():
        errors.extend(audit_evidence.verify_evidence(verdict, verdict_path.parent, sha, manifest))
    else:
        if not allow_legacy_verdict:
            errors.append("缺少同目录 physical_probes.json，默认严格门禁禁止无探针放行（历史项目请显式传 --allow-legacy-verdict）")
        ev = verdict.get("evidence")
        if not allow_legacy_verdict or (isinstance(ev, dict) and ev):
            if not isinstance(ev, dict) or not ev:
                errors.append("缺少 evidence 字段")
            else:
                for k, v in ev.items():
                    if not isinstance(v, str) or not re.search(r"(?<!\d)(\d+):([0-5]\d)(?!\d)", v):
                        errors.append(f"evidence.{k} 缺少 MM:SS 时间戳")

    metrics = {"content_review": "pending_human_confirmation"}
    if video_path and not video_path.is_file():
        errors.append("交付成片不存在")
    if video_path and video_path.is_file():
        deliver = preflight.check_deliver_stage(
            video_path, verdict_path, manifest=manifest, review_key=review_key,
            signature=signature, require_signed_review=require_signed_review,
            allow_legacy_verdict=allow_legacy_verdict,
        )
        metrics.update(deliver["metrics"])
        for e in deliver["errors"]:
            if e not in errors:
                errors.append(e)
    return {"ok": not errors, "errors": errors, "verdict": verdict.get("verdict"), "metrics": metrics}


def _cache_index_path(cache_dir: pathlib.Path) -> pathlib.Path:
    return cache_dir / "index.json"


def _read_cache(cache_dir: pathlib.Path) -> dict:
    p = _cache_index_path(cache_dir)
    if not p.is_file():
        return {"schema": "sd-cache-v1", "entries": {}}
    return json.loads(p.read_text(encoding="utf-8"))


def _write_cache(cache_dir: pathlib.Path, data: dict) -> None:
    cache_dir.mkdir(parents=True, exist_ok=True)
    p = _cache_index_path(cache_dir)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(p)


def _normalize_cache_value(val, base_dir: pathlib.Path | None, key_hint: str = "", assets: dict | None = None):
    """Recursively replace local file paths (including refs[], dicts, asset IDs, end_frame) with content SHA-256."""
    is_path_key = key_hint.endswith(("_file", "_path", "start_frame", "end_frame", "ref", "refs", "path", "file"))
    asset_map = assets if isinstance(assets, dict) else {}
    if isinstance(val, str):
        if base_dir and is_path_key:
            resolved_str = val
            if val in asset_map and isinstance(asset_map[val], dict) and asset_map[val].get("path"):
                resolved_str = str(asset_map[val]["path"])
            p = _resolve_path(resolved_str, base_dir)
            if p and p.is_file():
                return f"sha256:{_sha256_file(p)}"
        return val
    if isinstance(val, list):
        return [_normalize_cache_value(item, base_dir, key_hint, assets) for item in val]
    if isinstance(val, dict):
        return {k: _normalize_cache_value(v, base_dir, k, assets) for k, v in sorted(val.items())}
    return val


def cache_key_for_item(kind: str, spec: dict, base_dir: pathlib.Path | None = None, *, assets: dict | None = None) -> str:
    """Compute SHA-256 content-hash key for keyframe / tts / clip / artifact."""
    if kind == "keyframe":
        spec = dict(spec)
        spec.pop("id", None)
        if base_dir and spec.get("refs"):
            spec["refs"] = flow_batch._resolve_ref_entries(spec["refs"], base_dir, assets)
    norm: dict = {"kind": kind, "spec": _normalize_cache_value(spec, base_dir, assets=assets)}
    return hashlib.sha256(json.dumps(norm, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def cache_put(cache_dir: pathlib.Path, key: str, artifact_path: pathlib.Path, *, kind: str = "artifact") -> dict:
    if not artifact_path.is_file():
        raise FileNotFoundError(f"待缓存产物不存在: {artifact_path}")
    store = cache_dir / "objects" / kind
    store.mkdir(parents=True, exist_ok=True)
    dst = store / f"{key[:16]}_{artifact_path.name}"
    if artifact_path.resolve() != dst.resolve():
        shutil.copy2(artifact_path, dst)
    data = _read_cache(cache_dir)
    data.setdefault("entries", {})[key] = {
        "kind": kind,
        "output_path": str(dst),
        "source_path": str(artifact_path),
        "sha256": _sha256_file(dst),
        "size_bytes": dst.stat().st_size,
        "cached_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    _write_cache(cache_dir, data)
    return data["entries"][key]


def cache_get(cache_dir: pathlib.Path, key: str) -> dict | None:
    entry = (_read_cache(cache_dir).get("entries") or {}).get(key)
    if not isinstance(entry, dict):
        return None
    out_p = pathlib.Path(entry.get("output_path") or "")
    if not out_p.is_file():
        return None
    if entry.get("sha256") and _sha256_file(out_p) != entry["sha256"]:
        return None
    return entry


def cache_plan_manifest(cache_dir: pathlib.Path, manifest_path: pathlib.Path, *, resolution: str = "720p") -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    mdir = manifest_path.parent
    data = _read_cache(cache_dir)
    entries = data.get("entries") or {}
    summary: dict[str, dict] = {
        "keyframes": {"hit": 0, "miss": 0, "miss_ids": []},
        "tts": {"hit": 0, "miss": 0, "miss_ids": []},
        "clips": {"hit": 0, "miss": 0, "miss_ids": []},
    }
    meta = manifest.get("meta") or {}
    assets = manifest.get("assets") or {}
    for sh in manifest.get("shots") or []:
        sid = str(sh.get("id") or "?")
        kf_prompt = flow_batch._shot_prompt_text(sh, mdir)
        kf_spec: dict = {"id": sid, "prompt": kf_prompt, "refs": sh.get("refs") or []}
        for field in ("seed", "aspect_ratio", "camera", "negative", "model", "resolution", "keyframe_prompt"):
            value = sh.get(field, meta.get(field))
            if value is not None:
                kf_spec[field] = value
        if sh.get("end_frame"):
            kf_spec["end_frame"] = sh.get("end_frame")
        kf_key = cache_key_for_item("keyframe", kf_spec, mdir, assets=assets)
        if kf_key in entries and pathlib.Path(entries[kf_key].get("output_path", "")).is_file():
            summary["keyframes"]["hit"] += 1
        else:
            summary["keyframes"]["miss"] += 1
            summary["keyframes"]["miss_ids"].append(sid)

        ck = flow_batch.shot_cache_key(sh, mdir, resolution=resolution, meta=meta, assets=assets)
        if ck in entries and pathlib.Path(entries[ck].get("output_path", "")).is_file():
            summary["clips"]["hit"] += 1
        else:
            summary["clips"]["miss"] += 1
            summary["clips"]["miss_ids"].append(sid)

        for idx, dlg in enumerate(sh.get("dialogue") or [], 1):
            if not isinstance(dlg, dict):
                continue
            did = str(dlg.get("id") or f"{sid}_d{idx}")
            tts_spec: dict = {
                "text": dlg.get("text") or "",
                "voice_id": dlg.get("voice_id") or dlg.get("voice") or "",
                "emotion": dlg.get("emotion") or "",
                "speed": dlg.get("speed", 1.0),
                "pitch": dlg.get("pitch", 0),
            }
            tts_provider = dlg.get("provider") or meta.get("tts_provider") or ""
            tts_model = dlg.get("model") or meta.get("tts_model") or ""
            if tts_provider:
                tts_spec["provider"] = tts_provider
            if tts_model:
                tts_spec["model"] = tts_model
            tk = cache_key_for_item("tts", tts_spec)
            if tk in entries and pathlib.Path(entries[tk].get("output_path", "")).is_file():
                summary["tts"]["hit"] += 1
            else:
                summary["tts"]["miss"] += 1
                summary["tts"]["miss_ids"].append(did)
    return {"cache_dir": str(cache_dir), "summary": summary}


def run_stage(
    stage: str,
    *,
    manifest_path: pathlib.Path | None = None,
    script_path: pathlib.Path | None = None,
    review_path: pathlib.Path | None = None,
    video_path: pathlib.Path | None = None,
    verdict_path: pathlib.Path | None = None,
    ledger_path: pathlib.Path | None = None,
    out_dir: pathlib.Path | None = None,
    mode: str = "drama",
    skip_network: bool = False,
    skip_file_check: bool = False,
    render_animatic: bool = False,
    scene_shards: int = 0,
    shadow_media=False, review_key=None, signature=None, require_signed_review=False,
    allow_legacy_verdict: bool = False,
    lip_plan: pathlib.Path | None = None,
    reject_flat_keyframes=False,
    advisory_craft: bool = False,
    mute_rules: tuple[str, ...] = (),
    rule_log: pathlib.Path | None = None,
    state_file: pathlib.Path | None = None,
    strict: bool = False,
    probe_colab: bool = False,
) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    details: dict = {}
    tier = "fast"

    if stage == "0":
        p = run_probe(skip_network=skip_network, probe_colab=probe_colab, manifest_path=manifest_path)
        details["probe"] = p
        if p.get("flow_safety"):
            errors.extend(f["term"] + ": " + f["label"] for f in p["flow_safety"]["errors"])
            warnings.extend(f"{f['shot_id']} `{f['term']}`: {f['label']}" for f in p["flow_safety"]["warnings"])
    elif stage == "2":
        if not script_path or not script_path.is_file():
            return {"stage": stage, "ok": False, "errors": ["stage 2 需提供 --script"], "warnings": [], "recommended_model_tier": "reasoning"}
        stxt = script_path.read_text(encoding="utf-8", errors="replace")
        rtxt = review_path.read_text(encoding="utf-8", errors="replace") if (review_path and review_path.is_file()) else None
        manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if (manifest_path and manifest_path.is_file()) else None
        res = preflight.check_script_stage(stxt, mode=mode, manifest=manifest, review_text=rtxt)
        errors.extend(res["errors"])
        warnings.extend(res["warnings"])
        details["script_metrics"] = res["metrics"]
        if out_dir:
            out_dir.mkdir(parents=True, exist_ok=True)
            pack_path = out_dir / "script_review_pack.md"
            pack_path.write_text(prep_script_review.build_review_pack(stxt, mode=mode)["markdown"], encoding="utf-8")
            details["review_pack"] = str(pack_path)
        tier = "reasoning"
    elif stage == "4":
        if not manifest_path or not manifest_path.is_file():
            return {"stage": stage, "ok": False, "errors": ["stage 4 需提供 --manifest"], "warnings": [], "recommended_model_tier": "fast"}
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        pr = preflight.check_prerender_stage(manifest, manifest_path.parent, skip_file_check=skip_file_check)
        errors.extend(pr["errors"])
        warnings.extend(pr["warnings"])
        details["prerender"] = pr["metrics"]

        sf = flow_batch.lint_manifest(manifest, manifest_path.parent)
        details["flow_safety"] = {"errors": len(sf["errors"]), "warnings": len(sf["warnings"]), "findings": sf["findings"]}
        for f in sf["errors"]:
            errors.append(f"[FLOW_SAFETY] {f['shot_id']} `{f['term']}`: {f['label']}")
        for f in sf["warnings"]:
            warnings.append(f"[FLOW_SAFETY] {f['shot_id']} `{f['term']}`: {f['label']}")

        # Aggregate per-shot dialect checkers + craft_lint + whole-film continuity
        meta = manifest.get("meta") or {}
        craft_err_n, craft_warn_n = 0, 0
        dialect_err_n, dialect_warn_n = 0, 0
        skipped_prompt_shots: list[str] = []

        # Structured dedup keys: (shot_id, normalized_msg) — never substring matching like `sid in existing`
        seen_err_keys: set[tuple[str, str]] = set()
        seen_warn_keys: set[tuple[str, str]] = set()
        for existing in errors:
            m_sid = re.match(r"^(?:镜\s+|\[[A-Z0-9_:-]+\]\s+)([^\s:：]+)\s*[:：]\s*(.+)$", existing)
            if m_sid:
                seen_err_keys.add((m_sid.group(1), m_sid.group(2).strip()))
        for existing in warnings:
            m_sid = re.match(r"^(?:镜\s+|\[[A-Z0-9_:-]+\]\s+)([^\s:：]+)\s*[:：]\s*(.+)$", existing)
            if m_sid:
                seen_warn_keys.add((m_sid.group(1), m_sid.group(2).strip()))

        def _add_err(sid: str, tag: str, body: str) -> bool:
            key = (sid, body.strip())
            if key in seen_err_keys:
                return False
            seen_err_keys.add(key)
            errors.append(f"[{tag}] {sid}: {body}")
            return True

        def _add_warn(sid: str, tag: str, body: str) -> bool:
            key = (sid, body.strip())
            if key in seen_warn_keys:
                return False
            seen_warn_keys.add(key)
            warnings.append(f"[{tag}] {sid}: {body}")
            return True

        for idx, sh in enumerate(manifest.get("shots") or [], 1):
            sid = str(sh.get("id") or f"shot_{idx:02d}")
            declared_pfile = sh.get("prompt_file")
            if declared_pfile and not skip_file_check:
                p_resolved = _resolve_path(str(declared_pfile), manifest_path.parent)
                if not p_resolved or not p_resolved.is_file():
                    _add_err(sid, "PROMPT", f"声明的 prompt_file 缺失: `{declared_pfile}`")
                    continue
                if not p_resolved.read_text(encoding="utf-8", errors="replace").strip() and not (sh.get("body") or sh.get("prompt")):
                    _add_err(sid, "PROMPT", f"声明的 prompt_file 内容为空: `{declared_pfile}`")
                    continue

            ptxt = flow_batch._shot_prompt_text(sh, manifest_path.parent)
            if not ptxt:
                skipped_prompt_shots.append(sid)
                continue

            cfg = model_specs.resolve_effective_shot_config(sh, meta)
            mkey = cfg["model_key"] or cfg["fallback_spec_key"]
            prof = mkey if mkey in {"omni", "veo", "h3"} else "generic"

            dur_val, _ = model_specs._parse_finite_positive_duration(cfg["duration"])
            raw_refs = cfg["refs"]
            ref_count = len(raw_refs) if isinstance(raw_refs, (list, tuple)) else None

            # 1. Dialect-specific checker (run_craft=False so craft_lint runs once with full manifest context)
            if mkey == "omni":
                omni_mode = cfg["mode"] if cfg["mode"] in {"default", "fl2v", "extend"} else "default"
                o_err, o_warn, _ = omni_check.check_one(ptxt, version="1.2-flash", mode=omni_mode, run_craft=False)
                for oe in o_err:
                    if _add_err(sid, "DIALECT:omni", oe):
                        dialect_err_n += 1
                for ow in o_warn:
                    if _add_warn(sid, "DIALECT:omni", ow):
                        dialect_warn_n += 1
            elif mkey == "h3":
                h3_mode = cfg["mode"] if cfg["mode"] in {"auto", "ref2va", "base", "i2va", "fl2va", "l2va"} else "auto"
                _, h_err, h_warn, _ = h3_check.check_one(ptxt, forced_mode=h3_mode, seconds=dur_val, run_craft=False)
                for he in h_err:
                    if _add_err(sid, "DIALECT:h3", he):
                        dialect_err_n += 1
                for hw in h_warn:
                    if _add_warn(sid, "DIALECT:h3", hw):
                        dialect_warn_n += 1
            elif mkey == "seedance":
                d_res = diagnose_prompt.diagnose(ptxt, run_craft=False)
                for dc in d_res.get("contradictions") or []:
                    if _add_err(sid, "DIALECT:seedance", dc):
                        dialect_err_n += 1
                if (d_res.get("spec") or {}).get("over_char_budget"):
                    cap = d_res["spec"]["max_chars"]
                    if _add_err(sid, "DIALECT:seedance", f"全文 {d_res['length']} 字符超过 Seedance 预算上限 {cap} 字符"):
                        dialect_err_n += 1
                for dw in d_res.get("warnings") or []:
                    if "超过平台预算上限" in dw and (d_res.get("spec") or {}).get("over_char_budget"):
                        continue
                    if _add_warn(sid, "DIALECT:seedance", dw):
                        dialect_warn_n += 1

            # 2. Shared craft_lint (single pass with full manifest metadata)
            c_err, c_warn = craft_lint.lint_craft(
                ptxt,
                profile=prof,
                duration=dur_val,
                has_start_frame=bool(sh.get("start_frame")),
                aspect_ratio=cfg["aspect_ratio"],
                mode=cfg["mode"],
                resolution=cfg["resolution"],
                ref_count=ref_count,
                negative=cfg["negative"],
                dialogue=sh.get("dialogue"),
            )
            for ce in c_err:
                if _add_err(sid, f"CRAFT:{prof}", ce):
                    craft_err_n += 1
            for cw in c_warn:
                if _add_warn(sid, f"CRAFT:{prof}", cw):
                    craft_warn_n += 1

        details["craft_lint"] = {
            "errors": craft_err_n,
            "warnings": craft_warn_n,
            "skipped_no_prompt": skipped_prompt_shots,
        }
        details["dialect_checks"] = {
            "errors": dialect_err_n,
            "warnings": dialect_warn_n,
        }

        # 3. Whole-film continuity check (cast, two-hand prop transitions, start/end state)
        if hasattr(continuity_check, "check_manifest"):
            cont_res = continuity_check.check_manifest(manifest, manifest_path.parent)
            details["continuity"] = {
                "errors": len(cont_res["errors"]),
                "warnings": len(cont_res["warnings"]),
            }
            for ce in cont_res["errors"]:
                if ce not in errors:
                    errors.append(f"[CONTINUITY] {ce}")
            for cw in cont_res["warnings"]:
                if cw not in warnings:
                    warnings.append(f"[CONTINUITY] {cw}")

        if render_animatic and not errors:
            a_out = (out_dir or manifest_path.parent) / "animatic.mp4"
            details["animatic"] = animatic.render_animatic(manifest_path, a_out)
    elif stage == "4.5":
        if not manifest_path or not manifest_path.is_file():
            return {"stage": stage, "ok": False, "errors": ["stage 4.5 需提供 --manifest"], "warnings": [], "recommended_model_tier": "reasoning"}
        kf_dir = out_dir or (manifest_path.parent / "keyframe_audit")
        pack = generate_keyframe_audit_pack(manifest_path, kf_dir)
        details["keyframe_audit"] = pack
        if pack["missing_keyframes"]:
            errors.append(f"缺失关键帧: {', '.join(pack['missing_keyframes'])}")
        errors.extend(pack["calendar_errors"])
        for kind in ("flat_keyframes", "unchecked_keyframes"):
            if pack[kind]:
                (errors if reject_flat_keyframes else warnings).append(f"{kind}: {pack[kind]}")
        if verdict_path:
            chk = check_keyframe_verdict(manifest_path, verdict_path)
            details["verdict_check"] = chk
            errors.extend(chk["errors"])
        tier = "reasoning"
    elif stage == "8":
        if not video_path or not video_path.is_file():
            return {"stage": stage, "ok": False, "errors": ["stage 8 需提供 --video"], "warnings": [], "recommended_model_tier": "reasoning"}
        ad = out_dir or (video_path.parent / "audit_pack")
        ap_res = audit_pack.generate_audit_pack(
            video_path, ad, manifest_path=manifest_path, ledger_path=ledger_path,
            shadow_media=shadow_media, lip_plan=lip_plan,
        )
        details["audit_pack"] = ap_res
        if scene_shards > 1:
            details["scene_shards"] = shard_audit_pack(ad, manifest_path=manifest_path, ledger_path=ledger_path, max_shards=scene_shards)
        tier = "reasoning"
    elif stage == "9":
        if not video_path or not verdict_path:
            return {"stage": stage, "ok": False, "errors": ["stage 9 需提供 --video 与 --verdict"], "warnings": [], "recommended_model_tier": "fast"}
        vc = check_verdict_self(
            verdict_path, video_path=video_path, manifest_path=manifest_path,
            review_key=review_key, signature=signature, require_signed_review=require_signed_review,
            allow_legacy_verdict=allow_legacy_verdict,
        )
        details["verdict_check"] = vc
        errors.extend(vc["errors"])
    else:
        return {"stage": stage, "ok": False, "errors": [f"不支持的 stage: {stage}"], "warnings": [], "recommended_model_tier": "fast"}

    extra_rb: dict = {}
    if stage in ("2", "4") and (advisory_craft or mute_rules or rule_log):
        rb_res = {"stage": stage, "errors": errors, "warnings": warnings}
        try:
            rulebook.apply(rb_res, advisory=advisory_craft, muted=mute_rules, log=rule_log)
        except ValueError as exc:
            return {
                "stage": stage,
                "ok": False,
                "errors": [str(exc)],
                "warnings": [],
                "details": details,
                "recommended_model_tier": tier,
            }
        errors = rb_res["errors"]
        warnings = rb_res["warnings"]
        extra_rb = {
            "advice": rb_res["advice"],
            "rule_hits": rb_res["rule_hits"],
            "muted": rb_res["muted"],
        }

    stage_ok = not errors and (not strict or not warnings)
    if state_file is not None:
        sf_path = pathlib.Path(state_file).expanduser().resolve()
        stage_state.record_stage(
            sf_path,
            stage,
            stage_ok,
            {
                "script": script_path,
                "manifest": manifest_path,
                "verdict": verdict_path,
                "video": video_path,
                "ledger": ledger_path,
            },
            version=VERSION,
        )
        st_info = stage_state.inspect_state(sf_path)
        details["stage_state"] = st_info
        if stage in stage_state.STAGE_ORDER:
            cur_idx = stage_state.STAGE_ORDER.index(stage)
            stale_downstream = [
                s for s in st_info["stale_stages"]
                if s in stage_state.STAGE_ORDER and stage_state.STAGE_ORDER.index(s) > cur_idx
            ]
            if stale_downstream:
                warnings.append(f"[STAGE_STATE] 下游阶段已过期需重跑: {', '.join(stale_downstream)}")

    ok = stage_ok and (not strict or not warnings)

    result = {
        "stage": stage,
        "ok": ok,
        "errors": errors,
        "warnings": warnings,
        "details": details,
        "recommended_model_tier": tier,
    }
    result.update(extra_rb)
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description="shortdrama-producer 统一阶段编排器与缓存工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_probe = sub.add_parser("probe", help="Stage 0 并行环境/代理/Colab/Flow 敏感词探测")
    p_probe.add_argument("--manifest", help="可选：顺带扫描该 manifest 的 Flow 敏感词")
    p_probe.add_argument("--prompts", help="可选：顺带扫描该 prompt 文件的 Flow 敏感词")
    p_probe.add_argument("--timeout", type=int, default=5)
    p_probe.add_argument("--skip-network", action="store_true")
    p_probe.add_argument("--probe-colab", action="store_true")
    p_probe.add_argument("--json", action="store_true")

    p_cs = sub.add_parser("contact-sheet", help="将多张图片拼成带标签总览图")
    p_cs.add_argument("images", nargs="+", help="图片路径列表")
    p_cs.add_argument("--out-dir", required=True)
    p_cs.add_argument("--prefix", default="contact_sheet")
    p_cs.add_argument("--tile-w", type=int, default=560)
    p_cs.add_argument("--cols", type=int, default=4)
    p_cs.add_argument("--per-sheet", type=int, default=16)
    p_cs.add_argument("--json", action="store_true")

    p_kfa = sub.add_parser("keyframe-audit", help="Stage 4.5 出片前关键帧实体一致性盲审包")
    p_kfa.add_argument("manifest", help="production_manifest.json 路径")
    p_kfa.add_argument("--out-dir", required=True)
    p_kfa.add_argument("--tile-w", type=int, default=560)
    p_kfa.add_argument("--cols", type=int, default=4)
    p_kfa.add_argument("--json", action="store_true")

    p_kfv = sub.add_parser("keyframe-verdict-check", help="校验 Stage 4.5 关键帧盲审裁决")
    p_kfv.add_argument("manifest")
    p_kfv.add_argument("verdict")
    p_kfv.add_argument("--json", action="store_true")

    p_sa = sub.add_parser("scene-audit", help="将 Stage 8 audit_pack 切分为并行分场盲审分片")
    p_sa.add_argument("audit_dir")
    p_sa.add_argument("--manifest")
    p_sa.add_argument("--ledger")
    p_sa.add_argument("--max-shards", type=int, default=4)
    p_sa.add_argument("--json", action="store_true")

    p_sm = sub.add_parser("scene-merge", help="合并分场盲审裁决并运行 Stage 9 格式预检")
    p_sm.add_argument("audit_dir")
    p_sm.add_argument("--shards", nargs="+", required=True)
    p_sm.add_argument("--out", required=True)
    p_sm.add_argument("--video")
    p_sm.add_argument("--manifest")
    p_sm.add_argument("--review-key", type=pathlib.Path)
    p_sm.add_argument("--signature", type=pathlib.Path)
    p_sm.add_argument("--require-signed-review", action="store_true")
    p_sm.add_argument("--allow-legacy-verdict", action="store_true")
    p_sm.add_argument("--active-gpu-sessions", type=int)
    p_sm.add_argument("--active-autopilot-jobs", type=int)
    p_sm.add_argument("--json", action="store_true")

    p_vc = sub.add_parser("verdict-check", help="Stage 8->9 交回前自检 audit_verdict.json")
    p_vc.add_argument("verdict")
    p_vc.add_argument("--video")
    p_vc.add_argument("--manifest")
    p_vc.add_argument("--review-key", type=pathlib.Path)
    p_vc.add_argument("--signature", type=pathlib.Path)
    p_vc.add_argument("--require-signed-review", action="store_true")
    p_vc.add_argument("--allow-legacy-verdict", action="store_true")
    p_vc.add_argument("--json", action="store_true")

    p_cache = sub.add_parser("cache", help="内容哈希增量缓存")
    csub = p_cache.add_subparsers(dest="cache_cmd", required=True)
    pc_plan = csub.add_parser("plan")
    pc_plan.add_argument("--cache-dir", required=True)
    pc_plan.add_argument("--manifest", required=True)
    pc_plan.add_argument("--resolution", default="720p")
    pc_put = csub.add_parser("put")
    pc_put.add_argument("--cache-dir", required=True)
    pc_put.add_argument("--key", required=True)
    pc_put.add_argument("--file", required=True)
    pc_put.add_argument("--kind", default="artifact")
    pc_get = csub.add_parser("get")
    pc_get.add_argument("--cache-dir", required=True)
    pc_get.add_argument("--key", required=True)
    pc_st = csub.add_parser("stats")
    pc_st.add_argument("--cache-dir", required=True)

    p_diff = sub.add_parser("diff-plan", help="对比新旧清单生成返修重抽账本（透传 flow_batch diff-plan）")
    p_diff.add_argument("manifest", help="新版 production_manifest.json 路径")
    p_diff.add_argument("--prev", required=True, help="旧版 production_manifest.json 路径")
    p_diff.add_argument("--resolution", default="720p", choices=["360p", "720p", "1080p", "4k"])
    p_diff.add_argument("--json", action="store_true")

    p_state = sub.add_parser("state", help="检查跨阶段输入哈希账本与过期下游阶段")
    p_state.add_argument("--state-file", type=pathlib.Path, required=True)
    p_state.add_argument("--json", action="store_true")

    p_run = sub.add_parser("run", help="聚合执行单阶段全部确定性检查")
    p_run.add_argument("--stage", required=True, choices=["0", "2", "4", "4.5", "8", "9"])
    p_run.add_argument("--manifest")
    p_run.add_argument("--script")
    p_run.add_argument("--review")
    p_run.add_argument("--video")
    p_run.add_argument("--verdict")
    p_run.add_argument("--ledger")
    p_run.add_argument("--out-dir")
    p_run.add_argument("--mode", default="drama", choices=["generic", "drama", "microdrama"])
    p_run.add_argument("--skip-network", action="store_true")
    p_run.add_argument("--skip-file-check", action="store_true")
    p_run.add_argument("--render-animatic", action="store_true")
    p_run.add_argument("--scene-shards", type=int, default=0)
    p_run.add_argument("--probe-colab", action="store_true")
    p_run.add_argument("--require-signed-review", action="store_true")
    p_run.add_argument("--allow-legacy-verdict", action="store_true")
    p_run.add_argument("--review-key", type=pathlib.Path)
    p_run.add_argument("--signature", type=pathlib.Path)
    p_run.add_argument("--shadow-media", action="store_true")
    p_run.add_argument("--realistic-lips", type=pathlib.Path)
    p_run.add_argument("--reject-flat-keyframes", action="store_true")
    p_run.add_argument("--advisory-craft", action="store_true", help="按登记表将经验检查降为警告或建议")
    p_run.add_argument("--mute-rule", action="append", default=[], help="仅用于经验规则对照实验")
    p_run.add_argument("--rule-log", type=pathlib.Path, help="追加规则命中记录，不含剧本正文")
    p_run.add_argument("--state-file", type=pathlib.Path, help="跨阶段输入哈希账本 JSON 路径")
    p_run.add_argument("--strict", action="store_true")
    p_run.add_argument("--json", action="store_true")

    args = ap.parse_args()

    def _emit(obj: dict, ok: bool = True) -> int:
        print(json.dumps(obj, ensure_ascii=False, indent=2))
        return 0 if ok else 1

    if args.cmd == "probe":
        res = run_probe(
            timeout_s=args.timeout,
            skip_network=args.skip_network,
            probe_colab=args.probe_colab,
            manifest_path=pathlib.Path(args.manifest).expanduser().resolve() if args.manifest else None,
            prompts_path=pathlib.Path(args.prompts).expanduser().resolve() if args.prompts else None,
        )
        return _emit(res, ok=True)

    if args.cmd == "contact-sheet":
        tiles = [(pathlib.Path(p).stem, pathlib.Path(p).expanduser().resolve()) for p in args.images]
        sheets = build_contact_sheets(
            tiles, pathlib.Path(args.out_dir).expanduser().resolve(),
            prefix=args.prefix, tile_w=args.tile_w, cols=args.cols, max_tiles_per_sheet=args.per_sheet,
        )
        return _emit({"sheets": sheets, "count": len(sheets)}, ok=bool(sheets))

    if args.cmd == "keyframe-audit":
        res = generate_keyframe_audit_pack(
            pathlib.Path(args.manifest).expanduser().resolve(),
            pathlib.Path(args.out_dir).expanduser().resolve(),
            tile_w=args.tile_w, cols=args.cols,
        )
        return _emit(res, ok=not res["missing_keyframes"] and not res["calendar_errors"])

    if args.cmd == "keyframe-verdict-check":
        res = check_keyframe_verdict(
            pathlib.Path(args.manifest).expanduser().resolve(),
            pathlib.Path(args.verdict).expanduser().resolve(),
        )
        return _emit(res, ok=res["ok"])

    if args.cmd == "scene-audit":
        res = shard_audit_pack(
            pathlib.Path(args.audit_dir).expanduser().resolve(),
            manifest_path=pathlib.Path(args.manifest).expanduser().resolve() if args.manifest else None,
            ledger_path=pathlib.Path(args.ledger).expanduser().resolve() if args.ledger else None,
            max_shards=args.max_shards,
        )
        return _emit(res, ok=True)

    if args.cmd == "scene-merge":
        if (args.active_gpu_sessions is None) != (args.active_autopilot_jobs is None):
            ap.error("请同时提供 --active-gpu-sessions 与 --active-autopilot-jobs")
        teardown = (
            {
                "active_gpu_sessions": args.active_gpu_sessions,
                "active_autopilot_jobs": args.active_autopilot_jobs,
            }
            if args.active_gpu_sessions is not None and args.active_autopilot_jobs is not None
            else None
        )
        res = merge_scene_verdicts(
            [pathlib.Path(p).expanduser().resolve() for p in args.shards],
            pathlib.Path(args.audit_dir).expanduser().resolve(),
            pathlib.Path(args.out).expanduser().resolve(),
            video_path=pathlib.Path(args.video).expanduser().resolve() if args.video else None,
            manifest_path=pathlib.Path(args.manifest).expanduser().resolve() if args.manifest else None,
            teardown=teardown,
            review_key=args.review_key,
            signature=args.signature,
            require_signed_review=args.require_signed_review,
            allow_legacy_verdict=args.allow_legacy_verdict,
        )
        return _emit(res, ok=res["check"]["ok"])

    if args.cmd == "verdict-check":
        res = check_verdict_self(
            pathlib.Path(args.verdict).expanduser().resolve(),
            video_path=pathlib.Path(args.video).expanduser().resolve() if args.video else None,
            manifest_path=pathlib.Path(args.manifest).expanduser().resolve() if args.manifest else None,
            review_key=args.review_key,
            signature=args.signature,
            require_signed_review=args.require_signed_review,
            allow_legacy_verdict=args.allow_legacy_verdict,
        )
        return _emit(res, ok=res["ok"])

    if args.cmd == "cache":
        cdir = pathlib.Path(args.cache_dir).expanduser().resolve()
        if args.cache_cmd == "plan":
            return _emit(cache_plan_manifest(cdir, pathlib.Path(args.manifest).expanduser().resolve(), resolution=args.resolution))
        if args.cache_cmd == "put":
            return _emit(cache_put(cdir, args.key, pathlib.Path(args.file).expanduser().resolve(), kind=args.kind))
        if args.cache_cmd == "get":
            ent = cache_get(cdir, args.key)
            return _emit({"hit": ent is not None, "entry": ent}, ok=ent is not None)
        entries = (_read_cache(cdir).get("entries") or {})
        total_bytes = sum(int(e.get("size_bytes") or 0) for e in entries.values() if isinstance(e, dict))
        return _emit({"cache_dir": str(cdir), "entries": len(entries), "total_bytes": total_bytes})

    if args.cmd == "diff-plan":
        new_p = pathlib.Path(args.manifest).expanduser().resolve()
        prev_p = pathlib.Path(args.prev).expanduser().resolve()
        res = flow_batch.diff_batch_plan(
            json.loads(prev_p.read_text(encoding="utf-8")),
            json.loads(new_p.read_text(encoding="utf-8")),
            new_p.parent,
            prev_dir=prev_p.parent,
            resolution=args.resolution,
        )
        return _emit(res, ok=True)

    if args.cmd == "state":
        res = stage_state.inspect_state(args.state_file.expanduser().resolve())
        return _emit(res, ok=not res["stale_stages"])

    res = run_stage(
        args.stage,
        manifest_path=pathlib.Path(args.manifest).expanduser().resolve() if args.manifest else None,
        script_path=pathlib.Path(args.script).expanduser().resolve() if args.script else None,
        review_path=pathlib.Path(args.review).expanduser().resolve() if args.review else None,
        video_path=pathlib.Path(args.video).expanduser().resolve() if args.video else None,
        verdict_path=pathlib.Path(args.verdict).expanduser().resolve() if args.verdict else None,
        ledger_path=pathlib.Path(args.ledger).expanduser().resolve() if args.ledger else None,
        out_dir=pathlib.Path(args.out_dir).expanduser().resolve() if args.out_dir else None,
        mode=args.mode,
        skip_network=args.skip_network,
        skip_file_check=args.skip_file_check,
        render_animatic=args.render_animatic,
        scene_shards=args.scene_shards, shadow_media=args.shadow_media,
        require_signed_review=args.require_signed_review, review_key=args.review_key,
        signature=args.signature, allow_legacy_verdict=args.allow_legacy_verdict,
        lip_plan=args.realistic_lips, reject_flat_keyframes=args.reject_flat_keyframes,
        advisory_craft=args.advisory_craft,
        mute_rules=tuple(args.mute_rule),
        rule_log=args.rule_log,
        state_file=args.state_file,
        probe_colab=args.probe_colab,
        strict=args.strict,
    )
    return _emit(res, ok=res["ok"])


if __name__ == "__main__":
    sys.exit(main())
