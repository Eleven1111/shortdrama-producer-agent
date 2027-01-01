"""Reproduce a narrow test-chart challenge with no downloaded assets."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from review_lab import calibrate


def check(folder):
    rows = []
    sources = ["smptebars", "smptehdbars", "testsrc", "testsrc2"] * 2 + ["smptebars","smptehdbars"]
    sources += ["color=red","color=blue","color=gray","color=black","color=green",
                "gradients=seed=7","mandelbrot","gradients=seed=8","mandelbrot","gradients=seed=9"]
    for n, source in enumerate(sources):
        sep = ":" if "=" in source else "="
        size = ("320x240","640x360","240x320")[n%3]
        video = f"sample{n}.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i",source+sep+"s="+size,
                        "-t",str(1+n*.02),"-crf",str(20+n%10),"-pix_fmt","yuv420p",str(folder/video)],check=True)
        rows.append(dict(video=video,probe="bars",defect=n<10))
    labels = folder / "labels.json"
    labels.write_text(json.dumps(rows))
    return calibrate(labels)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        print(json.dumps(check(Path(work)), indent=2))
