#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v5.6 增量门禁、单源模型规格、场记补盲、返修重抽账本与缓存修复回归测试（含正/负控）。"""
from __future__ import annotations

import json
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import compile_manifest  # noqa: E402
import continuity_check  # noqa: E402
import craft_lint  # noqa: E402
import flow_batch  # noqa: E402
import model_specs  # noqa: E402
import omni_check  # noqa: E402
import pipeline  # noqa: E402
import preflight  # noqa: E402
import validate_structure  # noqa: E402


class TestV56FlowVeoGates(unittest.TestCase):
    # --- U1: craft_lint & omni_check 6 new failure-mode guards ---

    def test_u1_start_frame_static_framing_conflict_and_negative_control(self):
        bad = "Wide establishing shot of a neon alley. Slow dolly in as rain falls."
        _, w_bad = craft_lint.lint_craft(bad, profile="omni", has_start_frame=True)
        self.assertTrue(any("首帧模式" in w for w in w_bad), w_bad)

        # Negative control: motion-only description with start_frame stays clean
        good = "Slow dolly in as rain streaks across the wet asphalt and the woman turns her head."
        _, w_good = craft_lint.lint_craft(good, profile="omni", has_start_frame=True)
        self.assertFalse(any("首帧模式" in w for w in w_good), w_good)

    def test_u1_ots_listener_face_pollution_and_rear_only_control(self):
        bad = (
            "Over-the-shoulder medium shot. Man frozen in shock visible at frame edge left in soft focus, "
            "semi-rimless glasses, stunned expression, gaze fixed on her."
        )
        _, w_bad = craft_lint.lint_craft(bad, profile="omni")
        self.assertTrue(any("过肩镜" in w for w in w_bad), w_bad)

        good = (
            "Over-the-shoulder medium shot. The back of his head and shoulders visible at frame edge left "
            "in soft focus, shirt collar seen from behind, facing away from camera toward her."
        )
        _, w_good = craft_lint.lint_craft(good, profile="omni")
        self.assertFalse(any("过肩镜" in w for w in w_good), w_good)

        # Edge: mixed rear cue + foreground facial expression must still be caught
        mixed = (
            "Over-the-shoulder medium shot. Back of his shoulders at frame edge left in soft focus, "
            "semi-rimless glasses and stunned expression visible."
        )
        _, w_mixed = craft_lint.lint_craft(mixed, profile="omni")
        self.assertTrue(any("过肩镜" in w for w in w_mixed), w_mixed)

    def test_u1_silent_clip_language_and_mouth_trigger(self):
        bad_lang = "Static shot of an empty hallway. No dialogue, ambient sound only. Audio language: Chinese."
        e_lang, _ = craft_lint.lint_craft(bad_lang, profile="veo", duration=8)
        self.assertTrue(any("Audio language" in e for e in e_lang), e_lang)

        bad_mouth = "Close-up of a man listening. No dialogue. His mouth opens slightly as if about to speak."
        _, w_mouth = craft_lint.lint_craft(bad_mouth, profile="veo", duration=8)
        self.assertTrue(any("嘴部开启" in w for w in w_mouth), w_mouth)

        # Negative control: Stillness Anchor "lips remain gently closed" must NOT false-trigger
        good_still = (
            "Static close-up, face and shoulders still, lips remain gently closed, "
            "only her gaze shifts quietly leftward. No dialogue, ambient sound only."
        )
        e_ok, w_ok = craft_lint.lint_craft(good_still, profile="veo", duration=8)
        self.assertEqual(e_ok, [])
        self.assertFalse(any("嘴部开启" in w for w in w_ok), w_ok)

    def test_u1_dialogue_midline_ellipsis_and_period(self):
        bad_ell = "Static close-up. She says: I wanted to tell you... never mind."
        _, w1 = craft_lint.lint_craft(bad_ell, profile="omni")
        self.assertTrue(any("省略号" in w for w in w1), w1)

        bad_per = "Static close-up. She says: We leave at dawn. Bring the key."
        _, w2 = craft_lint.lint_craft(bad_per, profile="omni")
        self.assertTrue(any("句中句号" in w for w in w2), w2)

        good = "Static close-up. She says: We leave at dawn, bring the key."
        _, w3 = craft_lint.lint_craft(good, profile="omni")
        self.assertFalse(any("省略号" in w or "句中句号" in w for w in w3), w3)

    def test_u1_text_bleed_tokens_implicit_memory_and_tripod(self):
        bad = (
            "Duration: 6s. 9:16. Single continuous shot, no scene cuts. "
            "Locked tripod shot in (Market Lane), 4100K fluorescent light, jacket #9F2B68, "
            "the same vendor still wet from earlier stands by the counter."
        )
        errs, warns, _ = omni_check.check_one(bad, version="1.2-flash")
        self.assertTrue(any("4100K" in e for e in errs), errs)
        self.assertTrue(any("#9F2B68" in e for e in errs), errs)
        self.assertTrue(any("括号场景标签" in w for w in warns), warns)
        self.assertTrue(any("tripod" in w for w in warns), warns)
        self.assertTrue(any("隐式记忆词" in w for w in warns), warns)

    def test_u1_beat_timeline_gap_and_final_beat_overload(self):
        bad_tl = (
            "[0-2s] She steps into the doorway.\n"
            "[4-6s] She runs across the street and then fights two guards."
        )
        _, warns = craft_lint.lint_craft(bad_tl, profile="omni", duration=6)
        self.assertTrue(any("空洞" in w for w in warns), warns)
        self.assertTrue(any("末拍" in w for w in warns), warns)

        good_tl = (
            "[0-2s] She steps into the doorway.\n"
            "[2-4s] She pauses and listens to footsteps.\n"
            "[4-6s] Hold on her face as her hair settles quietly."
        )
        e_ok, w_ok = craft_lint.lint_craft(good_tl, profile="omni", duration=6)
        self.assertEqual(e_ok, [])
        self.assertFalse(any("空洞" in w or "末拍" in w for w in w_ok), w_ok)

    # --- U2 & U3: Veo profile, model_specs single source & Stage 4 aggregation ---

    def test_u2_u3_veo_profile_and_negative_polarity(self):
        bad_veo = (
            "Reference image 1, Reference image 2, Reference image 3, Reference image 4. "
            "He walks through the door. Static shot."
        )
        errs, warns = craft_lint.lint_craft(
            bad_veo,
            profile="veo",
            duration=6,
            resolution="1080p",
            aspect_ratio="9:16",
            ref_count=4,
            negative=["no text", "no subtitles"],
        )
        self.assertTrue(any("必须使用 8s" in e for e in errs), errs)
        self.assertTrue(any("上限为 3 张" in e for e in errs), errs)
        self.assertTrue(any("目标房间" in w for w in warns), warns)
        self.assertTrue(any("纯名词" in w for w in warns), warns)

        # Text-only ref count heuristic (ref_count=None) emits WARN only, never double-counting
        e_two, w_two = craft_lint.lint_craft(
            "Reference image 1: hero. Reference image 2: bag. No dialogue.",
            profile="veo",
            duration=8,
        )
        self.assertEqual(e_two, [])
        self.assertEqual(w_two, [])
        e_four, w_four = craft_lint.lint_craft(
            "@image1 @image2 @image3 @image4. No dialogue.",
            profile="veo",
            duration=8,
        )
        self.assertEqual(e_four, [])
        self.assertTrue(any("疑似提及 4 张" in w for w in w_four), w_four)

        # Runway drop_positive_only warning
        rw_warns = model_specs.lint_negative_polarity(["morphing", "blur"], "runway")
        self.assertTrue(any("忽略负面提示词" in w for w in rw_warns), rw_warns)

    def test_u2_pipeline_stage4_aggregates_craft_lint(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            tdp = pathlib.Path(td)
            mpath = tdp / "production_manifest.json"
            manifest = {
                "meta": {"backend": "veo-3.1-fast", "aspect_ratio": "9:16"},
                "shots": [
                    {
                        "id": "shot_01",
                        "duration": 8,
                        "aspect_ratio": "9:16",
                        "body": "Static shot at 4100K light. No dialogue, ambient sound only.",
                        "negative": ["no subtitles"],
                    }
                ],
            }
            mpath.write_text(json.dumps(manifest), encoding="utf-8")
            res = pipeline.run_stage("4", manifest_path=mpath, skip_file_check=True)
            self.assertFalse(res["ok"])
            self.assertTrue(any("[CRAFT:veo]" in e and "4100K" in e for e in res["errors"]), res["errors"])
            self.assertTrue(any("纯名词" in w for w in res["warnings"]), res["warnings"])

    # --- U4: continuity_check Cast-in-Look & two-handed prop stowage ---

    def test_u4_continuity_cast_and_prop_stowage(self):
        doc = """
# shot 1 / 2 | 场 1 走廊 | 衔接: —
# cast: [@Lin]
# start state: @Lin 手持铜钥匙站在铁门前
# end state: @Lin 攀爬铁梯翻墙
# start continuity: {"prop.key.holder": "in_hand"}
@Lin climbs the iron ladder with both hands while looking at @Chen across the yard.
@Guard (off-screen) shouts from outside.

# shot 2 / 2 | 场 1 走廊 | 衔接: 延续 from shot 1
# cast: [@Lin, @Chen]
# start state: @Lin 攀爬铁梯翻墙后落地
# end state: @Lin 面向 @Chen 站定
@Lin pockets the key before climbing down to meet @Chen.
"""
        shots = continuity_check.parse_shots(doc)
        errs, warns = continuity_check.check(shots)
        self.assertEqual(errs, [])
        # @Chen missing from shot 1 # cast -> WARN; @Guard has (off-screen) -> exempted!
        self.assertTrue(any("Chen" in w and "# cast" in w for w in warns), warns)
        self.assertFalse(any("Guard" in w for w in warns), warns)
        # Shot 1 holds key + climbs without stowing -> WARN
        self.assertTrue(any("双手动作" in w for w in warns), warns)

    # --- U5: flow_batch diff-plan regeneration impact ledger & compliance wording ---

    def test_u5_diff_plan_ledger_and_compliance_wording(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            tdp = pathlib.Path(td)
            old_m = {
                "shots": [
                    {"id": "shot_01", "duration": 6, "body": "Woman enters cafe.", "end_state": "by door"},
                    {"id": "shot_02", "duration": 6, "body": "Woman picks up red mug.", "end_state": "holding mug"},
                    {"id": "shot_03", "duration": 6, "body": "Man reacts across table.", "end_state": "man frowns"},
                    {"id": "shot_04", "duration": 6, "body": "Close-up of coffee cup.\nNo music.", "end_state": "cup still"},
                ]
            }
            new_m = {
                "shots": [
                    {"id": "shot_01", "duration": 6, "body": "Woman enters cafe.", "end_state": "by door"},
                    {"id": "shot_02", "duration": 6, "body": "Woman drops red mug on floor.", "end_state": "mug shattered"},
                    {"id": "shot_03", "duration": 6, "body": "Man reacts across table.", "end_state": "man frowns"},
                    {"id": "shot_04", "duration": 6, "body": "Close-up of coffee cup.\nNo music.\nNo subtitles.", "end_state": "cup still"},
                    {"id": "shot_05", "duration": 6, "body": "Waiter sweeps shards.", "end_state": "clean floor"},
                ]
            }
            ledger = flow_batch.diff_batch_plan(old_m, new_m, tdp)
            by_id = {r["id"]: r["verdict"] for r in ledger["shots"]}
            self.assertEqual(by_id["shot_01"], "KEEP")
            self.assertEqual(by_id["shot_02"], "REGENERATE")
            self.assertEqual(by_id["shot_03"], "CHECK")  # neighbor handoff changed!
            self.assertEqual(by_id["shot_04"], "CHECK")  # reinforcement-only line added!
            self.assertEqual(by_id["shot_05"], "GENERATE")

            # Edge: negative-only field edit must classify as CHECK, not KEEP
            neg_old = {"shots": [{"id": "s1", "duration": 6, "body": "Static shot.", "negative": ["blur"]}]}
            neg_new = {"shots": [{"id": "s1", "duration": 6, "body": "Static shot.", "negative": ["blur", "subtitles"]}]}
            neg_ledger = flow_batch.diff_batch_plan(neg_old, neg_new, tdp)
            self.assertEqual(neg_ledger["shots"][0]["verdict"], "CHECK")

        # Audit P0 compliance check: minor_or_age_word must NOT suggest disguising minors as adults
        findings = flow_batch.scan_safety_words("A 12-year-old boy sits at a desk.", shot_id="s1")
        self.assertTrue(findings)
        for f in findings:
            self.assertNotIn("young woman", f["suggestion"])
            self.assertIn("人工确认", f["suggestion"])

    # --- Audit P0: pipeline keyframe cache recursive refs[] hashing & TTS provider key ---

    def test_p0_cache_key_hashes_nested_refs_list_and_tts_provider(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            tdp = pathlib.Path(td)
            ref_img = tdp / "char_v1.png"
            ref_img.write_bytes(b"IMG_V1_BYTES")
            k1 = pipeline.cache_key_for_item("keyframe", {"id": "s1", "prompt": "p", "refs": ["char_v1.png"]}, tdp)
            ref_img.write_bytes(b"IMG_V2_MODIFIED_BYTES")
            k2 = pipeline.cache_key_for_item("keyframe", {"id": "s1", "prompt": "p", "refs": ["char_v1.png"]}, tdp)
            self.assertNotEqual(k1, k2, "Changing ref image content at same path MUST invalidate keyframe cache key")

            t1 = pipeline.cache_key_for_item("tts", {"text": "hi", "provider": "minimax", "model": "speech-02-hd"})
            t2 = pipeline.cache_key_for_item("tts", {"text": "hi", "provider": "gemini", "model": "gemini-3.8-flash-tts"})
            self.assertNotEqual(t1, t2)

    # --- Audit Remediation Regression Suite (C01-C11, W01-W58) ---

    def test_c01_c02_w22_w28_model_resolution_variants_and_safety(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            tdp = pathlib.Path(td)
            # C01: unknown model on flow must NOT bypass flow's 3-15s and 16:9/9:16 guardrails
            m_c01 = {
                "meta": {"backend": "flow", "aspect_ratio": "9:16"},
                "shots": [{"id": "s1", "duration": 16, "model": "custom-omni", "aspect_ratio": "1:1", "body": "Single continuous shot."}],
            }
            pr1 = preflight.check_prerender_stage(m_c01, tdp, skip_file_check=True)
            self.assertTrue(any("越界" in e for e in pr1["errors"]), pr1["errors"])
            self.assertTrue(any("不支持画幅 `1:1`" in e for e in pr1["errors"]), pr1["errors"])
            self.assertTrue(any("未知模型 `custom-omni`" in w for w in pr1["warnings"]), pr1["warnings"])

            # C02: shot backend=flow must NOT override project meta.model=veo-3.1-fast
            m_c02 = {
                "meta": {"backend": "flow", "model": "veo-3.1-fast"},
                "shots": [{"id": "s1", "backend": "flow", "duration": 5, "body": "No dialogue."}],
            }
            pr2 = preflight.check_prerender_stage(m_c02, tdp, skip_file_check=True)
            self.assertTrue(any("4/6/8s" in e for e in pr2["errors"]), pr2["errors"])

            # W22: version-specific limits (kling-3.0 <=15s, seedance-2.0 <=15s, wan-3.0 <=30s, veo-3.1-lite no extend)
            self.assertTrue(model_specs.validate_shot_spec("kling-3.0", duration=29)[0])
            self.assertTrue(model_specs.validate_shot_spec("seedance-2.0", duration=30)[0])
            self.assertTrue(model_specs.validate_shot_spec("wan-3.0", duration=45)[0])
            self.assertTrue(model_specs.validate_shot_spec("veo-3.1-lite", duration=8, mode="extend")[0])

            # W23: H3 non-standard aspect ratio is WARN, not hard ERROR
            h3_e, h3_w = model_specs.validate_shot_spec("h3", duration=6, aspect_ratio="21:9")
            self.assertEqual(h3_e, [])
            self.assertTrue(h3_w)

            # W24: NaN / inf / string duration / negative ref_count return structured errors without raising
            for bad_d in (float("nan"), float("inf"), "8s", -1):
                e_d, _ = model_specs.validate_shot_spec("veo", duration=bad_d)
                self.assertTrue(e_d, f"expected error for duration={bad_d!r}")
            self.assertTrue(model_specs.validate_shot_spec("veo", duration=8, ref_count=-1)[0])

            # W26: negativePrompt field supported + Flow safety word advises DELETE, not stripping `no`
            neg_w = model_specs.lint_negative_polarity(["no blood"], "veo-3.1-fast")
            self.assertTrue(any("直接删除" in w for w in neg_w), neg_w)

            # W28: retired models checked first and never resolve as active
            self.assertTrue(model_specs.is_retired_model("veo-3.1-fast-generate-preview"))
            self.assertIsNone(model_specs.resolve_model_key("veo-3.1-fast-generate-preview"))
            self.assertTrue(model_specs.is_retired_model("gemini-omni-1.1"))
            self.assertIsNone(model_specs.resolve_model_key("gemini-omni-1.1"))

    def test_c03_c11_w27_stage4_mixed_dialects_missing_prompt_and_dedup(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            tdp = pathlib.Path(td)
            # C03: 4-shot mixed dialect manifest (Omni / H3 / Seedance / Veo)
            mixed = {
                "meta": {"aspect_ratio": "9:16", "backend": "flow"},
                "shots": [
                    {"id": "s_omni", "model": "omni-1.2-flash", "duration": 6, "body": "Hard cut. 85mm lens. No dialogue."},
                    {"id": "s_h3", "model": "minimax-h3", "duration": 6, "body": "85mm lens. A man stands alone."},
                    {"id": "s_seed", "model": "seedance-2.5", "duration": 6, "body": "A" * 5100},
                    {"id": "s_veo", "model": "veo-3.1-fast", "duration": 8, "body": "Static shot. No dialogue, ambient sound only."},
                ],
            }
            mp = tdp / "mixed.json"
            mp.write_text(json.dumps(mixed), encoding="utf-8")
            st4 = pipeline.run_stage("4", manifest_path=mp, skip_file_check=True)
            self.assertFalse(st4["ok"])
            self.assertTrue(any("DIALECT:omni" in e for e in st4["errors"]), st4["errors"])
            self.assertTrue(any("DIALECT:h3" in e for e in st4["errors"]), st4["errors"])
            self.assertTrue(any("DIALECT:seedance" in e for e in st4["errors"]), st4["errors"])

            # C11: declared missing prompt_file must fail Stage 4 when file checks enabled
            m_miss = {
                "meta": {"aspect_ratio": "9:16", "backend": "flow"},
                "shots": [{"id": "s1", "duration": 6, "prompt_file": "prompts/missing.txt"}],
            }
            mp_miss = tdp / "miss.json"
            mp_miss.write_text(json.dumps(m_miss), encoding="utf-8")
            st_miss = pipeline.run_stage("4", manifest_path=mp_miss, skip_file_check=False)
            self.assertFalse(st_miss["ok"])
            self.assertTrue(any("prompt_file 缺失" in e for e in st_miss["errors"]), st_miss["errors"])

            # W27: shot_10 vs shot_1 order-independent structured dedup
            s10 = {"id": "shot_10", "model": "veo-3.1-fast", "duration": 8, "body": "Static 4100K light. No dialogue."}
            s1 = {"id": "shot_1", "model": "veo-3.1-fast", "duration": 8, "body": "Static 4100K light. No dialogue."}
            p_a = tdp / "a.json"
            p_b = tdp / "b.json"
            p_a.write_text(json.dumps({"meta": {"aspect_ratio": "9:16"}, "shots": [s10, s1]}), encoding="utf-8")
            p_b.write_text(json.dumps({"meta": {"aspect_ratio": "9:16"}, "shots": [s1, s10]}), encoding="utf-8")
            ra = pipeline.run_stage("4", manifest_path=p_a, skip_file_check=True)
            rb = pipeline.run_stage("4", manifest_path=p_b, skip_file_check=True)
            self.assertEqual(len(ra["errors"]), len(rb["errors"]))
            self.assertEqual(len(ra["errors"]), 2)

    def test_c04_c05_compile_bundle_preserves_fields_and_strips_cast(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            out_dir = pathlib.Path(td) / "bundle"
            shots_md = (
                "# shot 1 / 1 | scene 1\n"
                "# cast: [@Lin]\n"
                "Duration: 6s. 9:16. Static shot. No dialogue, ambient sound only.\n"
            )
            sidecar = {
                "shots": {
                    "shot_01": {
                        "model": "veo-3.1-fast",
                        "mode": "ingredients",
                        "resolution": "1080p",
                        "negative": ["no text"],
                    }
                }
            }
            manifest = compile_manifest.compile_bundle(shots_md, out_dir, sidecar=sidecar)
            prompt_txt = (out_dir / "prompts" / "shot_01.txt").read_text(encoding="utf-8")
            self.assertNotIn("# cast", prompt_txt)
            sh0 = manifest["shots"][0]
            self.assertEqual(sh0["model"], "veo-3.1-fast")
            self.assertEqual(sh0["mode"], "ingredients")
            self.assertEqual(sh0["resolution"], "1080p")
            self.assertEqual(sh0["characters"], ["Lin"])
            self.assertEqual(sh0["negative"], ["no text"])

            flow_jobs = json.loads((out_dir / "flow_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(flow_jobs[0]["model"], "veo-3.1-fast")
            self.assertEqual(flow_jobs[0]["mode"], "ingredients")
            self.assertEqual(flow_jobs[0]["resolution"], "1080p")

            st4 = pipeline.run_stage("4", manifest_path=out_dir / "production_manifest.json", skip_file_check=True)
            self.assertFalse(st4["ok"])
            self.assertTrue(any("必须使用 8s" in e for e in st4["errors"]), st4["errors"])

    def test_c06_w01_w21_craft_lint_adversarial_matrix(self):
        # C06: legitimate EN/ZH dialogue with `No voice-over` must NOT error
        e1, w1 = craft_lint.lint_craft("She says: Stay. No voice-over. Audio language: English.", profile="omni", duration=6)
        self.assertEqual(e1, [])
        self.assertEqual(w1, [])
        e2, w2 = craft_lint.lint_craft("林岚：别走。\nAudio language: Mandarin.", profile="omni", duration=6)
        self.assertEqual(e2, [])
        self.assertEqual(w2, [])
        # Dialogue: None + Audio language -> ERROR
        e3, _ = craft_lint.lint_craft("Dialogue: None. Audio language: English.", profile="veo", duration=8)
        self.assertTrue(e3)
        # Generic profile unaffected by Omni/Veo Audio language rule
        e4, _ = craft_lint.lint_craft("No dialogue. Audio language: English.", profile="generic")
        self.assertEqual(e4, [])

        # W01-W03: Chinese adjacent 4100K / #FF4500 / #FAB caught; dialogue `1000K` spared
        e5, _ = craft_lint.lint_craft("无对白。走廊灯光4100K，墙为#FF4500色。", profile="veo", duration=8)
        self.assertEqual(len(e5), 2, e5)
        e6, _ = craft_lint.lint_craft("No dialogue. Wall #FAB.", profile="veo", duration=8)
        self.assertTrue(any("#FAB" in e for e in e6), e6)
        e7, _ = craft_lint.lint_craft("She says: We need 1000K to buy the factory.", profile="omni", duration=6)
        self.assertEqual(e7, [])

        # W04-W07: abbreviations & stage directions spared; inline ellipsis & Chinese unquoted caught
        _, w_abbr = craft_lint.lint_craft("She says: Dr. Lin will see you.", profile="omni")
        self.assertFalse(any("句中句号" in w for w in w_abbr), w_abbr)
        _, w_sd = craft_lint.lint_craft("She says: Wait. She folds the letter.", profile="omni")
        self.assertFalse(any("句中句号" in w for w in w_sd), w_sd)
        _, w_inl = craft_lint.lint_craft("Duration: 6s. She says: Wait... don't go.", profile="omni")
        self.assertTrue(any("省略号" in w for w in w_inl), w_inl)
        _, w_zh = craft_lint.lint_craft("他低声说：我……回来了。", profile="omni")
        self.assertTrue(any("省略号" in w for w in w_zh), w_zh)

        # W08-W10: OTS ZH caught, bg-in-focus spared, multi-sentence fg caught
        _, w_ots_zh = craft_lint.lint_craft("过肩镜头，前景是她的眼镜和惊讶的表情。", profile="omni")
        self.assertTrue(any("过肩镜" in w for w in w_ots_zh), w_ots_zh)
        _, w_ots_bg = craft_lint.lint_craft("OTS. His back in foreground, in focus beyond him the smiling woman wears glasses.", profile="omni")
        self.assertFalse(any("过肩镜" in w for w in w_ots_bg), w_ots_bg)
        _, w_ots_ms = craft_lint.lint_craft("OTS. Back of head in foreground. His round glasses are visible.", profile="omni")
        self.assertTrue(any("过肩镜" in w for w in w_ots_ms), w_ots_ms)

        # W12-W19 & W21: H3 exempt, same-shot room, tripod prop, walks through rain, single bad beat, parameter 9:16
        _, w_h3 = craft_lint.lint_craft("Medium close-up of hero.", profile="h3", has_start_frame=True, mode="ref2va")
        self.assertFalse(any("首帧模式" in w for w in w_h3), w_h3)
        _, w_sr = craft_lint.lint_craft("Both brothers sit in the same room.", profile="omni")
        self.assertFalse(any("隐式记忆" in w for w in w_sr), w_sr)
        _, w_tp = craft_lint.lint_craft("The actor picks up a tripod.", profile="omni")
        self.assertFalse(any("tripod" in w for w in w_tp), w_tp)
        _, w_rain = craft_lint.lint_craft("He walks through rain. No dialogue.", profile="veo", duration=8)
        self.assertFalse(any("目标房间" in w for w in w_rain), w_rain)
        _, w_next = craft_lint.lint_craft("He walks into the next room. No dialogue.", profile="veo", duration=8)
        self.assertTrue(any("目标房间" in w for w in w_next), w_next)
        e_sb, _ = craft_lint.lint_craft("[6-2s] No dialogue.", profile="veo", duration=8)
        self.assertTrue(any("区间非法" in e for e in e_sb), e_sb)
        _, w_ar = craft_lint.lint_craft("cinematic film grain. No dialogue.", profile="omni", aspect_ratio="9:16")
        self.assertTrue(any("黑边" in w for w in w_ar), w_ar)

    def test_w29_w32_continuity_prop_vo_zh_and_two_handed(self):
        doc = """
# shot 1 / 1 | 场 1 | 衔接: —
# cast: [@Lin]
# start state: @Lin 站立
# end state: @Lin 离开
# start continuity: {"left_hand": "empty", "right_hand": "key"}
@Lin picks up <<<prop_key_v2>>>.
@Chen enters as @Guard speaks off-screen.
@陈明走进来。
@Lin climbs the iron ladder, then pockets the key.
"""
        shots = continuity_check.parse_shots(doc)
        errs, warns = continuity_check.check(shots)
        self.assertEqual(errs, [])
        self.assertFalse(any("prop_key_v2" in w for w in warns), warns)
        self.assertTrue(any("Chen" in w for w in warns), warns)
        self.assertFalse(any("Guard" in w for w in warns), warns)
        self.assertTrue(any("陈明" in w for w in warns), warns)
        # Climbing BEFORE pocketing key must still warn; empty left_hand must not appear in held items
        self.assertTrue(any("双手动作" in w and "right_hand=key" in w and "left_hand=empty" not in w for w in warns), warns)

        # Negated climb must NOT warn
        doc_neg = """
# shot 1 / 1 | 场 1 | 衔接: —
# start state: @Lin 持钥匙
# end state: @Lin 离开
# start continuity: {"left_hand": "key"}
@Lin does not climb the ladder.
"""
        _, w_neg = continuity_check.check(continuity_check.parse_shots(doc_neg))
        self.assertFalse(any("双手动作" in w for w in w_neg), w_neg)

    def test_c08_c09_c10_w33_w40_diff_plan_and_cache_consistency(self):
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            tdp = pathlib.Path(td)
            a_img = tdp / "a.png"
            b_img = tdp / "b.png"
            a_img.write_bytes(b"IMG_A")
            b_img.write_bytes(b"IMG_B")
            clip_a = tdp / "a.mp4"
            clip_b = tdp / "b.mp4"
            clip_a.write_bytes(b"VID_A")
            clip_b.write_bytes(b"VID_B")

            base_a = {
                "id": "A",
                "duration": 6,
                "body": "No dialogue. She enters.",
                "video_file": "a.mp4",
                "refs": ["a.png", "b.png"],
                "post": {"continuity": {"end": {"bag": "bench"}}},
            }
            base_b = {"id": "B", "duration": 6, "body": "He waits.", "video_file": "b.mp4"}

            # C08: end-only continuity change propagates CHECK to B with concrete diff anchor
            mod_end = dict(base_a, post={"continuity": {"end": {"bag": "traveller"}}})
            l_end = flow_batch.diff_batch_plan({"shots": [base_a, base_b]}, {"shots": [mod_end, base_b]}, tdp)
            self.assertEqual([r["verdict"] for r in l_end["shots"]], ["KEEP", "CHECK"])
            self.assertIn("bag: bench → traveller", l_end["shots"][1]["verify_anchor"])

            # C09: camera change -> REGENERATE AND cache key MUST invalidate
            mod_cam = dict(base_a, camera="push")
            l_cam = flow_batch.diff_batch_plan({"shots": [base_a, base_b]}, {"shots": [mod_cam, base_b]}, tdp)
            self.assertEqual([r["verdict"] for r in l_cam["shots"]], ["REGENERATE", "CHECK"])
            self.assertNotEqual(flow_batch.shot_cache_key(base_a, tdp), flow_batch.shot_cache_key(mod_cam, tdp))

            # C10: ref swap & registered asset byte change MUST invalidate
            mod_swap = dict(base_a, refs=["b.png", "a.png"])
            self.assertNotEqual(flow_batch.shot_cache_key(base_a, tdp), flow_batch.shot_cache_key(mod_swap, tdp))
            assets = {"hero": {"kind": "char", "path": "a.png"}}
            sh_asset = {"id": "A", "duration": 6, "body": "Walk.", "refs": ["hero"]}
            k_before = flow_batch.shot_cache_key(sh_asset, tdp, assets=assets)
            a_img.write_bytes(b"IMG_A_V2")
            k_after = flow_batch.shot_cache_key(sh_asset, tdp, assets=assets)
            self.assertNotEqual(k_before, k_after)

            # W33: deleting middle shot B causes C predecessor change -> CHECK
            base_c = {"id": "C", "duration": 6, "body": "Door closes.", "video_file": "b.mp4"}
            l_del = flow_batch.diff_batch_plan({"shots": [base_a, base_b, base_c]}, {"shots": [base_a, base_c]}, tdp)
            self.assertEqual([r["verdict"] for r in l_del["shots"]], ["KEEP", "CHECK"])

            # W34: action after `No dialogue.` must NOT be stripped as reinforcement
            mod_act = dict(base_a, body="No dialogue. She leaves.")
            l_act = flow_batch.diff_batch_plan({"shots": [base_a, base_b]}, {"shots": [mod_act, base_b]}, tdp)
            self.assertEqual([r["verdict"] for r in l_act["shots"]], ["REGENERATE", "CHECK"])

            # W36: missing clip -> GENERATE, not counted in confirmed_saved
            miss_shot = {"id": "M", "duration": 6, "body": "Walk.", "video_file": "missing.mp4"}
            l_miss = flow_batch.diff_batch_plan({"shots": [miss_shot]}, {"shots": [miss_shot]}, tdp)
            self.assertEqual(l_miss["shots"][0]["verdict"], "GENERATE")
            self.assertEqual(l_miss["confirmed_saved"], 0)

            # W40: duplicate IDs reported in errors
            l_dup = flow_batch.diff_batch_plan({"shots": [base_a, base_a]}, {"shots": [base_a]}, tdp)
            self.assertTrue(l_dup["errors"])

            # W57: real cache_plan_manifest TTS provider/model HIT vs MISS
            cdir = tdp / "cache"
            m1_p = tdp / "m1.json"
            m2_p = tdp / "m2.json"
            m1 = {"meta": {"tts_provider": "minimax", "tts_model": "speech-02-hd"}, "shots": [{"id": "s1", "duration": 6, "body": "Hi", "dialogue": [{"id": "d1", "text": "你好", "voice_id": "v1"}]}]}
            m2 = {"meta": {"tts_provider": "gemini", "tts_model": "gemini-3.8-flash-tts"}, "shots": [{"id": "s1", "duration": 6, "body": "Hi", "dialogue": [{"id": "d1", "text": "你好", "voice_id": "v1"}]}]}
            m1_p.write_text(json.dumps(m1), encoding="utf-8")
            m2_p.write_text(json.dumps(m2), encoding="utf-8")
            wav = tdp / "d1.wav"
            wav.write_bytes(b"RIFF")
            tk1 = pipeline.cache_key_for_item("tts", {"text": "你好", "voice_id": "v1", "emotion": "", "speed": 1.0, "pitch": 0, "provider": "minimax", "model": "speech-02-hd"})
            pipeline.cache_put(cdir, tk1, wav, kind="tts")
            self.assertEqual(pipeline.cache_plan_manifest(cdir, m1_p)["summary"]["tts"]["hit"], 1)
            self.assertEqual(pipeline.cache_plan_manifest(cdir, m2_p)["summary"]["tts"]["hit"], 0)

            # W58: validate_structure model_specs parity check passes
            v_errs: list[str] = []
            validate_structure.check_model_specs_parity(v_errs)
            self.assertEqual(v_errs, [])

    def test_codex_reaudit_5_regression_fixes(self):
        import tempfile

        # 1. model_specs: versioned Veo variants & unknown meta.model with shot.backend="flow"
        cfg_lite = model_specs.resolve_effective_shot_config(
            {"model": "veo-3.1-lite-001", "mode": "extend", "duration": 8}, {}
        )
        self.assertEqual(cfg_lite["variant"], "veo-3.1-lite")
        e_lite, _ = model_specs.validate_effective_shot_config(cfg_lite)
        self.assertTrue(any("Extend" in e for e in e_lite), e_lite)

        cfg_fast = model_specs.resolve_effective_shot_config(
            {"model": "veo-3.1-fast-generate-001", "duration": 6}, {}
        )
        self.assertEqual(cfg_fast["variant"], "veo-3.1-fast")
        e_fast, w_fast = model_specs.validate_effective_shot_config(cfg_fast)
        self.assertEqual(e_fast, [])
        self.assertEqual(w_fast, [])

        cfg_pika = model_specs.resolve_effective_shot_config(
            {"backend": "flow", "duration": 6}, {"model": "Pika"}
        )
        self.assertEqual(cfg_pika["raw_model"], "Pika")
        self.assertEqual(cfg_pika["unknown_model"], "Pika")
        _, w_pika = model_specs.validate_effective_shot_config(cfg_pika)
        self.assertTrue(any("未知模型" in w and "Pika" in w for w in w_pika), w_pika)

        # 2. compile_manifest: quoted # cast list, empty # cast: [], and sidecar meta.aspect_ratio
        with tempfile.TemporaryDirectory() as td:
            tdp = pathlib.Path(td)
            body = "Duration: 6s. Single continuous shot. No dialogue."
            man_q = compile_manifest.compile_bundle(
                '# cast: ["Lin", "Chen"]\n' + body,
                tdp / "b1",
                sidecar={"meta": {"aspect_ratio": "16:9", "backend": "flow"}},
            )
            self.assertEqual(man_q["shots"][0]["characters"], ["Lin", "Chen"])
            flow_q = json.loads((tdp / "b1" / "flow_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(flow_q[0]["aspect_ratio"], "16:9")

            man_empty = compile_manifest.compile_bundle(
                "# cast: []\n" + body,
                tdp / "b2",
                sidecar={"meta": {"aspect_ratio": "16:9", "backend": "flow"}},
            )
            self.assertEqual(man_empty["shots"][0]["characters"], [])

            # 3. flow_batch: meta change must invalidate build_batch_plan (no legacy_key HIT)
            kf = tdp / "kf.png"
            kf.write_bytes(b"png")
            clip = tdp / "clip.mp4"
            clip.write_bytes(b"mp4")
            m_old = {
                "meta": {"aspect_ratio": "16:9", "backend": "flow"},
                "shots": [{"id": "shot_01", "duration": 6, "start_frame": "kf.png", "prompt": "Calm desk.", "video_file": "clip.mp4"}],
            }
            m_new = {
                "meta": {"aspect_ratio": "9:16", "backend": "flow"},
                "shots": [{"id": "shot_01", "duration": 6, "start_frame": "kf.png", "prompt": "Calm desk.", "video_file": "clip.mp4"}],
            }
            cdir = tdp / "cache"
            k_old = flow_batch.shot_cache_key(m_old["shots"][0], tdp, resolution="720p", meta=m_old["meta"])
            pipeline.cache_put(cdir, k_old, clip, kind="clips")
            idx = flow_batch._load_cache_index(cdir)
            plan_new = flow_batch.build_batch_plan(m_new, tdp, resolution="720p", cache_index=idx)
            self.assertEqual(plan_new["jobs"][0]["cache_status"], "MISS")
            ledger = flow_batch.diff_batch_plan(m_old, m_new, tdp, prev_dir=tdp)
            self.assertEqual(ledger["shots"][0]["verdict"], "REGENERATE")

            # 4. preflight: adding a 3rd shot without editorial metadata must NOT suppress axis error
            m_axis_3 = {
                "meta": {"aspect_ratio": "16:9", "backend": "flow"},
                "shots": [
                    {"id": "shot_01", "duration": 4, "editorial": {"facing": "L", "subject": "hero"}},
                    {"id": "shot_02", "duration": 4, "editorial": {"facing": "L", "subject": "villain"}},
                    {"id": "shot_03", "duration": 4},
                ],
            }
            pf_ax = preflight.check_prerender_stage(m_axis_3, tdp, skip_file_check=True)
            self.assertTrue(any("180°" in e for e in pf_ax["errors"]), pf_ax["errors"])

            # 5. Built-in Omni template passes compile_bundle + Stage 4 with zero start-frame warning
            tpl = (ROOT / "references" / "prompt-templates.md").read_text(encoding="utf-8")
            omni_tpl = tpl.split("## 3. Gemini Omni")[1].split("```text\n")[1].split("\n```")[0]
            compile_manifest.compile_bundle(omni_tpl, tdp / "omni_tpl")
            st4 = pipeline.run_stage("4", manifest_path=tdp / "omni_tpl" / "production_manifest.json", skip_file_check=True)
            self.assertTrue(st4["ok"], st4["errors"])
            self.assertFalse(any("首帧模式" in w for w in st4["warnings"]), st4["warnings"])


if __name__ == "__main__":
    unittest.main()
