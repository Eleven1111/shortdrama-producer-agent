"""Offline blind comparisons and labeled, per-probe evaluation. No auto-release."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import secrets
import subprocess

import preflight


def blind_pair(a, b, directory, creator):
    """Give the reviewer only public/. Withhold the key and script until recall."""
    if not creator.strip() or preflight._sha256_file(a) == preflight._sha256_file(b):
        raise ValueError("two distinct cuts and a creator identifier are required")
    public = directory / "public"
    directory.mkdir(parents=True, exist_ok=False)
    public.mkdir()
    cuts = [a, b]
    secrets.SystemRandom().shuffle(cuts)
    key = {"creator": creator.strip(), "cuts": {}}
    for label, path in zip("AB", cuts):
        dest = public / (label + ".mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(path),
                        "-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "-1",
                        "-map_chapters", "-1", "-c", "copy", str(dest)], check=True)
        key["cuts"][label] = {"source": str(path.resolve()), "sha256": preflight._sha256_file(dest)}
    (directory / "private.json").write_text(json.dumps(key, ensure_ascii=False))
    form = {"reviewer": "", "recall": {"A": "", "B": ""}, "prefer": "", "continue_watching": None,
            "reason": "", "media": {k: v["sha256"] for k,v in key["cuts"].items()}}
    if form["media"]["A"] == form["media"]["B"]:
        raise ValueError("identical cuts after removing metadata")
    (public / "response.json").write_text(json.dumps(form, indent=2))
    return {"share_only": str(public), "status": "awaiting_blind_recall"}


def unblind(directory, response, script):
    key = json.loads((directory / "private.json").read_bytes())
    form = json.loads(response.read_bytes())
    reviewer = str(form["reviewer"]).strip().casefold()
    if not reviewer or reviewer == key["creator"].casefold():
        raise ValueError("use a different reviewer")
    for label, cut in key["cuts"].items():
        media = directory / "public" / (label + ".mp4")
        if preflight._sha256_file(media) != cut["sha256"] or form["media"][label] != cut["sha256"]:
            raise ValueError("blind media changed")
        if not isinstance(form["recall"][label],str) or not form["recall"][label].strip():
            raise ValueError("recall both cuts before script comparison")
    if (form["prefer"] not in ("A","B","tie") or type(form["continue_watching"]) is not bool
            or not form["reason"].strip()):
        raise ValueError("provide preference A/B/tie, continue_watching and reason")
    return {"status": "pending_human_comparison", "response": form, "key": key["cuts"],
            "script": script.read_text(encoding="utf-8")}


def evaluate(case, base):
    """Read labels separately. Never accept submitted probe predictions."""
    import media_judge
    path = base / case["video"]
    kind = case["probe"]
    if kind == "bars":
        return preflight.detect_test_pattern(path)
    seg = dict(index=0, id="fixture", start_s=case.get("start_s", 0), duration_s=case["duration_s"])
    manifest = {"assets": case.get("assets", {}), "shots": [dict(case["shot"], id="fixture")]}
    result = media_judge.measure(path, manifest, [seg], base)["segments"][0][kind]
    if result["status"] != "measured":
        return None
    if kind == "ocr":
        if not manifest["shots"][0].get("post", {}).get("continuity", {}).get("overlay"):
            raise ValueError("OCR requires expected overlay")
        return bool(result["unmatched"])
    metric = {"motion": "peak_fraction", "speech": "character_similarity", "face": "crop_correlation"}[kind]
    return result[metric] < case["threshold"]


def calibrate(labels):
    groups = {}
    seen = set()
    for case in json.loads(labels.read_bytes()):
        kind = case["probe"]
        identity = kind, preflight._sha256_file(labels.parent / case["video"]), case.get("start_s", 0)
        if identity in seen or type(case["defect"]) is not bool:
            raise ValueError("duplicate sample or invalid label")
        seen.add(identity)
        counts = groups.setdefault(kind, dict(good=0, bad=0, detected=0, false_positive=0,
                                             unknown=0, threshold=case.get("threshold")))
        if counts["threshold"] != case.get("threshold"):
            raise ValueError("use one threshold per probe")
        bad = case["defect"]
        result = evaluate(case, labels.parent)
        counts["bad" if bad else "good"] += 1
        counts["unknown"] += result is None
        if result:
            counts["detected" if bad else "false_positive"] += 1
    for c in groups.values():
        c["recall"] = c["detected"]/c["bad"] if c["bad"] else None
        c["false_positive_rate"] = c["false_positive"]/c["good"] if c["good"] else None
        c["meets_sample_targets"] = (min(c["good"],c["bad"]) >= 10 and c["unknown"] == 0
                                     and c["recall"] >= .9 and c["false_positive_rate"] <= .1)
    return {"mode": "shadow", "probes": groups}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    pair = sub.add_parser("pair")
    for name in ("a","b","directory"):
        pair.add_argument(name,type=Path)
    pair.add_argument("--creator",required=True)
    reveal = sub.add_parser("reveal")
    for name in ("directory","response","script"):
        reveal.add_argument(name,type=Path)
    sub.add_parser("calibrate").add_argument("labels",type=Path)
    a = parser.parse_args()
    try:
        if a.command == "pair":
            result = blind_pair(a.a,a.b,a.directory,a.creator)
        elif a.command == "reveal":
            result = unblind(a.directory,a.response,a.script)
        else:
            result = calibrate(a.labels)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
