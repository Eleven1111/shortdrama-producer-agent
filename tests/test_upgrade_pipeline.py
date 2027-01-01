import json
import re
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import flow_batch
import pipeline
import preflight
import score_spotting


def test_reorder_and_ref_invalidation(tmp_path):
    ref = tmp_path / "a.png"
    ref.write_bytes(b"A")
    assets = {"alice": {"path": ref.name}}
    shot = {"id":"s1", "refs":[{"id":"alice"}], "prompt":"smile"}
    def keys():
        return (flow_batch.shot_cache_key(shot, tmp_path, assets=assets),
                pipeline.cache_key_for_item("keyframe", shot, tmp_path, assets=assets))
    before = keys()
    shot["id"] = "s2"
    assert before == keys()
    ref.write_bytes(b"B")
    assert all(x != y for x,y in zip(before, keys()))
    after = keys()
    shot["prompt"] = "blink"
    assert all(x != y for x,y in zip(after, keys()))


def test_dialogue_and_random_control():
    result = preflight.check_script_stage("老陈：你心里明白，那笔钱是谁拿的。\n小林：我不是来要钱的，而是来还钱的。")
    assert not any("心理" in e or "负向排比" in e for e in result["errors"] + result["warnings"])
    for pts, strong in [([1,2,3,4,5,6,7,8],True), ([1,1.32,3.56,4.01,5.36,7.79],False)]:
        score = score_spotting.fit_cut_tempo_candidates(pts)[0]
        assert (score_spotting.random_cut_p(pts,score) <= .05) == strong


def test_bars(tmp_path):
    for source, expected in [("smptebars",True),("testsrc",True),("color=blue",False)]:
        video = tmp_path / "clip.mp4"
        subprocess.run(["ffmpeg","-y","-v","error","-f","lavfi","-i",source,"-t","1","-pix_fmt","yuv420p",str(video)],check=True)
        assert preflight.detect_test_pattern(video) is expected


def test_review_signature_and_chart_gate(tmp_path):
    import shutil
    import pytest
    if not shutil.which("openssl"):
        pytest.skip("optional openssl unavailable")
    video,verdict,key,pub,sig = [tmp_path / n for n in ("v.mp4","review.json","test.pem","pub.pem","sig")]
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","smptebars","-t","1",str(video)], check=True)
    verdict.write_text(json.dumps(dict(verdict="PASS", independent_auditor=True,
                                      video_sha256=preflight._sha256_file(video))))
    subprocess.run(["openssl","genrsa","-out",str(key),"2048"],check=True)
    subprocess.run(["openssl","rsa","-in",str(key),"-pubout","-out",str(pub)],check=True)
    subprocess.run(["openssl","dgst","-sha256","-sign",str(key),"-out",str(sig),str(verdict)],check=True)
    def check():
        return preflight.check_deliver_stage(video,verdict,review_key=pub,signature=sig)
    result = check()
    assert result["metrics"]["signature_verified"]
    assert any("彩条" in e for e in result["errors"])
    verdict.write_text(verdict.read_text()+" ")
    assert any("签名" in e for e in check()["errors"])

def test_documented_project(tmp_path):
    import compile_manifest
    import render
    root = Path(__file__).resolve().parents[1]
    doc = (root / "docs/upgrade.md").read_text()
    spec = json.loads(re.search(r"```json(.*?)```", doc, re.S)[1])
    (tmp_path / "refs").mkdir()
    (tmp_path / "refs/hero.png").write_bytes((root / "benchmark/dialogue_2p.png").read_bytes())
    manifest = compile_manifest.compile_structured(spec, tmp_path)
    assert not preflight.check_prerender_stage(manifest, tmp_path)["errors"]
    assert all(not d["errors"] for d in manifest["shots"][0]["prompt_checks"].values())
    jobs = json.loads((tmp_path / "omni_jobs.json").read_text())
    assert render.execute(jobs,tmp_path,tmp_path)["mode"] == "dry-run"
