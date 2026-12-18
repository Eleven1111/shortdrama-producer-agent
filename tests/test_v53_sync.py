"""Known delay and negative controls using local, deterministic audio only."""
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
from dialogue_sync import check_sync


class DialogueSyncTests(unittest.TestCase):
    def test_missing_sources_do_not_masquerade_as_zero_drift(self):
        self.assertEqual(check_sync("unused.mp4", [{}]), [])
        windows = [{"id": str(i), "start_s": i, "end_s": i + 1} for i in range(9)]
        results = check_sync("unused.mp4", [{"dialogue_windows": windows}])
        self.assertEqual([r["id"] for r in results], ["0", "2", "4", "6", "8"])
        self.assertTrue(all(r["status"] == "inconclusive" and r["offset_ms"] is None for r in results))

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires ffmpeg")
    def test_real_aac_tempo_and_ambiguous_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            stem, master = (pathlib.Path(tmp) / f for f in ("voice.wav", "master.mp4"))

            def measure(source, delay, tempo=1.0, noise=0):
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                                source, "-t", "1.25", "-ar", "48000", "-ac", "2", str(stem)], check=True)
                subprocess.run([
                    "ffmpeg", "-v", "error", "-y", "-i", str(stem), "-f", "lavfi", "-i",
                    f"anoisesrc=r=48000:seed=75:d=4:a={noise}", "-filter_complex",
                    f"[0:a]atempo={tempo},adelay={delay}|{delay}[speech];[speech][1:a]amix=inputs=2",
                    "-c:a", "aac", "-b:a", "192k", str(master),
                ], check=True)
                cue = {"id": "cue", "start_s": 1.5, "end_s": 1.5 + 1.25 / tempo,
                       "wav": str(stem), "atempo": tempo}
                return check_sync(master, [{"dialogue_windows": [cue]}])[0]

            source = "anoisesrc=r=48000:seed=124:a=0.45,lowpass=f=720"
            for delay, tempo in ((1250, 1.0), (1500, 1.0), (2240, 1.05)):
                result = measure(source, delay, tempo, noise=0.035)
                self.assertEqual(result["status"], "measured", result)
                self.assertAlmostEqual(result["offset_ms"], delay - 1500, delta=5)
            for src, noise in (("anullsrc", 0), ("sine=f=350", 0), (source.replace("0.45", "0.01"), 0.7)):
                result = measure(src, 1500, noise=noise)
                self.assertEqual(result["status"], "inconclusive", result)
                self.assertIsNone(result["offset_ms"])
