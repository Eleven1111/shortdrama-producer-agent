import json
from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import render
import runs


JOB = dict(id="s", prompt="wind", duration=4, aspect_ratio="9:16", resolution="360p",
           output="videos/s.mp4")


def test_quote_and_disconnect_recovery(tmp_path, monkeypatch):
    state = tmp_path / "queue"
    monkeypatch.setattr(render, "playable", lambda path: path.is_file())
    monkeypatch.setattr(render, "_align_download", lambda path: None)
    calls = []

    def provider(cmd, **opts):
        calls.append(cmd)
        if cmd[1] == "video":
            assert runs.read_runs(state / "runs.jsonl")[0]["render_status"] == "reserved"
            assert cmd[cmd.index("--max-credits")+1] == "4"
            raise subprocess.CalledProcessError(1, cmd, output=b'{"media_id":"abc","quoted_credits":3}')
        if cmd[1] == "data":
            assert cmd == ["gflow", "data", "media", "abc", "--check", "--json"]
            return subprocess.CompletedProcess(cmd, 0, b'{"status":"ok"}')
        assert cmd[:4] == ["gflow", "download", "abc", "--out"]
        path = Path(cmd[4]) / "take.mp4"
        path.write_bytes(b"clip")
        return subprocess.CompletedProcess(cmd, 0, json.dumps(dict(path=str(path), media_id="abc")))

    def run(**opts):
        return render.execute([JOB], tmp_path, state, budget=4, cap=4, launch=provider, **opts)

    quote = run()
    key = quote["tasks"][0]
    assert quote["max_new_credits"] == 4 and not calls and not state.exists()
    with pytest.raises(subprocess.CalledProcessError):
        run(authorize=True)
    assert run()["max_new_credits"] == 0
    assert run()["reserved_credits"] == 4
    with pytest.raises(RuntimeError, match="never resubmit"):
        run(authorize=True)
    row, = runs.read_runs(state / "runs.jsonl")
    assert row["render_status"] == "interrupted" and row["cost"] is None
    assert row["quoted_credits"] == 3 and row["media_id"] == "abc"
    with pytest.raises(ValueError, match="mismatch"):
        render.reconcile(state, key, "other", launch=provider)
    assert render.reconcile(state, key, launch=provider)["status"] == "ok"
    render.reconcile(state, key, download=True, launch=provider)
    row, = runs.read_runs(state / "runs.jsonl")
    assert row["render_status"] == "done"
    target = tmp_path / JOB["output"]
    assert not target.exists()
    run(place_outputs=True)
    run(place_outputs=True)
    target.write_bytes(b"editor's cut")
    with pytest.raises(ValueError, match="overwrite"):
        run(place_outputs=True)
    assert Path(row["result"]).read_bytes() == b"clip"
    assert [cmd[1] for cmd in calls] == ["video", "data", "download"]


@pytest.mark.parametrize("trial", [0, True, "1", 2, 5, 6])
def test_trial_scope(tmp_path, trial):
    with pytest.raises(ValueError, match="trial"):
        render.prepare(dict(JOB, trial=trial), tmp_path)


def test_fixed_trials():
    case = runs.cases()[0]
    job = dict(case, id=case["shot"], refs=[case["ref"]], duration=case["duration_s"],
               aspect_ratio="9:16", resolution="360p", trial=5, prompt=case["script"])
    _, record, _ = render.prepare(job, runs.BENCHMARK)
    assert record["script_sha"] == case["script_sha"]
    with pytest.raises(ValueError, match="benchmark"):
        render.prepare(dict(job, script="different"), runs.BENCHMARK)


def test_paths_and_unknown_budget(tmp_path):
    with pytest.raises(ValueError, match="placement"):
        render.execute([dict(JOB, output="../clip.mp4")], tmp_path, tmp_path,
                       authorize=True, place_outputs=True, budget=1, cap=1, launch=pytest.fail)
    with pytest.raises(ValueError, match="integer"):
        render.execute([JOB], tmp_path, tmp_path, authorize=True, cap=True, budget=1, launch=pytest.fail)


def test_flow_aac_tail(tmp_path):
    import shutil
    from audit_pack import _probe_media

    audio, source = tmp_path / "tone.aac", tmp_path / "flow.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "sine=sample_rate=48000:duration=6", "-c:a", "aac", str(audio)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "color=blue:s=160x90:r=24:d=6", "-i", str(audio),
                    "-c:v", "libx264", "-c:a", "copy", str(source)], check=True)
    assert _probe_media(source)["av_skew_ms"] == 37.3

    def provider(cmd, **kwargs):
        shutil.copyfile(source, cmd[cmd.index("--out-file") + 1])

    state = tmp_path / "state"
    result, = render.execute([JOB], tmp_path, state, authorize=True, budget=1, cap=1,
                             launch=provider, place_outputs=True)
    assert _probe_media(Path(result))["av_skew_ms"] == 0
    assert Path(result).with_suffix(".original.mp4").read_bytes() == source.read_bytes()
    assert (tmp_path / JOB["output"]).read_bytes() == Path(result).read_bytes()
    assert not render.align_audio(Path(result), tmp_path / "already.mp4")
    assert not (tmp_path / "already.mp4").exists()
    with pytest.raises(ValueError, match="overwrite"):
        render.align_audio(source, source)
    assert _probe_media(source)["av_skew_ms"] == 37.3

    key = Path(result).stem
    Path(result).unlink()
    render.recover(state, key, source)
    assert _probe_media(Path(result))["av_skew_ms"] == 0


@pytest.mark.parametrize("samples", [287744, 288768, 290816])
def test_skip_short_tolerable_or_long_audio(tmp_path, monkeypatch, samples):
    monkeypatch.setattr(render, "_streams", lambda path: [
        dict(codec_type="video", time_base="1/24", start_pts=0, duration_ts=144, nb_frames="144"),
        dict(codec_type="audio", codec_name="aac", sample_rate="48000", time_base="1/48000",
             start_pts=0, duration_ts=samples, nb_frames=str(samples // 1024)),
    ])
    assert not render.align_audio(tmp_path / "input.mp4", tmp_path / "output.mp4")
