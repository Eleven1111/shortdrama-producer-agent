"""Offline compiler contracts. No provider or generation calls."""
import datetime
import json
import pathlib
import tempfile
import unittest

import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import compile_manifest as compiler
import diagnose_prompt
import h3_check
import model_specs
import omni_check


class CompilerUpgrade(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = pathlib.Path(temp.name)
        self.description = {
            "id": "shot_03", "duration": 4.5,
            "subject": [{"ref": "hero", "action": "slides a note across the table"}],
            "framing": "eye-level medium shot",
            "camera": {"move": "static", "motivation": "keep both hands visible"},
            "light": "cool light from the left",
            "beats": [[0, 2, "wait"], [2, 4, "slide the note"]],
            "dialogue": [{"who": "hero", "lang": "zh", "text": "你自己看。"}],
            "sound": ["rain", "paper rustle"], "end_state": "the note rests by the other hand",
        }
        self.project = {"assets": {"characters": {"hero": "refs/a.png"}}, "shots": [self.description]}

    def job(self, filename):
        return json.loads((self.root / filename).read_text())[0]

    def test_legacy(self):
        src = "# shot 1 / 1 | first\n# edit: refs=refs/alice.png,refs/b.png\nDuration: 4.5s"
        shot = compiler.compile_bundle(src, self.root)["shots"][0]
        self.assertEqual(shot["duration"], 5)
        self.assertEqual(shot["post"]["trim_out"], 4.5)
        self.assertEqual(shot["refs"], ["refs/alice.png", "refs/b.png"])
        for batch in ("omni_jobs.json", "h3_shots.json", "flow_manifest.json"):
            self.assertEqual(self.job(batch)["refs"], shot["refs"])
        self.assertEqual(self.job("h3_shots.json")["image"], "refs/alice.png")
        self.assertEqual((self.root / shot["prompt_file"]).read_text(), "Duration: 4.5s\n")
        self.assertFalse((self.root / "seedance_jobs.json").exists())

    def test_structured_dialects(self):
        manifest = compiler.compile_structured(self.project, self.root)
        self.assertEqual(manifest["shots"][0]["refs"], ["hero"])
        omni = self.job("omni_jobs.json")["prompt"]
        h3 = (self.root / self.job("h3_shots.json")["prompt"]).read_text()
        seed = self.job("seedance_jobs.json")["prompt"]
        self.assertEqual(len({omni, h3, seed}), 3)
        self.assertIn("(S1) says: <d>[Chinese] 你自己看。</d>", h3)
        self.assertEqual(omni_check.check_one(omni)[0], [])
        self.assertEqual(h3_check.check_one(h3)[:2], ("ref2va", []))
        self.assertEqual(diagnose_prompt.diagnose(seed)["contradictions"], [])
        for batch in ("omni_jobs.json", "h3_shots.json", "flow_manifest.json", "seedance_jobs.json"):
            self.assertEqual(self.job(batch)["refs"], ["refs/a.png"])

    def test_override_is_local(self):
        self.description["override"] = {"seedance": "manual", "omni": None}
        self.project["meta"] = {"model": "seedance-2.6"}
        shot = compiler.compile_structured(self.project, self.root)["shots"][0]
        self.assertEqual((self.root / shot["prompt_file"]).read_text(), "manual\n")
        self.assertEqual(self.job("seedance_jobs.json")["prompt"], "manual")
        self.assertIn("Single continuous shot", self.job("flow_manifest.json")["prompt"])

    def test_advisory(self):
        self.description["subject"][0]["action"] = "把纸条慢慢推过桌面"
        shot = compiler.compile_structured(self.project, self.root)["shots"][0]
        self.assertTrue(shot["prompt_checks"]["h3"]["errors"])
        self.assertEqual(shot["dialogue"][0]["speaker"], "hero")

    def test_invalid_beats(self):
        self.description["beats"] = [[0, 5, "hold"]]
        with self.assertRaises(ValueError):
            compiler.compile_structured(self.project, self.root)

    def test_registry(self):
        self.assertEqual(model_specs.get_model_spec("seedance-2.6")["max_image_refs"], 30)
        self.assertEqual(model_specs.get_model_spec("seedance-2.6-flash")["max_image_refs"], 10)
        self.assertTrue(model_specs.staleness_warnings(datetime.date(2030, 1, 1)))
