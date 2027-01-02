"""Regression tests for all §5 CRITICAL and WARN review findings."""
from __future__ import annotations

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
AD_PACK = ROOT / "packs" / "ad-creative"
SERIES = ROOT / "packs" / "series"
for _p in (str(SCRIPTS), str(AD_PACK), str(SERIES)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import ad_gate  # noqa: E402
import audit_evidence  # noqa: E402
import audit_pack  # noqa: E402
import compliance_check  # noqa: E402
import preflight  # noqa: E402
import prep_script_review  # noqa: E402
import runs  # noqa: E402
import script_lint  # noqa: E402
import world_state_check  # noqa: E402


def test_crit1_claims_ledger_blocks_short_substring_bypass():
    mf = {
        "meta": {"content_type": "ad"},
        "compliance": {
            "ai_disclosure": {"enabled": True, "explicit_label": "AI生成内容", "position": "top-right", "duration_s": 3.0},
            "claims": [
                {"text": "有效", "evidence_ref": "LAB-1", "scope": "general"},
                {"text": "第一", "evidence_ref": "LAB-2", "scope": "general"},
            ],
        },
    }
    txt = "旁白：100%有效，全国第一，提升99%有效！"
    res = compliance_check.check_compliance(mf, txt, stage="pre-render")
    assert res["ok"] is False
    errs = "\n".join(res["errors"])
    assert "100%有效" in errs
    assert "99%有效" in errs


def test_crit2_ad_identity_rejects_negated_prose():
    mf = {
        "meta": {"content_type": "ad"},
        "commercial": {"has_shopping_link": True, "cta": "去购买"},
        "compliance": {
            "disclosures": ["纯分享，非广告"],
            "ai_disclosure": {"enabled": True, "explicit_label": "AI生成内容", "position": "top-right", "duration_s": 3.0},
        },
    }
    res = compliance_check.check_compliance(mf, "旁白：真实体验分享，我们绝不接【广告】。", stage="pre-render")
    assert res["ok"] is False
    assert any("广告" in e for e in res["errors"])

    # Positive control: structured ad_identity enabled passes
    mf_ok = json.loads(json.dumps(mf))
    mf_ok["compliance"]["ad_identity"] = {"enabled": True, "label": "广告"}
    res_ok = compliance_check.check_compliance(mf_ok, "旁白：真实体验分享。", stage="pre-render")
    assert not any("互联网广告管理办法" in e for e in res_ok["errors"])


def test_crit3_script_and_deliver_check_evidence_file_on_disk(tmp_path: pathlib.Path):
    mf = {
        "meta": {"content_type": "ad", "aspect_ratio": "9:16"},
        "commercial": {"brand": "晨雾", "objective": "conversion", "cta": "领首购装"},
        "compliance": {
            "ai_disclosure": {"enabled": True, "explicit_label": "AI生成内容", "position": "top-right", "duration_s": 3.0},
            "claims": [{"text": "温和洁面", "evidence_file": "DOES_NOT_EXIST.pdf", "scope": "n=30"}],
        },
    }
    scr_res = preflight.check_script_stage(
        "# content_type: ad\n旁白（VO）：温和洁面。",
        manifest=mf,
        base_dir=tmp_path,
    )
    assert any("证据文件不存在" in e for e in scr_res["errors"])

    # Deliver-stage check_compliance with base_dir catches missing file
    dlv_res = compliance_check.check_compliance(mf, stage="deliver", base_dir=tmp_path)
    assert any("证据文件不存在" in e for e in dlv_res["errors"])

    # Positive control when file exists
    ev = tmp_path / "proof.pdf"
    ev.write_bytes(b"%PDF-1.4")
    mf["compliance"]["claims"][0]["evidence_file"] = "proof.pdf"
    ok_res = preflight.check_script_stage(
        "# content_type: ad\n旁白（VO）：温和洁面。",
        manifest=mf,
        base_dir=tmp_path,
    )
    assert ok_res["errors"] == []


def test_crit4_drama_cannot_evade_freeze_hold_with_end_card_role():
    manifest = {
        "meta": {"content_type": "drama"},
        "shots": [{"id": "s1", "duration": 10.0, "post": {"role": "end_card"}}],
    }
    _, _, _, _, hold_wins = audit_pack._segments_from_inputs(10.0, manifest, None)
    assert hold_wins == []

    # Positive control: ad with end_card role gets exempt hold window
    ad_manifest = {
        "meta": {"content_type": "ad"},
        "shots": [{"id": "s1", "duration": 3.0, "post": {"role": "end_card"}}],
    }
    _, _, _, _, ad_holds = audit_pack._segments_from_inputs(3.0, ad_manifest, None)
    assert ad_holds == [(0.0, 3.0)]


def test_crit5_blind_read_fails_closed_on_none_and_checks_total_10():
    script = "### 第一场\n内景 · 书房 · 夜\n△ 门响。\n甲：“谁？”\n"
    # Fake total=100 must NOT grant blocking authority
    fake_cal = {"score": 9, "total": 100, "blocking_authority": True}
    blind_none = {
        "segments": [{"questions": {"what_happened": "敲门", "next_prediction": "开门", "who_care": "甲", "want_continue": True}}],
        "summary": {"recall_accurate": None, "debts_paid_off": None},
    }
    adv = prep_script_review.verify_blind_read(script, blind_none, calibration=fake_cal)
    assert adv["gate_mode"] == "advisory"
    assert any("recall_accurate" in w for w in adv["warnings"])

    # Real calibrated 9/10 cert MUST fail closed on None summary fields
    real_cal = {"score": 9, "total": 10, "blocking_authority": True}
    blk = prep_script_review.verify_blind_read(script, blind_none, calibration=real_cal)
    assert blk["gate_mode"] == "blocking"
    assert blk["ok"] is False
    assert any("recall_accurate" in e for e in blk["errors"])
    assert any("debts_paid_off" in e for e in blk["errors"])

    # Positive control: calibrated drama passes with explicit True fields
    blind_ok = {
        "segments": [{"questions": {"what_happened": "甲在书房听见敲门", "next_prediction": "甲会起身看门", "who_care": "甲", "want_continue": True}}],
        "summary": {"recall_accurate": True, "debts_paid_off": True, "twist_detected": False},
    }
    ok_res = prep_script_review.verify_blind_read(script, blind_ok, calibration=real_cal)
    assert ok_res["ok"] is True and ok_res["errors"] == []


def test_warns_matrix_variants_originality_retention_and_headers():
    # Empty variants dicts rejected by ad_gate
    empty_variants_matrix = {
        "concepts": [
            {"id": "C1", "audience_situation": "早起通勤", "buying_motive": "省时", "narrative_format": "对比", "hooks": ["A", "B"]},
            {"id": "C2", "audience_situation": "深夜加班", "buying_motive": "舒缓", "narrative_format": "微剧", "hooks": ["C", "D"]},
            {"id": "C3", "audience_situation": "出差旅行", "buying_motive": "便携", "narrative_format": "开箱", "hooks": ["E", "F"]},
        ],
        "variants": [{}, {}, {}, {}, {}, {}],
    }
    assert ad_gate.check_concept_matrix(empty_variants_matrix)["ok"] is False

    # Empty chosen_twist raises in check_originality
    with pytest.raises(ValueError, match="chosen_twist"):
        prep_script_review.check_originality("", ["x"] * 8)

    # Pooled retention ignores rows missing views_2s
    rows = [
        {"concept_id": "C1", "objective": "brand_memory", "delivery": {"impressions": 1000, "views_2s": 600, "brand_lift": 0.1}},
        {"concept_id": "C1", "objective": "brand_memory", "delivery": {"impressions": 1000, "brand_lift": 0.1}},
        {"concept_id": "C2", "objective": "brand_memory", "delivery": {"impressions": 1000, "views_2s": 500, "brand_lift": 0.05}},
    ]
    rep = runs.concept_report(rows, objective="brand_memory", min_sample=1000)
    c1 = next(c for c in rep["concepts"] if c["concept_id"] == "C1")
    assert c1["retention_2s"] == 0.6

    # Invalid # content_type: header errors in preflight
    typo_res = preflight.check_script_stage("# content_type: typo\n甲：“你好。”\n")
    assert any("非法 # content_type" in e for e in typo_res["errors"])

    # Standalone script_lint reads # content_type: ad header
    vo_ad = "# content_type: ad\n△ 镜前涂抹。\n旁白（VO）：晨雾洁面。\n旁白（VO）：洗净不拔干。\n旁白（VO）：点击领装。\n"
    assert script_lint.lint_script(vo_ad)["metrics"]["content_type"] == "ad"
    assert script_lint.lint_script(vo_ad)["errors"] == []

    # branded_drama requires ad_brand_attribution alongside story_* checks
    bd_keys = audit_evidence.required_checks({"content_type": "branded_drama", "cut_review": {}})
    assert "story_causal_recall" in bd_keys and "ad_brand_attribution" in bd_keys

    # free_ad receives zero fire/paywall reference_notes even when fire ratio != 25-35%
    st_free = {
        "project_meta": {"title": "t", "monetization": "free_ad", "current_ep": 1, "target_episodes": 10},
        "timeline_clock": {"current_day": 1, "elapsed_hours_since_inciting": 0},
        "characters_state": [],
        "chekhov_props": [],
        "used_twist_mechanisms": [],
    }
    outline = "\n".join(f"第{i}集《平淡》| | 推进" for i in range(1, 11))
    ws_free = world_state_check.validate_world_state(st_free, outline_text=outline)
    assert ws_free["metrics"]["reference_notes"] == []


def test_extra_positive_controls_30s_and_overseas():
    # 1. <=30s 4-item passing blind-read control
    cal = {"score": 9, "total": 10, "blocking_authority": True}
    ok_30s = prep_script_review.verify_blind_read(
        "### 第一场\n△ 她摘下口罩。\n甲：“怕洗干。”\n",
        {
            "summary": {
                "short_film_30s": {
                    "recognizable_person_situation": True,
                    "active_problem": True,
                    "visible_change": True,
                    "visible_result": True,
                }
            }
        },
        calibration=cal,
        duration_s=15,
    )
    assert ok_30s["ok"] is True and ok_30s["errors"] == []

    # 2. EU + US-NY compliant positive control
    eu_ny_ok = compliance_check.check_compliance(
        {
            "meta": {"content_type": "ad", "aspect_ratio": "9:16"},
            "compliance": {
                "markets": ["CN", "EU", "US-NY"],
                "has_synthetic_performer": True,
                "synthetic_performer_disclosure": {"enabled": True, "label": "Synthetic performer"},
                "ai_disclosure": {
                    "enabled": True,
                    "explicit_label": "AI生成内容",
                    "position": "top-right",
                    "start_s": 0,
                    "duration_s": 3.0,
                    "font_size_px": 54,
                    "implicit_metadata": True,
                },
            },
        },
        stage="pre-render",
    )
    assert eu_ny_ok["ok"] is True and eu_ny_ok["errors"] == []


def test_delta_reaudit_fixes_prerender_cli_and_ad_identity_disabled(tmp_path: pathlib.Path):
    import subprocess

    # 1. preflight.py --stage pre-render CLI must work with both --manifest and positional arg
    mf_path = tmp_path / "manifest.json"
    mf_path.write_text(
        json.dumps({
            "meta": {"content_type": "ad", "aspect_ratio": "9:16"},
            "commercial": {"brand": "晨雾", "objective": "conversion", "cta": "领首购装"},
            "compliance": {
                "ai_disclosure": {"enabled": True, "explicit_label": "AI生成内容", "position": "top-right", "duration_s": 3.0},
            },
            "shots": [{"id": "s1", "duration": 5}],
        }, ensure_ascii=False),
        encoding="utf-8",
    )
    p1 = subprocess.run(
        [sys.executable, str(SCRIPTS / "preflight.py"), "--stage", "pre-render", "--manifest", str(mf_path), "--skip-file-check"],
        capture_output=True, text=True, check=False,
    )
    assert p1.returncode == 0, p1.stdout + p1.stderr
    p2 = subprocess.run(
        [sys.executable, str(SCRIPTS / "preflight.py"), str(mf_path), "--stage", "pre-render", "--skip-file-check"],
        capture_output=True, text=True, check=False,
    )
    assert p2.returncode == 0, p2.stdout + p2.stderr

    # 2. ad_identity enabled=False with label="广告" must be blocked
    mf_disabled = {
        "meta": {"content_type": "ad"},
        "commercial": {"has_shopping_link": True, "cta": "去购买"},
        "compliance": {
            "ad_identity": {"enabled": False, "label": "广告"},
            "ai_disclosure": {"enabled": True, "explicit_label": "AI生成内容", "position": "top-right", "duration_s": 3.0},
        },
    }
    res_dis = compliance_check.check_compliance(mf_disabled, stage="pre-render")
    assert res_dis["ok"] is False
    assert any("互联网广告管理办法" in e for e in res_dis["errors"])

    # 3. preflight.check_deliver_stage uses finding term == "implicit_metadata"
    video = tmp_path / "no_aigc.mp4"
    video.write_bytes(b"not-a-valid-mp4")
    verdict = tmp_path / "verdict.json"
    verdict.write_text(json.dumps({
        "verdict": "PASS",
        "independent_auditor": True,
        "critical_count": 0,
        "video_sha256": preflight._sha256_file(video),
        "teardown": {"active_gpu_sessions": 0, "active_autopilot_jobs": 0},
    }), encoding="utf-8")
    dlv = preflight.check_deliver_stage(
        video, verdict,
        manifest={
            "meta": {"content_type": "ad"},
            "compliance": {
                "ai_disclosure": {"enabled": True, "explicit_label": "AI生成内容", "position": "top-right", "duration_s": 3.0},
            },
        },
        allow_legacy_verdict=True,
    )
    assert dlv["metrics"]["ai_disclosure_verified"] is False


