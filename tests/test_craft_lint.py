import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import craft_lint  # noqa: E402
import h3_check  # noqa: E402
import omni_check  # noqa: E402


CLEAN_OMNI_UNIT = (
    "Full-frame 9:16 vertical grounded live-action Chinese wuxia drama, edge to edge, no bars, no border. "
    "One unified dark-night rain-slick courtyard scene containing 3 purposeful film cuts with matched night lighting and identical characters. "
    "[0-3.2s] Cut 1 (Tight 3/4 profile behind red silk curtain): The white-robed adult East Asian swordswoman parts the red veil, "
    "right hand resting visibly on her dark scabbard at her waist. "
    "[3.2-6.8s] Cut 2 (Low-angle oblique medium shot): Rooted in a deep low bow stance with torso torque and heavy downward chop, "
    "the emerald-green heroine snaps to a crisp dead-stop; no dance, no twirling. "
    "[6.8-10.0s] Cut 3 (Tight reaction close-up): Her smile fades into stillness as her scabbard taps the red pillar. "
    "No music. No subtitles. No floating petals, no blade trails, no VFX."
)


class CraftLintTests(unittest.TestCase):
    def test_clean_omni_3_cut_dramatic_unit_passes_with_zero_errors_and_warnings(self):
        err, warn, ok = omni_check.check_one(CLEAN_OMNI_UNIT, version="1.2-flash")
        self.assertEqual(err, [])
        self.assertEqual(warn, [])
        self.assertTrue(any("3 镜" in item for item in ok))

    def test_rear_chase_running_caught_across_craft_omni_and_h3(self):
        bad = (
            "Full-frame 9:16 vertical grounded live-action wuxia drama. Single continuous shot. [0-10s] "
            "Positioned behind the heroine's right shoulder, the camera surges explosively across the wet courtyard "
            "as she rushes toward the red corridor."
        )
        _, c_warn = craft_lint.lint_craft(bad, profile="generic", duration=10.0)
        self.assertTrue(any("追尾跑图" in w for w in c_warn))

        _, o_warn, _ = omni_check.check_one(bad, version="1.2-flash")
        self.assertTrue(any("追尾跑图" in w for w in o_warn))

        # Regression: exact wording from the real failed Unit 2 prompt ("power center" + "over-the-shoulder rush")
        real_u2 = (
            "Full-frame 9:16 vertical grounded live-action Chinese wuxia drama. One unified courtyard scene containing 2 cuts. "
            "[0-4s] Cut 1: Positioned right behind the deep teal-green heroine's power center, the camera surges explosively "
            "across wet bluestone toward the red-lantern corridor. [4-10s] Cut 2: Blades lock."
        )
        _, u2_warn, _ = omni_check.check_one(real_u2, version="1.2-flash")
        self.assertTrue(any("追尾跑图" in w for w in u2_warn))

        h3_bad = (
            "subject_definitions:\n<Subject 1>: Heroine.\n"
            "summary:\n[reference generation] Action.\n"
            "retention_analysis:\n<Subject 1>: fully_preserved.\n"
            "detailed_description:\n[Shot 1] Tracking shot positioned behind the heroine's right shoulder "
            "surges across the wet courtyard as she runs toward the corridor. Clean frame.\n"
            "overall_soundscape:\nRain.\nnon_diegetic_music:\nNo non-diegetic background music."
        )
        _, _, h_warn, _ = h3_check.check_one(h3_bad, forced_mode="ref2va", seconds=10.0)
        self.assertTrue(any("追尾跑图" in w for w in h_warn))

    def test_dance_wushu_caught_only_when_not_negated(self):
        bad = "Grounded live-action wuxia duel: she holds twin sabers, spinning gracefully across the wet stone."
        _, w_bad = craft_lint.lint_craft(bad, profile="generic", duration=6.0)
        self.assertTrue(any("舞蹈化" in w for w in w_bad))

        good = "Grounded live-action wuxia duel: deep low bow stance, heavy downward chop, crisp dead-stop; no spinning, no dance, no twirling."
        _, w_good = craft_lint.lint_craft(good, profile="generic", duration=6.0)
        self.assertEqual(w_good, [])

    def test_vfx_petal_and_flashing_caught_only_when_not_negated(self):
        bad = "Grounded live-action wuxia courtyard: osmanthus blossoms swirl in the air, silver steel flashing brightly."
        _, w_bad = craft_lint.lint_craft(bad, profile="generic", duration=6.0)
        self.assertTrue(any("特效诱发词" in w for w in w_bad))

        good = "Grounded live-action wuxia courtyard: cold bare steel catches dim moonlight; no floating petals, no blade trails."
        _, w_good = craft_lint.lint_craft(good, profile="generic", duration=6.0)
        self.assertEqual(w_good, [])

    def test_four_cuts_in_10s_triggers_ping_pong_warning(self):
        ping_pong = (
            "9:16. One unified courtyard scene containing 3 cuts. "
            "[0-2.5s] Cut 1: A looks. [2.5-5s] Cut 2: B looks. [5-7.5s] Cut 3: A looks. [7.5-10s] Cut 4: B looks."
        )
        _, warns = craft_lint.lint_craft(ping_pong, profile="omni", duration=10.0)
        self.assertTrue(any("≥4 切" in w for w in warns))

    def test_flow_letterbox_and_safety_traps_including_negated_blood(self):
        risky = (
            "9:16 vertical cinematic 35mm film grain shot. Single continuous shot. [0-10s] "
            "A 19-year-old girl holds a sword near her opponent's throat; later a passionate kiss on a bed. "
            "No blood, no gore."
        )
        _, warns = craft_lint.lint_craft(risky, profile="omni", duration=10.0)
        joined = "\n".join(warns)
        self.assertIn("黑边诱发词", joined)
        self.assertIn("no blood / no gore", joined)
        self.assertIn("kiss + bed", joined)
        self.assertIn("易误杀词", joined)

    def test_overacting_amplifiers_caught_and_restrained_acting_passes(self):
        over = (
            "Full-frame 9:16 vertical grounded live-action wuxia drama. Single continuous shot. [0-5s] "
            "Extreme close-up: her pupils snap sharply leftward, brow furrowing hard, while the startled woman gasps."
        )
        _, w_over = craft_lint.lint_craft(over, profile="omni", duration=5.0)
        self.assertTrue(any("过演放大词" in w for w in w_over))
        joined = "\n".join(w_over)
        self.assertIn("snap sharply", joined)
        self.assertIn("furrowing hard", joined)
        self.assertIn("startled", joined)

        restrained = (
            "Full-frame 9:16 vertical grounded live-action wuxia drama. Single continuous shot. [0-5s] "
            "Extreme close-up: her face, head, and shoulders remain completely still, lips staying closed; "
            "only her gaze shifts quietly leftward with a subtle pause in blinking; understated restrained acting, "
            "no theatrical reaction, no wide eyes."
        )
        _, w_ok = craft_lint.lint_craft(restrained, profile="omni", duration=5.0)
        self.assertEqual(w_ok, [])

    def test_floor_object_perspective_trap_and_fix(self):
        bad = (
            "Eye-level medium shot of a courier standing outside the doorway, "
            "setting the cardboard box down on the elevator floor."
        )
        _, warns = craft_lint.lint_craft(bad, profile="generic", duration=6.0)
        self.assertTrue(any("齐腰金属台面" in w for w in warns), warns)

        good = (
            "High-angle wide shot showing full-body courier with winter boots on the continuous corridor tile, "
            "setting the cardboard box down on the elevator floor, flat continuous floor, no counter, no pedestal."
        )
        _, w_ok = craft_lint.lint_craft(good, profile="generic", duration=6.0)
        self.assertEqual(w_ok, [])

    def test_single_shot_duration_bloat_and_fixes(self):
        bloated = (
            "[Shot 1] Static wide shot of a man sitting at a table eating a sausage in silence, "
            "clean frame, no text."
        )
        _, warns = craft_lint.lint_craft(bloated, profile="generic", duration=12.0)
        self.assertTrue(any("单镜无切镜" in w for w in warns), warns)

        # Short 5s single shot is clean
        _, w_short = craft_lint.lint_craft(bloated, profile="generic", duration=5.0)
        self.assertEqual(w_short, [])

        # Multi-cut 10s unit is clean
        multi_cut = (
            "[Shot 1] Wide shot of the hallway.\n"
            "[Shot 2] At 00:04.500, the camera cuts to a close-up of the door handle turning."
        )
        _, w_multi = craft_lint.lint_craft(multi_cut, profile="generic", duration=10.0)
        self.assertEqual(w_multi, [])

    def test_cut_audit_two_stage_seek_and_edl(self):
        import tempfile
        import cut_audit_frames

        self.assertEqual(cut_audit_frames.two_stage_seek_args(10.125), (9.125, 1.0))
        self.assertEqual(cut_audit_frames.two_stage_seek_args(0.4), (0.0, 0.4))
        with tempfile.TemporaryDirectory() as td:
            edl = Path(td) / "edl.json"
            edl.write_text(
                json.dumps([{"start": 0.0, "end": 5.5}, {"start": 1.0, "end": 7.0}, {"duration": 4.0}]),
                encoding="utf-8",
            )
            self.assertEqual(cut_audit_frames.parse_cuts_from_edl(edl), [5.5, 11.5])

    def test_cli_json_output(self):
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / "craft_lint.py"), "--profile", "omni", "--seconds", "10", "--json"],
            input=CLEAN_OMNI_UNIT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["errors"], [])
        self.assertEqual(payload["warnings"], [])


if __name__ == "__main__":
    unittest.main()
