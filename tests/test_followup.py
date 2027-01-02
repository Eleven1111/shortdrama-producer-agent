from pathlib import Path
import json
import subprocess
import sys
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import assemble
import preflight
import pipeline
import compile_manifest


def test_overlap_opt_in(tmp_path):
    src = tmp_path / "take.mp4"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=s=160x90:r=24:d=2",
                    "-c:v","libx264",str(src)],check=True)
    ed = {"trim_in": .5, "trim_out":1.5, "overlap_frames":4}
    shots = [{"id":s,"video_file":src.name,"editorial":e} for s,e in [("a",{"trim_out":1}),("b",ed)]]
    m = tmp_path / "p.json"
    m.write_text(json.dumps(dict(shots=shots,fps=24)))
    out = tmp_path / "movie.mp4"
    assert assemble.assemble_film(m,out,dry_run=True)["plan"]["items"][1]["ss"] == .5
    result = assemble.assemble_film(m,out,width=160,height=90,preset="ultrafast",action_overlap=True)
    ledger = json.loads(Path(result["ledger"]).read_text())
    assert ledger["frame_count"] == 52
    assert ledger["segments"][1]["source_in_s"] == pytest.approx(8/24)
    assert ledger["segments"][1]["overlap_frames"] == 4
    ed["overlap_frames"] = 14
    m.write_text(json.dumps(dict(shots=shots,fps=24)))
    with pytest.raises(ValueError,match="overlap_frames"):
        assemble.assemble_film(m,out,action_overlap=True,dry_run=True)


def test_walk_and_talk(tmp_path):
    src = '\n'.join(f'# shot {i} / 2 | walking\n# edit: {{"subject":"p{i}","facing":"L","blocking":"side_by_side"}}\nDuration: 5s.' for i in (1,2))
    m = compile_manifest.compile_bundle(src,tmp_path)
    assert m["shots"][1]["editorial"]["blocking"] == "side_by_side"
    assert not any("180°" in e for e in preflight.check_prerender_stage(m,tmp_path)["errors"])


def test_late_bars(tmp_path):
    video = tmp_path/"v.mp4"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=blue:s=320x240:d=1",
                    "-f","lavfi","-i","smptebars=s=320x240:d=2","-filter_complex",
                    "[0:v][1:v]concat=n=2:v=1:a=0","-pix_fmt","yuv420p",str(video)],check=True)
    assert preflight.detect_test_pattern(video)


def test_no_phantom_delivery(tmp_path):
    verdict = tmp_path / "v.json"
    verdict.write_text(json.dumps(dict(verdict="PASS",evidence={"test":"00:01 ok"})))
    assert not pipeline.run_stage("9", video_path=tmp_path/"missing",verdict_path=verdict)["ok"]


def test_blind_and_calibration(tmp_path):
    import review_lab
    a,b = tmp_path/"first.mp4",tmp_path/"second.mp4"
    for video,src in ((a,"color=green"),(b,"smptebars")):
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i",src,"-t","1",str(video)],check=True)
    package = tmp_path/"pair"
    review_lab.blind_pair(a,b,package,"editor")
    form = package/"public/response.json"
    text = json.loads(form.read_bytes())
    assert "first.mp4" not in form.read_text()
    text.update(reviewer="editor",prefer="A",continue_watching=False,reason="detail",recall={"A":"a","B":"b"})
    form.write_text(json.dumps(text))
    with pytest.raises(ValueError,match="different reviewer"):
        review_lab.unblind(package,form,form)
    text.update(reviewer="viewer")
    form.write_text(json.dumps(text))
    assert review_lab.unblind(package,form,form)["status"] == "pending_human_comparison"
    labels=tmp_path/"labels.json"
    labels.write_text(json.dumps([dict(video=v.name,probe="bars",defect=v==b) for v in (a,b)]))
    stats=review_lab.calibrate(labels)["probes"]["bars"]
    assert stats["recall"]==1 and stats["false_positive_rate"]==0 and not stats["meets_sample_targets"]


def test_rules(tmp_path):
    import rulebook
    result=dict(stage="pre-render",errors=["ASL 节奏死水","标准测试彩条"],warnings=["推镜占比过高"])
    log=tmp_path/"log"
    rulebook.apply(result,advisory=True,muted=["PUSH01"],log=log)
    assert result["errors"]==["标准测试彩条"] and result["advice"]==["ASL 节奏死水"]
    dates={r["id"]:r["last_hit"] for r in rulebook.registry(log)}
    assert dates["BAR01"] and not dates["PUSH01"]
    with pytest.raises(ValueError):
        rulebook.apply(result,muted=["BAR01"])


def test_keyframe_and_signed_mode(tmp_path):
    from PIL import Image
    import audit_pack
    manifest = tmp_path/"project.json"
    Image.new("RGB",(100,100),"green").save(tmp_path/"kf.png")
    manifest.write_text(json.dumps(dict(shots=[dict(id="s",duration=4,start_frame="kf.png")])))
    result=pipeline.run_stage("4.5",manifest_path=manifest,reject_flat_keyframes=True)
    assert not result["ok"] and result["details"]["keyframe_audit"]["flat_keyframes"]==["s"]
    v=tmp_path/"video.mp4"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=blue:d=1","-t","1",str(v)],check=True)
    vp=tmp_path/"verdict.json"
    vp.write_text(json.dumps(dict(video_sha256=preflight._sha256_file(v),verdict="PASS",
                                  independent_auditor=True,evidence={"viewer":"00:00 ok"})))
    result=pipeline.run_stage("9",video_path=v,verdict_path=vp,require_signed_review=True)
    assert any("签名" in e for e in result["errors"])
    pack=tmp_path/"pack"
    audit_pack.generate_audit_pack(v,pack,shadow_media=True)
    report=json.loads((pack/"physical_probes.json").read_text())
    assert report["media_judge"]["mode"]=="shadow"


def test_all_reference_slots(tmp_path):
    import benchmark_compile
    report = benchmark_compile.build(tmp_path)
    assert not report["errors"] and report["dialects_checked"]==60 and report["verified_ref_lists"]==80
    core_report = benchmark_compile.build(tmp_path / "core", suite="core")
    assert not core_report["errors"] and core_report["dialects_checked"]==30 and core_report["verified_ref_lists"]==40


def test_reorder_detects_existing_clips(tmp_path):
    import flow_batch
    def shot(i, prompt):
        return dict(id=f"shot_{i:02}",prompt=prompt,video_file=f"{i}.mp4",start_frame=f"keyframes/kf_{i:02}.jpg")
    for i in (1,2):
        (tmp_path/f"{i}.mp4").write_bytes(b"prior")
    result=flow_batch.diff_batch_plan(dict(shots=[shot(1,"first"),shot(2,"second")]),
                                     dict(shots=[shot(1,"intro"),shot(2,"first"),shot(3,"second")]),tmp_path)
    assert [s.get("reuse_from") for s in result["shots"]]==[None,"shot_01","shot_02"]


def test_confirm_interrupted_failure(tmp_path):
    import render
    import runs
    job=dict(id="s",prompt="sky",duration=5,aspect_ratio="9:16",resolution="360p")
    def offline(*args,**kwargs):
        raise TimeoutError()
    with pytest.raises(TimeoutError):
        render.execute([job],tmp_path,tmp_path,authorize=True,cap=2,budget=3,launch=offline)
    key=render.prepare(job,tmp_path)[0]
    render.confirm_failure(tmp_path,key)
    runs.review(tmp_path/"runs.jsonl",key,"viewer",3,reject="platform_block")
    assert render.execute([job],tmp_path,tmp_path)["reserved_credits"]==2
    with pytest.raises(RuntimeError):
        render.execute([job],tmp_path,tmp_path,authorize=True,cap=2,budget=3,launch=pytest.fail)
