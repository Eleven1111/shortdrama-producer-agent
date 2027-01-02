"""Tests for Swift tool caching, lip frame-count stability, media_judge optimizations, and hygiene checks."""
from __future__ import annotations

import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import types

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import common_io  # noqa: E402
import media_judge  # noqa: E402
import realistic_lips  # noqa: E402
import validate_structure  # noqa: E402


def test_realistic_lips_shifted_equal_duration_windows_keep_132_frames(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rng = random.Random(7)
    db = [rng.uniform(-52, -16) for _ in range(132)]
    mouths = [[dict(x=30 + i * 0.1, y=30, width=25, gap=rng.uniform(1, 8), confidence=0.98)] for i in range(132)]
    seen_counts: list[int] = []

    def fake_extract(video, start, count, fps, width, height):
        seen_counts.append(count)
        return zip(mouths[:count], db[:count])

    monkeypatch.setattr(realistic_lips, "_extract", fake_extract)
    media = dict(has_audio=True, vfr_detected=False, width=100, height=100, fps_avg=24, video_duration_s=10.0)
    plan = tmp_path / "cues.json"

    # Window 2 intentionally hits round(5.5209*24)=133 vs round(0.0208*24)=0 (old formula yielded 133).
    cue_base = dict(role="A", region=[0, 0, 1, 1], start_s=0.0, end_s=5.5)
    plan.write_text(json.dumps([cue_base]), encoding="utf-8")
    base = realistic_lips.measure(tmp_path / "v.mp4", plan, media)[0]

    ref_file = tmp_path / "ref.json"
    ref_file.write_text(json.dumps({"video_sha256": "abc", "realistic_lips": [base]}), encoding="utf-8")

    cue_shifted = dict(role="A", region=[0, 0, 1, 1], start_s=0.0208, end_s=5.5209, reference="ref.json")
    plan.write_text(json.dumps([cue_shifted]), encoding="utf-8")
    shifted = realistic_lips.measure(tmp_path / "v.mp4", plan, media)[0]

    assert seen_counts == [132, 132]
    assert base["frames"] == base["tracked_frames"] == 132
    assert shifted["frames"] == shifted["tracked_frames"] == 132
    assert shifted["status"] == "aligned_to_reference"


def test_compile_swift_tool_fallback_and_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "vision_sample.swift"
    src.write_text("print(\"ok\")\n", encoding="utf-8")
    cache_root = tmp_path / "temp_cache"
    cache_root.mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(cache_root))

    # (a) Fallback when swiftc is absent.
    monkeypatch.setattr(shutil, "which", lambda name: None)
    assert common_io.compile_swift_tool(src) == ["swift", str(src)]

    # (b) Compile once with mocked swiftc, reuse cache on second call.
    compile_calls: list[list[str]] = []
    version_box = ["Apple Swift version 6.0 (swiftlang-6.0.0)"]

    def fake_run(cmd, **kw):
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=version_box[0], stderr="")
        compile_calls.append(list(cmd))
        out = Path(cmd[cmd.index("-o") + 1])
        out.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
        os.chmod(out, 0o755)
        return subprocess.CompletedProcess(cmd, 0)

    common_io._swiftc_tag.cache_clear()
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/swiftc" if name == "swiftc" else None)
    monkeypatch.setattr(subprocess, "run", fake_run)

    first = common_io.compile_swift_tool(src)
    second = common_io.compile_swift_tool(src)
    assert first == second
    assert len(compile_calls) == 1
    assert Path(first[0]).is_file() and os.access(first[0], os.X_OK)
    assert str(cache_root) in first[0]

    # (c) Changing swiftc version invalidates the cache key.
    version_box[0] = "Apple Swift version 6.1 (swiftlang-6.1.0)"
    common_io._swiftc_tag.cache_clear()
    third = common_io.compile_swift_tool(src)
    assert third != first
    assert len(compile_calls) == 2
    assert Path(third[0]).is_file() and os.access(third[0], os.X_OK)


def test_media_judge_speech_skips_ffmpeg_when_whisper_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    model = tmp_path / "ggml-tiny.bin"
    model.touch()
    monkeypatch.setenv("SDP_WHISPER_MODEL", str(model))
    monkeypatch.setattr(shutil, "which", lambda name: None)

    def forbid_run(*args, **kwargs):
        raise AssertionError("ffmpeg/subprocess.run must not be called when whisper-cli is missing")

    monkeypatch.setattr(subprocess, "run", forbid_run)
    result = media_judge._speech(tmp_path / "clip.mp4", 0.0, 2.0, "你好")
    assert result == {"status": "inconclusive", "reason": "missing whisper-cli"}


def test_media_judge_measure_opens_videocapture_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeMat:
        shape = (8, 8)
        size = 64

        def __getitem__(self, item):
            return self

        def __gt__(self, other):
            return self

        def mean(self) -> float:
            return 0.1

    state = {"opens": 0, "releases": 0}

    class FakeCapture:
        def __init__(self, path: str) -> None:
            state["opens"] += 1

        def set(self, prop, value) -> bool:
            return True

        def read(self):
            return True, FakeMat()

        def release(self) -> None:
            state["releases"] += 1

    fake_cv = types.SimpleNamespace(
        error=RuntimeError,
        CAP_PROP_POS_MSEC=0,
        COLOR_BGR2GRAY=1,
        VideoCapture=FakeCapture,
        cvtColor=lambda frame, code: frame,
        absdiff=lambda a, b: a,
        imencode=lambda ext, frame: (False, b""),
    )
    monkeypatch.setitem(sys.modules, "cv2", fake_cv)
    monkeypatch.setenv("SDP_WHISPER_MODEL", str(tmp_path / "missing.bin"))

    segs = [
        {"id": "s1", "index": 0, "start_s": 0.0, "duration_s": 1.0},
        {"id": "s2", "index": 1, "start_s": 1.0, "duration_s": 1.0},
        {"id": "s3", "index": 2, "start_s": 2.0, "duration_s": 1.0},
    ]
    report = media_judge.measure(tmp_path / "film.mp4", {}, segs, tmp_path)
    assert state == {"opens": 1, "releases": 1}
    assert len(report["segments"]) == 3
    assert all(len(row["sample_targets_s"]) == 5 for row in report["segments"])
    assert all(row["motion"]["status"] == "measured" for row in report["segments"])


def test_validate_structure_covers_docs_benchmark_and_swift(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "repo"
    for rel in ("references", "scripts", "packs", "docs", "benchmark"):
        (root / rel).mkdir(parents=True)

    (root / "LICENSE").write_text("MIT\n", encoding="utf-8")
    (root / "NOTICE.md").write_text("Notice\n", encoding="utf-8")
    (root / "SKILL.md").write_text('---\nversion: "5.6.0"\n---\n', encoding="utf-8")
    (root / "AGENTS.md").write_text("# Agents\n", encoding="utf-8")
    (root / "README.md").write_text(
        "version-5.6.0-blue v5.6.0 LICENSE NOTICE.md\n",
        encoding="utf-8",
    )
    (root / "docs" / "x.md").write_text("bad path /Users/alice/work/file.txt\n", encoding="utf-8")
    (root / "docs" / "orphan.md").write_text("clean doc\n", encoding="utf-8")
    (root / "benchmark" / "x.py").write_text("P = '/Users/alice/bench.png'\n", encoding="utf-8")
    (root / "scripts" / "x.swift").write_text('let p = "/Users/alice/img.png"\n', encoding="utf-8")
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "version": "5.6.0",
                "dependencies": {
                    "scripts": [],
                    "references": [],
                    "packs": [],
                    "data": [],
                    "docs": ["docs/x.md", "docs/missing.md"],
                },
            }
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(validate_structure, "ROOT", root)

    hygiene_errors: list[str] = []
    validate_structure.check_hygiene_and_legal(hygiene_errors)
    assert any("docs/x.md" in e and "/Users/" in e for e in hygiene_errors)
    assert any("benchmark/x.py" in e and "/Users/" in e for e in hygiene_errors)
    assert any("scripts/x.swift" in e and "/Users/" in e for e in hygiene_errors)

    manifest_errors: list[str] = []
    validate_structure.check_manifest_and_version(manifest_errors)
    assert any("docs/orphan.md" in e for e in manifest_errors)
    assert any("docs/missing.md" in e for e in manifest_errors)
