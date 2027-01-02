#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v5.0 离线核心回归与带负控变异测试（100% 合成脱敏夹具，零隐私/零本机路径）。"""
from __future__ import annotations

import hashlib
import json
import math
import pathlib
import shutil
import struct
import subprocess
import sys
import wave

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import animatic  # noqa: E402
import assemble  # noqa: E402
import audit_pack  # noqa: E402
import compile_manifest  # noqa: E402
import edit_check  # noqa: E402
import preflight  # noqa: E402
import script_lint  # noqa: E402


def _write_sine_wav(path: pathlib.Path, dur_s: float = 0.8, freq: float = 330.0, sr: int = 48000, amp: float = 0.25) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(sr * dur_s)
    frames = bytearray()
    for i in range(n):
        val = int(32767 * amp * math.sin(2.0 * math.pi * freq * i / sr))
        frames.extend(struct.pack("<hh", val, val))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))


def _write_solid_mp4(path: pathlib.Path, *, color: str = "navy", dur_s: float = 2.0, w: int = 320, h: int = 180) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"color=c={color}:s={w}x{h}:d={dur_s}:r=24",
            "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={dur_s}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path),
        ],
        check=True,
    )


def _write_dummy_png(path: pathlib.Path, color: tuple[int, int, int] = (40, 80, 120)) -> None:
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (320, 180), color).save(path)


# ---------------------------------------------------------------------------
# 1. script_lint Markdown formats + narration ratio mutation
# ---------------------------------------------------------------------------
def test_script_lint_parses_markdown_bullets_bold_and_tables():
    md_script = """## 第一场 · 雨夜站台
- **阿强（压低声音）**：“钥匙不在我这儿。”
> **阿梅**：「那你刚才藏进大衣口袋的是什么？」

| id | 角色 | 时间窗 | 台词 |
|---|---|---|---|
| l03 | **阿强** | 0.2-1.8 | “不过是一张旧车票。” |
"""
    res = script_lint.lint_script(md_script, mode="drama")
    assert res["errors"] == []
    assert res["metrics"]["dialogue_lines"] == 3
    assert res["metrics"]["dialogue_cjk_chars"] > 20


def test_script_lint_narration_ratio_mutation_and_noop():
    heavy_vo = """旁白：三年前的这场事故彻底改变了这座城市的地下秩序，几乎所有见证者都在随后几个月相继失踪或保持沉默。
旁白：直到这份加密账本在凌晨两点重新浮出水面，所有人才意识到当年的调查从未真正结束。
阿强：“门没锁。”
"""
    red = script_lint.lint_script(heavy_vo, mode="drama")
    assert any("旁白/画外音占比过高" in e for e in red["errors"])

    balanced = """旁白（VO）：三年前的暴雨夜，那串钥匙从码头消失了。
阿强：“你把账本放进保险柜了？”
阿梅：“没有。我把它寄给了当年负责值班的老队长。”
阿强：“他早就退休搬走三年了，你怎么找到他的？”
"""
    green = script_lint.lint_script(balanced, mode="drama")
    assert green["errors"] == []


# ---------------------------------------------------------------------------
# 2. edit_check ASL deadlock & push_ratio hard-block mutations
# ---------------------------------------------------------------------------
def test_edit_check_hard_blocks_long_flat_asl_and_excess_push():
    bad_shots = """# shot 1 / 4 | 场 1 | 衔接: —
# edit: {"scale": "MS", "camera": "push"}
Duration: 12s. Aspect ratio: 9:16.

# shot 2 / 4 | 场 1 | 衔接: 延续 from shot 1
# edit: {"scale": "CU", "camera": "push"}
Duration: 12s. Aspect ratio: 9:16.

# shot 3 / 4 | 场 1 | 衔接: 延续 from shot 2
# edit: {"scale": "WS", "camera": "static"}
Duration: 12s. Aspect ratio: 9:16.

# shot 4 / 4 | 场 1 | 衔接: 延续 from shot 3
# edit: {"scale": "MCU", "camera": "pull"}
Duration: 12s. Aspect ratio: 9:16.
"""
    res = edit_check.check_editorial(edit_check.parse_editorial_shots(bad_shots))
    errs = "\n".join(res["errors"])
    assert "ASL 节奏死水硬阻断" in errs
    assert "全片推镜占比过高硬阻断" in errs

    varied_shots = """# shot 1 / 4 | 场 1 | 衔接: —
# edit: {"scale": "WS", "camera": "static"}
Duration: 6s. Aspect ratio: 9:16.

# shot 2 / 4 | 场 1 | 衔接: 延续 from shot 1
# edit: {"scale": "CU", "camera": "multi_cut"}
Duration: 3s. Aspect ratio: 9:16.

# shot 3 / 4 | 场 1 | 衔接: 延续 from shot 2
# edit: {"scale": "MS", "camera": "rack_focus"}
Duration: 5s. Aspect ratio: 9:16.

# shot 4 / 4 | 场 1 | 衔接: 延续 from shot 3
# edit: {"scale": "ECU", "camera": "push"}
Duration: 2s. Aspect ratio: 9:16.
"""
    res_ok = edit_check.check_editorial(edit_check.parse_editorial_shots(varied_shots))
    assert res_ok["errors"] == []


# ---------------------------------------------------------------------------
# 3. compile_manifest sidecar + preflight 3-stage checks + mutations
# ---------------------------------------------------------------------------
def _clean_manifest_dict(tmp_path: pathlib.Path) -> tuple[pathlib.Path, dict]:
    _write_dummy_png(tmp_path / "assets" / "hero_v2.png")
    _write_sine_wav(tmp_path / "audio" / "score.wav", dur_s=3.0)
    m = {
        "schema_version": "5.0",
        "title": "Synth Test Film",
        "fps": 24,
        "meta": {"aspect_ratio": "16:9", "medium": "drama", "backend": "flow", "version_tag": "v2"},
        "cast": {
            "ALICE": {"voice_id": "v_alice", "pitch": 0, "emotion": "calm"},
            "BOB": {"voice_id": "v_bob", "pitch": 0, "emotion": "neutral"},
        },
        "assets": {
            "char_hero_v2": {"kind": "char", "path": "assets/hero_v2.png"},
        },
        "timeline_anchors": [
            {"id": "base", "label": "2025-10-29", "iso_date": "2025-10-29", "base_anchor": True},
            {"id": "flashback", "label": "四个月前 · 六月", "iso_date": "2025-06-12", "rel_months": -4},
        ],
        "audio_spotting": {"score_source": "flowmusic", "score_file": "audio/score.wav", "bed_db": -20.0},
        "shots": [
            {
                "id": "shot_01",
                "duration": 6,
                "aspect_ratio": "16:9",
                "camera": "static",
                "refs": ["char_hero_v2"],
                "dialogue": [{"id": "d1", "character": "ALICE", "text": "门开了。", "t0": 0.2, "t1": 1.8, "speed": 1.0}],
                "post": {"badge_overlay": False},
            },
            {
                "id": "shot_02",
                "duration": 4,
                "aspect_ratio": "16:9",
                "camera": "pull",
                "refs": ["char_hero_v2"],
                "dialogue": [{"id": "d2", "character": "BOB", "text": "谁在外面？", "t0": 0.3, "t1": 2.0, "speed": 1.0}],
                "post": {"badge_overlay": False},
            },
            {
                "id": "shot_03",
                "duration": 8,
                "aspect_ratio": "16:9",
                "camera": "rack_focus",
                "refs": ["char_hero_v2"],
                "dialogue": [],
                "post": {"badge_overlay": False},
            },
            {
                "id": "shot_04",
                "duration": 5,
                "aspect_ratio": "16:9",
                "camera": "push",
                "refs": ["char_hero_v2"],
                "dialogue": [],
                "post": {"badge_overlay": False},
            },
        ],
    }
    mp = tmp_path / "production_manifest.json"
    mp.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
    return mp, m


def test_compile_manifest_sidecar_emits_v5_fields(tmp_path: pathlib.Path):
    shots_md = """# shot 1 / 1 | 场 1 | 衔接: —
# edit: {"scale": "MS", "camera": "static", "refs": "char_hero_v2"}
Duration: 5 seconds. Aspect ratio: 16:9. Static corridor frame.
"""
    sidecar = {"meta": {"aspect_ratio": "16:9", "medium": "drama", "backend": "flow"}, "cast": {"HERO": {"voice_id": "v1", "pitch": 0}}}
    out_dir = tmp_path / "dist"
    manifest = compile_manifest.compile_bundle(shots_md, out_dir, title="Sidecar Test", sidecar=sidecar)
    assert manifest["schema_version"] == "5.0"
    assert manifest["cast"]["HERO"]["voice_id"] == "v1"
    assert manifest["shots"][0]["refs"] == ["char_hero_v2"]
    assert manifest["shots"][0]["camera"] == "static"


def test_preflight_script_blocks_prompt_leakage_and_empty_dialogue():
    leaked = "Duration: 6 seconds. Aspect ratio: 16:9.\n<<<hero_v1>>> stands.\n甲：“你好。”\n"
    res = preflight.check_script_stage(leaked, mode="drama")
    assert any("Prompt" in e or "锚点" in e or "规格头" in e for e in res["errors"])

    clean = "内景 · 走廊 · 夜\n△ 甲推开虚掩的房门。\n甲：“你还没睡？”\n乙：“在等这通电话。”\n"
    res_ok = preflight.check_script_stage(clean, mode="drama")
    assert res_ok["errors"] == []


def test_preflight_prerender_green_and_per_rule_mutations(tmp_path: pathlib.Path):
    mp, base = _clean_manifest_dict(tmp_path)
    ok = preflight.check_prerender_stage(base, mp.parent)
    assert ok["errors"] == []

    # Mutation 1: calendar arithmetic contradiction (10 - 4 = 6 != 5)
    m_cal = json.loads(json.dumps(base))
    m_cal["timeline_anchors"][1]["label"] = "四个月前 · 五月"
    assert any("日历算术矛盾" in e for e in preflight.check_prerender_stage(m_cal, mp.parent)["errors"])

    # Mutation 2: corner badge in drama
    m_badge = json.loads(json.dumps(base))
    m_badge["shots"][0]["post"]["badge_overlay"] = True
    assert any("角标" in e for e in preflight.check_prerender_stage(m_badge, mp.parent)["errors"])

    # Mutation 3: shared voice_id across cast
    m_voice = json.loads(json.dumps(base))
    m_voice["cast"]["BOB"]["voice_id"] = "v_alice"
    assert any("一角一音色" in e for e in preflight.check_prerender_stage(m_voice, mp.parent)["errors"])

    # Mutation 4: v1/ cross-version contamination
    _write_dummy_png(tmp_path / "v1" / "old.png")
    m_ver = json.loads(json.dumps(base))
    m_ver["assets"]["old_char"] = {"kind": "char", "path": "v1/old.png"}
    m_ver["shots"][0]["refs"].append("old_char")
    assert any("跨版本" in e for e in preflight.check_prerender_stage(m_ver, mp.parent)["errors"])

    # Mutation 5: synthetic sine BGM
    m_sine = json.loads(json.dumps(base))
    m_sine["audio_spotting"]["score_source"] = "python_sine_440hz"
    assert any("正弦波" in e for e in preflight.check_prerender_stage(m_sine, mp.parent)["errors"])


# ---------------------------------------------------------------------------
# 4. End-to-end offline synthetic pipeline: animatic + assemble + audit_pack + deliver
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="requires ffmpeg/ffprobe")
def test_synthetic_animatic_assemble_audit_and_deliver_pipeline(tmp_path: pathlib.Path):
    mp, m = _clean_manifest_dict(tmp_path)
    # Prepare 4 synthetic 2-second mp4 clips and 2 wavs so full pipeline runs locally
    _write_sine_wav(tmp_path / "audio" / "d1.wav", dur_s=0.9, freq=300.0)
    _write_sine_wav(tmp_path / "audio" / "d2.wav", dur_s=0.9, freq=500.0)
    _write_sine_wav(tmp_path / "audio" / "score.wav", dur_s=2.5, freq=180.0, amp=0.1)
    colors = ["royalblue", "darkgreen", "maroon", "purple"]
    for idx, sh in enumerate(m["shots"]):
        sh["duration"] = 2.0
        sh["start_frame"] = "assets/hero_v2.png"
        vrel = f"videos/{sh['id']}.mp4"
        sh["video_file"] = vrel
        _write_solid_mp4(tmp_path / vrel, color=colors[idx], dur_s=2.0)
    m["shots"][0]["dialogue"][0]["wav"] = "audio/d1.wav"
    m["shots"][1]["dialogue"][0]["wav"] = "audio/d2.wav"
    m["cards"] = [{"id": "card_open", "kind": "breath", "text": "四个月前 · 六月", "duration_s": 1.0, "fade_s": 0.2}]
    m["timeline"] = [
        {"kind": "card", "id": "card_open"},
        {"kind": "shot", "id": "shot_01"},
        {"kind": "shot", "id": "shot_02"},
        {"kind": "shot", "id": "shot_03"},
        {"kind": "shot", "id": "shot_04"},
    ]
    mp.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")

    # Animatic dry-run & real build
    an_dry = animatic.render_animatic(mp, tmp_path / "animatic.mp4", dry_run=True)
    assert an_dry["status"] == "dry_run"
    an_real = animatic.render_animatic(mp, tmp_path / "animatic.mp4", width=320, height=180)
    assert (tmp_path / "animatic.mp4").is_file()
    assert (tmp_path / "animatic_timeline.json").is_file()
    assert an_real["plan"]["total_duration_s"] == pytest.approx(9.0, abs=0.2)

    # Assemble real master
    final_mp4 = tmp_path / "final.mp4"
    res_asm = assemble.assemble_film(mp, final_mp4, width=320, height=180, preset="ultrafast")
    assert res_asm["status"] == "ok"
    ledger_p = pathlib.Path(res_asm["ledger"])
    assert ledger_p.is_file()
    assert res_asm["output_probe"]["has_audio"] is True

    # Negative control: missing wav must fail loudly
    m_missing = json.loads(json.dumps(m))
    m_missing["shots"][0]["dialogue"][0]["wav"] = "audio/does_not_exist.wav"
    mp_bad = tmp_path / "bad_manifest.json"
    mp_bad.write_text(json.dumps(m_missing), encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        assemble.assemble_film(mp_bad, tmp_path / "bad_final.mp4", width=320, height=180)

    # Audit pack on clean synthetic master
    apack = audit_pack.generate_audit_pack(final_mp4, tmp_path / "audit_clean", manifest_path=mp, ledger_path=ledger_p)
    assert (tmp_path / "audit_clean" / "physical_probes.json").is_file()
    assert (tmp_path / "audit_clean" / "qa_all_shots_hd.png").is_file()
    assert (tmp_path / "audit_clean" / "qa_char_char_hero_v2.png").is_file()
    assert apack["cut_pairs_count"] >= 3
    crit_clean = [f for f in apack["auto_flags"] if f["severity"] == "CRITICAL"]
    assert crit_clean == []

    # Deliver gate: clean verdict + exact SHA256 passes; tampered SHA fails; residual GPU fails
    verdict_p = tmp_path / "audit_clean" / "audit_verdict.json"
    verdict_obj = {
        "video_sha256": res_asm["video_sha256"],
        "independent_auditor": True,
        "verdict": "PASS",
        "critical_count": 0,
        "defects": [],
        "teardown": {"active_gpu_sessions": 0, "active_autopilot_jobs": 0},
    }
    # A legacy verdict must not downgrade a new audit pack, even without --manifest.
    verdict_p.write_text(json.dumps(verdict_obj), encoding="utf-8")
    assert preflight.check_deliver_stage(final_mp4, verdict_p)["errors"]
    legacy = tmp_path / "legacy.json"
    legacy.write_text(json.dumps(verdict_obj), encoding="utf-8")
    assert preflight.check_deliver_stage(final_mp4, legacy)["errors"]
    legacy_ok = preflight.check_deliver_stage(final_mp4, legacy, allow_legacy_verdict=True)
    assert legacy_ok["errors"] == []
    assert legacy_ok["metrics"]["legacy_unverified"] is True
    template = json.loads((verdict_p.parent / "audit_verdict_template.json").read_bytes())
    template.update(verdict_obj)
    template["evidence"] = {k: f"00:01 synthetic {k} observation" for k in template["evidence"]}
    verdict_p.write_text(json.dumps(template), encoding="utf-8")
    assert preflight.check_deliver_stage(final_mp4, verdict_p, manifest=m)["errors"] == []

    bad_ver = tmp_path / "audit_clean" / "audit_verdict_bad_sha.json"
    bad_obj = dict(verdict_obj, video_sha256="0" * 64)
    bad_ver.write_text(json.dumps(bad_obj), encoding="utf-8")
    assert any("SHA256" in e for e in preflight.check_deliver_stage(final_mp4, bad_ver)["errors"])

    gpu_ver = tmp_path / "audit_clean" / "audit_verdict_gpu.json"
    gpu_obj = dict(verdict_obj, teardown={"active_gpu_sessions": 1, "active_autopilot_jobs": 0})
    gpu_ver.write_text(json.dumps(gpu_obj), encoding="utf-8")
    assert any("GPU" in e for e in preflight.check_deliver_stage(final_mp4, gpu_ver)["errors"])

    # Freeze injection mutation test on audit_pack
    freeze_mp4 = tmp_path / "freeze.mp4"
    _write_solid_mp4(freeze_mp4, color="blue", dur_s=3.5)
    ap_freeze = audit_pack.generate_audit_pack(freeze_mp4, tmp_path / "audit_freeze")
    assert any(f["code"] == "FREEZE_HOLD" and f["severity"] == "CRITICAL" for f in ap_freeze["auto_flags"])
