#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v4.3 连载微短剧工具链单测（script_lint.py + world_state_check.py）。"""
from __future__ import annotations
import json, pathlib, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "packs" / "series"))
sys.path.insert(0, str(ROOT / "packs" / "seedance-retrieval"))

import script_lint  # noqa: E402
import world_state_check  # noqa: E402


CLEAN_MICRODRAMA_SCRIPT = """集号：第 1 集
内景 · 老宅书房 · 夜
△ 全景：冷灰窗光斜切暗色长桌，宾客落座。
△ 特写：林昭盲杖在掌心拧转半圈，手背青筋微凸，脸上却挂着温顺浅笑。
苏曼（轻拍手背，温声）：“凉茶伤胃。管家先喝热的。”
△ 中景：瓷杯触唇刹那，林昭手肘“误撞”醒酒器，红酒泼满旗袍；盲杖一挑，毒茶砸地粉碎。
林昭（慌乱垂头）：“妈，对不起，我手笨。”
△ 大特写：苏曼两指如刃直刺林昭双目，距墨镜一厘米骤停。镜片内瞳孔纹丝不动。
苏曼（气声轻笑）：“昭昭，这只手……好看吗？” 🎣[黑屏断切]
"""


def test_script_lint_clean_microdrama_passes():
    res = script_lint.lint_script(CLEAN_MICRODRAMA_SCRIPT, mode="microdrama")
    assert res["errors"] == []
    assert res["warnings"] == []
    assert res["metrics"]["has_tail_cliffhanger"] is True
    assert len(res["metrics"]["shot_sizes_found"]) >= 3


def test_script_lint_catches_ai_ism_unfilmable_and_bleaching():
    bad = """△ 林昭内心十分愤怒，心里盘算着复仇计划，这是一场错综复杂的较量。这并非意外，而是蓄谋。
反派（突然痛哭）：“这份遗产不仅仅是财富，更是权力的象征！我错了，我不该这么做！”
这告诉我们，真正的强者终将赢得尊严。
"""
    res = script_lint.lint_script(bad, mode="microdrama")
    errs = "\n".join(res["errors"])
    warns = "\n".join(res["warnings"])
    assert "负向排比" in errs
    assert "不仅是…更是" in warns
    assert "不可拍心理活动" in errs
    assert "鸡汤式主题升华" in errs
    assert "咨询体" in warns
    assert "道德漂白" in warns
    assert "景别标注不足" in warns
    assert "强卡点" in warns


def test_script_lint_microdrama_dialogue_line_length_warning():
    long_dlg = """△ 全景 · 中景 · 特写
甲：“你今天把话说清楚否则谁也别想从这个门走出去听到没有我说的是真的”
乙：“我早就知道你在背后搞小动作今天我就把所有证据全都摊在桌面上给大家看”
🎣[黑屏断切]
"""
    res = script_lint.lint_script(long_dlg, mode="microdrama")
    assert any("超 15 字上限" in w for w in res["warnings"])


def _base_world_state() -> dict:
    return {
        "project_meta": {
            "title": "盲听遗嘱",
            "format": "vertical_microdrama_9x16",
            "monetization": "paid_paywall",
            "target_episodes": 60,
            "current_ep": 5,
            "language_market": "zh-CN",
            "current_stage": "stage_3",
        },
        "timeline_clock": {
            "current_day": 2,
            "time_of_day": "NIGHT",
            "elapsed_hours_since_inciting": 26,
        },
        "characters_state": [
            {
                "id": "C1",
                "location": "老宅书房",
                "physical_status": "正常",
                "known_secrets": ["S1_已复明"],
                "unknown_secrets": ["S2_遗嘱真本位置"],
                "resources": ["失准C调音叉", "盲杖"],
            }
        ],
        "chekhov_props": [
            {
                "prop_id": "P1",
                "name": "失准C调音叉",
                "planted_ep": 1,
                "payoff_ep": 58,
                "status": "planted",
            }
        ],
        "used_twist_mechanisms": [
            {"ep": 1, "mechanism": "physical_sabotage", "summary": "打翻红酒扫飞毒茶"},
            {"ep": 2, "mechanism": "psychological_wedge", "summary": "借遗嘱条款挑拨母子"},
            {"ep": 3, "mechanism": "rule_backfire", "summary": "公证录像反咬伪造者"},
        ],
    }


def test_world_state_clean_passes():
    res = world_state_check.validate_world_state(_base_world_state())
    assert res["errors"] == []
    assert res["warnings"] == []


def test_world_state_catches_knowledge_paradox_and_destroyed_prop():
    st = _base_world_state()
    st["characters_state"][0]["unknown_secrets"].append("S1_已复明")
    st["chekhov_props"][0]["status"] = "destroyed"
    st["chekhov_props"].append(
        {"prop_id": "P2", "name": "旧钥匙", "planted_ep": 12, "payoff_ep": 8, "status": "planted"}
    )
    res = world_state_check.validate_world_state(st)
    errs = "\n".join(res["errors"])
    assert "知识边界冲突" in errs
    assert "已毁道具复现矛盾" in errs
    assert "BNDT 时间悖论" in errs


def test_world_state_catches_three_consecutive_twist_mechanisms():
    st = _base_world_state()
    st["used_twist_mechanisms"] = [
        "Ep01: [偷听曝光] 门外偷听阴谋",
        "Ep02: [偷听曝光] 手机忘关麦曝光",
        "Ep03: [偷听曝光] 录音笔当众播放",
    ]
    res = world_state_check.validate_world_state(st)
    assert any("DraMaze 套路熵减红线" in e for e in res["errors"])


def test_world_state_outline_matrix_audit():
    st = _base_world_state()
    # 10 episodes: 3 🔥 (30%) and 1 💰 (10%): ratios live in metrics.reference_notes (no paywall warning)
    outline = "\n".join(
        [
            "第1集《毒茶》| 🔥 | 破局",
            "第2集《反噬》| | 升级",
            "第3集《试探》| 🔥 | 反击",
            "第4集《暗涌》| | 铺垫",
            "第5集《对峙》| | 升级",
            "第6集《密室》| | 铺垫",
            "第7集《栽赃》| 🔥 | 反转",
            "第8集《证人》| | 铺垫",
            "第9集《裂痕》| | 升级",
            "第10集《一卡》| 💰 | 半揭晓",
        ]
    )
    res = world_state_check.validate_world_state(st, outline_text=outline)
    assert res["errors"] == []
    assert not any("前 10 集商业密度不足" in w for w in res["warnings"])
    assert any("参考值" in n for n in res["metrics"]["reference_notes"])

    st_free = _base_world_state()
    st_free["project_meta"]["monetization"] = "free_ad"
    res_free = world_state_check.validate_world_state(st_free, outline_text=outline)
    assert res_free["errors"] == []
    assert res_free["warnings"] == []
    assert res_free["metrics"]["reference_notes"] == []


def test_cli_smoke_exit_codes(tmp_path: pathlib.Path):
    script_file = tmp_path / "ep01.md"
    script_file.write_text(CLEAN_MICRODRAMA_SCRIPT, encoding="utf-8")
    p1 = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "script_lint.py"), str(script_file), "--mode", "microdrama", "--strict"],
        capture_output=True, text=True, check=False,
    )
    assert p1.returncode == 0, p1.stdout + p1.stderr

    ws_file = tmp_path / "world-state.json"
    ws_file.write_text(json.dumps(_base_world_state(), ensure_ascii=False), encoding="utf-8")
    p2 = subprocess.run(
        [sys.executable, str(ROOT / "packs" / "series" / "world_state_check.py"), str(ws_file), "--strict"],
        capture_output=True, text=True, check=False,
    )
    assert p2.returncode == 0, p2.stdout + p2.stderr


def test_world_state_episode_plan_hook_repetition_and_paywall():
    st = _base_world_state()
    st["episode_plan"] = [
        {"ep": 1, "cliffhanger_type": "slap_freeze", "is_paywall": False, "stops_before_payoff": True},
        {"ep": 2, "cliffhanger_type": "slap_freeze", "is_paywall": False, "stops_before_payoff": True},
        {"ep": 3, "cliffhanger_type": "slap_freeze", "is_paywall": True, "stops_before_payoff": False},
    ]
    res = world_state_check.validate_world_state(st)
    assert any("集尾钩子连续同类" in e for e in res["errors"])
    assert any("未停在爆前一拍" in w for w in res["warnings"])


def test_seedance_search_zh_microdrama_and_nfs_malformed_fallback(tmp_path: pathlib.Path, monkeypatch):
    import sqlite3
    import seedance_search

    # 1. Chinese vertical microdrama query must now hit original patterns
    bm = seedance_search.BM25(seedance_search.CORPUS, cache_path=str(tmp_path / "ok.sqlite"))
    hits = bm.search("豪门 退婚 打脸", 3)
    assert len(hits) >= 1
    assert any("haomen_tuihun" in h["folder"] or "豪门" in h["prompt"] for h in hits)

    # 2. Simulate NFS database disk image is malformed during build: must fall back to :memory: and remove .tmp
    cache_file = tmp_path / "nfs.sqlite"
    tmp_file = tmp_path / "nfs.sqlite.tmp"
    orig_populate = seedance_search.BM25._populate
    calls = {"n": 0}

    def flaky_populate(self, conn, stamp):
        calls["n"] += 1
        if calls["n"] == 1:
            raise sqlite3.DatabaseError("database disk image is malformed")
        return orig_populate(self, conn, stamp)

    monkeypatch.setattr(seedance_search.BM25, "_populate", flaky_populate)
    bm2 = seedance_search.BM25(seedance_search.CORPUS, cache_path=str(cache_file))
    assert bm2.N > 0
    assert not tmp_file.exists(), "stale .tmp file must be cleaned up on NFS error"
    assert len(bm2.search("豪门 退婚 打脸", 2)) >= 1


def test_continuity_check_entity_naming_drift():
    import continuity_check

    # 1. Explicit glossary alias drift + built-in cross-shot synonym pair drift
    drifted = """# entity glossary: {"brass key": ["gold key"]}
# shot 1 / 2 | 场 1 | 衔接: 延续
# start state: A small fridge sprite holds a jar of tomato sauce and a brass key.
# end state: The sprite drops the brass key beside the tomato sauce.
Close-up of the brass key and tomato sauce jar on the cold shelf.

# shot 2 / 2 | 场 1 | 衔接: 延续 from shot 1
# start state: The brass key rests beside the ketchup jar on the shelf.
# end state: The sprite picks up the gold key.
Macro shot of the gold key gleaming next to the ketchup bottle.
"""
    errs, warns = continuity_check.check(continuity_check.parse_shots(drifted))
    assert errs == []
    assert any("实体命名漂移" in w and "gold key" in w and "brass key" in w for w in warns)
    assert any("跨镜实体同义词漂移" in w and "tomato sauce" in w and "ketchup" in w for w in warns)

    # 2. Clean control: consistent canonical naming produces zero drift warnings
    clean = """# entity glossary: {"brass key": ["gold key"]}
# shot 1 / 2 | 场 1 | 衔接: 延续
# start state: Sprite holds a jar of tomato sauce and a brass key.
# end state: Sprite places the brass key beside the tomato sauce.
Close-up of the brass key and tomato sauce jar.

# shot 2 / 2 | 场 1 | 衔接: 延续 from shot 1
# start state: The brass key rests beside the tomato sauce jar.
# end state: Sprite picks up the brass key.
Macro shot of the brass key gleaming next to the tomato sauce jar.
"""
    errs2, warns2 = continuity_check.check(continuity_check.parse_shots(clean))
    assert errs2 == []
    assert warns2 == []


