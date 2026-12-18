"""Regression tests for editorial intent, final evidence and false approvals."""
import hashlib
import json
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
import animatic
import audit_pack
import compile_manifest
import preflight

SHOTS = """# shot 1 / 2 | pier
# end continuity: {"coat":"dry"}
# edit: {"trim_in":1,"trim_out":3}
Duration: 6 seconds. Aspect ratio: 16:9. Rain starts.
# shot 2 / 2 | pier
# start continuity: {"coat":"wet"}
Duration: 5 seconds. Aspect ratio: 16:9. Waiting.
"""


def test_state_survives_compilation_and_preview_uses_selected_duration(tmp_path):
    m = compile_manifest.compile_bundle(SHOTS, tmp_path)
    assert m["shots"][0]["post"]["continuity"]["end"]["coat"] == "dry"
    assert preflight.check_prerender_stage(m, tmp_path, skip_file_check=True)["errors"]
    with pytest.raises(ValueError, match="coat"):
        animatic.build_animatic_plan(m, tmp_path)
    m["shots"][1]["post"]["continuity"]["start"]["coat"] = "dry"
    assert animatic.build_animatic_plan(m, tmp_path)["total_duration_s"] == 7
    with pytest.raises(ValueError, match="trim"):
        compile_manifest.compile_bundle(SHOTS.replace('":3}', '":8}'), tmp_path)


def test_sidecar_trim_matches_rough_cut_and_preview(tmp_path):
    sidecar = {"shots":{"shot_01":{"post":{"trim_out":4}}}}
    m = compile_manifest.compile_bundle(SHOTS.replace("wet", "dry"), tmp_path, sidecar=sidecar)
    assert m["effective_duration_s"] == 8
    assert m["shots"][0]["editorial"]["trim_out"] == 4
    assert "00:00:04:00" in (tmp_path / "rough_cut.edl").read_text()
    assert animatic.build_animatic_plan(m, tmp_path)["total_duration_s"] == 8


def test_audit_refuses_unrelated_ledger_before_sampling(tmp_path):
    film, ledger = tmp_path / "x.mp4", tmp_path / "x.json"
    film.write_bytes(b"new")
    ledger.write_text(json.dumps({"video_sha256":"old"}))
    with pytest.raises(ValueError, match="SHA256"):
        audit_pack.generate_audit_pack(film, tmp_path / "pack", ledger_path=ledger)


def test_actual_cut_review():
    from audit_evidence import review_cut
    segs = [dict(id=str(i), index=i, kind="shot", source_duration_s=6, source_in_s=0,
                 start_s=i*6, duration_s=6) for i in range(8)]
    segs[2].update(keep_native_sfx_gain=.4, native_audio_file="foley.wav")
    m = {"shots":[{"id":str(i)} for i in range(8)]}
    m["shots"][3]["editorial"] = {"target_duration_s":2}
    result = review_cut(m, segs, 24)
    assert result["whole_count"] == 8 and result["reconsider_full_takes"]
    assert result["native_audio"][0]["index"] == 2
    assert result["timing_misses"][0]["id"] == "3"
    for s in segs:
        s.update(source_in_s=1, duration_s=2)
    result = review_cut(m, segs, 24)
    assert not result["reconsider_full_takes"] and not result["timing_misses"]


def test_unsubstantiated_pass_cannot_override_probes(tmp_path, monkeypatch):
    from audit_evidence import verdict_template, manifest_hash
    monkeypatch.setattr(preflight.shutil, "which", lambda _: None)
    film, vp, pp = tmp_path/"f.mp4", tmp_path/"v.json", tmp_path/"physical_probes.json"
    film.write_bytes(b"sample")
    sha = hashlib.sha256(film.read_bytes()).hexdigest()
    m = {"audit_policy":"evidence-v1"}
    probes = {"video_sha256":sha,"manifest_hash":manifest_hash(m),"auto_flags":[],
              "cut_review":{"native_audio":[{"index":4}]}, "ledger_verified":True}
    def check():
        vp.write_text(json.dumps(v))
        return preflight.check_deliver_stage(film, vp, manifest=m)["errors"]
    v = {"video_sha256":sha,"independent_auditor":True,"verdict":"PASS","critical_count":0}
    assert check()
    pp.write_text(json.dumps(probes))
    v = verdict_template(probes, pp)
    assert not v["independent_auditor"]
    v.update(independent_auditor=True, verdict="PASS", critical_count=0,
             teardown={"active_gpu_sessions":0,"active_autopilot_jobs":0})
    assert check()
    v["evidence"] = {k:f"00:03 reviewed {k} with the final clip" for k in v["evidence"]}
    assert "native_4" in v["evidence"]
    assert check() == []
    v["teardown"]["active_gpu_sessions"] = 2
    assert any("GPU" in error for error in check())
    v["teardown"]["active_gpu_sessions"] = 0
    m["shots"] = []
    assert check()
    del m["shots"]
    probes["auto_flags"] = [{"severity":"CRITICAL","code":"AUDIO_CLIPPING"}]
    pp.write_text(json.dumps(probes))
    assert check()
    v["probes_sha256"] = hashlib.sha256(pp.read_bytes()).hexdigest()
    assert any("AUDIO_CLIPPING" in e for e in check())


def test_preflight_uses_edited_durations_and_rejects_invalid_recut(tmp_path):
    m = {"shots":[{"id":str(i),"duration":10, "post":{"trim_out":i+1}} for i in range(4)]}
    result = preflight.check_prerender_stage(m, tmp_path)
    assert not result["errors"]
    assert result["metrics"]["asl_s"] == 2.5
    m["timeline"] = [{"id":"2","ss":5,"dur":3},{"id":"0","ss":0,"dur":1}]
    assert preflight.check_prerender_stage(m, tmp_path)["metrics"]["asl_s"] == 2
    m["timeline"][0]["dur"] = 6
    assert preflight.check_prerender_stage(m, tmp_path)["errors"]


def test_screen_values_and_timing_are_bound_to_contract():
    from continuity_contract import screen_cues
    c = {"render":"post","decreasing":{"fuel":[100,80,30]}}
    box = {"fuel":[.2,.3,.4,.3]}
    cues = screen_cues(c, box, 24)
    assert [(a,b,v) for a,b,v,_ in cues] == [(0,8,"100"),(8,16,"80"),(16,24,"30")]
    for bad in ({"other":[0,0,1,1]}, {"fuel":[.8,.2,.3,.2]}, {"fuel":[0,0,0,.4]}):
        with pytest.raises(ValueError):
            screen_cues(c, bad, 24)
    with pytest.raises(ValueError):
        screen_cues(c, box, 2)


def test_final_plate_and_independent_pack_roundtrip(tmp_path):
    import shutil
    import subprocess
    import assemble
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("requires ffmpeg")
    pytest.importorskip("PIL")
    src, out = tmp_path/"take.mp4", tmp_path/"master.mp4"
    subprocess.run(["ffmpeg", "-v","error","-f","lavfi","-i","color=blue:s=320x180:r=24:d=1",
                    "-f","lavfi","-i","anoisesrc=d=1:r=48000:seed=17:a=0.1", "-c:v","libx264",
                    "-c:a","aac",str(src)],check=True)
    post = {"continuity":{"render":"post","increasing":{"score":[1,88]}},
            "screen_boxes":{"score":[.25,.2,.5,.45]}, "keep_native_sfx_gain":.8}
    m = {"audit_policy":"evidence-v1","shots":[{"id":"game","duration":1,"video_file":src.name,"post":post}]}
    mp = tmp_path/"production_manifest.json"
    mp.write_text(json.dumps(m))
    result = assemble.assemble_film(mp, out, width=320, height=180, preset="ultrafast")
    # Check actual decoded pixels on both sides of the half-second boundary.
    pixels = subprocess.check_output(["ffmpeg","-v","error","-i",str(out),"-vf","crop=140:70:90:40",
                                      "-pix_fmt","gray","-f","rawvideo","-"])
    counts = [sum(x > 160 for x in pixels[i:i+9800]) for i in range(0,len(pixels),9800)]
    assert len(counts) == 24 and 0 < counts[11] < counts[12]
    pack = tmp_path/"pack"
    audit_pack.generate_audit_pack(out,pack,manifest_path=mp,ledger_path=pathlib.Path(result["ledger"]))
    tpl = json.loads((pack/"audit_verdict_template.json").read_text())
    assert (pack/"motion_000.jpg").is_file()
    assert {"state_0","native_0"} <= tpl["evidence"].keys()
    vp = pack/"audit_verdict.json"
    tpl.update(independent_auditor=True, verdict="PASS", teardown={"active_gpu_sessions":0,"active_autopilot_jobs":0})
    vp.write_text(json.dumps(tpl))
    assert preflight.check_deliver_stage(out,vp,manifest=m)["errors"]
    tpl["evidence"] = {k:f"00:00 synthetic fixture {k}" for k in tpl["evidence"]}
    vp.write_text(json.dumps(tpl))
    assert not preflight.check_deliver_stage(out,vp,manifest=m)["errors"]
