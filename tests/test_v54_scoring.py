#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v5.4.0 电影级配乐、点乐拟合与心理声学混音回归测试（含真实 FFmpeg 端到端与反相负控）。"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import shutil
import subprocess
import sys

import pytest

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
HAS_PIL = importlib.util.find_spec("PIL") is not None

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import assemble  # noqa: E402
import audit_pack  # noqa: E402
import preflight  # noqa: E402
import score_spotting  # noqa: E402


def _make_video(path: pathlib.Path, dur_s: float = 2.0, freq: int = 330) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"color=c=#182430:s=320x180:r=24:d={dur_s}",
            "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={dur_s}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "24",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", str(path),
        ],
        check=True,
    )


def _make_wav(path: pathlib.Path, dur_s: float = 2.0, freq: int = 440, amp: float = 0.25) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={dur_s}",
            "-af", f"volume={amp}", "-ar", "48000", "-ac", "2", str(path),
        ],
        check=True,
    )


def test_comb_filter_tempo_fit_exact_and_sparse() -> None:
    # 120 BPM => 0.5s beat grid with 0.1s phase offset
    cuts_120 = [0.6, 1.1, 1.6, 2.1, 3.1, 4.1, 5.1]
    cands = score_spotting.fit_cut_tempo_candidates(cuts_120, bpm_lo=60.0, bpm_hi=140.0)
    assert cands, "应拟合出至少一个节奏候选"
    assert abs(cands[0]["bpm"] - 120.0) <= 0.05
    assert cands[0]["mean_error_ms"] <= 2.0

    # Sparse cuts (<3) fall back cleanly without crashing
    assert score_spotting.fit_cut_tempo_candidates([2.0, 5.0]) == []


def test_dialogue_pockets_and_composer_guard() -> None:
    dm = score_spotting.compute_dialogue_pockets([(1.0, 3.0), (5.5, 7.0)], total_dur_s=10.0, min_pocket_s=1.2)
    assert dm["speech_s"] == pytest.approx(3.5, abs=0.01)
    assert dm["speech_ratio"] == pytest.approx(0.35, abs=0.01)
    assert len(dm["open_pockets"]) == 2
    assert dm["open_pockets"][0] == {"start_s": 3.0, "end_s": 5.5, "duration_s": 2.5}
    assert dm["open_pockets"][1] == {"start_s": 7.0, "end_s": 10.0, "duration_s": 3.0}

    # Every built-in archetype prompt must be 100% Flow/Lyria-safe (zero real composer/film names)
    for aid, cfg in score_spotting.ARCHETYPES.items():
        rendered = cfg["prompt_template"].format(bpm=cfg["default_bpm"])
        assert score_spotting.find_forbidden_composer_names(rendered) == [], f"{aid} prompt 含禁用人名"

    # Negative controls: real composer & film names must be caught
    assert score_spotting.find_forbidden_composer_names("Hans Zimmer Interstellar brass swell")
    assert score_spotting.find_forbidden_composer_names("坂本龙一风格极简钢琴")


def test_sfx_perceived_peak_scheduling_and_clamp() -> None:
    sched, warns = score_spotting.schedule_sfx_cues(
        [
            {"id": "door_slam", "file": "audio/door.wav", "hit_s": 5.0, "peak_offset_s": 0.18, "gain_db": -2.0},
            {"id": "early_whoosh", "file": "audio/whoosh.wav", "hit_s": 0.05, "peak_offset_s": 0.25},
        ],
        total_dur_s=10.0,
    )
    assert sched[0]["onset_s"] == pytest.approx(4.82, abs=1e-4)
    assert sched[1]["onset_s"] == 0.0
    assert any("early_whoosh" in w for w in warns)


def test_preflight_blocks_bad_cues_and_composer_leak(tmp_path: pathlib.Path) -> None:
    manifest = {
        "title": "Spotting Gate Test",
        "fps": 24,
        "meta": {"aspect_ratio": "16:9", "backend": "gemini-omni"},
        "audio_spotting": {
            "prompt": "Hans Zimmer epic brass drone",
            "cues": [
                {"id": "M1", "file": "audio/missing_m1.wav", "start_s": 5.0, "end_s": 2.0, "source": "python_sine", "prompt": "Trent Reznor dark pulse"},
            ],
            "sfx_cues": [
                {"id": "hit1", "file": "audio/missing_sfx.wav", "hit_s": -1.0, "peak_offset_s": -0.2},
            ],
        },
        "shots": [
            {"id": "shot_01", "duration": 4, "prompt": "medium close-up, locked camera", "editorial": {"scale": "MCU", "cut_type": "j_cut"}},
        ],
    }
    res = preflight.check_prerender_stage(manifest, tmp_path, skip_file_check=False)
    errs = "\n".join(res["errors"])
    assert "audio_spotting.prompt" in errs
    assert "分幕配乐 Cue M1" in errs
    assert "合成正弦波" in errs
    assert "时段无效" in errs
    assert "文件缺失" in errs
    assert "Spot SFX hit1" in errs


@pytest.mark.skipif(not (HAS_FFMPEG and HAS_PIL), reason="requires ffmpeg, ffprobe and Pillow")
def test_assemble_multicue_sfx_smooth_duck_ebu_r128_and_stem_export(tmp_path: pathlib.Path) -> None:
    vdir = tmp_path / "videos"
    adir = tmp_path / "audio"
    vdir.mkdir()
    adir.mkdir()

    _make_video(vdir / "shot_01.mp4", dur_s=2.5, freq=220)
    _make_video(vdir / "shot_02.mp4", dur_s=2.5, freq=260)
    _make_wav(adir / "cue_m1.wav", dur_s=2.5, freq=180, amp=0.30)
    _make_wav(adir / "cue_m2.wav", dur_s=2.5, freq=240, amp=0.30)
    _make_wav(adir / "dlg_01.wav", dur_s=1.0, freq=660, amp=0.40)
    _make_wav(adir / "sfx_hit.wav", dur_s=0.4, freq=110, amp=0.45)

    manifest = {
        "title": "v5.4 MultiCue Test",
        "fps": 24,
        "meta": {"aspect_ratio": "16:9", "width": 320, "height": 180, "crf": 23, "preset": "ultrafast"},
        "audio_spotting": {
            "archetype": "degrading_pulse",
            "dialogue_eq": True,
            "speech_duck_db": -8.0,
            "duck_pre_s": 0.18,
            "duck_post_s": 0.25,
            "cues": [
                {"id": "M1", "file": "audio/cue_m1.wav", "start_s": 0.0, "end_s": 2.2, "gain_db": -14.0, "fade_in_s": 0.2, "fade_out_s": 0.3},
                {"id": "M2", "file": "audio/cue_m2.wav", "start_s": 2.6, "end_s": 5.0, "gain_db": -12.0, "fade_in_s": 0.2, "fade_out_s": 0.3},
            ],
            "sfx_cues": [
                {"id": "lock_click", "file": "audio/sfx_hit.wav", "hit_s": 2.5, "peak_offset_s": 0.12, "gain_db": -4.0},
            ],
        },
        "shots": [
            {
                "id": "shot_01",
                "duration": 2.5,
                "video_file": "videos/shot_01.mp4",
                "editorial": {"scale": "MCU", "cut_type": "hard_cut"},
                "dialogue": [{"id": "d1", "wav": "audio/dlg_01.wav", "t0": 0.5, "t1": 1.8, "text": "测试对白"}],
            },
            {
                "id": "shot_02",
                "duration": 2.5,
                "video_file": "videos/shot_02.mp4",
                "editorial": {"scale": "CU", "cut_type": "j_cut", "impact_beat": True},
            },
        ],
    }
    mpath = tmp_path / "production_manifest.json"
    mpath.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # 1. Verify score_spotting.py produces clean spotting sheet
    sheet = score_spotting.build_spotting_sheet(manifest, tmp_path)
    assert sheet["archetype"]["id"] == "degrading_pulse"
    assert sheet["archetype"]["composer_guard_clean"] is True
    assert sheet["sfx_schedule"][0]["onset_s"] == pytest.approx(2.38, abs=1e-4)

    # 2. Verify assemble.py renders final.mp4 + isolated score stem + EBU R128 ledger
    out_mp4 = tmp_path / "final.mp4"
    stem_wav = tmp_path / "score_stem.wav"
    res = assemble.assemble_film(mpath, out_mp4, export_score_stem=stem_wav)
    assert res["status"] == "ok"
    assert out_mp4.is_file()
    assert stem_wav.is_file() and stem_wav.stat().st_size > 10000
    assert res["audio_lufs"] is not None
    assert res["audio_true_peak_dbtp"] is not None
    assert res["audio_true_peak_dbtp"] <= -1.0

    ledger = json.loads(pathlib.Path(res["ledger"]).read_text(encoding="utf-8"))
    assert ledger["score_cues_count"] == 2
    assert ledger["sfx_cues_count"] == 1
    assert ledger["audio_lufs"] == res["audio_lufs"]
    assert ledger["audio_true_peak_dbtp"] == res["audio_true_peak_dbtp"]


@pytest.mark.skipif(not HAS_FFMPEG, reason="requires ffmpeg and ffprobe")
def test_audit_pack_ebu_r128_and_mono_fold_probe(tmp_path: pathlib.Path) -> None:
    normal_mp4 = tmp_path / "normal.mp4"
    _make_video(normal_mp4, dur_s=2.0, freq=440)
    normal_probe = audit_pack._probe_loudness(normal_mp4)
    assert normal_probe["lufs"] is not None
    assert normal_probe["true_peak_dbtp"] is not None
    assert normal_probe["mono_fold_db"] is not None
    assert normal_probe["mono_phase_loss"] is False

    # Negative control: anti-phase stereo (R = -L) cancels completely on mono fold
    antiphase_mp4 = tmp_path / "antiphase.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=#182430:s=320x180:r=24:d=2.0",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2.0",
            "-af", "pan=stereo|c0=c0|c1=-1*c0",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "24",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", str(antiphase_mp4),
        ],
        check=True,
    )
    anti_probe = audit_pack._probe_loudness(antiphase_mp4)
    assert anti_probe["mono_fold_db"] is not None
    assert anti_probe["mono_fold_db"] < -10.0
    assert anti_probe["mono_phase_loss"] is True
