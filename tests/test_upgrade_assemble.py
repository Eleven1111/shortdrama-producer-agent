"""Opt-in mastering regression tests. Set FCPXML_DTD to Apple's 1.10 DTD for validation."""
import array
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import assemble
import compile_manifest


class TestAssemblyUpgrade(unittest.TestCase):
    def test_apple_media_references_and_anchor_order(self):
        ed = dict(effective_duration_s=2, trim_in=0, cut_type="hard", scale="", overlap_frames=0,
                  audio_pre_lap_s=0, audio_post_lap_s=0, speed=1)
        shot = dict(id="A", editorial=ed, raw_duration=3, aspect_ratio="9:16")
        for bed in (None, {"file": 'audio/a #b.wav', "name": 'A & "B"'}):
            xml = compile_manifest.build_fcpxml('A & "B"', [shot], bed)
            root = ET.fromstring(xml)
            for asset in root.findall(".//asset"):
                self.assertNotIn("src", asset.attrib)
                self.assertTrue(asset.find("media-rep").get("src").startswith("file:///"))
            if bed:
                self.assertIn("a%20%23b.wav", xml)
                self.assertEqual([c.tag for c in root.find(".//spine/asset-clip")], ["asset-clip", "marker"])
            if os.environ.get("FCPXML_DTD"):
                subprocess.run(["xmllint", "--nonet", "--noout", "--dtdvalid", os.environ["FCPXML_DTD"], "-"],
                               input=xml.encode(), check=True)

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "requires Pillow")
    def test_wrap_and_font_fallback(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "caption.png"
            assemble.render_sub_png(path, "long subtitle " * 3, width=320, height=180)
            with Image.open(path) as img:
                left, top, right, bottom = img.getchannel("R").point(lambda x: 255 if x > 180 else 0).getbbox()
                self.assertGreater(bottom - top, 40)
                self.assertTrue(0 < left < right < 320)
            with patch.object(Path, "exists", return_value=False), self.assertWarnsRegex(RuntimeWarning, "中文字体"):
                assemble._find_cjk_font(22)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg and ffprobe")
    def test_native_handles_and_lufs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            src = root / "production_manifest.json"
            out = root / "out.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=160x90:r=24:d=2",
                            "-f", "lavfi", "-i", "sine=f=700:r=48000:d=2", "-c:v", "libx264",
                            "-c:a", "aac", str(root / "clip.mp4")], check=True)
            shots = [{"id": i, "video_file": "clip.mp4"} for i in "ABC"]
            shots[1]["editorial"] = dict(trim_in=.5, trim_out=1.5, audio_pre_lap_s=.25, audio_post_lap_s=.25)
            shots[1]["post"] = dict(keep_native_sfx_gain=.2)
            src.write_text(json.dumps({"shots": shots}))
            for enabled in (False, True):
                result = assemble.assemble_film(src, out, width=160, height=90, preset="ultrafast",
                                                audio_laps=enabled, target_lufs=-16 if enabled else None)
                samples = array.array("h", subprocess.check_output(
                    ["ffmpeg", "-v", "error", "-i", str(out), "-vn", "-ac", "1", "-ar", "48000", "-f", "s16le", "-"]))
                first = next(i for i, x in enumerate(samples) if abs(x) > 100)
                last = next(i for i, x in enumerate(reversed(samples)) if abs(x) > 100)
                self.assertAlmostEqual(first / 48000, 1.75 if enabled else 2, delta=.01)
                self.assertAlmostEqual((len(samples) - last) / 48000, 3.25 if enabled else 3, delta=.01)
                if enabled:
                    self.assertAlmostEqual(result["audio_lufs"], -16, delta=.5)
                else:
                    self.assertTrue(any("J/L-Cut" in w for w in result["warnings"]))
                    self.assertTrue(any("原声已静音" in w for w in result["warnings"]))
