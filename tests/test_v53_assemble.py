"""Frame-clock and dialogue regressions using only synthetic local media."""
import array
import hashlib
import importlib.util
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import assemble  # noqa: E402


class TestEditBounds(unittest.TestCase):
    def test_dry_run_rejects_invalid_ranges(self):
        for edit in ({"trim_in": -1}, {"trim_in": 1, "trim_out": 1}, {"trim_out": -2},
                     {"trim_out": float("nan")}):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                assemble.build_cinema_plan({"shots": [{"id": "A", "post": edit}]}, pathlib.Path("."))
        for dur in (0, -1, float("inf")):
            with self.subTest(dur=dur), self.assertRaises(ValueError):
                assemble.build_cinema_plan({"shots": [{"id": "A"}], "timeline": [{"id": "A", "dur": dur}]},
                                           pathlib.Path("."))

    def test_zero_override_and_editorial_range(self):
        shot = {"id": "A", "post": {"trim_in": 0}, "editorial": {"trim_in": 1, "trim_out": 2}}
        plan = assemble.build_cinema_plan({"shots": [shot]}, pathlib.Path("."))
        self.assertEqual((plan["items"][0]["ss"], plan["items"][0]["dur_ov"]), (0, 2))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe") and importlib.util.find_spec("PIL"),
                     "requires ffmpeg, ffprobe and Pillow")
class TestMasterClock(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.out = self.root / "master.mp4"
        # Audio tail is deliberately longer than the 24 video frames.
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=320x180:r=24:d=1",
                        "-f", "lavfi", "-i", "anullsrc=r=48000:d=1.25", "-c:v", "libx264", "-c:a", "aac",
                        str(self.root / "clip.mp4")], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=600:r=48000:d=0.2",
                        str(self.root / "voice.wav")], check=True)
        self.line = {"id": "v", "wav": "voice.wav", "text": "Test", "t0": 0.25}
        self.manifest = {"fps": 24, "shots": [{"id": "A", "video_file": "clip.mp4"},
                                             {"id": "B", "video_file": "clip.mp4", "dialogue": [self.line]}]}

    def render(self):
        src = self.root / "production_manifest.json"
        src.write_text(json.dumps(self.manifest), encoding="utf-8")
        result = assemble.assemble_film(src, self.out, width=320, height=180, preset="ultrafast")
        return json.loads(pathlib.Path(result["ledger"]).read_text(encoding="utf-8"))

    def test_integer_frame_clock_and_decoded_subtitle_audio_alignment(self):
        self.manifest["cards"] = [{"id": "pre", "text": "Test", "duration_s": 0.29}]
        self.manifest["timeline"] = [{"kind": "card", "id": "pre"}, {"id": "A", "keep_native_sfx_gain": 0.5},
                                     {"id": "B", "ss": 0.125, "dur": 0.625}]
        ledger = self.render()
        card, first, last = ledger["segments"]
        self.assertEqual(ledger["fps"], 24)
        self.assertEqual(ledger["frame_count"], 46)
        self.assertEqual([(s["start_frame"], s["end_frame"]) for s in (card, first, last)],
                         [(0, 7), (7, 31), (31, 46)])
        self.assertEqual(first["keep_native_sfx_gain"], 0.5)
        self.assertEqual(first["source_duration_s"], 1)
        self.assertTrue(pathlib.Path(first["native_audio_file"]).is_file())
        self.assertEqual(ledger["manifest_sha256"],
                         hashlib.sha256((self.root / "production_manifest.json").read_bytes()).hexdigest())
        self.assertEqual(last["source_in_s"], 0.125)
        self.assertEqual(ledger["dialogue_timing"], "scheduled")
        cue, = last["dialogue_windows"]
        self.assertEqual(cue["id"], "v")
        self.assertEqual(cue["wav"], str((self.root / "voice.wav").resolve()))
        self.assertEqual(cue["atempo"], 1.0)
        self.assertAlmostEqual(cue["start_s"], 37 / 24, places=4)
        self.assertAlmostEqual(cue["end_s"], 37 / 24 + 0.2, places=4)
        raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(self.out), "-an",
                                       "-pix_fmt", "gray", "-f", "rawvideo", "-"])
        size = 320 * 180
        self.assertEqual(len(raw), size * 46)
        self.assertLess(max(raw[36 * size:37 * size]), 100)
        self.assertGreater(max(raw[37 * size:38 * size]), 100)
        samples = array.array("h", subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(self.out),
                                                           "-vn", "-ac", "1", "-ar", "48000", "-f", "s16le", "-"]))
        onset = next(i for i, s in enumerate(samples) if abs(s) > 1000)
        self.assertLess(abs(onset / 48000 - 37 / 24), 0.005)

    def test_shortened_audio_container_must_never_remove_last_video_frame(self):
        # 23/24 s rounds down to 958ms. FFmpeg -shortest can remove the
        # final picture when the audio base was rounded to milliseconds.
        self.manifest["timeline"] = [{"id": "A", "ss": 1 / 24}]
        self.assertEqual(self.render()["frame_count"], 23)

    def test_reject_source_overrun_even_with_audio_tail(self):
        for edit in ({"ss": 1.01}, {"ss": 0.9, "dur": 0.2}, {"dur": 0.001}):
            with self.subTest(edit=edit), self.assertRaisesRegex(ValueError, "A"):
                self.manifest["timeline"] = [{"id": "A", **edit}]
                self.render()

    def test_dialogue_requires_explicit_overlap_and_room_after_cut(self):
        self.manifest["timeline"] = [{"id": "B", "dur": 0.375}, {"id": "A"}]
        with self.assertRaisesRegex(ValueError, "budget_extra_s"):
            self.render()
        self.line["budget_extra_s"] = 0.2
        ledger = self.render()
        self.assertAlmostEqual(ledger["segments"][0]["dialogue_windows"][0]["end_s"], 0.45)
        raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(self.out), "-an",
                                       "-pix_fmt", "gray", "-f", "rawvideo", "-"])
        size = 320 * 180
        self.assertGreater(max(raw[9 * size:10 * size]), 100)
        self.assertLess(max(raw[12 * size:13 * size]), 100)
        self.manifest["timeline"].pop()
        with self.assertRaisesRegex(ValueError, "片尾"):
            self.render()
