"""Shadow probes read actual final frames, never declared results."""
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import media_judge as judge


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="requires ffmpeg")
def test_real_roi_and_ocr(tmp_path, monkeypatch):
    cv = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    video = tmp_path / "synthetic.mp4"
    frames = []
    for i in range(10):
        frame = np.full((240, 640), 255, np.uint8)
        cv.putText(frame, "HARBOR", (60, 103), cv.FONT_HERSHEY_SIMPLEX, 3, 0, 6)
        cv.rectangle(frame, (i * 50, 160), (i * 50 + 50, 218), 0, -1)
        frames.append(frame.tobytes())
    subprocess.run(["ffmpeg", "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "640x240",
                    "-r", "10", "-i", "-", "-pix_fmt", "yuv420p", str(video)],
                   input=b"".join(frames), check=True)
    seg = {"id": "s", "index": 0, "start_s": 0, "duration_s": 1}
    post = {"motion_roi": [0, .6, 1, 1], "continuity": {"overlay": {"sign": "PORT"}}}
    manifest = {"shots": [{"id": "s", "post": post, "dialogue": [{"text": "hello"}]}]}
    monkeypatch.setenv("SDP_WHISPER_MODEL", str(tmp_path / "missing.bin"))
    row = judge.measure(video, manifest, [seg], tmp_path)["segments"][0]
    assert row["motion"]["peak_fraction"] > .05
    assert row["face"]["status"] == row["speech"]["status"] == "inconclusive"
    if shutil.which("tesseract") and "eng" in subprocess.check_output(
            ["tesseract", "--list-langs"], text=True).splitlines():
        assert "HARBOR" in row["ocr"]["text"]
        assert row["ocr"]["unmatched"] == ["PORT"]
    post["motion_roi"] = [0, 0, 1, .5]
    assert judge.measure(video, manifest, [seg], tmp_path)["segments"][0]["motion"]["peak_fraction"] < .005


def test_speech_uses_measured_output(tmp_path, monkeypatch):
    model = tmp_path / "mock.bin"
    model.touch()
    monkeypatch.setenv("SDP_WHISPER_MODEL", str(model))
    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/whisper-cli" if name == "whisper-cli" else None)
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(
        cmd, 0, stdout="开门！" if cmd[0] == "whisper-cli" else ""))
    assert judge._speech("clip", 1, 2, "开 门")["character_similarity"] == 1
    assert judge._speech("clip", 1, 2, "关窗")["character_similarity"] == 0


def test_missing_cv_and_tools(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "cv2", None)
    seg = {"id": "s", "index": 0, "start_s": 0, "duration_s": 1}
    report = judge.measure(tmp_path / "missing", {}, [seg], tmp_path)
    assert report["mode"] == "shadow"
    assert all(report["segments"][0][key]["status"] == "inconclusive"
               for key in ("motion", "face", "ocr", "speech"))


def test_face_correlation_with_controlled_boxes(tmp_path, monkeypatch):
    cv = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    image = np.tile(np.arange(64, dtype=np.uint8), (64, 1))
    assert cv.imwrite(str(tmp_path / "ref.png"), image)

    class Detector:
        def empty(self):
            return False

        def detectMultiScale(self, *args, **kwargs):
            return [(0, 0, 64, 64)]

    monkeypatch.setattr(cv, "CascadeClassifier", lambda path: Detector())
    args = (["char_a"], {"char_a": {"path": "ref.png"}}, tmp_path)
    assert judge._face(cv, image, *args)["crop_correlation"] > .99
    assert judge._face(cv, 255 - image, *args)["crop_correlation"] < -.99
    for assets in ({"characters": {"a": "ref.png"}}, {"a": {"kind": "character", "file": "ref.png"}}):
        assert judge._face(cv, image, [{"id": "a"}], assets, tmp_path)["reference"] == "a"


def test_missing_window(tmp_path):
    row = judge.measure("clip", {}, [{"id": "s"}], tmp_path)["segments"][0]
    assert row["index"] == 0 and row["motion"]["status"] == "inconclusive"
