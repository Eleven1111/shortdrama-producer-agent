#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v4.6.0 regression & mutation tests:
- voice_cast_check.py (one-character-one-voice, pitch=0, emotion lock, VO/on-screen match, speed/atempo, ASR gate)
- script_lint.py (documentary narration & exposition-dump dialogue detection vs clean noir cinema dialogue)
- SKILL.md YAML frontmatter integrity
"""
from __future__ import annotations
import json, pathlib, subprocess, sys
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import script_lint  # noqa: E402
import voice_cast_check  # noqa: E402


CLEAN_CAST_MANIFEST = {
    "lines": [
        {
            "id": "n01",
            "character": "老陈_VO",
            "voice_id": "male-qn-jingying",
            "pitch": 0,
            "emotion": "calm",
            "speed": 1.0,
            "duration": 4.4,
            "window_dur": 4.5,
            "asr_ok": True,
        },
        {
            "id": "s07_2",
            "character": "老陈",
            "voice_id": "male-qn-jingying",
            "pitch": 0,
            "emotion": "calm",
            "speed": 1.05,
            "duration": 3.8,
            "window_dur": 4.0,
            "asr_ok": True,
        },
        {
            "id": "s10_1",
            "character": "小林",
            "voice_id": "male-qn-qingse",
            "pitch": 0,
            "emotion": "neutral",
            "speed": 1.0,
            "duration": 3.2,
            "window_dur": 3.5,
            "asr_ok": True,
        },
        {
            "id": "s19_1",
            "character": "黑客",
            "voice_id": "male-qn-badao",
            "pitch": 0,
            "emotion": "calm",
            "speed": 1.02,
            "duration": 3.6,
            "window_dur": 4.0,
            "asr_ok": True,
        },
        {
            "id": "s27_1",
            "character": "安全官",
            "voice_id": "Chinese (Mandarin)_Reliable_Executive",
            "pitch": 0,
            "emotion": "calm",
            "speed": 1.0,
            "duration": 4.1,
            "window_dur": 4.5,
            "asr_ok": True,
        },
    ]
}


def test_voice_cast_clean_passes():
    res = voice_cast_check.check_voice_manifest(CLEAN_CAST_MANIFEST, require_asr=True)
    assert res["errors"] == []
    assert res["warnings"] == []
    assert res["metrics"]["characters"] == 4
    assert res["metrics"]["unique_voices"] == 4


def test_voice_cast_shared_voice_across_roles_fails():
    mutated = json.loads(json.dumps(CLEAN_CAST_MANIFEST))
    # Security officer reuses Chen's voice_id with pitch=-3 (real incident from anime_v2 v3)
    mutated["lines"][4]["voice_id"] = "male-qn-jingying"
    mutated["lines"][4]["pitch"] = -3
    res = voice_cast_check.check_voice_manifest(mutated)
    assert any("一角一音色" in e for e in res["errors"])
    assert any("非零 pitch" in e for e in res["errors"])


def test_voice_cast_vo_vs_onscreen_mismatch_fails():
    mutated = json.loads(json.dumps(CLEAN_CAST_MANIFEST))
    mutated["lines"][0]["voice_id"] = "other-narrator-voice"
    res = voice_cast_check.check_voice_manifest(mutated)
    assert any("切换了多个 voice_id" in e for e in res["errors"])


def test_voice_cast_emotion_jump_and_speed_fail():
    mutated = json.loads(json.dumps(CLEAN_CAST_MANIFEST))
    mutated["lines"].append({
        "id": "s14_1",
        "character": "小林",
        "voice_id": "male-qn-qingse",
        "pitch": 0,
        "emotion": "sad",
        "speed": 1.25,
        "atempo": 1.15,
        "duration": 5.2,
        "window_dur": 4.0,
        "asr_ok": False,
    })
    res = voice_cast_check.check_voice_manifest(mutated, require_asr=True)
    assert any("情绪预设" in e for e in res["errors"])
    assert any("语速超出上限" in e for e in res["errors"])
    assert any("atempo" in e for e in res["errors"])
    assert any("ASR" in e for e in res["errors"])
    assert any("超出实测开口窗" in w for w in res["warnings"])


def test_voice_cast_cli_exit_codes(tmp_path):
    good = tmp_path / "good.json"
    good.write_text(json.dumps(CLEAN_CAST_MANIFEST), encoding="utf-8")
    p_ok = subprocess.run(
        [sys.executable, str(SCRIPTS / "voice_cast_check.py"), str(good), "--require-asr", "--strict"],
        capture_output=True, text=True, check=False,
    )
    assert p_ok.returncode == 0, p_ok.stdout + p_ok.stderr

    bad_data = json.loads(json.dumps(CLEAN_CAST_MANIFEST))
    bad_data["lines"][4]["voice_id"] = "male-qn-jingying"
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(bad_data), encoding="utf-8")
    p_bad = subprocess.run(
        [sys.executable, str(SCRIPTS / "voice_cast_check.py"), str(bad)],
        capture_output=True, text=True, check=False,
    )
    assert p_bad.returncode == 1


def test_script_lint_catches_docu_narration_and_exposition_dump():
    docu_script = (
        "旁白：据统计，这场震惊世界的盗案涉案金额高达六十三亿，这一切要从六月说起。\n"
        "老陈：装个假AI工具居然带毒。好在新机换了、密码也全重置了。\n"
    )
    res = script_lint.lint_script(docu_script, mode="generic")
    assert any("纪录片/新闻解说腔" in w for w in res["warnings"])
    assert any("报幕式案情摘要" in w for w in res["warnings"])


def test_script_lint_allows_first_person_noir_confession():
    noir_script = (
        "老陈（画外）：六十三亿美金。听着挺吓人吧？其实也就一行权限的事。那把钥匙，正好在我手里。\n"
        "老陈：丢大人了，下错个野工具。还好换得快，算我躲过一劫。\n"
        "安全官：小林。九月你跑的那份面试代码，删了吗？\n"
    )
    res = script_lint.lint_script(noir_script, mode="generic")
    assert res["errors"] == []
    assert res["warnings"] == []


def test_skill_frontmatter_valid_yaml():
    text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    parts = text.split("---", 2)
    assert len(parts) == 3
    meta = yaml.safe_load(parts[1])
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    assert meta["name"] == "shortdrama-producer"
    assert meta["metadata"]["version"] == manifest["version"]
