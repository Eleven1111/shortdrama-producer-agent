import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import pipeline
import preflight
import render
import rulebook
import stage_state


def _make_clip(path: Path) -> None:
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-f", "lavfi",
            "-i", "color=blue:s=160x90:r=24", "-t", "0.5",
            str(path),
        ],
        check=True,
    )


def test_render_frames_and_sha_invalidation(tmp_path):
    sf = tmp_path / "start.png"
    ef = tmp_path / "end.png"
    ref = tmp_path / "ref.png"
    sf.write_bytes(b"start-v1")
    ef.write_bytes(b"end-v1")
    ref.write_bytes(b"ref-v1")

    job = {
        "id": "s1",
        "prompt": "steady slow walk across courtyard",
        "duration": 6,
        "aspect_ratio": "9:16",
        "resolution": "720p",
        "start_frame": "start.png",
        "end_frame": "end.png",
    }
    key1, rec1, args1 = render.prepare(job, tmp_path)
    assert args1[args1.index("--initial-frame") + 1] == str(sf.resolve())
    assert args1[args1.index("--end-frame") + 1] == str(ef.resolve())
    assert "--ref" not in args1
    assert "--resolution" in args1
    assert rec1["start_frame_sha"] and rec1["end_frame_sha"]

    # Changing keyframe bytes must invalidate task key
    sf.write_bytes(b"start-v2")
    key2, _, _ = render.prepare(job, tmp_path)
    assert key2 != key1

    # Changing end_frame bytes must also invalidate task key
    ef.write_bytes(b"end-v2")
    key3, _, _ = render.prepare(job, tmp_path)
    assert key3 != key2

    # Mutual exclusion with refs
    with pytest.raises(ValueError, match="cannot combine"):
        render.prepare(dict(job, refs=["ref.png"]), tmp_path)

    # end_frame without start_frame rejected
    with pytest.raises(ValueError, match="end_frame requires start_frame"):
        render.prepare(
            {
                "id": "s2",
                "prompt": "quiet breeze",
                "duration": 5,
                "aspect_ratio": "9:16",
                "resolution": "360p",
                "end_frame": "end.png",
            },
            tmp_path,
        )


def test_render_ingredients_veo_lite_and_rejections(tmp_path):
    ref = tmp_path / "hero.png"
    ref.write_bytes(b"hero-bytes")

    # mode="ingredients" ignores nonexistent placeholder start_frame and uses --ref
    ing_job = {
        "id": "s_ing",
        "mode": "ingredients",
        "start_frame": "keyframes/kf_01.jpg",
        "refs": ["hero.png"],
        "prompt": "subtle glance toward window",
        "duration": 6,
        "aspect_ratio": "9:16",
        "resolution": "360p",
    }
    _, ing_rec, ing_args = render.prepare(ing_job, tmp_path)
    assert "--ref" in ing_args and "--initial-frame" not in ing_args
    assert "start_frame_sha" not in ing_rec
    assert ing_args[ing_args.index("--ref") + 1] == str(ref.resolve())

    # veo-3.1-lite maps to veo-lite, omits --resolution, enforces 4/6/8s
    veo_job = {
        "id": "s_veo",
        "model": "veo-3.1-lite",
        "prompt": "rain on stone steps",
        "duration": 6,
        "aspect_ratio": "16:9",
    }
    _, veo_rec, veo_args = render.prepare(veo_job, tmp_path)
    assert veo_args[veo_args.index("--model") + 1] == "veo-lite"
    assert "--resolution" not in veo_args
    assert veo_rec["backend"] == "veo-lite"
    assert veo_rec["resolution"] == "default"

    veo_job_8s = dict(veo_job, duration=8)
    veo_job_8s_1080 = dict(veo_job_8s, resolution="1080p")
    _, veo_rec_8s, _ = render.prepare(veo_job_8s, tmp_path)
    _, veo_rec_8s_1080, _ = render.prepare(veo_job_8s_1080, tmp_path)
    assert render._sd_key(veo_job_8s, tmp_path, veo_rec_8s) == render._sd_key(veo_job_8s_1080, tmp_path, veo_rec_8s_1080)

    with pytest.raises(ValueError, match="4/6/8s"):
        render.prepare(dict(veo_job, duration=5), tmp_path)

    # Unsupported models rejected
    for bad_model in ("veo-3.1-fast", "veo-3.1-quality", "veo-3.1-ga", "veo-3.1-generate", "sora-2"):
        with pytest.raises(ValueError, match="gflow CLI supports only"):
            render.prepare(dict(veo_job, model=bad_model, duration=6), tmp_path)

    # negativePrompt and seed rejected
    with pytest.raises(ValueError, match="seed or negativePrompt"):
        render.prepare(dict(ing_job, negativePrompt="blur"), tmp_path)
    with pytest.raises(ValueError, match="seed or negativePrompt"):
        render.prepare(dict(ing_job, seed=42), tmp_path)


def test_render_sd_cache_bridge_and_cli(tmp_path):
    job = {
        "id": "s_cache",
        "prompt": "morning fog over river",
        "duration": 4,
        "aspect_ratio": "9:16",
        "resolution": "360p",
    }
    state = tmp_path / "render_state"
    cache_dir = tmp_path / ".sd_cache"

    def submit(cmd, **opts):
        _make_clip(Path(cmd[cmd.index("--out-file") + 1]))

    q0 = render.execute([job], tmp_path, state, cap=2, cache_dir=cache_dir)
    assert q0["sd_cache_hits"] == 0

    render.execute([job], tmp_path, state, authorize=True, budget=4, cap=2, launch=submit, cache_dir=cache_dir)

    q1 = render.execute([job], tmp_path, state, cap=2, cache_dir=cache_dir)
    assert q1["sd_cache_hits"] == 1

    # CLI --cache-dir quote should report hit as well
    jobs_file = tmp_path / "jobs.json"
    jobs_file.write_text(json.dumps([job]), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "render.py"), str(jobs_file), "--state", str(state), "--cache-dir", str(cache_dir)],
        capture_output=True, text=True, check=True,
    )
    assert json.loads(proc.stdout)["sd_cache_hits"] == 1


def test_rulebook_prefixes_relaxed_regex_and_structured_dicts(tmp_path):
    res = {
        "stage": "4",
        "errors": [
            "[CRAFT:omni] shot_01: ASL 节奏死水",
            "[CONTINUITY] 镜 1 → 镜 2: 180° 轴线跳轴",
            {"rule_id": "PUSH01", "message": "custom camera push note"},
            "资产 SSOT 缺失文件: assets[a] -> a.png",
        ],
        "warnings": [],
        "advice": ["existing advice"],
    }
    log_path = tmp_path / "rules.jsonl"
    rulebook.apply(res, advisory=True, muted=("PUSH01",), log=log_path)
    assert res["rule_hits"] == {"ASL01": 1, "AXIS01": 1, "PUSH01": 1, "REF01": 1}
    assert res["errors"] == ["资产 SSOT 缺失文件: assets[a] -> a.png"]
    assert res["warnings"] == ["[CONTINUITY] 镜 1 → 镜 2: 180° 轴线跳轴"]
    assert res["advice"] == ["existing advice", "[CRAFT:omni] shot_01: ASL 节奏死水"]
    assert res["muted"] == ["PUSH01"]
    assert log_path.is_file()


def test_pipeline_stage4_rulebook_wiring(tmp_path):
    manifest = {
        "meta": {"backend": "flow", "model": "omni-1.2-flash", "aspect_ratio": "9:16", "resolution": "720p"},
        "shots": [
            {"id": f"shot_{i:02d}", "duration": 10, "aspect_ratio": "9:16", "camera": "push",
             "prompt": f"Single continuous shot. Steady action {i}. Natural sound."}
            for i in range(1, 5)
        ],
    }
    mp = tmp_path / "production_manifest.json"
    mp.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    # Without advisory/mute, PUSH01 error blocks stage 4
    strict_res = pipeline.run_stage("4", manifest_path=mp, skip_file_check=True)
    assert not strict_res["ok"]
    assert any("推镜占比" in e for e in strict_res["errors"])

    # With advisory_craft + mute_rules=("PUSH01",), PUSH01 is suppressed and ASL01 moves to advice
    log_path = tmp_path / "stage4_rules.jsonl"
    res = pipeline.run_stage(
        "4", manifest_path=mp, skip_file_check=True,
        advisory_craft=True, mute_rules=("PUSH01",), rule_log=log_path,
    )
    assert res["ok"], res["errors"]
    assert res["muted"] == ["PUSH01"]
    assert res["rule_hits"].get("PUSH01") == 1
    assert any("ASL" in a for a in res["advice"])
    assert log_path.is_file()


def test_preflight_nested_assets_missing_and_cross_version(tmp_path):
    proj_v2 = tmp_path / "v2"
    proj_v2.mkdir()
    ok_file = proj_v2 / "ok_v2.png"
    ok_file.write_bytes(b"ok")
    bad_v1 = proj_v2 / "hero_v1.png"
    bad_v1.write_bytes(b"old")
    allowed_v1 = proj_v2 / "prop_v1.png"
    allowed_v1.write_bytes(b"legacy")

    manifest = {
        "meta": {"backend": "flow", "model": "omni-1.2-flash", "version_tag": "v2"},
        "assets": {
            "characters": {
                "hero": "hero_v1.png",
                "missing_char": "nope.png",
            },
            "props": {
                "legacy_prop": {"path": "prop_v1.png", "allow_cross_version": True},
                "current_prop": {"path": "ok_v2.png"},
            },
        },
        "shots": [
            {"id": "shot_01", "duration": 5, "aspect_ratio": "9:16", "prompt": "calm room"},
        ],
    }
    res = preflight.check_prerender_stage(manifest, proj_v2)
    errs = res["errors"]
    assert any("assets[missing_char]" in e for e in errs)
    assert any("跨版本资产目录污染" in e and "`hero`" in e for e in errs)
    assert not any("`legacy_prop`" in e for e in errs)
    assert not any("`current_prop`" in e for e in errs)


def test_stage_state_propagation_and_pipeline_state_cli(tmp_path):
    script = tmp_path / "script.md"
    manifest = tmp_path / "production_manifest.json"
    video = tmp_path / "final.mp4"
    verdict = tmp_path / "verdict.json"
    ledger = tmp_path / "ledger.json"
    sf = tmp_path / "stage_state.json"

    for p, content in (
        (script, "v1 script"),
        (manifest, "{}"),
        (video, "mp4"),
        (verdict, "{}"),
        (ledger, "{}"),
    ):
        p.write_text(content, encoding="utf-8")

    stage_state.record_stage(sf, "2", True, {"script": script}, version="5.6.0")
    stage_state.record_stage(sf, "4", True, {"manifest": manifest}, version="5.6.0")
    stage_state.record_stage(sf, "4.5", True, {"manifest": manifest}, version="5.6.0")
    stage_state.record_stage(sf, "8", True, {"video": video, "ledger": ledger}, version="5.6.0")
    stage_state.record_stage(sf, "9", True, {"video": video, "verdict": verdict}, version="5.6.0")

    clean = stage_state.inspect_state(sf)
    assert clean["stale_stages"] == []

    # Editing script.md must invalidate stage 2 and all downstream stages
    script.write_text("v2 script", encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "pipeline.py"), "state", "--state-file", str(sf), "--json"],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 1
    report = json.loads(proc.stdout)
    assert report["stale_stages"] == ["2", "4", "4.5", "8", "9"]
    assert report["stages"]["2"]["status"] == "stale"
    assert report["stages"]["2"]["changed_inputs"][0]["name"] == "script"
    assert report["stages"]["4"]["stale_because"] == "upstream_stage:2"
    assert report["stages"]["9"]["status"] == "stale"


def test_verifier_regressions_omni_refs_veo_res_rulebook_and_teardown(tmp_path):
    # 1. Omni >6 refs must be rejected in render.prepare
    refs = []
    for i in range(7):
        p = tmp_path / f"r{i}.png"
        p.write_bytes(f"ref{i}".encode())
        refs.append(p.name)
    omni_job = {
        "id": "shot_01",
        "model": "omni-1.2-flash",
        "prompt": "quiet corridor",
        "duration": 5,
        "aspect_ratio": "9:16",
        "resolution": "360p",
        "refs": refs,
    }
    with pytest.raises(ValueError, match="exceeds limit 6"):
        render.prepare(omni_job, tmp_path)

    # 2. veo-lite identity & _sd_key ignore unused resolution
    veo_a = {"id": "v1", "model": "veo-3.1-lite", "prompt": "quiet harbor", "duration": 6, "aspect_ratio": "9:16", "resolution": "360p"}
    veo_b = dict(veo_a, resolution="720p")
    key_a, rec_a, _ = render.prepare(veo_a, tmp_path)
    key_b, rec_b, _ = render.prepare(veo_b, tmp_path)
    assert key_a == key_b
    assert rec_a["resolution"] == rec_b["resolution"] == "default"
    veo_no_res = dict(veo_a)
    veo_no_res.pop("resolution")
    import flow_batch
    assert render._sd_key(veo_no_res, tmp_path, rec_a) == flow_batch.shot_cache_key(veo_no_res, tmp_path)

    # 3. rulebook matches [CRAFT:omni] without shot_id prefix
    rb = {"stage": "pre-render", "errors": [], "warnings": [
        "[CRAFT:omni] 镜 1 → 镜 2: 180° 轴线翻转",
        "[CRAFT:omni] 动作描写命中不可拍心理",
    ]}
    rulebook.apply(rb, advisory=True)
    assert rb["rule_hits"] == {"AXIS01": 1, "TEXT01": 1}

    # 4. scene-merge rejects partial teardown pair
    proc = subprocess.run(
        [sys.executable, str(SCRIPTS / "pipeline.py"), "scene-merge", str(tmp_path),
         "--shards", str(tmp_path / "s.json"), "--out", str(tmp_path / "o.json"),
         "--active-gpu-sessions", "0"],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 2
    assert "active-autopilot-jobs" in proc.stderr
