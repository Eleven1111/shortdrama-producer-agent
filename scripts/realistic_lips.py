"""Offline, role-scoped lip motion checks. No identity or phoneme inference."""
import array
import hashlib
import json
import math
from pathlib import Path
import shutil
import statistics
import subprocess
import tempfile

if __package__:
    from . import common_io
else:
    import common_io


def pick(faces, box, previous):
    left, top, right, bottom = box
    candidates = [f for f in faces if f["confidence"] >= .6 and f["width"] >= 12
                  and left <= f["x"] < right and top <= f["y"] < bottom]
    if previous:
        w = previous["width"]
        candidates = [f for f in candidates if .6*w <= f["width"] <= 1.6*w and
                      math.hypot(f["x"]-previous["x"], f["y"]-previous["y"]) <= w]
    return candidates[0] if len(candidates) == 1 else None


def lag(reference, current, fps):
    """Unique envelope match in a +/- 400 ms window. Positive means later."""
    if len(reference) != len(current):
        return None
    scores = []
    limit = round(.4 * fps)
    for shift in range(-limit, limit+1):
        pairs = [(v, current[i+shift]) for i, v in enumerate(reference)
                 if 0 <= i+shift < len(current) and v is not None and current[i+shift] is not None]
        if len(pairs) < max(10, len(reference)*.65):
            continue
        x, y = zip(*pairs)
        sx, sy = statistics.pstdev(x), statistics.pstdev(y)
        if min(sx, sy) < .01:
            continue
        mx, my = statistics.fmean(x), statistics.fmean(y)
        covariance = statistics.fmean((a-mx)*(b-my) for a, b in pairs)
        scores.append((covariance / (sx*sy), shift))
    if len(scores) < 3:
        return None
    peak, offset = max(scores)
    runner = max((score for score, k in scores if abs(k-offset) > 1), default=1)
    if peak < .8 or peak-runner < .04 or abs(offset) == limit:
        return None
    return offset


def _extract(video, start, count, fps, width, height):
    if not (shutil.which("swiftc") or shutil.which("swift")):
        raise RuntimeError("Swift unavailable")
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-ss", str(start), "-i", str(video)]
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(cmd + ["-map", "0:v:0", "-frames:v", str(count), "-fps_mode", "passthrough",
                              str(Path(folder) / "%06d.png")], check=True, capture_output=True, timeout=120)
        swift_cmd = common_io.compile_swift_tool(Path(__file__).with_name("vision_lips.swift"))
        output = subprocess.run(swift_cmd + [folder, str(width), str(height)],
                                capture_output=True, check=True, timeout=300)
        faces = [json.loads(line) for line in output.stdout.splitlines()]
    if len(faces) != count:
        raise RuntimeError("incomplete frame extraction")
    data = subprocess.run(cmd + ["-map", "0:a:0", "-t", str(count/fps), "-ar", "16000",
                                 "-ac", "1", "-f", "s16le", "-"], capture_output=True, check=True, timeout=90)
    samples = array.array("h", data.stdout)
    if len(samples) < round((count-1)/fps*16000)+1:
        raise RuntimeError("incomplete audio")
    for i, observations in enumerate(faces):
        chunk = samples[round(i*16000/fps):round((i+1)*16000/fps)]
        db = 10*math.log10(max(1, sum(v*v for v in chunk)/len(chunk))/32768**2)
        yield observations, round(db, 2)


def _compare(row, baseline):
    if (baseline["fps"] != row["fps"] or baseline["role"] != row["role"] or
            baseline["status"] != "review" or len(baseline["track"]) != len(row["track"])):
        raise ValueError("reference must be a matching original role window")
    offsets = {}
    for field in ("opening", "dbfs"):
        ref = [t[field] for t in baseline["track"]]
        now = [t[field] for t in row["track"]]
        offset = lag(ref, now, row["fps"])
        if offset is None:
            return dict(status="inconclusive", reason="ambiguous " + field)
        offsets[field] = offset
    drift = offsets["dbfs"] - offsets["opening"]
    return dict(status="drift" if abs(drift) > 1 else "aligned_to_reference",
                video_shift_frames=offsets["opening"], audio_shift_frames=offsets["dbfs"],
                drift_frames=drift, drift_ms=round(drift*1000/row["fps"], 2))


def _summarize(track, fps):
    valid = [t["opening"] for t in track if t["opening"] is not None]
    speech = [i for i, t in enumerate(track) if t["dbfs"] >= -40]
    opened = [i for i, t in enumerate(track) if (t["opening"] or 0) >= .1]
    info = dict(tracked_frames=len(valid), frames=len(track))
    if len(valid) < .9*len(track) or len(speech) < fps*.2 or not opened or max(valid)-min(valid) < .05:
        return dict(info, status="inconclusive", reason="insufficient face, voice or movement")
    overlap = sum(track[i]["opening"] is not None and track[i]["opening"] >= .1 for i in speech)
    # Discard unrelated open-mouth poses separated from speech by more than 0.4 s.
    nearby = [i for i in opened if speech[0] - .4*fps <= i <= speech[-1] + .4*fps]
    if not nearby:
        return dict(info, status="inconclusive", reason="no mouth movement near voice")
    info.update(voice_frames=[speech[0], speech[-1]], open_frames=[nearby[0], nearby[-1]],
                active_overlap=round(overlap/len(speech), 3))
    # A smile or a closed consonant is not proof of drift. Never certify a raw take.
    if overlap < .15*len(speech) or min(t["dbfs"] for t in track) >= -40:
        return dict(info, status="inconclusive", reason="weak overlap or no quiet interval")
    return dict(info, status="review")


def measure(video, plan, media):
    cues = json.loads(plan.read_text(encoding="utf-8"))
    if not isinstance(cues, list) or not cues:
        raise ValueError("expected non-empty role window list")
    width, height, fps = media["width"], media["height"], media["fps_avg"]
    results = []
    for index, cue in enumerate(cues):
        role, start, end = cue["role"], cue["start_s"], cue["end_s"]
        x, y, r, b = cue["region"]
        if (not isinstance(role, str) or not role.strip() or not 0 <= x < r <= 1 or not 0 <= y < b <= 1
                or not 0 <= start < end <= media["video_duration_s"]+.001 or not .5 <= end-start <= 30):
            raise ValueError("invalid role, normalized region or time window")
        box = (x*width, y*height, r*width, b*height)
        row = dict(index=index, role=role, start_s=start, duration_s=end-start, fps=fps,
                   region=cue["region"], status="inconclusive", track=[])
        results.append(row)
        if not media["has_audio"] or media["vfr_detected"] or not fps:
            row["reason"] = "requires CFR with audio"
            continue
        first = round(start * fps)
        count = max(1, round((end - start) * fps))
        previous = None
        try:
            for i, (faces, db) in enumerate(_extract(video, first/fps, count, fps, width, height)):
                face = pick(faces, box, previous)
                point = dict(frame=first+i, dbfs=db, opening=None)
                if face:
                    previous = face
                    point.update(x=round(face["x"], 1), y=round(face["y"], 1),
                                 width=round(face["width"], 1), gap=round(face["gap"], 2),
                                 opening=round(face["gap"]/face["width"], 4))
                row["track"].append(point)
            row.update(_summarize(row["track"], fps))
        except (OSError, RuntimeError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
            row["reason"] = f"Vision/FFmpeg unavailable or failed ({type(exc).__name__})"
            continue
        if "reference" in cue and row["status"] == "review":
            raw = (plan.parent / cue["reference"]).read_bytes()
            reference = json.loads(raw)
            row["reference_sha256"] = hashlib.sha256(raw).hexdigest()
            row["reference_video_sha256"] = reference["video_sha256"]
            row.update(_compare(row, reference["realistic_lips"][cue.get("reference_index", 0)]))
    return results
