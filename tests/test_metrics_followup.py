import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import runs


def batch(version):
    return [dict(run_id=f"{version}-{c['case']}-{n}", case=c["case"], trial=n, shot=c["shot"],
                 backend="demo", rules_version=version, prompt_sha=c["script_sha"], prompt=c["script"],
                 duration=6, refs_sha=c["refs_sha"], cost=1, wait_s=1, human_s=1,
                 accepted=True, used_range_s=[0, 1], reviewer="test")
            for c in runs.cases() for n in range(1, 6)]


def test_verified_coverage_excludes_production_and_ambiguous_trials():
    rows = batch("A")
    rows.append(dict(rows[0], case="production", run_id="prod", cost=123))
    report = runs.report(rows)
    assert report["production_metrics"]["total_cost"] == 123
    assert report["coverage"][0]["benchmark_metrics"]["total_cost"] == 100
    assert report["coverage"][0]["verified_five_each"]
    core_report = runs.report(rows, suite="core")
    assert core_report["coverage"][0]["benchmark_metrics"]["total_cost"] == 50
    assert core_report["coverage"][0]["verified_five_each"]
    for changes in (dict(trial=2), dict(trial=True), dict(prompt_sha="f"*64),
                    dict(script_sha="1"*64), dict(duration=4), dict(prompt="changed"), dict(refs_sha=[])):
        modified = [dict(rows[0], **changes)] + rows[1:]
        assert not runs.report(modified)["coverage"][0]["verified_five_each"]


def test_comparison_needs_complete_pairs():
    rows = batch("A") + batch("B")
    rows[0].update(accepted=False, reject_reason="lip_sync", used_range_s=None)
    result = runs.compare(rows, "demo", "A", "B")
    assert result["matched"] == 100 and result["acceptance_rate_delta"] == .01
    core_result = runs.compare(rows, "demo", "A", "B", suite="core")
    assert core_result["matched"] == 50 and core_result["acceptance_rate_delta"] == .02
    assert runs.compare(rows[:-1], "demo", "A", "B")["observed_no_drop"] is None
    rows[-1]["seed"] = 123
    assert runs.compare(rows, "demo", "A", "B")["matched"] == 99


def test_pending_render_not_reviewable(tmp_path):
    path = tmp_path / "runs.jsonl"
    row = dict(batch("A")[0], accepted=None, used_range_s=None, render_status="interrupted")
    runs.append_run(path, row)
    with pytest.raises(ValueError, match="unfinished"):
        runs.review(path, row["run_id"], "test", 2, accept=[0, 1])
    assert runs.read_runs(path)[0]["accepted"] is None


def test_retrieval_requires_current_complete_human_labels():
    queries = json.loads((runs.BENCHMARK / "queries.json").read_text())
    rows = [dict(r, situation=s, difficulty=d, rights="owned", result=r["run_id"] + ".mp4")
            for r, (s, d) in zip(batch("A"), queries.values())]
    report = runs.retrieval_eval(rows)
    assert len(report["queries"]) == 8 and report["meets_target"] is None
    labels = report["label_template"]
    labels["reviewer"] = "test"
    with pytest.raises(ValueError):
        runs.retrieval_eval(rows, labels=labels)
    for i, judgments in enumerate(labels["judgments"].values()):
        for entry in judgments.values():
            entry.update(relevant=i < 6, reason="test fixture")
    assert runs.retrieval_eval(rows, labels=labels)["top3_rate"] == .75
    rows[0]["rights"] = "unknown"
    with pytest.raises(ValueError, match="snapshot"):
        runs.retrieval_eval(rows, labels=labels)
