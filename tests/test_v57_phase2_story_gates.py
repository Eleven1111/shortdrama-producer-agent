"""Phase 2 story blind-read, 10-pair calibration, originality & anti-slop evidence tests."""
from __future__ import annotations

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import audit_evidence  # noqa: E402
import preflight  # noqa: E402
import prep_script_review  # noqa: E402
import review_lab  # noqa: E402


NOODLE_SCRIPT = """### 第一场 · 面馆
内景 · 街边面馆 · 夜
△ 两人面对面坐着吃面，热气升起。
甲：“这面还挺筋道的。”
乙：“嗯，我常来这家吃。”
甲：“汤也不咸。”
乙：“下次还可以再来。”
"""

REVERSED_SCRIPT = """### 第一场 · 会议室
内景 · 会议室 · 午
△ 阿杰把带刻痕的封条拍在桌上，盯住老赵。
阿杰：“昨晚只有你有钥匙。”
老赵：“你别血口喷人。”
### 第二场 · 茶水间
内景 · 茶水间 · 早
△ 阿杰发现红封条笔记本被调包，指尖摸到陌生刻痕。
阿杰：“这不是我昨天封的那台。”
"""


def test_story_calibration_10_pairs_9_grants_blocking_8_is_advisory(tmp_path: pathlib.Path):
    pairs = review_lab.load_story_calibration_pairs()
    assert len(pairs) == 10
    cal_dir = tmp_path / "cal"
    exp = review_lab.export_story_calibration(cal_dir, "reader_a")
    assert exp["total_pairs"] == 10
    pub_pairs = json.loads((cal_dir / "public" / "pairs.json").read_text(encoding="utf-8"))["pairs"]
    assert all(set(p.keys()) == {"pair_id", "A", "B"} for p in pub_pairs)

    key = json.loads((cal_dir / "private_key.json").read_text(encoding="utf-8"))["pairs"]
    # 9/10 -> blocking_authority=True
    ans_9 = {pid: {"pick": meta["better"] if i < 9 else ("B" if meta["better"] == "A" else "A"), "reason": "ok"} for i, (pid, meta) in enumerate(sorted(key.items()))}
    r9_path = tmp_path / "resp9.json"
    r9_path.write_text(json.dumps({"reader_id": "reader_a", "answers": ans_9}), encoding="utf-8")
    cert9 = review_lab.score_story_calibration(cal_dir, r9_path)
    assert cert9["score"] == 9
    assert cert9["blocking_authority"] is True
    assert cert9["mode"] == "blocking"
    assert cert9["p_value"] < 0.02

    # 8/10 -> advisory only
    ans_8 = {pid: {"pick": meta["better"] if i < 8 else ("B" if meta["better"] == "A" else "A"), "reason": "ok"} for i, (pid, meta) in enumerate(sorted(key.items()))}
    r8_path = tmp_path / "resp8.json"
    r8_path.write_text(json.dumps({"reader_id": "reader_a", "answers": ans_8}), encoding="utf-8")
    cert8 = review_lab.score_story_calibration(cal_dir, r8_path)
    assert cert8["score"] == 8
    assert cert8["blocking_authority"] is False
    assert cert8["mode"] == "advisory"


def test_exp1_noodle_and_reversed_scripts_blocked_only_when_calibrated():
    blind_bad_noodle = {
        "segments": [
            {"segment_index": 1, "questions": {"what_happened": "两人吃面闲聊", "next_prediction": "吃完走人", "who_care": "无", "want_continue": False}},
        ],
        "audience_state": [
            {"beat": "S1", "knows": "在吃面", "expects": "继续吃", "cares": "无", "change": "无", "debt": "无"},
        ],
        "summary": {"recall_accurate": True, "twist_detected": False, "debts_paid_off": None},
    }
    blind_bad_rev = {
        "segments": [
            {"segment_index": 1, "questions": {"what_happened": "摊牌但不知封条来历", "next_prediction": "未知", "who_care": "阿杰", "want_continue": False}},
            {"segment_index": 2, "questions": {"what_happened": "突然倒回发现封条", "next_prediction": "无", "who_care": "阿杰", "want_continue": False}},
        ],
        "summary": {"recall_accurate": False, "twist_detected": True, "prior_clue_cited": "", "debts_paid_off": False},
    }

    uncal = {"score": 8, "total": 10, "blocking_authority": False}
    cal = {"score": 9, "total": 10, "blocking_authority": True}

    # Uncalibrated -> advisory warnings only, NOT blocking
    res_noodle_adv = prep_script_review.verify_blind_read(NOODLE_SCRIPT, blind_bad_noodle, calibration=uncal)
    assert res_noodle_adv["ok"] is True
    assert res_noodle_adv["errors"] == []
    assert len(res_noodle_adv["warnings"]) >= 2

    # Calibrated -> blocked!
    res_noodle_blk = prep_script_review.verify_blind_read(NOODLE_SCRIPT, blind_bad_noodle, calibration=cal)
    assert res_noodle_blk["ok"] is False
    assert any("零变化拍" in e for e in res_noodle_blk["errors"])
    assert any("无任何关心对象" in e for e in res_noodle_blk["errors"])

    res_rev_blk = prep_script_review.verify_blind_read(REVERSED_SCRIPT, blind_bad_rev, calibration=cal)
    assert res_rev_blk["ok"] is False
    assert any("复述不准确" in e for e in res_rev_blk["errors"])
    assert any("前文线索" in e for e in res_rev_blk["errors"])
    assert any("欠账未兑现" in e for e in res_rev_blk["errors"])

    # <=30s short-film minimum story check
    res_30s_bad = prep_script_review.verify_blind_read(
        NOODLE_SCRIPT,
        {"summary": {"short_film_30s": {"recognizable_person_situation": True, "active_problem": False, "visible_change": False, "visible_result": False}}},
        calibration=cal,
        duration_s=20,
    )
    assert res_30s_bad["ok"] is False
    assert any("≤30s" in e for e in res_30s_bad["errors"])

    res_mood_ok = prep_script_review.verify_blind_read(
        NOODLE_SCRIPT,
        {"summary": {"viewing_experience": "雨声与暖光形成安静舒适的慢节奏停留感"}},
        calibration=cal,
        duration_s=20,
        content_type="mood",
    )
    assert res_mood_ok["ok"] is True


def test_exp2_perfunctory_review_rejected():
    perfunctory = """# 审读报告
VERDICT: PASS

## 第一遍 · 故事逻辑与真戏外科
好

## 第二遍 · 台词推敲耳检
好

## 逐句扫描索引
S1: L1-L4过
"""
    res = prep_script_review.verify_review(NOODLE_SCRIPT, perfunctory, require_pass=True)
    assert res["ok"] is False
    assert any("第一遍" in e and "敷衍" in e for e in res["errors"])
    assert any("第二遍" in e and "敷衍" in e for e in res["errors"])

    pack = prep_script_review.build_review_pack(NOODLE_SCRIPT, mode="drama")
    assert "## §5 观众状态表" in pack["markdown"]
    assert "| 拍号 | 知道 | 期待 | 在乎 | 变化 | 欠账 |" in pack["markdown"]


def test_originality_check_8_continuations():
    chosen = {"mechanism": "fake_death_insurance", "summary": "主角伪造死亡骗取保险金反杀"}
    cliche_8 = [
        {"mechanism": "fake_death_insurance", "summary": "假死骗保"},
        {"mechanism": "fake_death_insurance", "summary": "伪造身亡拿理赔"},
        {"mechanism": "fake_death_insurance", "summary": "假死设局"},
        {"mechanism": "poison_tea", "summary": "茶里下毒"},
        {"mechanism": "hidden_camera", "summary": "偷拍曝光"},
        {"mechanism": "twin_swap", "summary": "双胞胎互换"},
        {"mechanism": "lost_will", "summary": "藏起遗嘱"},
        {"mechanism": "blackmail", "summary": "匿名勒索"},
    ]
    res_bad = prep_script_review.check_originality(chosen, cliche_8)
    assert res_bad["ok"] is False
    assert res_bad["hits"] == 3

    fresh_8 = [
        {"mechanism": "time_loop_alarm", "summary": "利用停摆座钟错位时间差"},
        {"mechanism": "poison_tea", "summary": "茶里下毒"},
        {"mechanism": "hidden_camera", "summary": "偷拍曝光"},
        {"mechanism": "twin_swap", "summary": "双胞胎互换"},
        {"mechanism": "lost_will", "summary": "藏起遗嘱"},
        {"mechanism": "blackmail", "summary": "匿名勒索"},
        {"mechanism": "alibi_receipt", "summary": "一张外卖小票揭穿谎言"},
        {"mechanism": "locked_room", "summary": "密室冰块融化"},
    ]
    res_ok = prep_script_review.check_originality(chosen, fresh_8)
    assert res_ok["ok"] is True
    assert res_ok["hits"] == 0

    with pytest.raises(ValueError, match="8"):
        prep_script_review.check_originality(chosen, fresh_8[:4])


def test_exp11_audit_evidence_rejects_short_filler_and_adds_story_checks(tmp_path: pathlib.Path):
    film = tmp_path / "f.mp4"
    film.write_bytes(b"video")
    sha = audit_evidence.manifest_hash({"stub": 1})
    import hashlib
    vsha = hashlib.sha256(film.read_bytes()).hexdigest()
    m = {"audit_policy": "evidence-v1", "meta": {"content_type": "drama"}}
    probes = {
        "video_sha256": vsha,
        "manifest_hash": audit_evidence.manifest_hash(m),
        "content_type": "drama",
        "auto_flags": [],
        "cut_review": {},
        "ledger_verified": True,
        "media": {"duration_s": 30},
    }
    pp = tmp_path / "physical_probes.json"
    pp.write_text(json.dumps(probes), encoding="utf-8")
    req = audit_evidence.required_checks(probes)
    assert {"story_causal_recall", "story_dropoff", "story_payoff"} <= set(req)

    # Experiment 11: "00:01 看着还行" must be rejected
    verdict = audit_evidence.verdict_template(probes, pp)
    verdict["evidence"] = {k: "00:01 看着还行" for k in req}
    errs = audit_evidence.verify_evidence(verdict, tmp_path, vsha, m)
    assert errs
    assert any("看着还行" in e for e in errs)

    # Valid distinct observations pass
    verdict["evidence"] = {k: f"00:{i+1:02d} 实看复核 {k} 镜头因果清晰无穿帮" for i, k in enumerate(req)}
    assert audit_evidence.verify_evidence(verdict, tmp_path, vsha, m) == []

    # Ad probes require ad_brand_attribution & ad_claim_visual_proof instead of story_*
    ad_probes = dict(probes, content_type="ad")
    ad_req = audit_evidence.required_checks(ad_probes)
    assert {"ad_brand_attribution", "ad_claim_visual_proof"} <= set(ad_req)
    assert "story_causal_recall" not in ad_req
