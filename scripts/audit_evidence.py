"""Compare the actual cut with intent, and bind independent observations to the master."""
from __future__ import annotations

import hashlib
import json
import re


def manifest_hash(manifest):
    return hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()


def review_cut(manifest, segments, fps):
    """Counts are timeline segments, never an estimate of in-camera cuts."""
    shots = {s["id"]: s for s in manifest.get("shots", [])}
    timeline = manifest.get("timeline") or []
    native, misses, states, decisions = [], [], [], []
    whole = eligible = 0
    tolerance = 1 / (fps or 24) + 0.0001
    for seg in segments:
        i, sid = seg["index"], seg["id"]
        entry = timeline[i] if i < len(timeline) else {}
        card = seg.get("kind") == "card"
        sh = shots.get(sid, {}) if not card else next(
            (c for c in manifest.get("cards", []) if c.get("id") == sid), {})
        post = sh.get("post") or {}
        contract = entry.get("continuity", post.get("continuity"))
        ref = {"index": i, "id": sid, "start_s": seg["start_s"], "duration_s": seg["duration_s"]}
        if contract or post.get("review_motion"):
            states.append({**ref, "expected": contract, "motion": post.get("review_motion")})
        if card:
            continue
        duration = seg["duration_s"]
        source = seg.get("source_duration_s")
        ed = sh.get("editorial") or {}
        target = entry.get("target_duration_s", ed.get("target_duration_s"))
        if target is not None and abs(float(target) - duration) > tolerance:
            misses.append({**ref, "target_s": target, "actual_s": duration})
        if source:
            eligible += 1
            full = seg["source_in_s"] <= tolerance and abs(source - duration) <= tolerance
            whole += int(full)
            decisions.append({**ref, "source_in_s": seg["source_in_s"],
                              "whole": full, "reason": entry.get("reason", ed.get("reason"))})
        if seg.get("keep_native_sfx_gain", 0) > 0 and seg.get("native_audio_file"):
            native.append({**ref, "file": seg.get("native_audio_file"),
                           "overdub": bool(seg.get("dialogue_windows"))})
    return {"whole_count": whole, "measured_segments": eligible, "decisions": decisions,
            "reconsider_full_takes": eligible >= 6 and whole / eligible >= .8,
            "timing_misses": misses, "native_audio": native, "state_checks": states}


def required_checks(probes):
    keys = ["viewer", "editing", "continuity", "sound", "picture"]
    ctype = str(probes.get("content_type") or "drama").strip().lower()
    if ctype == "ad":
        keys.extend(["ad_brand_attribution", "ad_claim_visual_proof"])
    elif ctype == "branded_drama":
        keys.extend(["story_causal_recall", "story_dropoff", "story_payoff", "ad_brand_attribution"])
    elif ctype == "mood":
        keys.append("mood_experience")
    else:
        keys.extend(["story_causal_recall", "story_dropoff", "story_payoff"])
    cut = probes["cut_review"]
    keys.extend(f"native_{s['index']}" for s in cut.get("native_audio", []))
    keys.extend(f"state_{s['index']}" for s in cut.get("state_checks", []))
    if cut.get("timing_misses") or cut.get("reconsider_full_takes"):
        keys.append("cut_decisions")
    if probes.get("media_judge"):
        keys.append("media_judge")
    if probes.get("dialogue_sync"):
        keys.append("dialogue_sync")
    keys.extend(f"lips_{i}" for i, _ in enumerate(probes.get("realistic_lips", [])))
    return keys


def verdict_template(probes, path):
    return {"video_sha256": probes["video_sha256"], "audit_policy": "evidence-v1",
            "probes_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "independent_auditor": False, "verdict": "PENDING", "critical_count": 0,
            "evidence": {key: "" for key in required_checks(probes)},
            "repair_tier": "none", "defects": []}


_LOW_EFFORT_EVIDENCE_RE = re.compile(
    r"^(?:看着还行|还行|不错|挺好|可以|没问题|通过|合格|正常|无异常|ok|good|fine|pass|looks\s*good)+$",
    re.I,
)
_EFFECT_KEYS_PREFIXES = ("viewer", "story_", "ad_", "mood_")


def verify_evidence(verdict, directory, sha, manifest):
    path = directory / "physical_probes.json"
    if not path.is_file():
        return ["缺少同目录 physical_probes.json，请重新生成盲审包"]
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != verdict.get("probes_sha256"):
        return ["审片探针 SHA256 与裁决不一致，请复审"]
    probes = json.loads(raw)
    errors = []
    if probes.get("video_sha256") != sha:
        errors.append("探针与成片 SHA256 不一致")
    if not probes.get("ledger_verified"):
        errors.append("未核验终版时间轴，交付审片须提供与成片匹配的 --ledger 和 --manifest")
    if not manifest or probes.get("manifest_hash") != manifest_hash(manifest):
        errors.append("缺失或变更了送审清单，请用同一份 --manifest 复审")
    for flag in probes.get("auto_flags", []):
        if flag.get("severity") == "CRITICAL":
            errors.append(f"未解决的 CRITICAL 探针 {flag['code']}，修正后重审")
    evidence = verdict.get("evidence")
    if not isinstance(evidence, dict) or not isinstance(probes.get("cut_review"), dict):
        return errors + ["缺少独立复核 evidence 或 cut_review"]
    ranges = {f"{prefix}_{s['index']}": (s["start_s"], s["start_s"] + s["duration_s"])
              for prefix, field in (("native", "native_audio"), ("state", "state_checks"))
              for s in probes["cut_review"].get(field, []) if "duration_s" in s}
    ranges.update({f"lips_{i}": (s["start_s"], s["start_s"] + s["duration_s"])
                   for i, s in enumerate(probes.get("realistic_lips", []))})
    seen = set()
    for key in required_checks(probes):
        note = evidence.get(key)
        match = re.search(r"(?<!\d)(\d+):([0-5]\d)(?!\d)", note) if isinstance(note, str) else None
        if not match:
            errors.append(f"缺少 {key} 独立复核证据，需片中 MM:SS 和具体观察")
            continue
        body = note.replace(match[0], "").strip()
        compact = re.sub(r"[\s，。！？；：、,.!?;:\"'“”‘’()（）\[\]【】—\-·`]+", "", body)
        min_len = 8 if (key == "viewer" or key.startswith(_EFFECT_KEYS_PREFIXES)) else 4
        if len(compact) < min_len or _LOW_EFFORT_EVIDENCE_RE.match(compact) or note.strip() in seen:
            errors.append(f"缺少 {key} 独立复核证据，需片中 MM:SS 和具体观察（禁敷衍短评如“看着还行”）")
            continue
        duration = probes.get("media", {}).get("duration_s")
        second = int(match[1]) * 60 + int(match[2])
        if key in ranges:
            start, end = ranges[key]
            if not (second < end and second + 1 > start):
                errors.append(f"{key} 证据时间与所查片段不符")
        if duration and second >= duration:
            errors.append(f"{key} 证据时间超过成片长度")
        seen.add(note.strip())
    return errors
