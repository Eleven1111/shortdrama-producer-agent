"""Phase 4 tests: creative ledger delivery loop, series dual-ledger, mandatory monetization, and Experiment 3."""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
SERIES = ROOT / "packs" / "series"
for _p in (str(SCRIPTS), str(SERIES)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import runs  # noqa: E402
import world_state_check  # noqa: E402


def _make_run(run_id: str, concept_id: str, objective: str = "conversion", **extra) -> dict:
    base = {
        "run_id": run_id,
        "case": "ad_skincare_proof",
        "shot": "shot_01",
        "backend": "demo",
        "prompt_sha": "a" * 64,
        "refs_sha": ["b" * 64],
        "rules_version": "5.7.0",
        "cost": 2.0,
        "wait_s": 5.0,
        "human_s": 3.0,
        "content_type": "ad",
        "concept_id": concept_id,
        "hook_type": "pain_hook",
        "brand_first_appear_s": 1.2,
        "objective": objective,
        "placement": "douyin_9x16",
        "win_condition": "CPA 低于 30 元",
        "min_sample_size": 1000,
    }
    base.update(extra)
    return base


def _base_series(**meta_overrides) -> dict:
    meta = {
        "title": "暗潮契约",
        "format": "vertical_microdrama_9x16",
        "monetization": "free_ad",
        "target_episodes": 6,
        "current_ep": 3,
        "language_market": "zh-CN",
    }
    meta.update(meta_overrides)
    return {
        "project_meta": meta,
        "timeline_clock": {"current_day": 1, "elapsed_hours_since_inciting": 4},
        "characters_state": [{"id": "C1", "known_secrets": ["S1"], "unknown_secrets": ["S2"], "resources": []}],
        "chekhov_props": [],
        "used_twist_mechanisms": [
            {"ep": 1, "mechanism": "physical_sabotage", "summary": "打翻红酒掩护调包"},
            {"ep": 2, "mechanism": "rule_backfire", "summary": "双签锁死篡改人"},
        ],
    }


def test_runs_new_reject_reasons_and_creative_field_validation(tmp_path: pathlib.Path):
    log = tmp_path / "runs.jsonl"
    for idx, reason in enumerate(("incomprehensible", "no_empathy", "unclear_brand", "unconvincing_claim")):
        rid = f"r_{idx}"
        runs.append_run(log, _make_run(rid, "C1"))
        runs.review(log, rid, "Lin", 5, reject=reason)
    m = runs.metrics(runs.read_runs(log))
    for reason in ("incomprehensible", "no_empathy", "unclear_brand", "unconvincing_claim"):
        assert m["reject_reasons"][reason] == 1

    # Invalid optional creative / delivery fields must fail validation
    for bad in (
        _make_run("b1", "C1", content_type="podcast"),
        _make_run("b2", "C1", objective="likes"),
        _make_run("b3", "C1", min_sample_size=0),
        _make_run("b4", "C1", delivery={"retention_2s": 1.5}),
        _make_run("b5", "C1", delivery={"spend": -1}),
    ):
        with pytest.raises(ValueError):
            runs.validate(bad)


def test_runs_import_delivery_json_csv_and_concept_report_guards(tmp_path: pathlib.Path):
    log = tmp_path / "runs.jsonl"
    runs.append_run(log, _make_run("r1", "C1", hook_type="pain_hook"))
    runs.append_run(log, _make_run("r2", "C2", hook_type="proof_hook"))

    # JSON import with small sample (<1000) -> winner MUST be 未定
    dlv_json = tmp_path / "dlv_small.json"
    dlv_json.write_text(json.dumps([
        {"run_id": "r1", "spend": 100, "impressions": 200, "views_2s": 100, "views_6s": 40, "conversions": 5},
        {"run_id": "r2", "spend": 100, "impressions": 250, "views_2s": 120, "views_6s": 60, "conversions": 8},
    ]), encoding="utf-8")
    res_imp = runs.import_delivery(log, dlv_json)
    assert res_imp["updated"] == 2
    rep_small = runs.concept_report(runs.read_runs(log), objective="conversion", min_sample=1000)
    assert rep_small["status"] == "undecided"
    assert rep_small["winner"] == "未定"

    # CSV import raising sample above threshold -> decided with non-formula disclaimer
    dlv_csv = tmp_path / "dlv_full.csv"
    dlv_csv.write_text(
        "run_id,spend,impressions,views_2s,views_6s,conversions,shares,brand_lift\n"
        "r1,300,1500,900,450,15,20,0.05\n"
        "r2,200,1600,1040,560,20,35,0.08\n",
        encoding="utf-8",
    )
    runs.import_delivery(log, dlv_csv)
    rep_full = runs.concept_report(runs.read_runs(log), objective="conversion", min_sample=1000)
    assert rep_full["status"] == "decided"
    assert rep_full["winner"] == "C2"
    assert rep_full["primary_metric"] == "cpa"
    assert "不构成通用爆款公式" in rep_full["note"]

    # Mixed objectives without filter -> undecided
    runs.append_run(log, _make_run("r3", "C3", objective="brand_memory"))
    rep_mixed = runs.concept_report(runs.read_runs(log))
    assert rep_mixed["status"] == "undecided"
    assert rep_mixed["winner"] == "未定"

    # Unknown run_id preserves original file atomically
    before = log.read_bytes()
    with pytest.raises(ValueError, match="unknown run_id"):
        runs.import_delivery(log, [{"run_id": "nope", "spend": 10}])
    assert log.read_bytes() == before


def test_world_state_mandatory_monetization_and_all_four_modes():
    st_missing = _base_series()
    del st_missing["project_meta"]["monetization"]
    res_miss = world_state_check.validate_world_state(st_missing)
    assert any("monetization 必填" in e for e in res_miss["errors"])

    for mode in ("free_ad", "paid_paywall", "membership", "branded_custom"):
        st = _base_series(monetization=mode, brand="晨雾", brand_role="关键道具")
        res = world_state_check.validate_world_state(st)
        assert res["errors"] == [], f"mode={mode} errors={res['errors']}"
        assert res["metrics"]["monetization_profile"]["mode"] == mode


def test_world_state_suspense_debts_dual_ledger():
    # Clean paid debt passes
    st_ok = _base_series()
    st_ok["suspense_debts"] = [
        {"debt_id": "D1", "question": "谁在茶里下毒", "opened_ep": 1, "paid_ep": 2, "status": "paid"},
        {"debt_id": "D2", "question": "真遗嘱藏在哪", "opened_ep": 2, "status": "open"},
    ]
    res_ok = world_state_check.validate_world_state(st_ok)
    assert res_ok["errors"] == []
    assert res_ok["warnings"] == []
    assert res_ok["metrics"]["suspense_debts"] == {"total": 2, "open": 1, "paid": 1, "abandoned": 0}

    # Time paradox + 3-ep unpaid cadence WARN + finale clearance ERROR
    st_bad = _base_series(current_ep=6, target_episodes=6)
    st_bad["suspense_debts"] = [
        {"debt_id": "D1", "question": "谁动了印章", "opened_ep": 3, "paid_ep": 1, "status": "paid"},
        {"debt_id": "D2", "question": "谁寄出密信", "opened_ep": 4, "status": "open"},
        {"debt_id": "D3", "question": "门外是谁", "opened_ep": 5, "status": "open"},
        {"debt_id": "D4", "question": "账本去哪了", "opened_ep": 6, "status": "open"},
    ]
    res_bad = world_state_check.validate_world_state(st_bad)
    errs = "\n".join(res_bad["errors"])
    warns = "\n".join(res_bad["warnings"])
    assert "悬念欠账时间悖论" in errs
    assert "完结前悬念欠账未清零" in errs
    assert "只借不还" in warns


def test_exp3_rotating_fake_tags_on_eating_noodles_blocked():
    st = _base_series()
    st["used_twist_mechanisms"] = [
        {"ep": i, "mechanism": f"mech_variant_{i}", "summary": "两人坐在小摊一起安静吃面"}
        for i in range(1, 7)
    ]
    st["episode_plan"] = [
        {"ep": i, "event": "两人坐在小摊一起安静吃面", "cliffhanger_type": f"hook_{i}"}
        for i in range(1, 7)
    ]
    res = world_state_check.validate_world_state(st)
    errs = "\n".join(res["errors"])
    assert "疑似换标签伪造反转多样性" in errs
    assert "疑似换标签复用重复剧情" in errs


def test_runs_concept_report_cli_smoke(tmp_path: pathlib.Path):
    log = tmp_path / "runs.jsonl"
    runs.append_run(log, _make_run("r1", "C1"))
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "runs.py"), "--log", str(log), "concept-report", "--objective", "conversion"],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    data = json.loads(proc.stdout)
    assert data["status"] == "undecided"
    assert data["winner"] == "未定"
