#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v4.5 单元测试：运镜多样性门禁、胶片介质词放行、Google Flow 清单编译与静音红线/限幅装配。"""
from __future__ import annotations
import json
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import compile_manifest  # noqa: E402
import edit_check  # noqa: E402
import h3_check  # noqa: E402
import rough_cut  # noqa: E402


class TestV45AnimeAndFlow(unittest.TestCase):
    def test_edit_check_blocks_consecutive_and_excessive_push_in(self):
        shots_md = """
# shot 1 / 5 | duration: 5s | scale: MS
Locked static frame of bedroom at 02:17.

# shot 2 / 5 | duration: 6s | scale: CU
Slow push in on the engineer typing at his desk.

# shot 3 / 5 | duration: 7s | scale: MCU
Camera slowly pushes in on the darkroom monitor.

# shot 4 / 5 | duration: 4s | scale: WS
Locked static wide shot of the office corridor.

# shot 5 / 5 | duration: 8s | scale: ECU
Slow pull out from the red alert wall.
"""
        shots = edit_check.parse_editorial_shots(shots_md)
        res = edit_check.check_editorial(shots)
        joined_warn = "\n".join(res["warnings"])
        joined_err = "\n".join(res["errors"])
        self.assertIn("连续 2 镜同向推镜", joined_warn)
        self.assertIn("全片推镜占比过高", joined_err)
        self.assertEqual(res["metrics"]["push_ratio"], 0.4)

    def test_edit_check_passes_diverse_2d_anime_camera_grammar(self):
        shots_md = """
# shot 1 / 5 | duration: 5s | scale: MS
Locked static frame of bedroom at 02:17.

# shot 2 / 5 | duration: 8s | scale: MCU
One unified scene containing 2 purposeful film cuts. Cut 1: engineer sighs. Cut 2: laptop screen glows.

# shot 3 / 5 | duration: 6s | scale: CU
Locked frame with rack focus from phone screen to character face.

# shot 4 / 5 | duration: 4s | scale: WS
Slow pull out revealing the empty night office.

# shot 5 / 5 | duration: 7s | scale: ECU
Slow push in on the final blinking red LED.
"""
        shots = edit_check.parse_editorial_shots(shots_md)
        res = edit_check.check_editorial(shots)
        self.assertEqual(res["errors"], [])
        self.assertEqual(res["warnings"], [])
        self.assertEqual(res["metrics"]["push_ratio"], 0.2)

    def test_h3_check_allows_film_stock_medium_but_blocks_lens_focal_length(self):
        base_ok = (
            "integrated_multimodal_description: Classic 35mm cel-film texture and subtle 16mm film grain. "
            "No on-screen text, no subtitles.\n"
            "overall_soundscape: Quiet room tone.\n"
            "non_diegetic_music: None.\n"
        )
        _, err_ok, _, _ = h3_check.check_one(base_ok, "base", 6.0)
        self.assertFalse(any("焦距数值" in e for e in err_ok), f"Unexpected focal error: {err_ok}")

        base_bad = (
            "integrated_multimodal_description: Shot on an 85mm lens with shallow depth of field. "
            "No on-screen text.\n"
            "overall_soundscape: Quiet room tone.\n"
            "non_diegetic_music: None.\n"
        )
        _, err_bad, _, _ = h3_check.check_one(base_bad, "base", 6.0)
        self.assertTrue(any("焦距数值" in e for e in err_bad), f"Expected focal error, got: {err_bad}")

    def test_compile_manifest_emits_flow_manifest_and_silence_redline(self):
        shots_md = """# sound_bed: file=score.wav | gain_db=-18
# shot 1 / 2 | duration: 5s | scale: MS
# edit: camera: static | start_frame: keyframes/kf_01.jpg | interstitial_before: 四个月前 · 六月
16:9 duration: 5s. Locked static frame of sleeping engineer.

# shot 2 / 2 | duration: 5s | scale: ECU
# edit: camera: rack_focus
16:9 duration: 5s. [POST-EDIT REDLINE: ZERO BGM] Green shield turns to red webcam LED.
"""
        with tempfile.TemporaryDirectory() as td:
            out_dir = pathlib.Path(td)
            manifest = compile_manifest.compile_bundle(shots_md, out_dir, title="Anime Test")
            self.assertEqual(manifest["files"]["flow_batch"], "flow_manifest.json")
            flow_path = out_dir / "flow_manifest.json"
            self.assertTrue(flow_path.is_file())
            flow_jobs = json.loads(flow_path.read_text(encoding="utf-8"))
            self.assertEqual(len(flow_jobs), 2)
            self.assertEqual(flow_jobs[0]["start_frame"], "keyframes/kf_01.jpg")
            self.assertEqual(flow_jobs[0]["resolution"], "720p")
            self.assertEqual(manifest["shots"][0]["editorial"]["interstitial_before"], "四个月前 · 六月")
            self.assertTrue(manifest["shots"][1]["editorial"]["silence_bed"])

            plan = rough_cut.build_assembly_plan(
                manifest, out_dir, sound_bed_path=out_dir / "score.wav"
            )
            self.assertEqual(plan["silence_windows"], [[5.0, 10.0]])
            cmd = rough_cut.build_ffmpeg_command(
                plan, out_dir / "out.mp4", [True, True], normalize_loudness=True
            )
            fc = cmd[cmd.index("-filter_complex") + 1]
            self.assertIn("between(t,5.000,10.000)", fc)
            self.assertIn("alimiter=limit=-2.0dB:level=false", fc)


if __name__ == "__main__":
    unittest.main()
