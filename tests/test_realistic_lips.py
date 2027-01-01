import json
from pathlib import Path
import random
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_evidence
import realistic_lips as lips


def test_relative_drift():
    rng = random.Random(32)
    gap = [rng.random() / 2 for _ in range(120)]
    db = [rng.uniform(-50, -15) for _ in gap]
    def delay(seq, n):
        return [seq[0]] * n + seq[:len(seq)-n]
    for v, a in ((0, 0), (0, 3), (3, 0), (3, 3)):
        assert lips.lag(gap, delay(gap, v), 24) == v
        assert lips.lag(db, delay(db, a), 24) == a
    assert lips.lag(gap, [0]*120, 24) is None
    assert lips.lag(gap, [None]*120, 24) is None


def test_face_selection():
    face = dict(x=30, y=40, width=20, confidence=.98, gap=3)
    other = dict(face, x=80)
    assert lips.pick([face, other], (0,0,50,100), None) == face
    assert lips.pick([face, other], (0,0,100,100), None) is None
    assert lips.pick([other], (0,0,100,100), face) is None
    assert lips.pick([face, dict(face, x=32)], (0,0,100,100), face) is None


def test_evidence_required():
    assert "lips_0" in audit_evidence.required_checks({"cut_review": {}, "realistic_lips": [{}]})
    assert "lips_0" not in audit_evidence.required_checks({"cut_review": {}})


def test_role_check_and_missing_tracker(tmp_path, monkeypatch):
    plan = tmp_path / "cues.json"
    media = dict(has_audio=True, vfr_detected=False, width=100, height=100,
                 fps_avg=24, video_duration_s=5)
    cue = dict(role="A", region=[0, 0, 1, 1], start_s=0, end_s=5)
    plan.write_text(json.dumps([cue]))
    rng = random.Random(17)
    db = [rng.uniform(-52, -16) for _ in range(120)]
    mouths = [[dict(x=30+i*.1, y=30, width=25, gap=rng.uniform(1, 8), confidence=.98)]
              for i in range(120)]
    def measure():
        return lips.measure(tmp_path / "test.mp4", plan, media)[0]
    monkeypatch.setattr(lips, "_extract", lambda *args: zip(mouths, db))
    base = measure()
    assert base["tracked_frames"] == 120 and base["status"] == "review"
    (tmp_path/"ref.json").write_text(json.dumps({"video_sha256": "sample", "realistic_lips":[base]}))
    plan.write_text(json.dumps([dict(cue, reference="ref.json")]))
    assert measure()["status"] == "aligned_to_reference"
    monkeypatch.setattr(lips, "_extract", lambda *args: zip(mouths, [-60]*3+db[:-3]))
    shifted = measure()
    assert shifted["status"] == "drift" and shifted["drift_ms"] == 125
    monkeypatch.setattr(lips, "_extract", lambda *args: zip([[]]*120, db))
    assert measure()["status"] == "inconclusive"
    def no_engine(*args):
        raise OSError("no Vision")
    monkeypatch.setattr(lips, "_extract", no_engine)
    assert measure()["status"] == "inconclusive"
    plan.write_text(json.dumps([dict(cue, region=[0,0,2,2])]))
    with pytest.raises(ValueError):
        measure()


def test_silent_pose_not_speech():
    track = [dict(dbfs=-25 if 25 <= i < 40 else -60, opening=.3 if i<3 or 22<=i<42 else .02)
             for i in range(60)]
    assert lips._summarize(track,24)["open_frames"] == [22,41]
    assert lips._summarize([dict(p,dbfs=-60) for p in track],24)["status"] == "inconclusive"
    assert lips._summarize([dict(p,opening=.2) for p in track],24)["status"] == "inconclusive"
