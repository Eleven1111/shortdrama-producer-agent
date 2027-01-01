"""Deterministic dialect formatting. Supply English visual prose for H3 or override.h3."""
from __future__ import annotations

if __package__:
    from . import model_specs
else:
    import model_specs

import math
import re


def ref_id(item):
    return item.get("id") or item.get("path") or item.get("file") if isinstance(item, dict) else item


def resolve_refs(refs, assets):
    """Retain slot order. IDs stay on the production manifest, jobs get paths."""
    paths = []
    for item in refs:
        key = ref_id(item)
        if not isinstance(key, str) or not key.strip():
            raise ValueError(f"Invalid reference: {item!r}")
        path = (item.get("path") or item.get("file")) if isinstance(item, dict) else None
        asset = assets.get(key)
        for group in ("characters", "locations", "props"):
            if asset is None and isinstance(assets.get(group), dict):
                asset = assets[group].get(key)
        if isinstance(asset, dict):
            asset = asset.get("path") or asset.get("file")
        paths.append(path or asset or key)
    return paths


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Expected non-empty text in {field}")
    return value.strip()


def _list(spec, field):
    items = spec.get(field, [])
    if not isinstance(items, list):
        raise ValueError(f"Expected list in {field}")
    return items


def render(spec, shot, omni_duration, omni_ratio):
    subjects = _list(spec, "subject")
    if not subjects or not all(isinstance(x, dict) for x in subjects):
        raise ValueError("subject must contain one or more objects")
    refs = [ref_id(item) for item in shot["refs"]]
    definitions, actions = [], []
    for i, entry in enumerate(subjects, 1):
        name = _text(entry.get("ref") or entry.get("name"), "subject.ref or name")
        if entry.get("ref") and name not in refs:
            refs.append(name)
            shot["refs"].append(name)
        picture = f" from <Picture {refs.index(name)+1}>" if name in refs else ""
        definitions.append(f"<Subject {i}>: {name}{picture}")
        actions.append(f"{name}: {_text(entry.get('action'), 'subject.action')}")
    camera = spec.get("camera", {})
    if not isinstance(camera, dict):
        raise ValueError("camera must contain move and optional motivation")
    view = ". ".join(_text(x, "framing/camera/light") for x in
                     (spec.get("framing"), camera.get("move"), camera.get("motivation"), spec.get("light")) if x)
    sounds = ", ".join(_text(x, "sound") for x in _list(spec, "sound")) or "Natural ambience"
    end = "End frame: " + _text(spec["end_state"], "end_state") if spec.get("end_state") else ""
    timing = []
    last = 0
    for beat in _list(spec, "beats"):
        if not isinstance(beat, list) or len(beat) != 3:
            raise ValueError("Expected beats [[start, end, action], ...]")
        a, b, cue = beat
        if not all(type(x) in (int, float) and math.isfinite(x) for x in (a, b)) or not last <= a < b <= shot["raw_duration"]:
            raise ValueError(f"Invalid beat timing {beat}")
        timing.append(f"[{a:g}-{b:g}s] {_text(cue, 'beat')}")
        last = b
    speakers = {}
    omni_lines, h3_lines, seed_lines = [], [], []
    for line in _list(spec, "dialogue"):
        if not isinstance(line, dict):
            raise ValueError("dialogue entries must be objects")
        who = _text(line.get("who") or line.get("speaker"), "dialogue.who")
        text = _text(line.get("text"), "dialogue.text")
        lang = _text(line.get("lang", "zh"), "dialogue.lang")
        if not re.fullmatch("[a-zA-Z][a-zA-Z0-9 _-]{1,24}", lang):
            raise ValueError("Invalid dialogue.lang")
        lang = {"zh": "Chinese", "en": "English", "ja": "Japanese", "ko": "Korean"}.get(lang, lang)
        num = speakers.setdefault(who, len(speakers) + 1)
        omni_lines.append(f"{who} says in {lang}: {text}")
        h3_lines.append(f"{who} (S{num}) says: <d>[{lang}] {text}</d>")
        seed_lines.append(f'{who} ({lang}): “{text}”')
    motion = ". ".join(actions)
    seed_duration = max(shot["duration"], int(model_specs.MODELS["seedance"]["min_dur"]))
    prompts = {
        "omni": "\n".join(filter(None, [
            f"Single continuous shot. Duration: {omni_duration}s. Aspect ratio: {omni_ratio}.",
            view, motion, *timing, *omni_lines, end, f"Sound: {sounds}"])),
        "h3": "\n".join(filter(None, [
            "subject_definitions:", *definitions,
            f"summary: [reference generation] {motion}",
            "retention_analysis: " + ", ".join(f"<Subject {i}> identity fully_preserved" for i in range(1, len(subjects)+1)),
            f"detailed_description: {view}. Clean frame.", f"[Shot 1] {motion}",
            *timing, *h3_lines, end, f"overall_soundscape: {sounds}",
            "non_diegetic_music: None."])),
        "seedance": "\n".join(filter(None, [
            f"Duration: {seed_duration}s. Aspect ratio: {shot['aspect_ratio']}.",
            f"SCENE CONTEXT: {spec.get('scene') or motion}",
            f"CAMERA: {camera.get('move') or 'static'}. {camera.get('motivation') or ''}",
            f"OPTICS: {spec.get('framing') or 'eye-level perspective'}",
            f"LIGHTING: {spec.get('light') or 'maintain the reference lighting'}",
            f"STYLE: {spec.get('style') or 'preserve the source visual style'}",
            f"PHYSICS: {spec.get('physics') or 'consistent contact, scale and momentum'}",
            f"SUBJECT: {motion}",
            "ACTION TIMING:" if timing else "", *timing,
            "DIALOGUE:" if seed_lines else "", *seed_lines, end, f"AUDIO: {sounds}"])),
    }
    overrides = spec.get("override", {})
    if not isinstance(overrides, dict):
        raise ValueError("override must be an object")
    for key, value in overrides.items():
        if key not in prompts:
            raise ValueError(f"Unknown override: {key}")
        if value is not None:
            _text(value, key)
            prompts[key] = value
    return prompts


def check(prompts, shot, omni_ratio, seed_model):
    """Observe dialect failures without blocking an unrelated backend or hand-written override."""
    if __package__:
        from . import diagnose_prompt, h3_check, model_specs, omni_check
    else:
        import diagnose_prompt, h3_check, model_specs, omni_check

    omni_errors, omni_warn, _ = omni_check.check_one(prompts["omni"])
    _, h3_errors, h3_warn, _ = h3_check.check_one(prompts["h3"], seconds=max(model_specs.MODELS["h3"]["min_dur"], shot["duration"]))
    seed = diagnose_prompt.diagnose(prompts["seedance"])
    report = {
        "omni": {"errors": omni_errors, "warnings": omni_warn},
        "h3": {"errors": h3_errors, "warnings": h3_warn},
        "seedance": {"errors": seed["contradictions"], "warnings": seed["warnings"]},
    }
    if seed["spec"]["over_char_budget"]:
        report["seedance"]["errors"].append("Seedance prompt exceeds character budget")
    for dialect, result in report.items():
        errors, warnings = model_specs.validate_shot_spec(
            seed_model if dialect == "seedance" else dialect, duration=max(model_specs.MODELS[dialect]["min_dur"], shot["duration"]),
            aspect_ratio=omni_ratio if dialect == "omni" else shot["aspect_ratio"],
            ref_count=len(shot["refs"]),
        )
        result["errors"].extend(errors)
        result["warnings"].extend(warnings)
    return report
