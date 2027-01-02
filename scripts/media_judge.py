"""Optional local shadow measurements. No quality verdict or downloaded models."""
from __future__ import annotations

import difflib
import os
from pathlib import Path
import re
import subprocess
import sys
import shutil
import tempfile
import unicodedata

if __package__:
    from . import common_io
    from .prompt_compiler import ref_id, resolve_refs
else:
    import common_io
    from prompt_compiler import ref_id, resolve_refs


def _unknown(reason):
    return {"status": "inconclusive", "reason": reason}


def _probe(fn, *args):
    try:
        return fn(*args)
    except (OSError, subprocess.SubprocessError, ValueError, ImportError) as exc:
        return _unknown(f"{fn.__name__}: {type(exc).__name__}")


def _normalize(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def _speech(video, start, duration, expected):
    if not _normalize(expected):
        return _unknown("no dialogue text")
    model = Path(os.getenv("SDP_WHISPER_MODEL", "~/.cache/whisper.cpp/ggml-tiny.bin")).expanduser()
    if not model.is_file():
        return _unknown("missing local whisper model")
    if not shutil.which("whisper-cli"):
        return _unknown("missing whisper-cli")
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "mix.wav"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", str(start), "-i", str(video),
                        "-t", str(duration), "-map", "0:a:0", "-ac", "1", "-ar", "16000", str(wav)],
                       check=True, capture_output=True, timeout=30)
        transcript = subprocess.run(["whisper-cli", "-ng", "-m", str(model), "-f", str(wav),
                                     "-nt", "-l", "auto"], check=True, capture_output=True,
                                    text=True, timeout=90).stdout.strip()
    if not _normalize(transcript):
        return _unknown("empty transcript")
    ratio = difflib.SequenceMatcher(None, _normalize(expected), _normalize(transcript), autojunk=False)
    return {"status": "measured", "model": model.name, "transcript": transcript,
            "expected": expected, "character_similarity": round(ratio.ratio(), 4)}


def _motion(cv, frames, roi):
    if len(frames) < 2:
        return _unknown("too few frames")
    if (not isinstance(roi, (list, tuple)) or len(roi) != 4 or
            not all(isinstance(v, (int, float)) for v in roi)):
        return _unknown("invalid motion ROI")
    x, y, right, bottom = roi
    if not (0 <= x < right <= 1 and 0 <= y < bottom <= 1):
        return _unknown("invalid motion ROI")
    h, w = frames[0].shape
    crops = [f[int(y*h):int(bottom*h), int(x*w):int(right*w)] for f in frames]
    if not crops[0].size:
        return _unknown("empty motion ROI")
    changes = [round(float((cv.absdiff(a, b) > 20).mean()), 5) for a, b in zip(crops, crops[1:])]
    return {"status": "measured", "roi": roi, "changed_pixel_fractions": changes,
            "peak_fraction": max(changes)}


def _face(cv, frame, refs, assets, base):
    chars = []
    for item in refs:
        key = ref_id(item)
        if not isinstance(key, str):
            continue
        configs = [cfg for cfg in (item, assets.get(key)) if isinstance(cfg, dict)]
        if (key.startswith("char_") or key in (assets.get("characters") or {}) or
                any((cfg.get("type") or cfg.get("kind")) in ("character", "char") for cfg in configs)):
            chars.append(item)
    if len(chars) != 1:
        return _unknown("requires one character reference")
    path = Path(base) / resolve_refs(chars, assets)[0]
    if not path.is_file():
        return _unknown("missing reference image")
    cascade = cv.CascadeClassifier(cv.data.haarcascades + "haarcascade_frontalface_default.xml")
    if cascade.empty():
        return _unknown("missing frontal face detector")
    crops = []
    for image in (cv.imread(str(path), cv.IMREAD_GRAYSCALE), frame):
        if image is None:
            return _unknown("unreadable image")
        boxes = cascade.detectMultiScale(image, minNeighbors=5, minSize=(32, 32))
        if len(boxes) != 1:
            return _unknown("no unique frontal face")
        x, y, w, h = boxes[0]
        crop = cv.resize(image[y:y+h, x:x+w], (64, 64), interpolation=cv.INTER_AREA)
        if crop.std() < 1:
            return _unknown("flat crop")
        crops.append(cv.equalizeHist(crop))
    score = cv.matchTemplate(*crops, cv.TM_CCOEFF_NORMED)
    return {"status": "measured", "reference": ref_id(chars[0]), "crop_correlation": round(float(score[0, 0]), 4)}


def _ocr(cv, frame, expected):
    lang = "chi_sim+eng" if re.search("[一-鿿]", "".join(expected)) else "eng"
    ok, png = cv.imencode(".png", frame)
    if not ok:
        return _unknown("cannot encode frame")
    engine = "tesseract"
    command = ["tesseract", "stdin", "stdout", "-l", lang, "--psm", "6"]
    if "chi_sim" in lang:
        languages = (subprocess.run(["tesseract", "--list-langs"], capture_output=True,
                                    text=True, timeout=10).stdout.splitlines()
                     if shutil.which("tesseract") else [])
        if "chi_sim" not in languages:
            if sys.platform != "darwin" or not (shutil.which("swiftc") or shutil.which("swift")):
                return _unknown("missing chi_sim OCR data")
            engine, lang = "Vision", "zh-Hans+en-US"
            command = common_io.compile_swift_tool(Path(__file__).with_name("vision_ocr.swift"))
    result = subprocess.run(command, input=png.tobytes(), capture_output=True, check=True,
                            timeout=120 if engine == "Vision" else 15)
    text = result.stdout.decode().strip()
    if not _normalize(text):
        return _unknown("no readable text")
    return {"status": "measured", "engine": engine, "language": lang, "text": text,
            "unmatched": [e for e in expected if _normalize(e) not in _normalize(text)]}


def _visuals(cv, cap, row, shot, assets, base, contract):
    frames = []
    times = []
    for fraction in (.1, .3, .5, .7, .9):
        t = row["start_s"] + fraction * row["duration_s"]
        if not cap.set(cv.CAP_PROP_POS_MSEC, t * 1000):
            return
        ok, frame = cap.read()
        if not ok:
            return
        frames.append(cv.cvtColor(frame, cv.COLOR_BGR2GRAY))
        times.append(round(t, 4))
    row["sample_targets_s"] = times
    roi = (shot.get("post") or {}).get("motion_roi", [0, 0, 1, 1])
    row["motion"] = _motion(cv, frames, roi)
    expected = [str(v) for v in (contract.get("overlay") or {}).values()]
    row["ocr"] = _probe(_ocr, cv, frames[2], expected)
    row["face"] = _face(cv, frames[2], shot.get("refs") or [], assets, base)


def measure(video_path, manifest, segments, manifest_dir):
    """Measure rendered segments without accepting externally supplied results."""
    video = Path(video_path).resolve()
    shots = {s["id"]: s for s in manifest.get("shots", [])}
    timeline = manifest.get("timeline") or []
    rows = []
    cv = None
    cap = None
    has_positive_window = any(
        seg.get("duration_s", seg.get("end_s", seg.get("start_s", 0)) - seg.get("start_s", 0)) > 0
        for seg in segments
    )
    try:
        if has_positive_window:
            try:
                import cv2 as cv_mod
                cv = cv_mod
            except (ImportError, OSError):
                cv = None
            if cv is not None:
                try:
                    opened = cv.VideoCapture(str(video))
                    cap = opened if (not hasattr(opened, "isOpened") or opened.isOpened()) else None
                    if cap is None and hasattr(opened, "release"):
                        opened.release()
                except (cv.error, OSError, AttributeError, ValueError):
                    cap = None
        for index, seg in enumerate(segments):
            start = seg.get("start_s", 0)
            row = {"index": seg.get("index", index), "id": seg.get("id"), "start_s": start,
                   "duration_s": seg.get("duration_s", seg.get("end_s", start) - start)}
            rows.append(row)
            shot = shots.get(row["id"], seg)
            entry = timeline[row["index"]] if row["index"] < len(timeline) else {}
            contract = entry.get("continuity", (shot.get("post") or {}).get("continuity")) or {}
            expected = " ".join(str(d.get("text") or "") for d in shot.get("dialogue") or [])
            if row["duration_s"] <= 0:
                for key in ("speech", "motion", "ocr", "face"):
                    row[key] = _unknown("missing time window")
                continue
            row["speech"] = _probe(_speech, video, row["start_s"], row["duration_s"], expected)
            for key in ("motion", "ocr", "face"):
                row[key] = _unknown("OpenCV or frame unavailable")
            if cv is None or cap is None:
                continue
            try:
                _visuals(cv, cap, row, shot, manifest.get("assets") or {}, manifest_dir, contract)
            except (cv.error, OSError, AttributeError, ValueError):
                continue
    finally:
        if cap is not None:
            cap.release()
    return {"mode": "shadow", "segments": rows}
