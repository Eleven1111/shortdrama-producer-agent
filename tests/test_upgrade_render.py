from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "scripts"))
import render
import runs


def clip(path):
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=blue:s=160x90",
                    "-t","0.5",str(path)],check=True)


def test_guard_resume_limits(tmp_path):
    job = dict(id="s", prompt="rain", aspect_ratio="9:16", duration=6, resolution="360p")
    state = tmp_path / "state"
    calls = []
    def submit(cmd, **opts):
        assert cmd[cmd.index("--max-credits")+1] == "5"
        calls.append(cmd)
        clip(cmd[cmd.index("--out-file")+1])
    def run(j, **options):
        return render.execute([j],tmp_path,state,launch=submit,cap=5,**options)
    assert run(job)["mode"] == "dry-run"
    assert not state.exists()
    with pytest.raises(ValueError):
        run(job,authorize=True)
    for _ in range(2):
        run(job,authorize=True,budget=5)
    with pytest.raises(ValueError,match="budget"):
        run(dict(job,prompt="snow"),authorize=True,budget=5)
    assert len(calls) == len(runs.read_runs(state/"runs.jsonl")) == 1
    for prompt in ("snow","fog"):
        run(dict(job,prompt=prompt),authorize=True,budget=20)
    with pytest.raises(ValueError,match="three attempts"):
        run(dict(job,prompt="sun"),authorize=True,budget=20)
    assert len(calls) == 3


def test_lost_response(tmp_path):
    job = dict(id="s",prompt="walk",aspect_ratio="16:9",duration=4,resolution="720p")
    calls = []
    def disconnect(cmd, **opts):
        calls.append(cmd)
        raise TimeoutError
    def run():
        return render.execute([job],tmp_path,tmp_path,authorize=True,budget=10,cap=1,launch=disconnect)
    with pytest.raises(TimeoutError):
        run()
    with pytest.raises(RuntimeError,match="never resubmit"):
        run()
    src = tmp_path/"download.mp4"
    clip(src)
    render.recover(tmp_path,render.prepare(job,tmp_path)[0],src)
    assert Path(run()[0]).is_file()
    assert len(calls) == 1
