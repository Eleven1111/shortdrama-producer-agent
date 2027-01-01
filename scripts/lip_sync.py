"""Local mouth retiming for locked-off animated shots with reviewed frame cues."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile


def _probe(path):
    data = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)
    ])
    streams = json.loads(data)["streams"]
    if len(streams) != 2 or {s["codec_type"] for s in streams} != {"audio", "video"}:
        raise ValueError("expected one video track and one audio track")
    audio, video = sorted(streams, key=lambda s: s["codec_type"])
    if (video["pix_fmt"] != "yuv420p" or video["avg_frame_rate"] != video["r_frame_rate"]
            or any(s.get("start_pts") != 0 for s in streams)):
        raise ValueError("expected zero-based CFR yuv420p with audio")
    return video, audio


def _filters(video, edits):
    if not isinstance(edits, list) or not 1 <= len(edits) <= 64:
        raise ValueError("provide 1 to 64 local edits per shot")
    filters = ["[0:v]split=" + str(len(edits)+1) + "[v0]" +
               "".join(f"[s{i}]" for i in range(len(edits)))]
    for i, edit in enumerate(edits):
        x, y, w, h = edit["box"]
        first, last, ref = edit["first"], edit["last"], edit["from"]
        if (not edit["role"] or any(type(n) is not int for n in (x,y,w,h,first,last,ref))
                or min(x,y) < 0 or min(w,h) <= 0 or any(n % 2 for n in (x,y,w,h))
                or x+w > video["width"] or y+h > video["height"]
                or not 0 <= first <= last < int(video["nb_frames"])
                or not 0 <= ref < int(video["nb_frames"])):
            raise ValueError("invalid frame range or even-pixel mouth box")
        for prev in edits[:i]:
            a, b, c, d = prev["box"]
            if (first <= prev["last"] and last >= prev["first"]
                    and x < a+c and a < x+w and y < b+d and b < y+h):
                raise ValueError("overlapping mouth edits")
        # Always sample the unmodified shot, even when an edit references another edited frame.
        filters.append(f"[s{i}]crop={w}:{h}:{x}:{y},trim=start_frame={ref}:end_frame={ref+1},"
                       f"setpts=PTS-STARTPTS[m{i}]")
        filters.append(f"[v{i}][m{i}]overlay={x}:{y}:enable='between(n,{first},{last})'[v{i+1}]")
    return ";".join(filters)


def apply(source, plan, output):
    source = source.resolve()
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    digest = hashlib.sha256()
    with source.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    if digest.hexdigest() != plan["sha256"]:
        raise ValueError("shot digest mismatch")
    video, audio = _probe(source)
    graph = _filters(video, plan["edits"])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        tmp = Path(folder) / "result.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(source),
                        "-filter_complex", graph, "-map", f"[v{len(plan['edits'])}]", "-map", "0:a:0",
                        "-c:v", "libx264", "-crf", "0", "-c:a", "copy", "-movflags", "+faststart",
                        str(tmp)], check=True)
        result, sound = _probe(tmp)
        if (any(result[k] != video[k] for k in ("width","height","duration","nb_frames","avg_frame_rate"))
                or sound["duration"] != audio["duration"]):
            raise ValueError("track timing changed")
        os.link(tmp, output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    apply(args.source, json.loads(args.plan.read_text(encoding="utf-8")), args.output)
