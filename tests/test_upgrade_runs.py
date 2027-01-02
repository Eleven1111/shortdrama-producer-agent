import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import runs


def sample(i=1, **changes):
    return dict(dict(run_id=str(i), case="production", shot="shot_01", backend="demo",
                     prompt_sha="abc", refs_sha=[], rules_version="1", cost=2, wait_s=5,
                     human_s=1, situation="双人对话", difficulty="口型", prompt="对话",
                     result="shot.mp4", ref_types=["人像"]), **changes)


class RunsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "runs.jsonl"

    def test_coverage_separates_versions_and_checks_references(self):
        fixed = runs.cases(self.path.parent)
        self.assertEqual(len({c["case"] for c in fixed}), 20)
        self.assertEqual(len(runs.cases(suite="core")), 10)
        rows = [sample(f"{c['case']}-{i}", case=c["case"], refs_sha=c["refs_sha"],
                       accepted=True, reviewer="A", used_range_s=[0, 2]) for c in fixed for i in range(5)]
        self.assertTrue(runs.report(rows)["coverage"][0]["five_each"])
        rows[-1]["refs_sha"] = []
        self.assertFalse(runs.report(rows)["coverage"][0]["five_each"])
        rows[-1]["rules_version"] = "2"
        self.assertEqual(len(runs.report(rows)["coverage"]), 2)

    def test_manual_review_and_replay(self):
        for i in range(3):
            self.assertTrue(runs.append_run(self.path, sample(i)))
        runs.review(self.path, "0", "A", 2, accept=[1, 3])
        runs.review(self.path, "1", "A", 4, reject="lip_sync")
        self.assertFalse(runs.append_run(self.path, sample(0)))
        m = runs.metrics(runs.read_runs(self.path))
        self.assertEqual((m["pending"], m["acceptance_rate"], m["cost_per_accepted_s"]), (1, .5, 2))
        self.assertEqual(m["accepted_s_per_human_hour"], 900)
        self.assertEqual(m["reject_reasons"], {"lip_sync": 1})

    def test_invalid_review_preserves_log(self):
        runs.append_run(self.path, sample())
        original = self.path.read_bytes()
        for args in (dict(accept=[1, 1]), dict(accept=[0, float("nan")]), dict(reject="unknown")):
            with self.assertRaises(ValueError):
                runs.review(self.path, "1", "A", 3, **args)
        with self.assertRaises(ValueError):
            runs.append_run(self.path, sample(backend="other"))
        self.assertEqual(original, self.path.read_bytes())

    def test_unconfirmed_cost(self):
        runs.append_run(self.path, sample(cost=None, reserved_credits=4))
        runs.review(self.path, "1", "A", 1, accept=[0, 2])
        m = runs.metrics(runs.read_runs(self.path))
        self.assertEqual(m["reserved_credits"], 4)
        self.assertIsNone(m["total_cost"])
        self.assertIsNone(m["cost_per_accepted_s"])

    def test_rights_before_ranking(self):
        rows = [sample(i, rights=right, accepted=i != 2) for i, right in
                enumerate([None, "unknown", "licensed", "owned", "owned", "owned", "owned"])]
        result = runs.search(rows, "双人对话", "口型", "demo")
        self.assertEqual(result["failure"]["run_id"], "2")
        self.assertEqual(result["success"]["run_id"], "3")
        self.assertEqual(result["recommendation"]["acceptance_rate"], .8)
        self.assertFalse(runs.search(rows, "双人对话", "光影")["top3"])
        self.assertFalse(runs.search(rows, "双人对话", "口型", "other")["top3"])

    def test_review_metadata_confirms_cost_and_checks_prompt(self):
        import hashlib
        digest = hashlib.sha256("对话".encode()).hexdigest()
        runs.append_run(self.path, sample(prompt_sha=digest, cost=None))
        with self.assertRaises(ValueError):
            runs.review(self.path, "1", "A", 1, accept=[0, 1], metadata={"prompt": "wrong"})
        runs.review(self.path, "1", "A", 1, accept=[0, 1],
                    metadata={"rights": "owned", "cost": 8, "prompt": "对话"})
        rows = runs.read_runs(self.path)
        self.assertEqual(runs.metrics(rows)["cost_per_accepted_s"], 8)
        self.assertEqual(runs.search(rows, "双人对话", "口型")["success"]["run_id"], "1")
