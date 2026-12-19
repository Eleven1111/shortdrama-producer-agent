#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""麦基《故事》原理工程化门禁回归及正负控变异测试（100% 合成夹具）。"""
from __future__ import annotations

import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SERIES = ROOT / "packs" / "series"
for _p in (SCRIPTS, SERIES):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import prep_script_review  # noqa: E402
import world_state_check  # noqa: E402


def _base_world_state() -> dict:
    return {
        "project_meta": {
            "title": "暗潮契约",
            "format": "vertical_microdrama_9x16",
            "monetization": "paid_paywall",
            "target_episodes": 60,
            "current_ep": 4,
            "language_market": "zh-CN",
            "current_stage": "stage_3",
        },
        "timeline_clock": {
            "current_day": 2,
            "time_of_day": "NIGHT",
            "elapsed_hours_since_inciting": 18,
        },
        "characters_state": [
            {
                "id": "C1",
                "location": "会议室",
                "physical_status": "正常",
                "known_secrets": ["S1"],
                "unknown_secrets": ["S2"],
                "resources": ["加密U盘"],
            }
        ],
        "chekhov_props": [
            {
                "prop_id": "P1",
                "name": "加密U盘",
                "planted_ep": 1,
                "payoff_ep": 24,
                "status": "planted",
            }
        ],
        "used_twist_mechanisms": [
            {"ep": 1, "mechanism": "physical_sabotage", "summary": "借泼茶掩护调包"},
            {"ep": 2, "mechanism": "rule_backfire", "summary": "触发审计双签锁死"},
        ],
    }


def test_world_state_nonevent_value_turn_mutation():
    # RED: same start/end polarity across ASCII and Unicode arrows
    st_bad = _base_world_state()
    st_bad["episode_plan"] = [
        {"ep": 1, "value_turn": "+ -> +", "cliffhanger_type": "threat"},
        {"ep": 2, "value_turn": "- -> -", "cliffhanger_type": "reveal"},
        {"ep": 3, "value_turn": "-- → --", "cliffhanger_type": "countdown"},
    ]
    red = world_state_check.validate_world_state(st_bad)
    assert red["metrics"]["nonevent_episodes"] == 3
    assert sum(1 for e in red["errors"] if "麦基废戏门禁（Nonevent）" in e) == 3

    # GREEN: valid polarity shifts
    st_ok = _base_world_state()
    st_ok["episode_plan"] = [
        {"ep": 1, "value_turn": "+ -> -", "cliffhanger_type": "threat"},
        {"ep": 2, "value_turn": "- -> +", "cliffhanger_type": "reveal"},
        {"ep": 3, "value_turn": "- -> --", "cliffhanger_type": "countdown"},
        {"ep": 4, "value_turn": "+→-", "cliffhanger_type": "betrayal"},
    ]
    green = world_state_check.validate_world_state(st_ok)
    assert green["errors"] == []
    assert green["warnings"] == []
    assert green["metrics"]["nonevent_episodes"] == 0


def test_world_state_three_consecutive_revelation_drivers_mutation():
    # RED: 3 consecutive revelation drivers mixing English and Chinese aliases
    st_bad = _base_world_state()
    st_bad["episode_plan"] = [
        {"ep": 1, "value_turn": "+ -> -", "turning_driver": "revelation", "cliffhanger_type": "threat"},
        {"ep": 2, "value_turn": "- -> --", "turning_driver": "揭示", "cliffhanger_type": "reveal"},
        {"ep": 3, "value_turn": "-- -> +", "turning_driver": "REVELATION", "cliffhanger_type": "countdown"},
    ]
    red = world_state_check.validate_world_state(st_bad)
    assert red["metrics"]["turning_drivers_logged"] == 3
    assert any("麦基驱动单一红线" in e for e in red["errors"])

    # GREEN: interleaving action / 行动 breaks the consecutive revelation run
    st_ok = _base_world_state()
    st_ok["episode_plan"] = [
        {"ep": 1, "value_turn": "+ -> -", "turning_driver": "revelation", "cliffhanger_type": "threat"},
        {"ep": 2, "value_turn": "- -> --", "turning_driver": "行动", "cliffhanger_type": "reveal"},
        {"ep": 3, "value_turn": "-- -> +", "turning_driver": "揭示", "cliffhanger_type": "countdown"},
        {"ep": 4, "value_turn": "+ -> -", "turning_driver": "action", "cliffhanger_type": "betrayal"},
    ]
    green = world_state_check.validate_world_state(st_ok)
    assert green["errors"] == []
    assert green["warnings"] == []
    assert green["metrics"]["turning_drivers_logged"] == 4


def test_world_state_value_tier_ping_pong_and_flatline_mutation():
    # 1. 4 consecutive identical tiers -> flatline warning
    st_flat = _base_world_state()
    st_flat["episode_plan"] = [
        {"ep": i, "value_turn": "+ -> -" if i % 2 else "- -> +", "value_tier": "contrary"}
        for i in range(1, 5)
    ]
    res_flat = world_state_check.validate_world_state(st_flat)
    assert res_flat["errors"] == []
    assert res_flat["metrics"]["value_tiers_logged"] == 4
    assert any("对抗层级停滞预警" in w for w in res_flat["warnings"])

    # 2. Alternating positive/contrary across 4 episodes -> bipolar ping-pong warning
    st_pp = _base_world_state()
    st_pp["episode_plan"] = [
        {"ep": 1, "value_turn": "+ -> -", "value_tier": "positive"},
        {"ep": 2, "value_turn": "- -> +", "value_tier": "contrary"},
        {"ep": 3, "value_turn": "+ -> -", "value_tier": "+"},
        {"ep": 4, "value_turn": "- -> +", "value_tier": "相反"},
    ]
    res_pp = world_state_check.validate_world_state(st_pp)
    assert res_pp["errors"] == []
    assert any("两极乒乓疲劳预警" in w for w in res_pp["warnings"])
    assert not any("对抗层级停滞预警" in w for w in res_pp["warnings"])

    # 3. Escalating across all 4 tiers -> 0 error, 0 warning
    st_deep = _base_world_state()
    st_deep["episode_plan"] = [
        {"ep": 1, "value_turn": "+ -> -", "value_tier": "positive"},
        {"ep": 2, "value_turn": "- -> --", "value_tier": "contrary"},
        {"ep": 3, "value_turn": "+ -> -", "value_tier": "contradictory"},
        {"ep": 4, "value_turn": "- -> --", "value_tier": "negation"},
    ]
    res_deep = world_state_check.validate_world_state(st_deep)
    assert res_deep["errors"] == []
    assert res_deep["warnings"] == []
    assert res_deep["metrics"]["value_tiers_logged"] == 4

    # 4. Backward compatibility: legacy episode_plan omitting McKee fields -> 0 error, 0 warning
    st_legacy = _base_world_state()
    st_legacy["episode_plan"] = [
        {"ep": 1, "event": "旧版记录", "cliffhanger_type": "threat", "is_paywall": False, "stops_before_payoff": True},
        {"ep": 2, "event": "旧版记录2", "cliffhanger_type": "reveal", "is_paywall": True, "stops_before_payoff": True},
    ]
    res_legacy = world_state_check.validate_world_state(st_legacy)
    assert res_legacy["errors"] == []
    assert res_legacy["warnings"] == []
    assert res_legacy["metrics"]["nonevent_episodes"] == 0
    assert res_legacy["metrics"]["turning_drivers_logged"] == 0
    assert res_legacy["metrics"]["value_tiers_logged"] == 0


def test_prep_script_review_mckee_axes_and_strict_isolation():
    script = """### 第一场 · 档案室
内景 · 地下档案室 · 夜
△ 林岚把旧账册推过铁桌，指尖按在红色封皮边沿。
林岚：“账页少了一张，你先给我看底单。”
周明：“底单早就归档了，你非要现在翻旧账？”

### 第二场 · 走廊对峙
内景 · 走廊尽头 · 晨
△ 周明把钥匙串握紧在掌心，退到消防门前。
周明：“三年前那笔亏空，签的可是你师父的名字。”
林岚：“所以你宁可烧掉整本账，也要捂住那页？”
"""
    pack = prep_script_review.build_review_pack(script, mode="drama", source_name="mckee.md")
    md = pack["markdown"]
    view_a = md.split("## §2 视图 A")[1].split("## §3 视图 B")[0]
    view_b = md.split("## §3 视图 B")[1].split("## §4 逐句扫描索引基线")[0]

    assert "鸿沟与最小保守行动" in view_a
    assert "真困境与辩证深度" in view_a
    assert "解说弹药化" in view_b

    # Strict View A / View B separation remains intact
    assert "把旧账册推过铁桌" in view_a
    assert "账页少了一张" not in view_a
    assert "账页少了一张" in view_b
    assert "把旧账册推过铁桌" not in view_b

    review = """# 双盲审读意见
VERDICT: PASS

## 第一遍 · 故事逻辑与真戏外科
七轴硬检通过：场内由保守试探受阻裂开鸿沟，升级为底单交锋，具备真困境。

## 第二遍 · 台词推敲耳检
五项硬检通过：三年前亏空作为筹码在当下交锋中打出，符合解说弹药化。

## 逐句扫描索引
S1: L1-L2过
S2: L1-L2过
"""
    res = prep_script_review.verify_review(script, review, require_pass=True)
    assert res["ok"] is True
    assert res["errors"] == []
    assert res["metrics"]["covered_lines"] == 4


def test_mckee_structure_and_entrypoints_sync():
    p_entry = subprocess.run(
        [sys.executable, str(SCRIPTS / "build_entrypoints.py"), "--check"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_entry.returncode == 0, p_entry.stdout + "\n" + p_entry.stderr

    p_struct = subprocess.run(
        [sys.executable, str(SCRIPTS / "validate_structure.py")],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_struct.returncode == 0, p_struct.stdout + "\n" + p_struct.stderr

    skill_lines = len((ROOT / "SKILL.md").read_text(encoding="utf-8").splitlines())
    assert skill_lines <= 90, f"SKILL.md exceeded 90 lines: {skill_lines}"
