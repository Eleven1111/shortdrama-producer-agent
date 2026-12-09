#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v4.4 港式戏剧动力学、剪辑文法门禁、EDL/FCPXML 与本地粗剪拼片回归测试。"""
from __future__ import annotations
import json, pathlib, shutil, subprocess, sys, tempfile
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "packs" / "series"))
sys.path.insert(0, str(ROOT / "packs" / "seedance-retrieval"))

import compile_manifest  # noqa: E402
import edit_check  # noqa: E402
import rough_cut  # noqa: E402
import seedance_search  # noqa: E402
import world_state_check  # noqa: E402


CLEAN_HK_SHOTS = """# sound_bed: {"name": "chachaanteng_room_tone", "desc": "持续茶餐厅吊扇与杯碟轻响", "gain_db": -22}
# lighting_bible: {"key": "冷白日光灯 5600K", "rim": "暖琥珀卡座壁灯 2800K", "contrast": "4:1"}

# shot 1 / 4 | 场 1 茶餐厅卡座 | 衔接: —
# start state: 阿城坐在卡座左侧，指尖压着温热瓷茶杯
# end state: 阿城食指抵住杯沿推过桌面中线
# edit: {"scale": "MS", "facing": "R", "subject": "cheng", "cut_type": "l_cut", "trim_in": 0.5, "trim_out": 4.2, "audio_post_lap": 0.6}
# drama: {"scene_meat": "试探", "power_shift": "阿城先手施压", "info_gap": "杯底压着折叠录音纸条"}
Duration: 5 seconds. Aspect ratio: 9:16. One continuous shot.
Medium shot in a Hong Kong diner booth. <<<cheng>>> slides the porcelain cup across the table.

# shot 2 / 4 | 场 1 茶餐厅卡座 | 衔接: 延续 from shot 1
# start state: 阿强盯着滑来的茶杯，眼神下扫
# end state: 阿强指尖轻叩桌面不动声色
# edit: {"scale": "CU", "facing": "L", "subject": "qiang", "cut_type": "hard_cut", "trim_in": 0.4, "trim_out": 2.4}
# drama: {"scene_meat": "试探", "power_shift": "阿强看穿并反制", "info_gap": "阿强早知杯底纸条"}
Duration: 3 seconds. Aspect ratio: 9:16. One continuous shot.
Close-up reaction shot of <<<qiang>>> glancing down, holding stillness.

# shot 3 / 4 | 场 1 茶餐厅卡座 | 衔接: 延续 from shot 2
# start state: 金属打火机在桌沿亮起微弱火苗
# end state: 反手扣合打火机盖火苗骤灭
# edit: {"scale": "ECU", "facing": "C", "subject": "lighter", "cut_type": "action_overlap", "trim_in": 0.5, "trim_out": 2.0, "impact_beat": true, "overlap_frames": 4, "speed": 0.8}
# drama: {"scene_meat": "反杀", "ticking_clock": "门外铁闸声逼近"}
Duration: 4 seconds. Aspect ratio: 9:16. One continuous shot.
Extreme close-up insert of a metal lighter snapping shut.

# shot 4 / 4 | 场 1 茶餐厅卡座 | 衔接: 延续 from shot 3
# start state: 侍应生托盘挡镜擦过
# end state: 铁门推开半尺强光直刺镜头，骤停黑屏
# edit: {"scale": "OTS", "facing": "R", "subject": "cheng", "cut_type": "j_cut", "trim_in": 0.4, "trim_out": 2.2, "audio_pre_lap": 0.5}
# drama: {"scene_meat": "截断", "power_shift": "第三方破门介入", "episode_end": true, "incomplete_action": true}
Duration: 3 seconds. Aspect ratio: 9:16. One continuous shot.
Over-the-shoulder shot as the diner door bursts half open, cut to black mid-action.
"""


def test_edit_check_clean_hk_sequence_passes():
    shots = edit_check.parse_editorial_shots(CLEAN_HK_SHOTS)
    res = edit_check.check_editorial(shots, episode_end=True)
    assert res["errors"] == []
    assert res["warnings"] == []
    assert res["metrics"]["shots"] == 4
    assert res["metrics"]["jl_cuts"] == 2
    assert res["metrics"]["impact_beats"] == 1


def test_edit_check_catches_axis_motion_scale_asl_trim_and_flatline():
    bad = """# shot 1 / 4 | 场 1 走廊 | 衔接: —
# edit: {"scale": "MS", "facing": "R", "motion_dir": "L->R", "subject": "a", "trim_in": 0.1, "trim_out": 4.9}
# drama: {}
Duration: 5 seconds. Aspect ratio: 9:16.

# shot 2 / 4 | 场 1 走廊 | 衔接: 延续 from shot 1
# edit: {"scale": "MS", "facing": "R", "motion_dir": "R->L", "subject": "b", "trim_in": 0.5, "trim_out": 6.0}
# drama: {}
Duration: 5 seconds. Aspect ratio: 9:16.

# shot 3 / 4 | 场 1 走廊 | 衔接: 延续 from shot 2
# edit: {"scale": "MS", "facing": "L", "subject": "b"}
# drama: {"scene_meat": "对话"}
Duration: 5 seconds. Aspect ratio: 9:16.

# shot 4 / 4 | 场 1 走廊 | 衔接: 延续 from shot 3
# edit: {"scale": "MCU", "facing": "L", "subject": "b", "impact_beat": true}
# drama: {"scene_meat": "收尾", "episode_end": true, "incomplete_action": false}
Duration: 5 seconds. Aspect ratio: 9:16.
一切归于平静，释怀微笑。
"""
    shots = edit_check.parse_editorial_shots(bad)
    res = edit_check.check_editorial(shots, episode_end=True)
    errs = "\n".join(res["errors"])
    warns = "\n".join(res["warnings"])
    assert "180° 轴线/视线冲突" in errs
    assert "运动方向突反" in errs
    assert "超出生成时长" in errs
    assert "连续 ≥3 镜锁死同一景别" in warns
    assert "Jump Cut" in warns
    assert "ASL 节奏波形平直" in warns
    assert "AI 安全手柄不足" in warns
    assert "Pacing Flatline" in warns
    assert "Cliffhanger Gate" in warns


def test_world_state_dramatic_ledger_catches_flatline_and_soft_end():
    st = {
        "project_meta": {"title": "港片测试", "current_ep": 2, "monetization": "paid_paywall"},
        "timeline_clock": {"current_day": 1, "elapsed_hours_since_inciting": 4},
        "characters_state": [{"id": "C1", "known_secrets": ["S1"], "unknown_secrets": ["S2"], "resources": []}],
        "chekhov_props": [],
        "used_twist_mechanisms": [{"ep": 1, "mechanism": "physical"}],
        "dramatic_ledger": [
            {"scene_id": "S1"},
            {"scene_id": "S2"},
            {"scene_id": "S3", "scene_meat": "反杀", "is_episode_end": True, "incomplete_action": False},
        ],
    }
    res = world_state_check.validate_world_state(st)
    warns = "\n".join(res["warnings"])
    assert res["errors"] == []
    assert "Pacing Flatline" in warns
    assert "Cliffhanger Gate" in warns
    assert res["metrics"]["dramatic_ledger_scenes"] == 3


def test_compile_manifest_emits_valid_edl_fcpxml_and_sound_bed():
    with tempfile.TemporaryDirectory() as td:
        out_dir = pathlib.Path(td)
        manifest = compile_manifest.compile_bundle(CLEAN_HK_SHOTS, out_dir, title="茶餐厅试探")
        assert manifest["shot_count"] == 4
        assert manifest["sound_bed"]["name"] == "chachaanteng_room_tone"
        assert manifest["lighting_bible"]["contrast"] == "4:1"
        assert manifest["files"]["edl"] == "rough_cut.edl"
        assert manifest["files"]["fcpxml"] == "rough_cut.fcpxml"

        edl_text = (out_dir / "rough_cut.edl").read_text(encoding="utf-8")
        assert "TITLE: 茶餐厅试探" in edl_text
        assert "L_CUT_POST_LAP=0.6s" in edl_text
        assert "ACTION_OVERLAP=4f" in edl_text
        assert "J_CUT_PRE_LAP=0.5s" in edl_text
        assert "SPEED=0.8x" in edl_text

        fcpxml_text = (out_dir / "rough_cut.fcpxml").read_text(encoding="utf-8")
        root = ET.fromstring(fcpxml_text)
        assert root.tag == "fcpxml"
        clips = root.findall(".//spine/asset-clip")
        assert len(clips) == 4
        assert any(el.get("lane") == "-1" for el in root.findall(".//asset-clip"))


def test_rough_cut_dry_run_and_real_ffmpeg_assembly():
    with tempfile.TemporaryDirectory() as td:
        base = pathlib.Path(td)
        dist = base / "dist"
        compile_manifest.compile_bundle(CLEAN_HK_SHOTS, dist, title="茶餐厅粗剪")
        manifest_path = dist / "production_manifest.json"
        out_mp4 = dist / "rough_cut.mp4"

        # 1. Dry-run always works without media files
        dry = rough_cut.assemble_rough_cut(manifest_path, out_mp4, dry_run=True)
        assert dry["status"] == "dry_run"
        assert len(dry["plan"]["clips"]) == 4
        assert dry["plan"]["clips"][2]["overlap_frames"] == 4
        assert "amix=" in " ".join(dry["ffmpeg_cmd"])

        # 2. Real ffmpeg end-to-end rough cut if ffmpeg is available
        if shutil.which("ffmpeg") and shutil.which("ffprobe"):
            vdir = dist / "videos"
            vdir.mkdir(parents=True, exist_ok=True)
            specs = [
                ("shot_01.mp4", 5, "0x112233", 440),
                ("shot_02.mp4", 3, "0x223344", 554),
                ("shot_03.mp4", 4, "0x334455", 659),
                ("shot_04.mp4", 3, "0x445566", 880),
            ]
            for name, dur, color, freq in specs:
                subprocess.run(
                    [
                        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                        "-f", "lavfi", "-i", f"color=c={color}:s=180x320:r=24:d={dur}",
                        "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={dur}",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-shortest", str(vdir / name),
                    ],
                    check=True,
                )
            bed_wav = base / "room_tone.wav"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "anoisesrc=color=pink:amplitude=0.05:r=48000:d=2",
                    str(bed_wav),
                ],
                check=True,
            )
            res = rough_cut.assemble_rough_cut(
                manifest_path, out_mp4,
                videos_dir=vdir, sound_bed_path=bed_wav,
                width=180, height=320, fps=24,
            )
            assert res["status"] == "ok"
            assert out_mp4.is_file() and out_mp4.stat().st_size > 1000
            probe = res["output_probe"]
            assert probe["width"] == 180 and probe["height"] == 320
            assert probe["has_audio"] is True
            # Expected effective cut duration ≈ 3.7 + 2.0 + (1.6667/0.8=2.083) + 1.8 = 9.58s
            assert 8.5 <= probe["duration_s"] <= 10.8


def test_seedance_search_retrieves_hk_spatial_and_action_patterns():
    bm = seedance_search.BM25()
    assert bm.N >= 1076
    hits1 = bm.search(seedance_search.expand_query("茶餐厅 试探"), 3)
    assert any("chachaanteng" in h["folder"] for h in hits1)
    hits2 = bm.search(seedance_search.expand_query("巴掌 动作重叠"), 3)
    assert any("action_overlap" in h["folder"] for h in hits2)
