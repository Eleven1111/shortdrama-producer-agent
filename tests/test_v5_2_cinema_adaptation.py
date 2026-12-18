#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v5.2 电影级改编、去修辞物理翻译、机械齐切预警与退役模型硬阻断回归及变异测试。"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import edit_check  # noqa: E402
import preflight  # noqa: E402
import script_lint  # noqa: E402


# ---------------------------------------------------------------------------
# 1. script_lint empty cinematic rhetoric -> physical translation mutation
# ---------------------------------------------------------------------------
def test_script_lint_empty_rhetoric_translation_mutation():
    bad_script = """### 第一场 · 末班地铁
内景 · 地铁车厢 · 夜
△ 车厢气氛特别压抑，镜头要有电影感，氛围感拉满。林岚看到窗外广告牌大惊失色，画面自然过渡到下一场。
林岚：“怎么会这样？”
男人：“门已经锁上了。”
"""
    red = script_lint.lint_script(bad_script, mode="drama")
    warns = "\n".join(red["warnings"])
    assert red["metrics"]["empty_rhetoric_hits"] >= 5
    assert "空洞修辞词" in warns
    assert "空间透视" in warns
    assert "1–3s J/L-Cut" in warns

    good_script = """### 第一场 · 末班地铁
内景 · 地铁车厢 · 夜
△ 车顶冷绿荧光灯闪烁一次，金属车门气动落锁。林岚把折叠整齐的单据揉成一团塞进大衣兜，转身时肩膀撞到门框却没有回头扶稳。
林岚：“下一站不是终点。”
男人：“这趟车直达编组段。”
"""
    green = script_lint.lint_script(good_script, mode="drama")
    assert green["errors"] == []
    assert green["warnings"] == []
    assert green["metrics"]["empty_rhetoric_hits"] == 0


# ---------------------------------------------------------------------------
# 2. edit_check mechanical hard-cut (0 J/L-Cut) mutation + negative controls
# ---------------------------------------------------------------------------
def test_edit_check_mechanical_hard_cut_warning_and_controls():
    all_hard = """# shot 1 / 4 | 场 1 | 衔接: —
# edit: {"scale": "WS", "camera": "static", "cut_type": "hard_cut"}
Duration: 5s. Aspect ratio: 16:9.

# shot 2 / 4 | 场 1 | 衔接: 延续 from shot 1
# edit: {"scale": "MS", "camera": "multi_cut", "cut_type": "hard_cut"}
Duration: 3s. Aspect ratio: 16:9.

# shot 3 / 4 | 场 1 | 衔接: 延续 from shot 2
# edit: {"scale": "CU", "camera": "rack_focus", "cut_type": "hard_cut"}
Duration: 6s. Aspect ratio: 16:9.

# shot 4 / 4 | 场 1 | 衔接: 延续 from shot 3
# edit: {"scale": "ECU", "camera": "pull", "cut_type": "hard_cut"}
Duration: 4s. Aspect ratio: 16:9.
"""
    red = edit_check.check_editorial(edit_check.parse_editorial_shots(all_hard))
    assert red["errors"] == []
    assert red["metrics"]["jl_cuts"] == 0
    assert any("机械齐切" in w for w in red["warnings"])

    with_jl = all_hard.replace(
        '# edit: {"scale": "CU", "camera": "rack_focus", "cut_type": "hard_cut"}',
        '# edit: {"scale": "CU", "camera": "rack_focus", "cut_type": "l_cut"}',
    )
    green = edit_check.check_editorial(edit_check.parse_editorial_shots(with_jl))
    assert green["errors"] == []
    assert green["warnings"] == []
    assert green["metrics"]["jl_cuts"] == 1

    # audio_pre_lap satisfies J/L-Cut without false positive
    with_pre_lap = all_hard.replace(
        '# edit: {"scale": "CU", "camera": "rack_focus", "cut_type": "hard_cut"}',
        '# edit: {"scale": "CU", "camera": "rack_focus", "cut_type": "hard_cut", "audio_pre_lap": 1.5}',
    )
    green_lap = edit_check.check_editorial(edit_check.parse_editorial_shots(with_pre_lap))
    assert green_lap["errors"] == []
    assert green_lap["warnings"] == []
    assert green_lap["metrics"]["jl_cuts"] == 1

    # Unspaced Chinese J-Cut mention in body satisfies check #7
    with_cjk_jl = all_hard.replace(
        "Duration: 6s. Aspect ratio: 16:9.",
        "Duration: 6s. Aspect ratio: 16:9. 采用J-Cut转场提前渗入列车声。",
    )
    green_cjk = edit_check.check_editorial(edit_check.parse_editorial_shots(with_cjk_jl))
    assert green_cjk["errors"] == []
    assert green_cjk["warnings"] == []


# ---------------------------------------------------------------------------
# 3. preflight retired-model blacklist & per-shot multi-model routing
# ---------------------------------------------------------------------------
def test_preflight_blocks_retired_models_and_allows_mixed_active_backends(tmp_path: pathlib.Path):
    base_manifest = {
        "schema_version": "5.0",
        "title": "Mixed Backend Smoke",
        "fps": 24,
        "meta": {
            "backend": "omni",
            "medium": "drama",
            "aspect_ratio": "16:9",
            "version_tag": "v1",
        },
        "shots": [
            {"id": "S01", "duration": 4.0, "backend": "omni", "camera": "static"},
            {"id": "S02", "duration": 18.0, "backend": "seedance", "camera": "pull"},
            {"id": "S03", "duration": 6.0, "backend": "h3", "camera": "rack_focus"},
            {"id": "S04", "duration": 5.0, "backend": "omni", "camera": "push"},
        ],
    }
    ok_res = preflight.check_prerender_stage(base_manifest, tmp_path, skip_file_check=True)
    assert ok_res["errors"] == []

    # Mutate meta.backend to retired model (Sora 2) -> RED
    bad_meta = {**base_manifest, "meta": {**base_manifest["meta"], "backend": "sora-2"}}
    res_meta = preflight.check_prerender_stage(bad_meta, tmp_path, skip_file_check=True)
    assert any("已停用/退市模型硬阻断" in e for e in res_meta["errors"])

    # Mutate single shot model to retired vendor slugs -> RED
    for retired_slug in (
        "veo-3.1-preview",
        "veo-3.1-generate-preview",
        "veo-2.0-generate-001",
        "gen-3-alpha",
        "gen-3-alpha-turbo",
        "runway-act-one",
        "kling-2.1-pro",
        "sora-2-pro",
        "hailuo-2.3-fast",
    ):
        bad_shots = [dict(s) for s in base_manifest["shots"]]
        bad_shots[1]["model"] = retired_slug
        res_shot = preflight.check_prerender_stage({**base_manifest, "shots": bad_shots}, tmp_path, skip_file_check=True)
        assert any("S02" in e and "已停用/退市模型硬阻断" in e for e in res_shot["errors"]), retired_slug

    # Normalized "J-Cut" in manifest editorial metadata must NOT false-trigger 0 J/L-Cut warning
    ed_shots = [
        {"id": "S01", "duration": 5.0, "camera": "static", "editorial": {"scale": "WS", "cut_type": "hard_cut"}},
        {"id": "S02", "duration": 3.0, "camera": "multi_cut", "editorial": {"scale": "MS", "cut_type": "hard_cut"}},
        {"id": "S03", "duration": 6.0, "camera": "rack_focus", "editorial": {"scale": "CU", "cut_type": "J-Cut"}},
        {"id": "S04", "duration": 4.0, "camera": "pull", "editorial": {"scale": "ECU", "cut_type": "hard_cut"}},
    ]
    res_ed = preflight.check_prerender_stage({**base_manifest, "shots": ed_shots}, tmp_path, skip_file_check=True)
    assert res_ed["errors"] == []
    assert not any("机械齐切" in w for w in res_ed["warnings"])

    # Mutate per-shot H3 duration out of bounds (3s < 5s) -> RED
    bad_dur_shots = [dict(s) for s in base_manifest["shots"]]
    bad_dur_shots[2]["duration"] = 3.0
    res_dur = preflight.check_prerender_stage({**base_manifest, "shots": bad_dur_shots}, tmp_path, skip_file_check=True)
    assert any("S03" in e and "MiniMax H3" in e for e in res_dur["errors"])


# ---------------------------------------------------------------------------
# 4. v5.2 structure & entrypoint consistency check
# ---------------------------------------------------------------------------
def test_v5_2_validate_structure_passes():
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "validate_structure.py")],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + "\n" + proc.stderr
    version = json.loads((ROOT / "manifest.json").read_text())["version"]
    assert f"v{version}" in proc.stdout
