import hashlib
from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import lip_sync


def test_local_patch(tmp_path):
    source, out = tmp_path / "a.mp4", tmp_path / "b.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=128x96:r=24:d=1",
                    "-f", "lavfi", "-i", "sine=d=1:r=48000", "-c:v", "libx264", "-c:a", "aac",
                    str(source)], check=True)
    plan = {"sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "edits": [{"role": "left", "box": [8, 8, 40, 40], "first": 5, "last": 6, "from": 4},
                      {"role": "right", "box": [64, 8, 48, 48], "first": 8, "last": 8, "from": 10}]}
    lip_sync.apply(source, plan, out)

    def decode(path, kind):
        return subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(path), "-map",
                                        "0:" + kind, "-f", "rawvideo" if kind == "v" else "s16le", "-"])

    assert decode(source, "a") == decode(out, "a")
    before = decode(source, "v")
    expected = bytearray(before)
    for edit in plan["edits"]:
        x, y, w, h = edit["box"]
        for frame in range(edit["first"], edit["last"] + 1):
            for line in range(y, y + h):
                start = frame * 18432 + line * 128 + x
                ref = start + (edit["from"] - frame) * 18432
                expected[start:start+w] = before[ref:ref+w]
    after = decode(out, "v")
    assert len(after) == len(before) and after != before
    for offset in range(0, len(before), 18432):
        assert after[offset:offset+12288] == expected[offset:offset+12288]
    with pytest.raises(FileExistsError):
        lip_sync.apply(source, plan, out)
    for bad in ({"sha256": "wrong"}, {"edits": plan["edits"] * 2},
                {"edits": [dict(plan["edits"][0], first=-1)]}):
        with pytest.raises(ValueError):
            lip_sync.apply(source, {**plan, **bad}, tmp_path / "bad.mp4")
