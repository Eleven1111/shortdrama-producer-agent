#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v5.5 吞吐量与前置拦截升级回归测试（离线零扣费 + 真实 FFmpeg 并发/硬件编码等价性验证）。"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import pathlib
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import animatic  # noqa: E402
import audit_evidence  # noqa: E402
import audit_pack  # noqa: E402
import flow_batch  # noqa: E402
import pipeline  # noqa: E402

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
HAS_PIL = importlib.util.find_spec("PIL") is not None


def _make_png(path: pathlib.Path, color: tuple[int, int, int] = (40, 80, 120), size: tuple[int, int] = (320, 180)) -> None:
    from PIL import Image  # type: ignore

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)


def _make_clip_from_color(path: pathlib.Path, color_hex: str = "0x285078", dur_s: float = 2.0, size: str = "320x180") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"color=c={color_hex}:s={size}:r=24:d={dur_s}",
            "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={dur_s}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "24",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", str(path),
        ],
        check=True,
    )


def test_flow_safety_lint_catches_real_triggers_and_passes_neutral() -> None:
    bad = "# shot 1 / 2\nA clerk says: 他把资金和密钥全扫走了。\nNo blood. No gore.\nPiercing crimson glow.\n"
    tmp_findings = flow_batch.scan_safety_words(bad, shot_id="shot_01")
    terms = {f["term"].lower() for f in tmp_findings}
    assert {"资金", "密钥", "扫走"}.issubset(terms)
    assert any(f["severity"] == "ERROR" and f["category"] == "negation_gore_trap" for f in tmp_findings)
    assert any(f["category"] == "timeout_intensity" for f in tmp_findings)

    clean = "Single continuous shot, no scene cuts. A calm clerk places a sealed envelope on a matte desk. Subtle minor harmonic."
    assert flow_batch.scan_safety_words(clean, shot_id="shot_02") == []


def test_batch_plan_single_wave_and_cache_skip(tmp_path: pathlib.Path) -> None:
    kf1 = tmp_path / "kf1.png"
    kf2 = tmp_path / "kf2.png"
    kf1.write_bytes(b"frame1")
    kf2.write_bytes(b"frame2")
    manifest = {
        "meta": {"aspect_ratio": "16:9", "backend": "flow"},
        "shots": [
            {"id": "shot_01", "duration": 5, "start_frame": "kf1.png", "prompt": "Calm desk."},
            {"id": "shot_02", "duration": 6, "start_frame": "kf2.png", "prompt": "No blood on the wall."},
        ],
    }
    cache_dir = tmp_path / "cache"
    k1 = flow_batch.shot_cache_key(manifest["shots"][0], tmp_path, resolution="720p", meta=manifest["meta"])
    cached_clip = tmp_path / "shot_01_cached.mp4"
    cached_clip.write_bytes(b"fake-video-1")
    pipeline.cache_put(cache_dir, k1, cached_clip, kind="clips")

    idx = flow_batch._load_cache_index(cache_dir)
    plan = flow_batch.build_batch_plan(manifest, tmp_path, resolution="720p", cache_index=idx)
    assert plan["total_shots"] == 2
    assert plan["cache_hits"] == 1
    assert plan["blocked"] == 1
    assert plan["to_submit"] == 0
    assert plan["jobs"][0]["cache_status"] == "HIT"
    assert plan["jobs"][0]["submit"] is False
    assert plan["jobs"][1]["safety_status"] == "BLOCKED"
    assert plan["jobs"][1]["submit"] is False

    # Mutating shot_01 prompt must invalidate cache key (negative control)
    manifest["shots"][0]["prompt"] = "Calm desk, camera tilts up."
    k1_new = flow_batch.shot_cache_key(manifest["shots"][0], tmp_path, resolution="720p", meta=manifest["meta"])
    assert k1_new != k1


@pytest.mark.skipif(not (HAS_FFMPEG and HAS_PIL), reason="requires ffmpeg and Pillow")
def test_flow_batch_verify_rmse_pass_and_mismatch(tmp_path: pathlib.Path) -> None:
    _make_png(tmp_path / "kf_match.png", (40, 80, 120))
    _make_png(tmp_path / "kf_wrong.png", (220, 30, 30))
    _make_clip_from_color(tmp_path / "clips" / "shot_01.mp4", "0x285078", dur_s=2.0, size="320x180")
    _make_clip_from_color(tmp_path / "clips" / "shot_02.mp4", "0x285078", dur_s=2.0, size="320x180")

    manifest = {
        "meta": {"aspect_ratio": "16:9"},
        "shots": [
            {"id": "shot_01", "duration": 2.0, "start_frame": "kf_match.png"},
            {"id": "shot_02", "duration": 2.0, "start_frame": "kf_wrong.png"},
        ],
    }
    res = flow_batch.verify_clips(
        manifest, tmp_path, clips_dir=tmp_path / "clips", expected_fps=24.0, rmse_max=12.0, workers=2,
    )
    assert res["total"] == 2
    assert res["passed"] == 1
    assert res["failed"] == 1
    assert res["exceptions"][0]["id"] == "shot_02"
    assert any("首帧未对齐" in msg for msg in res["exceptions"][0]["issues"])
    r1 = next(r for r in res["results"] if r["id"] == "shot_01")
    assert r1["first_frame_rmse"] < 10.0


@pytest.mark.skipif(not HAS_PIL, reason="requires Pillow")
def test_keyframe_audit_nested_assets_and_verdict_gate(tmp_path: pathlib.Path) -> None:
    _make_png(tmp_path / "lookdev" / "char_a.png", (90, 90, 90))
    _make_png(tmp_path / "keyframes" / "kf_01.png", (30, 60, 90))
    _make_png(tmp_path / "keyframes" / "kf_02.png", (60, 30, 90))
    manifest = {
        "meta": {"aspect_ratio": "16:9", "backend": "flow"},
        "assets": {"hero": "lookdev/char_a.png", "characters": {"老周": "lookdev/char_a.png"}},
        "timeline_anchors": [
            {"id": "a1", "label": "十月二十九日", "iso_date": "2026-10-29", "base_anchor": True},
        ],
        "shots": [
            {"id": "shot_01", "scene": 1, "duration": 5, "start_frame": "keyframes/kf_01.png", "refs": ["老周"], "prompt": "Calm room."},
            {"id": "shot_02", "scene": 2, "duration": 5, "start_frame": "keyframes/kf_02.png", "refs": ["老周"], "prompt": "Night desk."},
        ],
    }
    mp = tmp_path / "production_manifest.json"
    mp.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    pack = pipeline.generate_keyframe_audit_pack(mp, tmp_path / "kf_audit")
    assert pack["found_keyframes"] == 2
    assert not pack["missing_keyframes"]
    assert pack["overview_sheets"] and pathlib.Path(pack["overview_sheets"][0]).is_file()
    assert pack["entity_sheets"] and pathlib.Path(pack["entity_sheets"][0]).is_file()

    # Pending template must block rendering
    tpl_path = tmp_path / "kf_audit" / "keyframe_audit_verdict_template.json"
    chk_pending = pipeline.check_keyframe_verdict(mp, tpl_path)
    assert chk_pending["ok"] is False

    # Passing verdict unlocks rendering
    v = json.loads(tpl_path.read_text(encoding="utf-8"))
    v.update(independent_auditor=True, verdict="PASS", video_render_blocked=False, critical_count=0)
    v["checks"] = {k: "checked all keyframes cleanly" for k in v["checks"]}
    vp = tmp_path / "kf_audit" / "keyframe_audit_verdict.json"
    vp.write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")
    assert pipeline.check_keyframe_verdict(mp, vp)["ok"] is True

    # Mutating a keyframe invalidates digest (negative control)
    _make_png(tmp_path / "keyframes" / "kf_01.png", (10, 200, 10))
    assert pipeline.check_keyframe_verdict(mp, vp)["ok"] is False


def test_scene_shard_merge_and_verdict_self_check(tmp_path: pathlib.Path) -> None:
    audit_dir = tmp_path / "audit_pack"
    audit_dir.mkdir()
    video = tmp_path / "final.mp4"
    video.write_bytes(b"video-bytes")
    sha = hashlib.sha256(video.read_bytes()).hexdigest()
    manifest = {
        "audit_policy": "evidence-v1",
        "shots": [
            {"id": "s1", "scene": "A", "duration": 4},
            {"id": "s2", "scene": "A", "duration": 4},
            {"id": "s3", "scene": "B", "duration": 4},
            {"id": "s4", "scene": "B", "duration": 4},
        ],
    }
    mp = tmp_path / "m.json"
    mp.write_text(json.dumps(manifest), encoding="utf-8")
    segs = [
        {"index": i, "id": f"s{i+1}", "start_s": i * 4.0, "end_s": (i + 1) * 4.0, "duration_s": 4.0}
        for i in range(4)
    ]
    ledger = {"video_sha256": sha, "segments": segs}
    lp = tmp_path / "ledger.json"
    lp.write_text(json.dumps(ledger), encoding="utf-8")

    probes = {
        "video_sha256": sha,
        "manifest_hash": audit_evidence.manifest_hash(manifest),
        "ledger_verified": True,
        "media": {"duration_s": 16.0},
        "auto_flags": [],
        "cut_review": {
            "native_audio": [{"index": 0, "start_s": 0.0, "duration_s": 4.0}, {"index": 2, "start_s": 8.0, "duration_s": 4.0}],
            "state_checks": [],
        },
    }
    (audit_dir / "physical_probes.json").write_text(json.dumps(probes), encoding="utf-8")

    idx = pipeline.shard_audit_pack(audit_dir, manifest_path=mp, ledger_path=lp, max_shards=4)
    assert idx["shard_count"] == 2
    s1_p = pathlib.Path(idx["shards"][0]["dir"]) / "verdict_template.json"
    s2_p = pathlib.Path(idx["shards"][1]["dir"]) / "verdict_template.json"
    v1 = json.loads(s1_p.read_text(encoding="utf-8"))
    v2 = json.loads(s2_p.read_text(encoding="utf-8"))
    assert "native_0" in v1["evidence"] and "native_2" in v2["evidence"]

    # Missing MM:SS must fail verdict-check
    v1.update(independent_auditor=True, verdict="PASS")
    v1["evidence"] = {k: f"reviewed {k} without timestamp" for k in v1["evidence"]}
    v2.update(independent_auditor=True, verdict="PASS")
    v2["evidence"] = {k: f"00:09 reviewed {k} audio clean" for k in v2["evidence"]}
    s1_out = tmp_path / "s1_verdict.json"
    s2_out = tmp_path / "s2_verdict.json"
    s1_out.write_text(json.dumps(v1), encoding="utf-8")
    s2_out.write_text(json.dumps(v2), encoding="utf-8")

    bad_merge = pipeline.merge_scene_verdicts(
        [s1_out, s2_out], audit_dir, tmp_path / "audit_pack" / "audit_verdict.json",
        manifest_path=mp,
    )
    assert bad_merge["check"]["ok"] is False
    assert any("MM:SS" in e for e in bad_merge["check"]["errors"])

    # Fixing timestamps makes self-check pass
    v1["evidence"] = {k: f"00:01 reviewed {k} verified cleanly" for k in v1["evidence"]}
    s1_out.write_text(json.dumps(v1), encoding="utf-8")
    good_merge = pipeline.merge_scene_verdicts(
        [s1_out, s2_out], audit_dir, tmp_path / "audit_pack" / "audit_verdict.json",
        manifest_path=mp,
    )
    assert good_merge["check"]["ok"] is True


def test_probe_offline_and_stage_run_aggregation(tmp_path: pathlib.Path) -> None:
    manifest = {
        "meta": {"aspect_ratio": "16:9", "backend": "flow"},
        "shots": [
            {"id": "shot_01", "duration": 4, "prompt": "Single continuous shot. 16:9. 他说资金被密钥扫走了"},
        ],
    }
    mp = tmp_path / "manifest.json"
    mp.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    pr = pipeline.run_probe(skip_network=True, manifest_path=mp)
    assert pr["tools"]["python3"] is True
    assert pr["recommended_model_tier"] == "fast"
    assert len(pr["flow_safety"]["warnings"]) >= 1

    st4 = pipeline.run_stage("4", manifest_path=mp, skip_file_check=True)
    assert st4["ok"] is True
    assert st4["details"]["flow_safety"]["warnings"] >= 1


def test_cache_roundtrip_and_integrity(tmp_path: pathlib.Path) -> None:
    cdir = tmp_path / "sd_cache"
    art = tmp_path / "line_01.wav"
    art.write_bytes(b"RIFF-fake-wav")
    key = pipeline.cache_key_for_item("tts", {"text": "你好", "voice_id": "v1"})
    pipeline.cache_put(cdir, key, art, kind="tts")
    hit = pipeline.cache_get(cdir, key)
    assert hit is not None and pathlib.Path(hit["output_path"]).read_bytes() == b"RIFF-fake-wav"

    # Corrupt cached artifact -> cache_get must return None (negative control)
    pathlib.Path(hit["output_path"]).write_bytes(b"CORRUPT")
    assert pipeline.cache_get(cdir, key) is None


@pytest.mark.skipif(not (HAS_FFMPEG and HAS_PIL), reason="requires ffmpeg and Pillow")
def test_audit_pack_parallel_matches_sequential(tmp_path: pathlib.Path) -> None:
    film = tmp_path / "sample.mp4"
    _make_clip_from_color(film, "0x182430", dur_s=4.0, size="320x180")
    r_seq = audit_pack.generate_audit_pack(film, tmp_path / "pack_seq", workers=1)
    r_par = audit_pack.generate_audit_pack(film, tmp_path / "pack_par", workers=4)
    p_seq = json.loads((tmp_path / "pack_seq" / "physical_probes.json").read_text(encoding="utf-8"))
    p_par = json.loads((tmp_path / "pack_par" / "physical_probes.json").read_text(encoding="utf-8"))
    assert p_seq["video_sha256"] == p_par["video_sha256"]
    assert p_seq["media"] == p_par["media"]
    assert p_seq["loudness"] == p_par["loudness"]
    assert p_seq["cut_pairs_count"] == p_par["cut_pairs_count"]
    assert len(r_seq["matrices"]) == len(r_par["matrices"])


@pytest.mark.skipif(not HAS_FFMPEG, reason="requires ffmpeg")
def test_animatic_parallel_and_encoder_selection(tmp_path: pathlib.Path) -> None:
    manifest = {
        "title": "PerfAnimatic",
        "fps": 24,
        "meta": {"aspect_ratio": "16:9"},
        "shots": [
            {"id": f"shot_{i:02d}", "duration": 1.0, "body": f"Beat {i}"}
            for i in range(1, 5)
        ],
    }
    mp = tmp_path / "manifest.json"
    mp.write_text(json.dumps(manifest), encoding="utf-8")

    r_sw = animatic.render_animatic(mp, tmp_path / "sw.mp4", width=320, height=180, encoder="libx264", workers=1)
    r_auto = animatic.render_animatic(mp, tmp_path / "auto.mp4", width=320, height=180, encoder="auto", workers=4)
    assert r_sw["encoder"] == "libx264"
    assert pathlib.Path(r_sw["out"]).is_file()
    assert pathlib.Path(r_auto["out"]).is_file()
    assert r_auto["plan"]["total_duration_s"] == r_sw["plan"]["total_duration_s"] == 4.0
