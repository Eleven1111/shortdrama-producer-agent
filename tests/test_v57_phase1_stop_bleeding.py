"""Phase 1 stop-bleeding & compliance regression tests (experiments 4, 6, 8, 9, 10)."""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import assemble  # noqa: E402
import audit_pack  # noqa: E402
import compile_manifest  # noqa: E402
import compliance_check  # noqa: E402
import preflight  # noqa: E402
import script_lint  # noqa: E402


def test_exp4_vo_cleanser_ad_and_dialogue_parallel_downgrade():
    ad_script = """### 第一场 · 电梯镜前
内景 · 电梯间 · 早
△ 女孩摘下口罩看见勒痕，包里露出洁面瓶。
旁白（VO）：每天戴口罩闷出油光，洗脸又怕紧绷发干。
旁白（VO）：晨雾氨基酸洁面，一按出泡，冲净柔软。
旁白（VO）：现在点击链接，领取首购体验装。
"""
    drama_res = script_lint.lint_script(ad_script, mode="drama")
    assert any("旁白/画外音占比过高" in e for e in drama_res["errors"])

    ad_res = script_lint.lint_script(ad_script, mode="ad")
    assert ad_res["errors"] == []
    assert ad_res["metrics"]["content_type"] == "ad"

    bd_res = script_lint.lint_script(ad_script, mode="branded_drama")
    assert not any("旁白/画外音占比过高" in e for e in bd_res["errors"])
    assert any("品牌短剧旁白/画外音占比较高" in w for w in bd_res["warnings"])

    factory_script = """### 第一场 · 车间
内景 · 工厂车间 · 日
厂长：“这不仅仅是订单，更是整个车间三百口人的饭碗。”
"""
    dlg_res = script_lint.lint_script(factory_script, mode="drama")
    assert dlg_res["errors"] == []
    assert any("不仅是…更是" in w for w in dlg_res["warnings"])

    action_bad = """### 第一场 · 车间
△ 这不仅仅是订单，更是厂长的面子。
厂长：“干活吧。”
"""
    act_res = script_lint.lint_script(action_bad, mode="drama")
    assert any("负向排比" in e for e in act_res["errors"])


def test_exp6_health_supplement_compliance_hits_all_high_risk_terms():
    bad_ad = """旁白：这款保健品采用国家级配方，三天根治失眠，全国第一，百分之百有效，保证治疗效果！"""
    res = compliance_check.check_compliance(
        {"meta": {"content_type": "ad"}, "compliance": {"ai_disclosure": {"enabled": True, "explicit_label": "AI生成", "position": "top-right"}}},
        bad_ad,
        stage="pre-render",
    )
    assert res["ok"] is False
    terms = {item["term"] for item in res["human_review_items"]}
    assert any("治疗" in t for t in terms)
    assert any("国家级" in t for t in terms)
    assert any("第一" in t for t in terms)
    assert any("百分之百有效" in t for t in terms)
    assert all(item["action"] == "human_review" for item in res["human_review_items"])
    assert any("未建账功效/排名/数据宣称" in e for e in res["errors"])

    # Clean substantiated claim with evidence file passes claims check
    res_clean = compliance_check.check_compliance(
        {
            "meta": {"content_type": "ad", "aspect_ratio": "9:16"},
            "compliance": {
                "ai_disclosure": {"enabled": True, "explicit_label": "AI生成内容", "position": "top-right", "start_s": 0, "duration_s": 3.0, "font_size_px": 54},
                "claims": [{"text": "临床证明温和洁面", "evidence_ref": "lab-report-2026-01", "scope": "n=30 成人试用"}],
            },
        },
        "旁白：晨雾洁面，临床证明温和洁面。",
        stage="pre-render",
        skip_file_check=True,
    )
    assert res_clean["ok"] is True
    assert res_clean["errors"] == []


def test_exp6_gb45438_ad_identity_and_overseas_rules():
    # Too small font & missing 生成/合成 & duration < 2s & seeding without 广告
    mf = {
        "meta": {"content_type": "ad", "aspect_ratio": "9:16"},
        "commercial": {"ad_format": "种草测评", "has_shopping_link": True, "cta": "领首购装"},
        "compliance": {
            "markets": ["CN", "EU", "US-NY"],
            "has_synthetic_performer": True,
            "ai_disclosure": {
                "enabled": True,
                "explicit_label": "辅助制作",
                "position": "top-right",
                "start_s": 1.0,
                "duration_s": 1.0,
                "font_size_px": 20,
                "implicit_metadata": False,
            },
        },
    }
    res = compliance_check.check_compliance(mf, stage="pre-render")
    errs = "\n".join(res["errors"])
    assert "start_s=0" in errs
    assert "duration_s=1.0" in errs
    assert "生成" in errs and "合成" in errs
    assert "54px" in errs
    assert "广告" in errs
    assert "欧盟" in errs
    assert "纽约州" in errs


def test_exp8_compile_manifest_preserves_commercial_and_compliance_fields(tmp_path: pathlib.Path):
    shots_md = """# content_type: ad
# brand: 晨雾
# objective: conversion
# cta: 领首购装
# shot 1 / 2 | ad opening
Duration: 5s. Aspect ratio: 9:16.
Elevator mirror scene.
# shot 2 / 2 | ad end card
# edit: {"role": "end_card"}
Duration: 3s. Aspect ratio: 9:16.
Packshot hold.
"""
    sidecar = {
        "brand": "晨雾",
        "objective": "conversion",
        "cta": "领首购装",
        "claims": [{"text": "温和洁面", "evidence_ref": "LAB-01", "scope": "成人肌"}],
        "disclosures": ["AI生成内容", "广告"],
        "compliance": {
            "ai_disclosure": {"enabled": True, "explicit_label": "AI生成内容", "position": "top-right"},
            "ad_identity": {"enabled": True, "label": "广告"},
            "has_shopping_link": True,
        },
    }
    mf = compile_manifest.compile_bundle(shots_md, tmp_path, title="晨雾洁面", sidecar=sidecar)
    loaded = json.loads((tmp_path / "production_manifest.json").read_text(encoding="utf-8"))
    assert loaded["meta"]["content_type"] == "ad"
    assert loaded["content_type"] == "ad"
    for field in ("brand", "objective", "cta", "claims", "disclosures"):
        assert loaded[field] == sidecar[field]
    assert loaded["commercial"]["brand"] == "晨雾"
    assert loaded["commercial"]["objective"] == "conversion"
    assert loaded["commercial"]["cta"] == "领首购装"
    assert loaded["compliance"]["ai_disclosure"]["enabled"] is True
    assert loaded["shots"][1]["post"]["role"] == "end_card"

    with pytest.raises(ValueError, match="content_type"):
        compile_manifest.compile_bundle("# content_type: invalid_type\n# shot 1 / 1 | x\nDuration: 5s.", tmp_path)


def test_exp9_ai_disclosure_allowed_while_decorative_badge_blocked(tmp_path: pathlib.Path):
    # AI disclosure passes pre-render
    mf_ai = {
        "meta": {"content_type": "ad", "aspect_ratio": "9:16", "medium": "drama"},
        "commercial": {"brand": "晨雾", "objective": "conversion", "cta": "领首购装"},
        "compliance": {
            "ai_disclosure": {"enabled": True, "explicit_label": "AI生成内容", "position": "top-right", "duration_s": 3.0},
        },
        "shots": [{"id": "s1", "duration": 5, "post": {"badge_overlay": False}}],
    }
    res_ai = preflight.check_prerender_stage(mf_ai, tmp_path, skip_file_check=True)
    assert res_ai["errors"] == []

    # Decorative badge_overlay=true is STILL blocked even for ad
    mf_bad = json.loads(json.dumps(mf_ai))
    mf_bad["shots"][0]["post"]["badge_overlay"] = True
    res_bad = preflight.check_prerender_stage(mf_bad, tmp_path, skip_file_check=True)
    assert any("badge_overlay=true" in e for e in res_bad["errors"])


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="requires ffmpeg/ffprobe")
def test_exp10_ad_end_card_3s_static_hold_exempt_but_drama_still_flagged(tmp_path: pathlib.Path):
    # Build 2s moving + 3s static clip
    clip = tmp_path / "ad_tail.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc=s=320x180:r=24:d=2",
            "-f", "lavfi", "-i", "color=c=0x112233:s=320x180:r=24:d=3",
            "-f", "lavfi", "-i", "sine=f=440:r=48000:d=5",
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
            "-map", "[v]", "-map", "2:a",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            str(clip),
        ],
        check=True,
    )
    # 1. Ad with 3s static end shot -> NO FREEZE_HOLD
    ad_mf = {
        "meta": {"content_type": "ad", "aspect_ratio": "16:9", "width": 320, "height": 180, "preset": "ultrafast"},
        "shots": [
            {"id": "s1", "duration": 2, "video_file": clip.name, "post": {"trim_in": 0, "trim_out": 2}},
            {"id": "s2", "duration": 3, "video_file": clip.name, "post": {"trim_in": 2, "trim_out": 5}},
        ],
    }
    ad_mp = tmp_path / "ad_manifest.json"
    ad_mp.write_text(json.dumps(ad_mf), encoding="utf-8")
    ad_out = tmp_path / "ad_master.mp4"
    ad_res = assemble.assemble_film(ad_mp, ad_out, width=320, height=180, preset="ultrafast")
    ad_pack = tmp_path / "ad_pack"
    audit_pack.generate_audit_pack(ad_out, ad_pack, manifest_path=ad_mp, ledger_path=pathlib.Path(ad_res["ledger"]))
    ad_probes = json.loads((ad_pack / "physical_probes.json").read_text(encoding="utf-8"))
    assert ad_probes["content_type"] == "ad"
    assert ad_probes["freezes_over_2s"] == []
    assert not any(f["code"] == "FREEZE_HOLD" for f in ad_probes["auto_flags"])

    # 2. Drama with identical 3s static end shot -> FREEZE_HOLD CRITICAL
    dr_mf = json.loads(json.dumps(ad_mf))
    dr_mf["meta"]["content_type"] = "drama"
    dr_mp = tmp_path / "dr_manifest.json"
    dr_mp.write_text(json.dumps(dr_mf), encoding="utf-8")
    dr_out = tmp_path / "dr_master.mp4"
    dr_res = assemble.assemble_film(dr_mp, dr_out, width=320, height=180, preset="ultrafast")
    dr_pack = tmp_path / "dr_pack"
    audit_pack.generate_audit_pack(dr_out, dr_pack, manifest_path=dr_mp, ledger_path=pathlib.Path(dr_res["ledger"]))
    dr_probes = json.loads((dr_pack / "physical_probes.json").read_text(encoding="utf-8"))
    assert dr_probes["content_type"] == "drama"
    assert any(f["code"] == "FREEZE_HOLD" for f in dr_probes["auto_flags"])

    # 3. Verify GB 45438-2025 badge font default >= 5% short side on 1080x1920
    badge_png = tmp_path / "badge_1080.png"
    assemble.render_ai_disclosure_badge(badge_png, "AI生成", width=1080, height=1920)
    assert badge_png.is_file()
    from PIL import Image
    im = Image.open(badge_png)
    bbox = im.getbbox()
    assert bbox is not None
    # Box height must be >= 54px (5% of 1080)
    assert (bbox[3] - bbox[1]) >= 54
