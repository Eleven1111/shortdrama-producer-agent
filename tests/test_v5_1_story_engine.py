#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v5.1 第一性原理故事与台词引擎回归及带负控变异测试（100% 合成脱敏夹具）。"""
from __future__ import annotations

import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import preflight  # noqa: E402
import prep_script_review  # noqa: E402
import script_lint  # noqa: E402


# ---------------------------------------------------------------------------
# 1. script_lint PPT-fragmentation & UI-crutch structural mutations
# ---------------------------------------------------------------------------
def test_script_lint_ppt_fragmentation_and_ui_crutch_mutation():
    ppt_bad = """### 第一场 · 门禁
内景 · 大厅 · 早
△ 门禁屏闪出 `AUTH_DENIED`，前台抬头张望。
前台：“权限不对？”

### 第二场 · 工位
内景 · 二楼 · 午
△ 屏幕弹出 `SYNC_DONE` 与 `ENV_READY`，阿伟合上盖子。

### 第三场 · 走廊
内景 · 走廊 · 晚
△ 手机跳出 `ALERT_HIGH` 和 `TOKEN_EXPIRED` 两条弹窗。
阿伟：“坏了。”

### 第四场 · 地下室
内景 · 机房 · 夜
△ 面板红字闪烁 `FAIL_OVER` 与 `WIPE_OK`，门灯熄灭。

### 第五场 · 天台
内景 · 通道 · 凌晨
△ 警报灯照亮 `AUDIT_LOCKED` 提示框，众人沉默。

### 第六场 · 办公室
内景 · 办公室 · 早
△ 桌面上摊开 `CASE_CLOSED` 文件夹。
主管：“都看清楚了。”
"""
    red = script_lint.lint_script(ppt_bad, mode="drama")
    warns = "\n".join(red["warnings"])
    assert red["metrics"]["scene_count"] == 6
    assert red["metrics"]["interactive_scene_count"] == 0
    assert red["metrics"]["ppt_scene_ratio"] >= 0.70
    assert red["metrics"]["ui_popup_count"] >= 7
    assert "PPT 节点式碎片结构" in warns
    assert "屏幕/文档 UI 标签" in warns

    dramatic_good = """### 第一场 · 茶水间试探
内景 · 研发部茶水间 · 傍晚
△ 老赵端着马克杯靠在微波炉旁，桌角放着一只贴了红封条的银色笔记本袋。
阿杰：“真给封啦？”
老赵：“省得他们天天查日志。电脑全换了，钥匙也单独锁着。”
阿杰：“那上周那版补丁的签字人，还写你名字？”
老赵：“你先把今天测试跑完，署名的事下周再说。”

### 第二场 · 深夜办公室
内景 · 研发工位 · 深夜
△ 屏幕右下角弹出一次 `SYNC_DONE` 提示。阿杰把优盘拔下塞回裤兜，老赵端着冷茶推门进来。
老赵：“这么晚还不走？”
阿杰：“跑个本地校验，省得明天又背锅。”
老赵：“行，锁门记得卡实。”

### 第三场 · 会议室摊牌
内景 · 冷白会议室 · 次日早
△ 审计员把两张门禁记录推到玻璃桌中央，老赵抬眼盯住阿杰。
审计员：“昨晚两点进过机房？”
阿杰：“我十一点就打卡出去了。”
审计员：“你工卡是出去了，可签字记录用的是你桌上的钥匙。”
"""
    green = script_lint.lint_script(dramatic_good, mode="drama")
    assert green["errors"] == []
    assert green["warnings"] == []
    assert green["metrics"]["scene_count"] == 3
    assert green["metrics"]["interactive_scene_count"] == 3
    assert green["metrics"]["ui_popup_count"] <= 5


# ---------------------------------------------------------------------------
# 2. script_lint general month-recap & compressed-bulletin mutations
# ---------------------------------------------------------------------------
def test_script_lint_general_month_recap_and_bulletin_mutation():
    telegraph_bad = """### 第一场 · 办公室
内景 · 办公室 · 早
主管：“三月合同泄密了。”
主管：“全员换新卡配密钥，妥了。”
阿杰：“插件带毒。系统失守。”
"""
    red = script_lint.lint_script(telegraph_bad, mode="drama")
    assert red["metrics"]["telegraph_hits"] >= 3
    assert any("压缩电报体/报月份案情摘要" in w for w in red["warnings"])

    spoken_good = """### 第一场 · 办公室
内景 · 办公室 · 早
老赵（画外）：“那件事其实上个月就埋了雷，只是没人当回事。”
主管：“这事上个月就翻篇了，别提了。”
阿杰：“门没锁，直接进。”
老赵：“茶凉了。你走吧。”
"""
    green = script_lint.lint_script(spoken_good, mode="drama")
    assert green["errors"] == []
    assert green["warnings"] == []
    assert green["metrics"]["telegraph_hits"] == 0


# ---------------------------------------------------------------------------
# 3. prep_script_review.py dual-blind view isolation & verify mutations
# ---------------------------------------------------------------------------
SAMPLE_SCRIPT = """### 第一场 · 档案室
内景 · 地下档案室 · 夜
△ 铁柜门半掩，台灯照着一叠潮湿单据，表面印着 `LOCKED_LOG`。
阿强：“门没锁，谁刚进来过？”
阿梅：“风吹的吧。你先看那张签收单。”
阿强：“上面的日期不对。”

### 第二场 · 走廊对峙
内景 · 走廊尽头 · 晨
△ 走廊尽头逆光站着主任，手里攥着两把钥匙。
主任：“昨晚的钥匙，谁最后碰的？”
阿梅：“不是一直在您口袋里吗？”
"""


def test_prep_script_review_isolation_and_verify_mutations():
    pack = prep_script_review.build_review_pack(SAMPLE_SCRIPT, mode="drama", source_name="sample.md")
    md = pack["markdown"]
    assert pack["line_ids"] == ["S1-L1", "S1-L2", "S1-L3", "S2-L1", "S2-L2"]

    # Check View A / View B strict isolation
    view_a = md.split("## §2 视图 A")[1].split("## §3 视图 B")[0]
    view_b = md.split("## §3 视图 B")[1].split("## §4 逐句扫描索引基线")[0]
    assert "铁柜门半掩" in view_a
    assert "门没锁，谁刚进来过" not in view_a
    assert "门没锁，谁刚进来过" in view_b
    assert "铁柜门半掩" not in view_b
    assert "### 3.2 分角色声口汇总" in view_b
    assert "**阿梅**（2 句）" in view_b

    clean_review = """# 双盲审读意见
VERDICT: PASS

## 第一遍 · 故事逻辑与真戏外科
五轴审读全部成立：人物动机自洽，无 UI 依赖，终场存在认知反差。

## 第二遍 · 台词推敲耳检
全片口语自然，无伪缩写、无画面复读，分角色声口可辨。
- `[S1-L1]`【可选】：口语自然，无需改动。

## 逐句扫描索引
S1: L1过, L2过, L3过
S2: L1过, L2过
"""
    ok_res = prep_script_review.verify_review(SAMPLE_SCRIPT, clean_review, require_pass=True)
    assert ok_res["ok"] is True
    assert ok_res["errors"] == []
    assert ok_res["metrics"]["covered_lines"] == 5

    # Mutation A: missing 1 line ID (S2-L2 dropped)
    missing_review = clean_review.replace("S2: L1过, L2过", "S2: L1过")
    res_miss = prep_script_review.verify_review(SAMPLE_SCRIPT, missing_review, require_pass=True)
    assert res_miss["ok"] is False
    assert "S2-L2" in res_miss["metrics"]["missing_ids"]

    # Mutation B: phantom line ID S9-L9
    phantom_review = clean_review.replace("S2: L1过, L2过", "S2: L1过, L2过\nS9: L9过")
    res_ph = prep_script_review.verify_review(SAMPLE_SCRIPT, phantom_review, require_pass=True)
    assert res_ph["ok"] is False
    assert "S9-L9" in res_ph["metrics"]["phantom_ids"]

    # Mutation C: active 【阻断】 fails --require-pass
    blocked_review = clean_review.replace(
        "`[S1-L1]`【可选】：口语自然，无需改动。",
        "`[S1-L1]`【阻断】：疑似报幕腔，须改写。",
    )
    res_blk = prep_script_review.verify_review(SAMPLE_SCRIPT, blocked_review, require_pass=True)
    assert res_blk["ok"] is False
    assert res_blk["metrics"]["active_blockers"] == 1
    assert any("阻断" in e for e in res_blk["errors"])


# ---------------------------------------------------------------------------
# 4. preflight.py --stage script --review subprocess integration
# ---------------------------------------------------------------------------
def test_preflight_stage_script_with_review_cli(tmp_path: pathlib.Path):
    sp = tmp_path / "script.md"
    sp.write_text(SAMPLE_SCRIPT, encoding="utf-8")

    revise_p = tmp_path / "review_revise.md"
    revise_p.write_text(
        """# 审读意见
VERDICT: REVISE
## 第一遍 · 故事逻辑与真戏外科
- 终场信息碰撞不足【阻断】
## 第二遍 · 台词推敲耳检
- `[S1-L1]`【可选】：通顺。
## 逐句扫描索引
S1: L1-L3过
S2: L1-L2过
""",
        encoding="utf-8",
    )
    p_fail = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "preflight.py"),
            str(sp),
            "--stage",
            "script",
            "--review",
            str(revise_p),
            "--strict",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_fail.returncode == 1

    pass_p = tmp_path / "review_pass.md"
    pass_p.write_text(
        """# 审读意见
VERDICT: PASS
## 第一遍 · 故事逻辑与真戏外科
- 逻辑闭环，终场立场反转成立。
## 第二遍 · 台词推敲耳检
- 口语自然，每句均带行动意图。
## 逐句扫描索引
S1: L1-L3过
S2: L1-L2过
""",
        encoding="utf-8",
    )
    p_ok = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "preflight.py"),
            str(sp),
            "--stage",
            "script",
            "--review",
            str(pass_p),
            "--strict",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_ok.returncode == 0, p_ok.stdout + p_ok.stderr
    assert preflight.check_script_stage(SAMPLE_SCRIPT, review_text=pass_p.read_text(encoding="utf-8"))["errors"] == []
