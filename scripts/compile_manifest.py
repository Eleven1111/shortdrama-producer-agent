#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""compile_manifest.py — 确定性短剧交付包与剪辑时间线编译器（零第三方依赖）。

将短剧批次文件（shots.md）或单镜文本编译为可直接交付/执行的产物：
  1. index.html              — 零外部依赖可复制网页（逐镜 Copy + Copy All，安全转义 <<<anchor>>>）
  2. all_prompts.txt         — 纯文本整包
  3. prompts/shot_NN.txt     — 剥离序列注释头的干净逐镜 prompt
  4. h3_shots.json           — 下游 MiniMax H3 批量渲染清单（h3_render.py --batch）
  5. omni_jobs.json          — 下游 Gemini Omni 1.2 Flash 批量清单（默认 360p 预览档）
  6. flow_manifest.json      — 下游 Google Flow（Omni 1.2 Flash Frames / ego-browser）批量渲染清单
  7. rough_cut.edl           — CMX 3600 标准剪辑决策表（含裁切入出点、动作重叠、J/L-Cut 与变速备注）
  8. rough_cut.fcpxml        — Final Cut Pro XML v1.10 时间线（可直接导入剪映专业版/DaVinci/PR）
  9. production_manifest.json — 项目级机器可读总清单（含 editorial_timeline / sound_bed / lighting_bible）

用法：
  python3 scripts/compile_manifest.py <shots.md> --out-dir <dir>
  python3 scripts/compile_manifest.py <shots.md> --out-dir <dir> --title "买烟" --default-ref refs/hero.png
"""
from __future__ import annotations
import argparse, hashlib, html, json, math, pathlib, re, sys

if __package__:
    from . import continuity_check, model_specs, prompt_compiler
else:
    import continuity_check, model_specs, prompt_compiler

SHOT_HDR = re.compile(r"^#\s*shot\s+(\d+)\s*/\s*(\d+)\s*\|(.*)$", re.IGNORECASE)
META_LINE = re.compile(
    r"^#\s*(?:(?:start|end)\s+(?:state|continuity)|edit|drama|cast|entity\s+glossary)\s*[:：]",
    re.IGNORECASE,
)
CAST_LINE = re.compile(r"^#\s*cast\s*[:：]\s*(.*)$", re.IGNORECASE)
EDIT_LINE = re.compile(r"^#\s*edit\s*[:：]\s*(.*)$", re.IGNORECASE)
DRAMA_LINE = re.compile(r"^#\s*drama\s*[:：]\s*(.*)$", re.IGNORECASE)
SOUND_BED_LINE = re.compile(r"^#\s*sound_bed\s*[:：]\s*(.*)$", re.IGNORECASE)
LIGHTING_BIBLE_LINE = re.compile(r"^#\s*lighting_bible\s*[:：]\s*(.*)$", re.IGNORECASE)
CONTENT_TYPE_LINE = re.compile(r"^#\s*content_type\s*[:：]\s*(.*)$", re.IGNORECASE)
BRAND_LINE = re.compile(r"^#\s*brand\s*[:：]\s*(.*)$", re.IGNORECASE)
OBJECTIVE_LINE = re.compile(r"^#\s*objective\s*[:：]\s*(.*)$", re.IGNORECASE)
CTA_LINE = re.compile(r"^#\s*cta\s*[:：]\s*(.*)$", re.IGNORECASE)
VALID_CONTENT_TYPES = {"drama", "ad", "branded_drama", "mood"}
DUR_RE = re.compile(r"\bduration\s*[:：]\s*(\d+(?:\.\d+)?)", re.IGNORECASE)
RATIO_RE = re.compile(r"\b(16:9|9:16|21:9|1:1|4:3|3:4)\b")
ANCHOR_RE = re.compile(r"<<<([^<>]+)>>>")
TRIM_RANGE_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*[-–~]\s*(\d+(?:\.\d+)?)\s*s?\s*$")
SILENCE_REDLINE_RE = re.compile(
    r"\[POST-EDIT\s+REDLINE[^\]]*(?:ZERO\s+BGM|NO\s+BGM|禁垫乐|静音|死寂)[^\]]*\]",
    re.IGNORECASE,
)


def _parse_kv_or_json(raw: str) -> dict:
    s = raw.strip()
    if not s:
        return {}
    if s.startswith("{"):
        try:
            obj = json.loads(s)
            return obj if isinstance(obj, dict) else {}
        except ValueError:
            return {}
    out: dict[str, object] = {}
    # Commas and semicolons can separate reference slots as well as metadata keys.
    separator = r"[|;,]+"
    if re.search(r"(?:^|[|;,])\s*refs\s*[:=：]", s, re.I):
        separator = r"[|]+|[;,]+(?=\s*[A-Za-z0-9_.-]+\s*[:=：])"
    for part in re.split(separator, s):
        part = part.strip()
        if not part:
            continue
        m = re.match(r"^([A-Za-z0-9_.-]+)\s*[:=：]\s*(.+)$", part)
        if not m:
            continue
        k = m.group(1).strip().lower()
        v = m.group(2).strip()
        if v.lower() in {"true", "yes"}:
            out[k] = True
        elif v.lower() in {"false", "no"}:
            out[k] = False
        else:
            try:
                out[k] = float(v) if "." in v else int(v)
            except ValueError:
                out[k] = v
    return out


def _sec_to_tc(seconds: float, fps: int = 24) -> str:
    total_frames = max(0, int(round(seconds * fps)))
    ff = total_frames % fps
    total_sec = total_frames // fps
    ss = total_sec % 60
    mm = (total_sec // 60) % 60
    hh = total_sec // 3600
    return f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:02d}"


def _sec_to_fcpxml_time(seconds: float, fps: int = 24) -> str:
    frames = max(0, int(round(seconds * fps)))
    return f"{frames}/{fps}s"


def parse_project_meta(text: str) -> tuple[dict, dict, dict]:
    """提取文件顶部的全局 `# sound_bed:`、`# lighting_bible:` 及商业/类型声明。"""
    sound_bed: dict = {}
    lighting_bible: dict = {}
    project_extra: dict = {}
    for raw in text.splitlines():
        line = raw.strip()
        if m := SOUND_BED_LINE.match(line):
            parsed = _parse_kv_or_json(m.group(1))
            sound_bed.update(parsed if parsed else {"desc": m.group(1).strip()})
        elif m := LIGHTING_BIBLE_LINE.match(line):
            parsed = _parse_kv_or_json(m.group(1))
            lighting_bible.update(parsed if parsed else {"desc": m.group(1).strip()})
        elif m := CONTENT_TYPE_LINE.match(line):
            project_extra["content_type"] = m.group(1).strip().lower()
        elif m := BRAND_LINE.match(line):
            project_extra["brand"] = m.group(1).strip()
        elif m := OBJECTIVE_LINE.match(line):
            project_extra["objective"] = m.group(1).strip()
        elif m := CTA_LINE.match(line):
            project_extra["cta"] = m.group(1).strip()
    return sound_bed, lighting_bible, project_extra


def _parse_cast_items(raw_val: str) -> list[str]:
    """Parse `# cast: [@Lin, @Chen]` or `# cast: ["Lin", "Chen"]` or `# cast: []` cleanly."""
    s = raw_val.strip()
    if not s:
        return []
    out: list[str] = []
    if s.startswith("[") and s.endswith("]"):
        try:
            parsed = json.loads(s)
            if isinstance(parsed, list):
                for item in parsed:
                    name = str(item).strip().strip("\"'").lstrip("@").strip()
                    if name and name not in out:
                        out.append(name)
                return out
        except json.JSONDecodeError:
            pass
    raw_cast = s.strip("[]()")
    for tok in re.split(r"[,，、;；|]+", raw_cast):
        name = tok.strip().strip("\"'").lstrip("@").strip()
        if name and name not in out:
            out.append(name)
    return out


def parse_blocks(text: str) -> list[dict]:
    """按 `# shot N / total | ...` 切镜；若无序列头则将全文作为单镜处理。"""
    lines = text.splitlines()
    blocks: list[dict] = []
    cur: dict | None = None

    for raw in lines:
        stripped = raw.strip()
        if (
            SOUND_BED_LINE.match(stripped)
            or LIGHTING_BIBLE_LINE.match(stripped)
            or CONTENT_TYPE_LINE.match(stripped)
            or BRAND_LINE.match(stripped)
            or OBJECTIVE_LINE.match(stripped)
            or CTA_LINE.match(stripped)
        ):
            continue
        m = SHOT_HDR.match(stripped)
        if m:
            inline_edit = _parse_kv_or_json(m.group(3))
            cur = {
                "n": int(m.group(1)),
                "total": int(m.group(2)),
                "header": stripped,
                "meta_lines": [],
                "body_lines": [],
                "edit": {
                    k: v for k, v in inline_edit.items()
                    if k in {
                        "scale", "facing", "motion_dir", "cut_type", "cut",
                        "trim_hint", "trim", "trim_in", "trim_out", "subject", "blocking", "axis_reset", "turnaround",
                        "impact_beat", "overlap_frames", "audio_pre_lap",
                        "audio_post_lap", "speed", "camera", "camera_move",
                        "start_frame", "silence_bed", "interstitial_before", "interstitial",
                        "refs", "sfx_gain", "keep_native_sfx_gain", "fade_out",
                        "badge_overlay", "silence_cut_offset", "allow_static_hold", "role",
                    }
                },
                "drama": {},
                "characters": [],
                "cast_explicit": False,
            }
            blocks.append(cur)
            continue
        if cur is None:
            continue
        if em := EDIT_LINE.match(stripped):
            cur["meta_lines"].append(stripped)
            cur["edit"].update(_parse_kv_or_json(em.group(1)))
            continue
        if dm := DRAMA_LINE.match(stripped):
            cur["meta_lines"].append(stripped)
            cur["drama"].update(_parse_kv_or_json(dm.group(1)))
            continue
        if cm := CAST_LINE.match(stripped):
            cur["meta_lines"].append(stripped)
            cur["cast_explicit"] = True
            for name in _parse_cast_items(cm.group(1)):
                if name not in cur["characters"]:
                    cur["characters"].append(name)
            continue
        if META_LINE.match(stripped):
            cur["meta_lines"].append(stripped)
        else:
            cur["body_lines"].append(raw)

    if not blocks and text.strip():
        single_meta: list[str] = []
        single_edit = {}
        single_body: list[str] = []
        single_chars: list[str] = []
        single_cast_explicit = False
        for ln in lines:
            st = ln.strip()
            if (
                SOUND_BED_LINE.match(st)
                or LIGHTING_BIBLE_LINE.match(st)
                or CONTENT_TYPE_LINE.match(st)
                or BRAND_LINE.match(st)
                or OBJECTIVE_LINE.match(st)
                or CTA_LINE.match(st)
            ):
                continue
            if em := EDIT_LINE.match(st):
                single_meta.append(st)
                single_edit.update(_parse_kv_or_json(em.group(1)))
            elif cm := CAST_LINE.match(st):
                single_meta.append(st)
                single_cast_explicit = True
                for name in _parse_cast_items(cm.group(1)):
                    if name not in single_chars:
                        single_chars.append(name)
            elif META_LINE.match(st):
                single_meta.append(st)
            else:
                single_body.append(ln)
        blocks = [{
            "n": 1,
            "total": 1,
            "header": "# shot 1 / 1 | single shot",
            "meta_lines": single_meta,
            "body_lines": single_body,
            "edit": single_edit,
            "drama": {},
            "characters": single_chars,
            "cast_explicit": single_cast_explicit,
        }]

    parsed: list[dict] = []
    track = "main"
    for b in blocks:
        if any(continuity_check.TIME_JUMP.match(part.strip()) for part in b["header"].split("|")):
            track = f"jump_{b['n']}"
        body = "\n".join(b["body_lines"]).strip()
        dur_m = DUR_RE.search(body)
        ratio_m = RATIO_RE.search(body)
        raw_dur = float(dur_m.group(1)) if dur_m else 10.0
        duration = math.ceil(raw_dur)
        ratio = ratio_m.group(1) if ratio_m else "9:16"
        anchors = sorted(set(a.strip() for a in ANCHOR_RE.findall(body)))

        edit = b["edit"]
        trim_in = edit.get("trim_in")
        trim_out = edit.get("trim_out")
        if trim_in is None and trim_out is None:
            hint = edit.get("trim_hint") or edit.get("trim")
            if isinstance(hint, str):
                tm = TRIM_RANGE_RE.match(hint)
                if tm:
                    trim_in, trim_out = float(tm.group(1)), float(tm.group(2))
        ti = float(trim_in) if trim_in is not None else 0.0
        to = float(trim_out) if trim_out is not None else raw_dur
        if not 0 <= ti < to <= raw_dur:
            raise ValueError(f"shot {b['n']}: trim [{ti}, {to}] 超出素材 {raw_dur}s 或区间为空")
        speed = float(edit.get("speed", 1.0))
        if not math.isfinite(speed) or round(speed, 3) <= 0:
            raise ValueError(f"shot {b['n']}: speed 无效")
        eff_dur = round((to - ti) / speed, 3)

        silence_bed = bool(edit.get("silence_bed")) or bool(
            SILENCE_REDLINE_RE.search(body) or any(SILENCE_REDLINE_RE.search(m) for m in b["meta_lines"])
        )
        interstitial_before = edit.get("interstitial_before") or edit.get("interstitial")
        start_frame = str(edit.get("start_frame")) if edit.get("start_frame") else f"keyframes/kf_{b['n']:02d}.jpg"

        raw_refs = edit.get("refs")
        if isinstance(raw_refs, list):
            refs = [str(r).strip() for r in raw_refs if str(r).strip()]
        elif isinstance(raw_refs, str):
            refs = [r.strip() for r in re.split(r"[,;]+", raw_refs) if r.strip()]
        else:
            refs = []

        cam_move = (
            str(edit.get("camera") or edit.get("camera_move")).lower()
            if (edit.get("camera") or edit.get("camera_move"))
            else None
        )
        sfx_gain = float(edit.get("keep_native_sfx_gain") or edit.get("sfx_gain") or 0.0)
        fade_out = float(edit.get("fade_out") or 0.0)
        badge_overlay = bool(edit.get("badge_overlay"))
        allow_static_hold = bool(edit["allow_static_hold"]) if "allow_static_hold" in edit else None
        silence_cut_offset = (
            float(edit["silence_cut_offset"])
            if edit.get("silence_cut_offset") is not None
            else None
        )

        editorial = {
            "scale": str(edit.get("scale")).upper() if edit.get("scale") else None,
            "facing": str(edit.get("facing")).upper() if edit.get("facing") else None,
            "motion_dir": str(edit.get("motion_dir")) if edit.get("motion_dir") else None,
            "subject": str(edit.get("subject")) if edit.get("subject") else None,
            **{k: edit[k] for k in ("blocking","axis_reset","turnaround") if k in edit},
            "camera_move": cam_move,
            "cut_type": str(edit.get("cut_type") or edit.get("cut") or "hard_cut").lower(),
            "trim_in": round(ti, 3),
            "trim_out": round(to, 3),
            "effective_duration_s": eff_dur,
            "speed": round(speed, 3),
            "overlap_frames": int(edit.get("overlap_frames") or 0),
            "impact_beat": bool(edit.get("impact_beat")),
            "audio_pre_lap_s": round(float(edit.get("audio_pre_lap") or 0.0), 3),
            "audio_post_lap_s": round(float(edit.get("audio_post_lap") or 0.0), 3),
            "silence_bed": silence_bed,
            "interstitial_before": str(interstitial_before) if interstitial_before else None,
        }

        post_cfg = {
            "trim_in": round(ti, 3),
            "trim_out": round(to, 3),
            "keep_native_sfx_gain": round(sfx_gain, 3),
            "fade_out": round(fade_out, 3),
            "badge_overlay": badge_overlay,
            "allow_static_hold": allow_static_hold,
            "silence_cut_offset": silence_cut_offset,
        }

        if "role" in edit and edit["role"]:
            post_cfg["role"] = str(edit["role"]).strip().lower()
        for key in ("reason", "target_duration_s"):
            if key in edit:
                editorial[key] = edit[key]
        if "review_motion" in edit:
            post_cfg["review_motion"] = edit["review_motion"]
        for line in b["meta_lines"]:
            match = continuity_check.HEADER_CONTINUITY.match(line.strip())
            if match:
                state = post_cfg.setdefault("continuity", {"track": track})
                field = match[1].lower()
                if field in state:
                    raise ValueError(f"shot {b['n']}: 重复 {field} continuity")
                state[field] = continuity_check.parse_continuity(match[2])
        parsed.append({
            "id": f"shot_{b['n']:02d}",
            "n": b["n"],
            "total": b["total"] or len(blocks),
            "header": b["header"],
            "meta_lines": b["meta_lines"],
            "body": body,
            "char_count": len(body),
            "duration": duration,
            "raw_duration": raw_dur,
            "aspect_ratio": ratio,
            "aspect_ratio_explicit": bool(ratio_m),
            "anchors": anchors,
            "start_frame": start_frame,
            "refs": refs,
            "characters": list(b.get("characters") or []),
            "cast_explicit": bool(b.get("cast_explicit")),
            "dialogue": [],
            "camera": cam_move,
            "post": post_cfg,
            "editorial": editorial,
            "drama": b["drama"],
        })
    return parsed


def build_edl(title: str, shots: list[dict], fps: int = 24) -> str:
    """生成 CMX 3600 标准 EDL（零依赖，可直接导入 DaVinci Resolve / PR / 剪映专业版）。"""
    lines = [
        f"TITLE: {title}",
        "FCM: NON-DROP FRAME",
        "",
    ]
    rec_cursor = 0.0
    for idx, s in enumerate(shots, 1):
        ed = s["editorial"]
        src_in = ed["trim_in"]
        src_out = ed["trim_out"]
        eff = ed["effective_duration_s"]
        rec_in = rec_cursor
        rec_out = rec_cursor + eff
        reel = s["id"].upper()[:8].ljust(8)
        lines.append(
            f"{idx:03d}  {reel} AA/V  C        "
            f"{_sec_to_tc(src_in, fps)} {_sec_to_tc(src_out, fps)} "
            f"{_sec_to_tc(rec_in, fps)} {_sec_to_tc(rec_out, fps)}"
        )
        lines.append(f"* FROM CLIP NAME: videos/{s['id']}.mp4")
        notes = [f"CUT={ed['cut_type']}"]
        if ed["scale"]:
            notes.append(f"SCALE={ed['scale']}")
        if ed["facing"]:
            notes.append(f"FACING={ed['facing']}")
        if ed["overlap_frames"]:
            notes.append(f"ACTION_OVERLAP={ed['overlap_frames']}f")
        if ed["audio_pre_lap_s"] > 0:
            notes.append(f"J_CUT_PRE_LAP={ed['audio_pre_lap_s']}s")
        if ed["audio_post_lap_s"] > 0:
            notes.append(f"L_CUT_POST_LAP={ed['audio_post_lap_s']}s")
        if abs(ed["speed"] - 1.0) > 1e-3:
            notes.append(f"SPEED={ed['speed']}x")
        if ed["impact_beat"]:
            notes.append("IMPACT_BEAT")
        lines.append(f"* COMMENT: {' | '.join(notes)}")
        lines.append("")
        rec_cursor = rec_out
    return "\n".join(lines)


def build_fcpxml(
    title: str,
    shots: list[dict],
    sound_bed: dict | None = None,
    fps: int = 24,
    base_dir: pathlib.Path = pathlib.Path("."),
) -> str:
    """生成 Final Cut Pro XML v1.10 最小合法时间线（零依赖，可被 ElementTree 校验）。"""
    first_ratio = shots[0]["aspect_ratio"] if shots else "9:16"
    width, height = (1080, 1920) if first_ratio == "9:16" else (1920, 1080)
    total_eff = sum(s["editorial"]["effective_duration_s"] for s in shots)

    assets_xml = []
    for idx, s in enumerate(shots, 1):
        rid = f"r{idx + 1}"
        dur_str = _sec_to_fcpxml_time(s["raw_duration"], fps)
        uri = (base_dir / "videos" / f"{s['id']}.mp4").resolve().as_uri()
        assets_xml.append(
            f'    <asset id="{rid}" name="{html.escape(s["id"])}" '
            f'start="0s" '
            f'duration="{dur_str}" hasVideo="1" hasAudio="1" format="r1">'
            f'<media-rep kind="original-media" src="{uri}"/></asset>'
        )

    bed_rid = None
    if sound_bed:
        bed_rid = f"r{len(shots) + 2}"
        bed_file = str(sound_bed.get("file") or "audio/room_tone.wav")
        bed_name = str(sound_bed.get("name") or "sound_bed")
        assets_xml.append(
            f'    <asset id="{bed_rid}" name="{html.escape(bed_name)}" '
            f'start="0s" '
            f'duration="{_sec_to_fcpxml_time(total_eff, fps)}" hasVideo="0" hasAudio="1">'
            f'<media-rep kind="original-media" src="{(base_dir / bed_file).resolve().as_uri()}"/></asset>'
        )

    clips_xml = []
    cursor = 0.0
    for idx, s in enumerate(shots, 1):
        rid = f"r{idx + 1}"
        ed = s["editorial"]
        offset = _sec_to_fcpxml_time(cursor, fps)
        start = _sec_to_fcpxml_time(ed["trim_in"], fps)
        dur = _sec_to_fcpxml_time(ed["effective_duration_s"], fps)
        markers = []
        note_parts = [f"cut={ed['cut_type']}"]
        if ed["scale"]:
            note_parts.append(f"scale={ed['scale']}")
        if ed["overlap_frames"]:
            note_parts.append(f"overlap={ed['overlap_frames']}f")
        if ed["audio_pre_lap_s"] > 0:
            note_parts.append(f"j_cut={ed['audio_pre_lap_s']}s")
        if ed["audio_post_lap_s"] > 0:
            note_parts.append(f"l_cut={ed['audio_post_lap_s']}s")
        if abs(ed["speed"] - 1.0) > 1e-3:
            note_parts.append(f"speed={ed['speed']}x")
        markers.append(
            f'            <marker start="{start}" duration="1/{fps}s" '
            f'value="{html.escape(" | ".join(note_parts))}"/>'
        )
        # Attach global sound bed on the first clip lane=-1 so NLEs span it across the whole timeline
        extra_bed = ""
        if idx == 1 and bed_rid:
            bed_name = str(sound_bed.get("name") or "room_tone")
            extra_bed = (
                f'            <asset-clip ref="{bed_rid}" lane="-1" offset="{start}" '
                f'name="{html.escape(bed_name)}" duration="{_sec_to_fcpxml_time(total_eff, fps)}"/>\n'
            )
        clips_xml.append(
            f'          <asset-clip ref="{rid}" offset="{offset}" name="{html.escape(s["id"])}" '
            f'start="{start}" duration="{dur}">\n'
            + extra_bed
            + "\n".join(markers)
            + "\n          </asset-clip>"
        )
        cursor += ed["effective_duration_s"]

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE fcpxml>\n'
        '<fcpxml version="1.10">\n'
        '  <resources>\n'
        f'    <format id="r1" name="FFVideoFormat{height}p{fps}" frameDuration="1/{fps}s" '
        f'width="{width}" height="{height}"/>\n'
        + "\n".join(assets_xml)
        + '\n  </resources>\n'
        '  <library>\n'
        f'    <event name="{html.escape(title)}">\n'
        f'      <project name="{html.escape(title)} Rough Cut">\n'
        f'        <sequence format="r1" duration="{_sec_to_fcpxml_time(total_eff, fps)}">\n'
        '          <spine>\n'
        + "\n".join(clips_xml)
        + '\n          </spine>\n'
        '        </sequence>\n'
        '      </project>\n'
        '    </event>\n'
        '  </library>\n'
        '</fcpxml>\n'
    )


def build_html(title: str, shots: list[dict]) -> str:
    cards = []
    for s in shots:
        escaped_body = html.escape(s["body"])
        escaped_hdr = html.escape(s["header"])
        ed = s["editorial"]
        meta_html = "".join(
            f"<div class='meta'>{html.escape(line)}</div>" for line in s["meta_lines"]
        )
        extra_badges = []
        if ed["scale"]:
            extra_badges.append(f"<span>{html.escape(ed['scale'])}</span>")
        if ed["cut_type"] != "hard_cut":
            extra_badges.append(f"<span>{html.escape(ed['cut_type'])}</span>")
        if ed["trim_in"] > 0 or ed["trim_out"] < s["raw_duration"]:
            extra_badges.append(f"<span>trim {ed['trim_in']}–{ed['trim_out']}s</span>")
        cards.append(
            f"""<section class="card" data-shot="{s['id']}">
  <div class="card-head">
    <div>
      <h2>{escaped_hdr}</h2>
      <div class="badges">
        <span>{s['duration']}s</span>
        <span>{html.escape(s['aspect_ratio'])}</span>
        <span>{s['char_count']} chars</span>
        {"".join(extra_badges)}
      </div>
    </div>
    <button type="button" class="copy-btn" onclick="copyShot('{s['id']}', this)">Copy</button>
  </div>
  {meta_html}
  <pre id="prompt-{s['id']}">{escaped_body}</pre>
</section>"""
        )

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} — Prompt Bundle</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; max-width: 960px; margin: 24px auto; padding: 0 16px; background: #0f1115; color: #e8ecf2; }}
  header {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; border-bottom: 1px solid #2a303c; padding-bottom: 14px; margin-bottom: 20px; }}
  h1 {{ font-size: 20px; margin: 0; }}
  h2 {{ font-size: 14px; margin: 0 0 6px; color: #9ec5fe; font-weight: 600; }}
  .card {{ background: #161a22; border: 1px solid #2a303c; border-radius: 10px; padding: 14px 16px; margin-bottom: 16px; }}
  .card-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }}
  .badges span {{ display: inline-block; font-size: 12px; padding: 2px 8px; margin-right: 6px; border-radius: 999px; background: #232a36; color: #b8c4d9; }}
  .meta {{ font-size: 12px; color: #9aa7bd; margin-top: 4px; font-family: ui-monospace, SFMono-Regular, monospace; }}
  pre {{ white-space: pre-wrap; word-break: break-word; background: #0c0e12; border: 1px solid #232a36; border-radius: 8px; padding: 12px; font-size: 13px; line-height: 1.5; margin: 10px 0 0; }}
  button {{ background: #3b82f6; color: #fff; border: 0; border-radius: 6px; padding: 6px 12px; font-size: 13px; cursor: pointer; }}
  button:hover {{ background: #2563eb; }}
</style>
</head>
<body>
<header>
  <div>
    <h1>{html.escape(title)}</h1>
    <div class="meta">{len(shots)} shots · total {sum(s['duration'] for s in shots)}s</div>
  </div>
  <button type="button" id="copy-all-btn" onclick="copyAll(this)">Copy All</button>
</header>
{"".join(cards)}
<script>
function copyText(text, btn) {{
  navigator.clipboard.writeText(text).then(() => {{
    const old = btn.textContent;
    btn.textContent = 'Copied';
    setTimeout(() => btn.textContent = old, 1200);
  }});
}}
function copyShot(id, btn) {{
  const el = document.getElementById('prompt-' + id);
  copyText(el ? el.textContent : '', btn);
}}
function copyAll(btn) {{
  const blocks = Array.from(document.querySelectorAll('section.card')).map((sec) => {{
    const h = sec.querySelector('h2').textContent;
    const body = sec.querySelector('pre').textContent;
    return h + '\\n' + body;
  }});
  copyText(blocks.join('\\n\\n'), btn);
}}
</script>
</body>
</html>
"""


def compile_structured(project: dict, out_dir: pathlib.Path, **options) -> dict:
    """Compile a JSON project using the same editorial and asset pipeline as shots.md."""
    rows = project.get("shots") if isinstance(project, dict) else None
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected a non-empty shots array")
    blocks, seen = [], set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("subject"), list):
            raise ValueError("Each shot requires a subject array")
        sid = str(row.get("id"))
        if not re.fullmatch(r"shot_[0-9]{2,6}", sid) or sid in seen or f"shot_{int(sid[5:]):02d}" != sid:
            raise ValueError(f"Expected unique IDs like shot_01, got {sid}")
        seen.add(sid)
        duration = row.get("duration", 5)
        if type(duration) not in (int, float) or not math.isfinite(duration) or not 0 < duration <= model_specs.MODELS["seedance"]["max_dur"]:
            raise ValueError(f"{sid}: invalid duration")
        blocks.append(f"# shot {int(sid[5:])} / {len(rows)} | structured\nDuration: {duration}s")
    return compile_bundle("\n".join(blocks), out_dir, sidecar=project, **options)


def compile_bundle(
    src_text: str,
    out_dir: pathlib.Path,
    title: str = "Short-Drama Bundle",
    default_ref: str = "refs/character_sheet.png",
    omni_resolution: str = "360p",
    fps: int = 24,
    sidecar: dict | None = None,
) -> dict:
    sound_bed, lighting_bible, project_extra = parse_project_meta(src_text)
    shots = parse_blocks(src_text)
    if not shots:
        raise ValueError("空输入：未解析到任何 prompt")

    sc = sidecar or {}
    shot_overrides = sc.get("shots") or {}
    if isinstance(shot_overrides, list):
        shot_overrides = {item["id"]: item for item in shot_overrides if isinstance(item, dict) and item.get("id")}
    if isinstance(shot_overrides, dict):
        for sh in shots:
            ov = shot_overrides.get(sh["id"])
            if not isinstance(ov, dict):
                continue
            for k in (
                "start_frame", "end_frame", "refs", "dialogue", "camera",
                "video_file", "backend", "model", "mode", "resolution",
                "negative", "negative_prompt", "negativePrompt", "characters",
                "aspect_ratio", "role",
            ):
                if k in ov:
                    sh[k] = ov[k]
                    if k == "aspect_ratio":
                        sh["aspect_ratio_explicit"] = True
                    elif k == "characters":
                        sh["cast_explicit"] = True
                    elif k == "role":
                        sh["post"]["role"] = str(ov[k]).strip().lower()
            spec = ov.get("structured", ov if isinstance(ov.get("subject"), list) else None)
            if spec is not None:
                if not isinstance(spec, dict):
                    raise ValueError("structured must be an object")
                sh["structured"] = spec
                sh["dialogue"] = spec.get("dialogue", [])
                if isinstance(spec.get("camera"), dict):
                    sh["camera"] = spec["camera"].get("move")
                    sh["editorial"]["camera_move"] = sh["camera"]
            ed, post = sh["editorial"], sh["post"]
            ed_patch, post_patch = ov.get("editorial") or {}, ov.get("post") or {}
            ed.update(ed_patch)
            continuity = {**post.get("continuity", {}), **post_patch.get("continuity", {})}
            post.update(post_patch)
            if continuity:
                post["continuity"] = continuity
            for key in ("trim_in", "trim_out"):
                ed[key] = post[key] = float(post_patch.get(key, ed[key]))
            if not 0 <= ed["trim_in"] < ed["trim_out"] <= sh["raw_duration"]:
                raise ValueError(f"{sh['id']}: trim 范围无效")
            ed["speed"] = float(ed["speed"])
            if not math.isfinite(ed["speed"]) or ed["speed"] <= 0:
                raise ValueError(f"{sh['id']}: speed 无效")
            ed["effective_duration_s"] = round((ed["trim_out"] - ed["trim_in"]) / ed["speed"], 3)

    out_dir.mkdir(parents=True, exist_ok=True)
    prompts_dir = out_dir / "prompts"
    prompts_dir.mkdir(parents=True, exist_ok=True)

    h3_shots = []
    omni_jobs = []
    flow_jobs = []
    seedance_jobs = []
    all_txt_chunks = []

    eff_meta = dict(sc.get("meta") or {
        "aspect_ratio": shots[0]["aspect_ratio"],
        "medium": "drama",
        "backend": "flow",
    })
    raw_content_type = (
        eff_meta.get("content_type")
        or sc.get("content_type")
        or project_extra.get("content_type")
        or "drama"
    )
    eff_content_type = str(raw_content_type).strip().lower()
    if eff_content_type not in VALID_CONTENT_TYPES:
        raise ValueError(
            f"content_type 非法: `{raw_content_type}`（允许: {sorted(VALID_CONTENT_TYPES)}）"
        )
    if (
        "content_type" in eff_meta
        or "content_type" in sc
        or "content_type" in project_extra
    ):
        eff_meta["content_type"] = eff_content_type
    meta_ratio = str(eff_meta.get("aspect_ratio") or "").strip()
    if meta_ratio:
        for s in shots:
            if not s.get("aspect_ratio_explicit"):
                s["aspect_ratio"] = meta_ratio
    h3_spec = model_specs.MODELS["h3"]
    omni_spec = model_specs.MODELS["omni"]

    for s in shots:
        omni_ratio = s["aspect_ratio"] if s["aspect_ratio"] in omni_spec["aspects"] else "16:9"
        omni_dur = max(int(omni_spec["min_dur"]), min(int(omni_spec["max_dur"]), s["duration"]))
        cfg = model_specs.resolve_effective_shot_config(s, eff_meta)
        if not isinstance(s.get("refs"), list):
            raise ValueError(f"{s['id']}: refs must be a list")
        s["refs"] = list(s["refs"])
        prompts = {}
        if "structured" in s:
            prompts = prompt_compiler.render(s["structured"], s, omni_dur, omni_ratio)
            s["dialogue"] = [dict(line, speaker=line.get("speaker") or line["who"]) for line in s["dialogue"]]
            seed_model = cfg["raw_model"] if cfg["model_key"] == "seedance" else "seedance-2.6"
            s["prompt_checks"] = prompt_compiler.check(prompts, s, omni_ratio, seed_model)
            for dialect, content in prompts.items():
                (prompts_dir / dialect).mkdir(exist_ok=True)
                (prompts_dir / dialect / f"{s['id']}.txt").write_text(content + "\n", encoding="utf-8")
            s["body"] = prompts.get(cfg["model_key"], prompts["omni"])
            s["char_count"] = len(s["body"])
            s["anchors"] = sorted(set(ANCHOR_RE.findall(s["body"])))
        paths = prompt_compiler.resolve_refs(s["refs"], sc.get("assets") or {})
        ref_fields = {"refs": paths} if paths else {}
        if prompts:
            seedance_jobs.append({
                "id": s["id"], "model": seed_model,
                "prompt": prompts["seedance"], "duration": max(int(model_specs.MODELS["seedance"]["min_dur"]), s["duration"]),
                "aspect_ratio": s["aspect_ratio"], "output": f"videos/{s['id']}.mp4", **ref_fields,
            })
        pfile = prompts_dir / f"{s['id']}.txt"
        body_text = s["body"] + "\n"
        pfile.write_text(body_text, encoding="utf-8")
        s["prompt_sha256"] = hashlib.sha256(body_text.encode("utf-8")).hexdigest()

        header_block = "\n".join([s["header"], *s["meta_lines"]])
        all_txt_chunks.append(f"{header_block}\n{s['body']}\n")

        h3_sec = max(int(h3_spec["min_dur"]), min(int(h3_spec["max_dur"]), s["duration"]))
        h3_shots.append({
            "id": s["id"],
            "image": paths[0] if paths else default_ref,
            **ref_fields,
            "prompt": f"prompts/h3/{s['id']}.txt" if prompts else f"prompts/{s['id']}.txt",
            "out": f"videos/{s['id']}.mp4",
            "seconds": h3_sec,
        })

        omni_jobs.append({
            "id": s["id"],
            "prompt": prompts.get("omni", s["body"]),
            **ref_fields,
            "duration": omni_dur,
            "aspect_ratio": omni_ratio,
            "resolution": omni_resolution,
            "output": f"videos/{s['id']}.mp4",
        })

        flow_model = cfg["raw_model"] if cfg["raw_model"] and cfg["raw_model"] != "flow" else "omni-1.2-flash"
        flow_mode = cfg["mode"] or ("ingredients" if (s.get("refs") and cfg["model_key"] == "veo") else "frames")
        flow_res = cfg["resolution"] or ("720p" if omni_resolution == "360p" else omni_resolution)
        flow_dur = s["duration"] if cfg["model_key"] == "veo" else omni_dur
        flow_job: dict = {
            "id": s["id"],
            "model": flow_model,
            "mode": flow_mode,
            "start_frame": s["start_frame"],
            "duration": flow_dur,
            "aspect_ratio": s["aspect_ratio"] if s["aspect_ratio"] in ("16:9", "9:16") else omni_ratio,
            "resolution": flow_res,
            "prompt_file": f"prompts/{s['id']}.txt",
            "prompt": prompts.get("omni", s["body"]),
            **ref_fields,
            "output": f"videos/{s['id']}.mp4",
        }
        if s.get("end_frame"):
            flow_job["end_frame"] = s["end_frame"]
        if prompts:
            flow_job["prompt_file"] = f"prompts/omni/{s['id']}.txt"
            if cfg["model_key"] not in ("omni", "veo"):
                flow_job["model"] = "omni-1.2-flash"
        adapted_neg = model_specs.adapt_negative_for_model(cfg["negative"], cfg["raw_model"])
        if adapted_neg:
            flow_job["negativePrompt"] = ", ".join(adapted_neg)
        flow_jobs.append(flow_job)

    (out_dir / "index.html").write_text(build_html(title, shots), encoding="utf-8")
    (out_dir / "all_prompts.txt").write_text("\n".join(all_txt_chunks), encoding="utf-8")
    (out_dir / "h3_shots.json").write_text(
        json.dumps(h3_shots, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "omni_jobs.json").write_text(
        json.dumps(omni_jobs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "flow_manifest.json").write_text(
        json.dumps(flow_jobs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "rough_cut.edl").write_text(
        build_edl(title, shots, fps=fps), encoding="utf-8"
    )
    (out_dir / "rough_cut.fcpxml").write_text(
        build_fcpxml(title, shots, sound_bed=sound_bed or None, fps=fps, base_dir=out_dir), encoding="utf-8"
    )

    shot_entries = [
        {
            "id": s["id"],
            "duration": s["duration"],
            "aspect_ratio": s["aspect_ratio"],
            "char_count": s["char_count"],
            "anchors": s["anchors"],
            "start_frame": s["start_frame"],
            "refs": s["refs"],
            "dialogue": s["dialogue"],
            "camera": s["camera"],
            "post": s["post"],
            "prompt_file": f"prompts/{s['id']}.txt",
            "prompt_sha256": s["prompt_sha256"],
            "video_file": s.get("video_file", f"videos/{s['id']}.mp4"),
            **{
                key: s[key]
                for key in (
                    "backend", "model", "mode", "resolution",
                    "negative", "negative_prompt", "negativePrompt",
                    "end_frame", "prompt_checks",
                )
                if key in s
            },
            **({"characters": s["characters"]} if (s.get("characters") or s.get("cast_explicit")) else {}),
            **({"role": s["role"]} if "role" in s else {}),
            "editorial": s["editorial"],
            "drama": s["drama"] or None,
        }
        for s in shots
    ]

    manifest = {
        "schema_version": "5.0",
        "audit_policy": "evidence-v1",
        "title": title,
        "fps": fps,
        "shot_count": len(shots),
        "total_duration_s": sum(s["duration"] for s in shots),
        "effective_duration_s": round(sum(s["editorial"]["effective_duration_s"] for s in shots), 3),
        "anchors": sorted({a for s in shots for a in s["anchors"]}),
        "meta": eff_meta,
        "cast": sc.get("cast") or {},
        "assets": sc.get("assets") or {},
        "timeline_anchors": sc.get("timeline_anchors") or [],
        "audio_spotting": sc.get("audio_spotting") or {
            "score_file": (sound_bed or {}).get("file"),
            "bed_db": (sound_bed or {}).get("gain_db", -22),
            "speech_duck_db": -7.0,
        },
        "cards": sc.get("cards") or [],
        "sound_bed": sound_bed or {
            "name": "room_tone_default",
            "desc": "Continuous ambient room tone bed across all cuts (set # sound_bed: in shots.md)",
            "gain_db": -22,
            "file": None,
        },
        "lighting_bible": lighting_bible or None,
        "audit_verdict_ref": sc.get("audit_verdict_ref"),
        "files": {
            "html": "index.html",
            "text": "all_prompts.txt",
            "h3_batch": "h3_shots.json",
            "omni_batch": "omni_jobs.json",
            "flow_batch": "flow_manifest.json",
            "edl": "rough_cut.edl",
            "fcpxml": "rough_cut.fcpxml",
        },
        "shots": shot_entries,
    }
    if seedance_jobs:
        manifest["files"]["seedance_batch"] = "seedance_jobs.json"
        (out_dir / "seedance_jobs.json").write_text(
            json.dumps(seedance_jobs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    commercial: dict = {}
    for src_key in ("ad_brief", "commercial"):
        if isinstance(sc.get(src_key), dict):
            commercial.update(sc[src_key])
    for k in ("brand", "objective", "cta"):
        if k in project_extra and k not in commercial:
            commercial[k] = project_extra[k]
    for k in (
        "brand", "objective", "cta", "claims", "placement",
        "audience_situation", "concept_id", "hook_type",
        "ad_format", "has_shopping_link", "shopping_link",
    ):
        if k in sc and sc[k] is not None:
            commercial[k] = sc[k]

    compliance: dict = {}
    if isinstance(sc.get("compliance"), dict):
        compliance.update(sc["compliance"])
    if "disclosures" in sc and sc["disclosures"] is not None and "disclosures" not in compliance:
        compliance["disclosures"] = sc["disclosures"]
    if "ai_disclosure" in sc and isinstance(sc["ai_disclosure"], dict) and "ai_disclosure" not in compliance:
        compliance["ai_disclosure"] = sc["ai_disclosure"]
    if "claims" in sc and isinstance(sc["claims"], list) and "claims" not in compliance:
        compliance["claims"] = sc["claims"]
    for ck in ("has_shopping_link", "ad_format", "markets", "microdrama_filing", "require_ai_disclosure", "ai_generated", "has_synthetic_performer", "synthetic_performer_disclosure"):
        if ck in sc and sc[ck] is not None and ck not in compliance:
            compliance[ck] = sc[ck]

    if commercial:
        manifest["commercial"] = commercial
    if compliance:
        manifest["compliance"] = compliance
    for top_k in ("brand", "objective", "cta", "claims", "disclosures"):
        if top_k in sc and sc[top_k] is not None:
            manifest[top_k] = sc[top_k]
        elif top_k in project_extra:
            manifest[top_k] = project_extra[top_k]
    if "content_type" in eff_meta:
        manifest["content_type"] = eff_meta["content_type"]

    if "timeline" in sc:
        manifest["timeline"] = sc["timeline"]
    (out_dir / "production_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(description="将 shots.md 编译为 HTML + TXT + H3/Omni 清单 + EDL/FCPXML 时间线")
    ap.add_argument("input", help="输入的 shots.md / prompt.txt")
    ap.add_argument("--out-dir", required=True, help="交付产物输出目录")
    ap.add_argument("--title", default="Short-Drama Bundle", help="项目标题")
    ap.add_argument("--default-ref", default="refs/character_sheet.png", help="h3_shots.json 默认参考图相对路径")
    ap.add_argument("--omni-resolution", choices=["360p", "720p", "1080p", "4k"], default="360p",
                    help="omni_jobs.json 预设分辨率（默认 360p 金丝雀预览）")
    ap.add_argument("--fps", type=int, default=24, help="EDL/FCPXML 帧率（默认 24）")
    ap.add_argument("--structured", action="store_true", help="输入结构化 JSON 项目（shots 数组）")
    ap.add_argument("--sidecar", help="可选：v5.0 元数据 sidecar JSON（cast/assets/timeline_anchors/audio_spotting 等）")
    ap.add_argument("--json", action="store_true", help="输出编译摘要 JSON")
    args = ap.parse_args()

    for warning in model_specs.staleness_warnings():
        print(f"[WARN] {warning}", file=sys.stderr)
    try:
        src = pathlib.Path(args.input).read_text(encoding="utf-8", errors="replace")
        sc = None
        if args.sidecar:
            sc = json.loads(pathlib.Path(args.sidecar).read_text(encoding="utf-8"))
        if args.structured and sc is not None:
            raise ValueError("--structured includes its own sidecar metadata")
        compile_input = compile_structured if args.structured else compile_bundle
        manifest = compile_input(
            json.loads(src) if args.structured else src, pathlib.Path(args.out_dir),
            title=args.title, default_ref=args.default_ref,
            omni_resolution=args.omni_resolution, fps=args.fps,
            **({} if args.structured else {"sidecar": sc}),
        )
    except (OSError, ValueError) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    for shot in manifest["shots"]:
        for dialect, report in shot.get("prompt_checks", {}).items():
            for error in report["errors"]:
                print(f"[WARN] {shot['id']} {dialect}: {error}", file=sys.stderr)
    if args.json:
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
    else:
        print(
            f"Compiled {manifest['shot_count']} shot(s) "
            f"(raw {manifest['total_duration_s']}s / cut {manifest['effective_duration_s']}s) -> {args.out_dir}"
        )
        print(f"  HTML: {args.out_dir}/index.html | H3: h3_shots.json | Omni: omni_jobs.json | Flow: flow_manifest.json")
        print(f"  NLE:  {args.out_dir}/rough_cut.edl | {args.out_dir}/rough_cut.fcpxml")
    return 0


if __name__ == "__main__":
    sys.exit(main())
