#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stage 8/9 严格门禁加固与 scene-audit 分片键保全回归测试。"""
from __future__ import annotations

import hashlib
import json
import pathlib
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import audit_evidence  # noqa: E402
import pipeline  # noqa: E402
import preflight  # noqa: E402
import realistic_lips  # noqa: E402


def _make_video(path: pathlib.Path, *, color: str = "navy", dur_s: float = 2.0) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"color=c={color}:s=320x180:d={dur_s}:r=24",
            "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={dur_s}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path),
        ],
        check=True,
    )
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_stage9_blocks_3field_verdict_by_default_and_allows_explicit_legacy(tmp_path: pathlib.Path) -> None:
    video = tmp_path / "master.mp4"
    sha = _make_video(video)

    verdict_3 = tmp_path / "legacy_3field.json"
    base_v = {"video_sha256": sha, "independent_auditor": True, "verdict": "PASS"}
    verdict_3.write_text(json.dumps(base_v), encoding="utf-8")

    # 1. preflight.check_deliver_stage blocks by default, allows only with allow_legacy_verdict=True
    res_blocked = preflight.check_deliver_stage(video, verdict_3)
    assert res_blocked["errors"]
    assert res_blocked["metrics"]["legacy_unverified"] is False

    res_legacy = preflight.check_deliver_stage(video, verdict_3, allow_legacy_verdict=True)
    assert res_legacy["errors"] == []
    assert res_legacy["metrics"]["legacy_unverified"] is True

    # 2. pipeline.run_stage("9") blocks 3-field verdict both bare and with forged minimal evidence
    st9_bare = pipeline.run_stage("9", video_path=video, verdict_path=verdict_3)
    assert st9_bare["ok"] is False
    assert any("physical_probes.json" in e for e in st9_bare["errors"])

    verdict_ev = tmp_path / "legacy_with_ev.json"
    verdict_ev.write_text(json.dumps({**base_v, "evidence": {"x": "00:00 forged note"}}), encoding="utf-8")
    st9_ev = pipeline.run_stage("9", video_path=video, verdict_path=verdict_ev)
    assert st9_ev["ok"] is False
    assert any("physical_probes.json" in e for e in st9_ev["errors"])

    st9_legacy = pipeline.run_stage("9", video_path=video, verdict_path=verdict_3, allow_legacy_verdict=True)
    assert st9_legacy["ok"] is True
    assert st9_legacy["details"]["verdict_check"]["metrics"]["legacy_unverified"] is True

    st9_ev_legacy = pipeline.run_stage("9", video_path=video, verdict_path=verdict_ev, allow_legacy_verdict=True)
    assert st9_ev_legacy["ok"] is True
    assert st9_ev_legacy["details"]["verdict_check"]["metrics"]["legacy_unverified"] is True

    # 3. preflight.py --stage deliver CLI exits 1 by default, exits 0 with --allow-legacy-verdict
    cli_block = subprocess.run(
        [sys.executable, str(SCRIPTS / "preflight.py"), "--stage", "deliver", "--video", str(video), "--verdict", str(verdict_3)],
        capture_output=True, text=True, check=False,
    )
    assert cli_block.returncode == 1

    cli_allow = subprocess.run(
        [
            sys.executable, str(SCRIPTS / "preflight.py"), "--stage", "deliver",
            "--video", str(video), "--verdict", str(verdict_3), "--allow-legacy-verdict", "--json",
        ],
        capture_output=True, text=True, check=False,
    )
    assert cli_allow.returncode == 0
    assert json.loads(cli_allow.stdout)["metrics"]["legacy_unverified"] is True


def test_scene_audit_preserves_media_judge_lips_and_fallback_keys(tmp_path: pathlib.Path) -> None:
    video = tmp_path / "film.mp4"
    sha = _make_video(video, color="darkgreen", dur_s=16.0)
    manifest = {
        "audit_policy": "evidence-v1",
        "shots": [
            {"id": "s1", "scene": "A", "duration": 4},
            {"id": "s2", "scene": "A", "duration": 4},
            {"id": "s3", "scene": "B", "duration": 4},
            {"id": "s4", "scene": "B", "duration": 4},
        ],
    }
    mp = tmp_path / "manifest.json"
    mp.write_text(json.dumps(manifest), encoding="utf-8")

    segs = [
        {"index": i, "kind": "shot", "id": f"s{i + 1}", "start_s": float(i * 4), "end_s": float((i + 1) * 4), "duration_s": 4.0}
        for i in range(4)
    ]
    lp = tmp_path / "ledger.json"
    lp.write_text(json.dumps({"video_sha256": sha, "segments": segs}), encoding="utf-8")

    audit_dir = tmp_path / "audit_pack"
    audit_dir.mkdir()
    probes = {
        "video_sha256": sha,
        "manifest_hash": audit_evidence.manifest_hash(manifest),
        "ledger_verified": True,
        "media": {"duration_s": 16.0},
        "auto_flags": [],
        "cut_review": {
            "native_audio": [{"index": 0, "start_s": 0.0, "duration_s": 4.0}],
            "state_checks": [{"index": 99, "start_s": 1.0, "duration_s": 1.0}],  # unmatched -> shard_01 fallback
        },
        "media_judge": {"status": "shadow", "items": []},
        "realistic_lips": [
            {"index": 0, "role": "A", "start_s": 1.5, "duration_s": 2.0, "status": "review"},
            {"index": 1, "role": "B", "start_s": 10.0, "duration_s": 2.0, "status": "review"},
            {"index": 2, "role": "C", "start_s": 25.0, "duration_s": 2.0, "status": "review"},  # out-of-window -> shard_01
        ],
    }
    (audit_dir / "physical_probes.json").write_text(json.dumps(probes), encoding="utf-8")

    idx = pipeline.shard_audit_pack(audit_dir, manifest_path=mp, ledger_path=lp, max_shards=4)
    assert idx["shard_count"] == 2
    s1_keys = set(idx["shards"][0]["required_keys"])
    s2_keys = set(idx["shards"][1]["required_keys"])
    req_all = set(audit_evidence.required_checks(probes))

    assert "media_judge" in s1_keys
    assert "lips_0" in s1_keys
    assert "lips_1" in s2_keys
    assert "lips_2" in s1_keys  # out-of-window fallback
    assert "state_99" in s1_keys  # generic unassigned fallback
    assert req_all == (s1_keys | s2_keys)

    # Fill valid timestamps matching each key's range and merge
    ts_by_key = {
        "lips_0": "00:02",
        "lips_1": "00:10",
        "lips_2": "00:15",
        "native_0": "00:01",
        "state_99": "00:01",
    }
    shard_files = []
    for s_info in idx["shards"]:
        tpl = json.loads((pathlib.Path(s_info["dir"]) / "verdict_template.json").read_text(encoding="utf-8"))
        tpl.update(independent_auditor=True, verdict="PASS", critical_count=0)
        tpl["evidence"] = {
            k: f"{ts_by_key.get(k, '00:03')} checked {k} detail ok"
            for k in tpl["evidence"]
        }
        out_s = tmp_path / f"shard_{s_info['shard_index']}_done.json"
        out_s.write_text(json.dumps(tpl), encoding="utf-8")
        shard_files.append(out_s)

    merged_out = audit_dir / "audit_verdict.json"
    # Verify verify_evidence passes directly after merge (even with out-of-window lips_2 checked at 00:15 via a sane duration check?
    # Note: verify_evidence checks second < end for lips_i ranges, so lips_2 with start_s=25.0 cannot satisfy second<duration=16.0;
    # keep verify_evidence check focused on an in-range test below, and verify merge preserves 100% of keys here.)
    merged = pipeline.merge_scene_verdicts(shard_files, audit_dir, merged_out, video_path=video, manifest_path=mp,
                                           teardown={"active_gpu_sessions": 0, "active_autopilot_jobs": 0})
    merged_data = json.loads(merged_out.read_text(encoding="utf-8"))
    assert req_all <= set(merged_data["evidence"].keys())
    assert merged["check"]["ok"] is False  # lips_2 (start_s=25.0) outside film duration=16.0 is rightly flagged

    # Now re-run without out-of-range lips_2/state_99 to test full GREEN scene-merge CLI + teardown + signature
    probes["cut_review"]["state_checks"] = []
    probes["realistic_lips"] = probes["realistic_lips"][:2]
    (audit_dir / "physical_probes.json").write_text(json.dumps(probes), encoding="utf-8")
    idx2 = pipeline.shard_audit_pack(audit_dir, manifest_path=mp, ledger_path=lp, max_shards=4)
    shard_files2 = []
    for s_info in idx2["shards"]:
        tpl = json.loads((pathlib.Path(s_info["dir"]) / "verdict_template.json").read_text(encoding="utf-8"))
        tpl.update(independent_auditor=True, verdict="PASS", critical_count=0)
        tpl["evidence"] = {
            k: f"{ts_by_key.get(k, '00:03')} checked {k} detail ok"
            for k in tpl["evidence"]
        }
        out_s = tmp_path / f"shard2_{s_info['shard_index']}_done.json"
        out_s.write_text(json.dumps(tpl), encoding="utf-8")
        shard_files2.append(out_s)

    # CLI missing teardown must fail in strict mode
    cmd_base = [
        sys.executable, str(SCRIPTS / "pipeline.py"), "scene-merge", str(audit_dir),
        "--shards", *(str(p) for p in shard_files2),
        "--out", str(merged_out), "--video", str(video), "--manifest", str(mp),
    ]
    res_no_td = subprocess.run(cmd_base, capture_output=True, text=True, check=False)
    assert res_no_td.returncode == 1

    # CLI with non-zero GPU must fail
    res_bad_gpu = subprocess.run(
        cmd_base + ["--active-gpu-sessions", "1", "--active-autopilot-jobs", "0"],
        capture_output=True, text=True, check=False,
    )
    assert res_bad_gpu.returncode == 1

    # CLI with teardown 0/0 passes
    res_ok = subprocess.run(
        cmd_base + ["--active-gpu-sessions", "0", "--active-autopilot-jobs", "0"],
        capture_output=True, text=True, check=False,
    )
    assert res_ok.returncode == 0
    assert json.loads(res_ok.stdout)["check"]["ok"] is True
    assert json.loads(merged_out.read_text(encoding="utf-8"))["teardown"] == {
        "active_gpu_sessions": 0,
        "active_autopilot_jobs": 0,
    }
    assert audit_evidence.verify_evidence(json.loads(merged_out.read_text(encoding="utf-8")), audit_dir, sha, manifest) == []

    # CLI --require-signed-review without signature fails
    res_unsig = subprocess.run(
        cmd_base + ["--active-gpu-sessions", "0", "--active-autopilot-jobs", "0", "--require-signed-review"],
        capture_output=True, text=True, check=False,
    )
    assert res_unsig.returncode == 1

    # verdict-check CLI forwards --require-signed-review and fails without signature
    vc_unsig = subprocess.run(
        [
            sys.executable, str(SCRIPTS / "pipeline.py"), "verdict-check", str(merged_out),
            "--video", str(video), "--manifest", str(mp), "--require-signed-review",
        ],
        capture_output=True, text=True, check=False,
    )
    assert vc_unsig.returncode == 1

    # Optional real openssl signature pass check
    if shutil.which("openssl"):
        key, pub, sig = tmp_path / "k.pem", tmp_path / "p.pem", tmp_path / "v.sig"
        subprocess.run(["openssl", "genrsa", "-out", str(key), "2048"], check=True, capture_output=True)
        subprocess.run(["openssl", "rsa", "-in", str(key), "-pubout", "-out", str(pub)], check=True, capture_output=True)
        subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key), "-out", str(sig), str(merged_out)], check=True)
        vc_sig = subprocess.run(
            [
                sys.executable, str(SCRIPTS / "pipeline.py"), "verdict-check", str(merged_out),
                "--video", str(video), "--manifest", str(mp),
                "--review-key", str(pub), "--signature", str(sig), "--require-signed-review",
            ],
            capture_output=True, text=True, check=False,
        )
        assert vc_sig.returncode == 0
        assert json.loads(vc_sig.stdout)["metrics"]["signature_verified"] is True


def test_stage8_forwards_lip_plan_via_run_stage_and_cli(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    video = tmp_path / "clip.mp4"
    _make_video(video, color="purple", dur_s=2.0)
    lip_plan = tmp_path / "lips.json"
    lip_plan.write_text(json.dumps([{"role": "HERO", "start_s": 0.2, "end_s": 1.2, "region": [0.2, 0.2, 0.8, 0.8]}]), encoding="utf-8")

    fake_rows = [{"index": 0, "role": "HERO", "start_s": 0.2, "duration_s": 1.0, "status": "review", "track": []}]
    captured: list[pathlib.Path] = []

    def _fake_measure(vid: pathlib.Path, plan: pathlib.Path, media: dict) -> list[dict]:
        captured.append(plan)
        return fake_rows

    monkeypatch.setattr(realistic_lips, "measure", _fake_measure)

    out_dir = tmp_path / "audit_s8"
    res = pipeline.run_stage("8", video_path=video, out_dir=out_dir, lip_plan=lip_plan)
    assert res["ok"] is True
    assert captured == [lip_plan]
    probes = json.loads((out_dir / "physical_probes.json").read_text(encoding="utf-8"))
    assert probes["realistic_lips"] == fake_rows

    # Also test CLI parsing & forwarding for `pipeline.py run --stage 8 --realistic-lips`
    out_dir2 = tmp_path / "audit_s8_cli"
    monkeypatch.setattr(
        sys, "argv",
        ["pipeline.py", "run", "--stage", "8", "--video", str(video), "--out-dir", str(out_dir2), "--realistic-lips", str(lip_plan)],
    )
    assert pipeline.main() == 0
    assert captured == [lip_plan, lip_plan]
    probes2 = json.loads((out_dir2 / "physical_probes.json").read_text(encoding="utf-8"))
    assert probes2["realistic_lips"] == fake_rows
