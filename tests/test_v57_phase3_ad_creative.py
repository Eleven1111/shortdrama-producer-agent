"""Phase 3 tests: ad-creative pack, Experiment 5, Experiment 7 corpus, and 20-case benchmark."""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
AD_PACK = ROOT / "packs" / "ad-creative"
RETRIEVAL = ROOT / "packs" / "seedance-retrieval"
for _p in (str(SCRIPTS), str(AD_PACK), str(RETRIEVAL)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import ad_gate  # noqa: E402
import benchmark_compile  # noqa: E402
import preflight  # noqa: E402
import runs  # noqa: E402
import seedance_search  # noqa: E402


def _valid_brief(**overrides) -> dict:
    base = {
        "brand": "晨雾",
        "objective": "conversion",
        "audience_situation": "戴口罩通勤后摘下照镜子的上班族",
        "category_entry_point": "早上洗脸与晚上卸口罩洁面时刻",
        "barrier": "怕洗完皮肤紧绷发干",
        "single_proposition": "洗净但不拔干",
        "verifiable_proof": "实验报告 LAB-2026-01（n=30 成人试用）",
        "brand_assets": {"sound": "双音清脆短音", "pack": "琥珀色洁面瓶"},
        "cta": "领首购装",
        "platform_placement": "抖音 9:16 竖屏信息流",
        "guardrails": "禁用绝对化用语与治疗功效宣称",
    }
    base.update(overrides)
    return base


def test_brief_validation_and_completion_rate_block():
    ok = ad_gate.check_brief(_valid_brief())
    assert ok["ok"] is True
    assert ok["errors"] == []
    assert ok["warnings"] == []
    assert ok["metrics"]["has_sonic_asset"] is True

    # Missing fields block
    missing = _valid_brief()
    del missing["verifiable_proof"]
    del missing["guardrails"]
    res_miss = ad_gate.check_brief(missing)
    assert res_miss["ok"] is False
    assert any("verifiable_proof" in e and "guardrails" in e for e in res_miss["errors"])

    # Conversion with completion_rate as primary KPI blocks
    res_kpi = ad_gate.check_brief(_valid_brief(primary_kpi="completion_rate"))
    assert res_kpi["ok"] is False
    assert any("完播率" in e for e in res_kpi["errors"])

    # Missing sonic asset warns for brand_memory / conversion
    res_nosonic = ad_gate.check_brief(_valid_brief(brand_assets={"pack": "琥珀色洁面瓶"}))
    assert res_nosonic["ok"] is True
    assert any("声音线索" in w for w in res_nosonic["warnings"])


def test_exp5_no_brand_no_product_ad_blocked_in_script_and_prerender(tmp_path: pathlib.Path):
    empty_ad = """### 第一场 · 街道
外景 · 街道 · 日
旁白（VO）：今天阳光很好，我们一起感受更美好的生活方式吧。
"""
    # 1. Direct ad_gate
    gate_res = ad_gate.check_ad_script(empty_ad, content_type="ad")
    assert gate_res["ok"] is False
    joined = "\n".join(gate_res["errors"])
    assert "品牌" in joined
    assert "商业目标" in joined
    assert "产品" in joined or "行动引导" in joined

    # 2. preflight --stage script
    scr_res = preflight.check_script_stage(empty_ad, content_type="ad")
    assert any("品牌" in e for e in scr_res["errors"])
    assert any("商业目标" in e for e in scr_res["errors"])

    # 3. preflight --stage pre-render
    bad_mf = {
        "meta": {"content_type": "ad", "aspect_ratio": "9:16"},
        "shots": [{"id": "s1", "duration": 5}],
    }
    pr_res = preflight.check_prerender_stage(bad_mf, tmp_path, skip_file_check=True)
    assert any("品牌" in e for e in pr_res["errors"])
    assert any("商业目标" in e for e in pr_res["errors"])

    # 4. Positive control: valid commercial ad with substantiated claim passes
    good_ad = """# content_type: ad
# brand: 晨雾
# objective: conversion
# cta: 领首购装
### 第一场 · 电梯镜前
内景 · 电梯间 · 早
旁白（VO）：晨雾洁面，洗净不拔干，点击领首购装。
"""
    good_mf = {
        "meta": {"content_type": "ad", "aspect_ratio": "9:16"},
        "commercial": {"brand": "晨雾", "objective": "conversion", "cta": "领首购装"},
        "compliance": {
            "ai_disclosure": {"enabled": True, "explicit_label": "AI生成内容", "position": "top-right", "duration_s": 3.0},
            "claims": [{"text": "不拔干", "evidence_ref": "LAB-2026-01", "scope": "n=30 成人试用"}],
        },
        "shots": [{"id": "s1", "duration": 5}],
    }
    good_scr = preflight.check_script_stage(good_ad, manifest=good_mf)
    assert good_scr["errors"] == []

    good_pr = preflight.check_prerender_stage(good_mf, tmp_path, skip_file_check=True)
    assert good_pr["errors"] == []


def test_three_creative_tests_and_organic_share_exception():
    # Failing swap & removal & attribution
    bad = ad_gate.check_ad_script(
        brief=_valid_brief(objective="brand_memory"),
        creative_tests={
            "brand_swap_passed": False,
            "product_removal_passed": False,
            "blind_attribution_passed": False,
        },
    )
    assert bad["ok"] is False
    errs = "\n".join(bad["errors"])
    assert "换牌测试" in errs
    assert "删除测试" in errs
    assert "归因测试" in errs

    # organic_share late-brand exception accepts full_watch_attribution_passed
    org_ok = ad_gate.check_ad_script(
        brief=_valid_brief(objective="organic_share"),
        creative_tests={
            "brand_swap_passed": True,
            "product_removal_passed": True,
            "brand_late_reveal": True,
            "full_watch_attribution_passed": True,
        },
        require_tests=True,
    )
    assert org_ok["ok"] is True
    assert org_ok["errors"] == []
    assert any("organic_share" in w for w in org_ok["warnings"])

    # Missing tests blocked when require_tests=True
    miss = ad_gate.check_ad_script(brief=_valid_brief(), creative_tests={}, require_tests=True)
    assert miss["ok"] is False
    assert len(miss["errors"]) == 3


def test_concept_matrix_3x2_and_pseudo_variant_rejection():
    good_matrix = {
        "concepts": [
            {
                "id": "C1",
                "audience_situation": "早高峰戴口罩照镜子",
                "buying_motive": "怕拔干",
                "narrative_format": "痛点实测",
                "hooks": ["摘口罩看见勒痕", "朋友催拍合照"],
            },
            {
                "id": "C2",
                "audience_situation": "出差酒店行李精简",
                "buying_motive": "省事便携",
                "narrative_format": "行李开箱对比",
                "hooks": ["登机口液体超量", "洗手间一瓶搞定"],
            },
            {
                "id": "C3",
                "audience_situation": "深夜加班回家卸妆",
                "buying_motive": "快速舒缓",
                "narrative_format": "情绪反转微剧",
                "hooks": ["对着屏幕叹气", "一按泡沫秒治愈"],
            },
        ],
        "variants": [
            {"concept_id": "C1", "hook": "摘口罩看见勒痕", "body_cache_key": "c1_body"},
            {"concept_id": "C1", "hook": "朋友催拍合照", "body_cache_key": "c1_body"},
            {"concept_id": "C2", "hook": "登机口液体超量", "body_cache_key": "c2_body"},
            {"concept_id": "C2", "hook": "洗手间一瓶搞定", "body_cache_key": "c2_body"},
            {"concept_id": "C3", "hook": "对着屏幕叹气", "body_cache_key": "c3_body"},
            {"concept_id": "C3", "hook": "一按泡沫秒治愈", "body_cache_key": "c3_body"},
        ],
    }
    res_ok = ad_gate.check_concept_matrix(good_matrix)
    assert res_ok["ok"] is True
    assert res_ok["errors"] == []
    assert res_ok["metrics"]["distinct_concepts"] == 3
    assert res_ok["metrics"]["variant_count"] == 6
    assert res_ok["metrics"]["shared_body_reuse_count"] == 3

    # Pseudo-variant changing only caption/color/CTA fails
    bad_matrix = json.loads(json.dumps(good_matrix))
    bad_matrix["concepts"][1] = {
        "id": "C2",
        "audience_situation": "早高峰戴口罩照镜子",
        "buying_motive": "怕拔干",
        "narrative_format": "痛点实测",
        "diff_only": ["caption", "color", "cta"],
        "hooks": ["换字幕版A", "换颜色版B"],
    }
    res_bad = ad_gate.check_concept_matrix(bad_matrix)
    assert res_bad["ok"] is False
    assert any("不计为新概念" in e for e in res_bad["errors"])


def test_exp7_retrieval_corpus_returns_ad_hits(tmp_path: pathlib.Path):
    bm = seedance_search.BM25(seedance_search.CORPUS, cache_path=str(tmp_path / "ad.sqlite"))
    assert bm.N == 1082
    queries = {
        "咖啡广告": "ad_coffee_brand_memory",
        "护肤卖点": "ad_skincare_cleanser_proof",
        "口播带货": "ad_talking_head_live_commerce",
        "品牌短剧": "ad_branded_microdrama_prop",
    }
    for q, expected_folder in queries.items():
        hits = bm.search(q, 3)
        assert len(hits) >= 1, f"expected hits for {q}"
        assert any(h["folder"] == expected_folder for h in hits), (
            f"query {q!r} top3={[h['folder'] for h in hits]} missing {expected_folder}"
        )


def test_benchmark_20_cases_and_cli_smoke(tmp_path: pathlib.Path):
    assert len(runs.cases()) == 20
    assert len(runs.cases(suite="core")) == 10
    assert len(runs.cases(suite="ad")) == 6
    assert len(runs.cases(suite="story")) == 4

    compiled = benchmark_compile.build(tmp_path / "bench")
    assert compiled["errors"] == []
    assert compiled["cases"] == 20
    assert compiled["dialects_checked"] == 60
    assert compiled["verified_ref_lists"] == 80

    brief_path = tmp_path / "brief.json"
    brief_path.write_text(json.dumps(_valid_brief(), ensure_ascii=False), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(AD_PACK / "ad_gate.py"), "check-brief", str(brief_path), "--json"],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert json.loads(proc.stdout)["ok"] is True
