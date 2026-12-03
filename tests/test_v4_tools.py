"""v4.0 全量工具回归测试：compile_manifest / frame_handoff / h3_check / omni 1.2 / continuity 分隔符 / build_entrypoints / render_adapter omni+h3。"""
import html.parser
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "eval" / "render_loop"))

import compile_manifest  # noqa: E402
import continuity_check  # noqa: E402
import frame_handoff  # noqa: E402
import h3_check  # noqa: E402
import omni_check  # noqa: E402
import render_adapter  # noqa: E402


class _PreExtractor(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self._in_pre = False
        self.pres = []
        self._buf = []

    def handle_starttag(self, tag, attrs):
        if tag == "pre":
            self._in_pre = True
            self._buf = []

    def handle_endtag(self, tag):
        if tag == "pre" and self._in_pre:
            self._in_pre = False
            self.pres.append("".join(self._buf))

    def handle_data(self, data):
        if self._in_pre:
            self._buf.append(data)


class V4ToolsTests(unittest.TestCase):
    def test_continuity_detects_separator_drift_and_allows_versions(self):
        txt = "\n".join([
            "# shot 1 / 3 | 场 1 | 衔接: —",
            "# start state: 人物站在巷口",
            "# end state: 人物转身离开",
            "<<<Lin_Ke_v1>>> walks.",
            "# shot 2 / 3 | 场 1 | 衔接: 延续 from shot 1",
            "# start state: 人物转身走向门口",
            "# end state: 人物停在门前",
            "<<<Lin_Ke_v2>>> stops.",
            "# shot 3 / 3 | 场 1 | 衔接: 延续 from shot 2",
            "# start state: 人物停在门前抬头",
            "# end state: 人物推门进入",
            "<<<linke_v1>>> enters.",
        ])
        errors, warns = continuity_check.check(continuity_check.parse_shots(txt))
        self.assertEqual([], errors)
        self.assertEqual(1, len(warns))
        self.assertIn("分隔符漂移", warns[0])

    def test_omni_1_2_default_specs_and_fl2v_mode(self):
        p12 = "One unified 9:16 scene with 1 cut. Duration: 12s. [0-6s] Cut 1: Rain falls softly. [6-12s] Cut 2: Close-up of a puddle rippling."
        err, warn, _ = omni_check.check_one(p12, version="1.2-flash", mode="default")
        self.assertEqual([], err)
        self.assertEqual([], warn)  # 1.2 不应因正文未写 360p/Seed 报 WARN

        # fl2v / extend 超过 10s 必须报错
        err_fl, _, _ = omni_check.check_one(p12, version="1.2-flash", mode="fl2v")
        self.assertTrue(any("3–10s" in e for e in err_fl))

        # 1.2 不支持 1:1
        p11 = "Single continuous shot. 1:1. Duration: 8s."
        err_ratio, _, _ = omni_check.check_one(p11, version="1.2-flash")
        self.assertTrue(any("1:1" in e for e in err_ratio))

    def test_h3_check_catches_invalid_and_passes_valid_ref2va(self):
        tpl = (ROOT / "references" / "prompt-templates.md").read_text(encoding="utf-8")
        h3_block = tpl.split("## 4. MiniMax H3")[1].split("```text\n")[1].split("```")[0]
        mode, err, warn, _ = h3_check.check_one(h3_block, forced_mode="ref2va", seconds=6.0)
        self.assertEqual("ref2va", mode)
        self.assertEqual([], err)
        self.assertEqual([], warn)

        # 负例：含 35mm、引号对白与缺失闭嘴锁旁白
        bad = "subject_definitions:\n<Subject 1>: 35mm lens.\nHe says in voiceover \"hello\"."
        _, bad_err, _, _ = h3_check.check_one(bad, forced_mode="ref2va", seconds=10.0)
        self.assertGreaterEqual(len(bad_err), 3)

    def test_compile_manifest_end_to_end_and_html_anchor_roundtrip(self):
        sample = "\n".join([
            "# shot 1 / 2 | scene 1 | transition: —",
            "# start state: <<<hero_v1>>> enters",
            "# end state: <<<hero_v1>>> sits",
            "Duration: 10 seconds. Aspect ratio: 9:16. One continuous shot.",
            "<<<hero_v1>>> walks into the room.",
            "",
            "# shot 2 / 2 | scene 2 | transition: time jump from shot 1",
            "# start state: <<<hero_v1>>> sits by the window",
            "# end state: <<<hero_v1>>> stands up",
            "Duration: 12 seconds. Aspect ratio: 21:9. One continuous shot.",
            "<<<hero_v1>>> looks outside.",
        ])
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "bundle"
            manifest = compile_manifest.compile_bundle(sample, out, title="Test Drama")
            self.assertEqual(2, manifest["shot_count"])
            self.assertEqual(22, manifest["total_duration_s"])
            self.assertEqual(["hero_v1"], manifest["anchors"])

            # Verify HTML escapes <<<hero_v1>>> cleanly so textContent round-trips verbatim
            html_txt = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn("&lt;&lt;&lt;hero_v1&gt;&gt;&gt;", html_txt)
            parser = _PreExtractor()
            parser.feed(html_txt)
            self.assertEqual(2, len(parser.pres))
            self.assertIn("<<<hero_v1>>>", parser.pres[0])

            # Verify h3_shots.json & omni_jobs.json schemas
            h3_jobs = json.loads((out / "h3_shots.json").read_text(encoding="utf-8"))
            self.assertEqual(2, len(h3_jobs))
            self.assertEqual(10, h3_jobs[0]["seconds"])
            self.assertTrue((out / h3_jobs[0]["prompt"]).is_file())

            omni_jobs = json.loads((out / "omni_jobs.json").read_text(encoding="utf-8"))
            self.assertEqual("360p", omni_jobs[0]["resolution"])
            self.assertEqual("9:16", omni_jobs[0]["aspect_ratio"])
            self.assertEqual("16:9", omni_jobs[1]["aspect_ratio"])  # 21:9 safely mapped to 16:9

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg/ffprobe")
    def test_frame_handoff_real_synthesized_video_and_silent_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = pathlib.Path(tmp)
            vid = tdir / "clip.mp4"
            # Synthesize a real 1.5s 320x180 24fps mp4 with silent audio track
            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "lavfi", "-i", "color=c=blue:s=320x180:d=1.5:r=24",
                    "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono",
                    "-t", "1.5", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", str(vid),
                ],
                check=True,
            )
            res = frame_handoff.run_handoff(vid, out_end=tdir / "end.png", out_start=tdir / "start.png")
            self.assertEqual(320, res["probe"]["width"])
            self.assertEqual(180, res["probe"]["height"])
            self.assertTrue(res["probe"]["has_audio"])
            self.assertIn("audio_effectively_silent", res["audio"]["flags"])
            self.assertTrue((tdir / "end.png").is_file())
            self.assertGreater((tdir / "end.png").stat().st_size, 100)
            self.assertTrue((tdir / "start.png").is_file())

    def test_render_adapter_omni_and_h3_checkpoint_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = pathlib.Path(tmp)
            fake_cli = tdir / "fake_cli.py"
            fake_cli.write_text(
                "import pathlib, sys\n"
                "args = sys.argv[1:]\n"
                "out = args[args.index('--output')+1] if '--output' in args else args[args.index('--out')+1]\n"
                "pathlib.Path(out).write_bytes(b'fake-mp4-bytes')\n",
                encoding="utf-8",
            )
            fake_img = tdir / "ref.png"
            fake_img.write_bytes(b"png")

            with patch.dict(os.environ, {"GEMINI_API_KEY": "test-only"}):
                r1 = render_adapter.render_omni(
                    "Rainy street.", "c01A", tmp, ratio="9:16", duration=10,
                    resolution="360p", generate_script=str(fake_cli),
                )
                self.assertEqual("ok", r1["status"])
                self.assertTrue(pathlib.Path(r1["video"]).is_file())
                # Second call reuses checkpoint without re-invoking subprocess
                with patch.object(render_adapter.subprocess, "run") as mock_run:
                    r2 = render_adapter.render_omni(
                        "Rainy street.", "c01A", tmp, ratio="9:16", duration=10,
                        resolution="360p", generate_script=str(fake_cli),
                    )
                    self.assertEqual(r1, r2)
                    mock_run.assert_not_called()

            h1 = render_adapter.render_h3(
                "H3 prompt.", "c01B", tmp, image=str(fake_img), duration=10,
                render_script=str(fake_cli),
            )
            self.assertEqual("ok", h1["status"])
            self.assertTrue(pathlib.Path(h1["video"]).is_file())


if __name__ == "__main__":
    unittest.main()
