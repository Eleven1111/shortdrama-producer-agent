"""Check declared continuity in edit order. No frame analysis or OCR."""
from __future__ import annotations

import math


_FIELDS = ("start", "end", "facts", "overlay", "increasing", "decreasing")


def _contracts(manifest):
    if not manifest.get("timeline"):
        for shot in manifest.get("shots") or []:
            post = shot.get("post") or {}
            if isinstance(post, dict) and "continuity" in post:
                yield shot.get("id"), post["continuity"]
        return

    # Explicit timeline entries can override a reused source's whole-shot state.
    sources = {(kind, item.get("id")): item for kind in ("shot", "card")
               for item in manifest.get(kind + "s") or [] if isinstance(item, dict)}
    for entry in manifest["timeline"]:
        if not isinstance(entry, dict):
            continue
        sid = entry.get("id")
        source = sources.get((entry.get("kind", "shot"), sid), {})
        post = source.get("post") or {}
        if "continuity" in entry:
            yield sid, entry["continuity"]
        elif isinstance(post, dict) and "continuity" in post:
            yield sid, post["continuity"]


def _number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def check_contract(manifest: dict) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) for optional post.continuity declarations."""
    errors = []
    states, facts, counters = {}, {}, {}
    for sid, contract in _contracts(manifest):
        prefix = f"镜 {sid} post.continuity"
        if not isinstance(contract, dict):
            errors.append(f"{prefix} 必须是对象")
            continue
        track = contract.get("track", "main")
        if not _text(track):
            errors.append(f"{prefix}.track 需要非空字符串")
            continue
        for key in contract.keys() - {*_FIELDS, "track", "render"}:
            errors.append(f"{prefix} 未知字段 {key}")
        if any(contract.get(k) for k in ("overlay", "increasing", "decreasing")):
            if contract.get("render") != "post":
                errors.append(f'{prefix} 精确屏显须在后期制作，声明 render="post"')
        state = states.setdefault(track, {})
        for field in _FIELDS:
            data = contract.get(field, {})
            if not isinstance(data, dict):
                errors.append(f"{prefix}.{field} 需要键值对象")
                continue
            for key, value in data.items():
                where = f"{prefix}.{field} [{track}] {key}"
                if not _text(key):
                    errors.append(f"{where} 字段名不能为空")
                    continue
                if field in ("increasing", "decreasing"):
                    samples = value if isinstance(value, list) else [value]
                    if not samples or not all(_number(n) for n in samples):
                        errors.append(f"{where} 需要有限数值或非空数值序列")
                        continue
                    direction, prev = counters.get((track, key), (field, samples[0]))
                    if field != direction:
                        errors.append(f"{where} 同轨趋势由 {direction} 改为 {field}")
                        continue
                    for sample in samples:
                        if ((field == "increasing" and sample < prev) or
                                (field == "decreasing" and sample > prev)):
                            errors.append(f"{where} 数值逆转 {prev} → {sample}")
                            break
                        prev = sample
                    counters[track, key] = (field, samples[-1])
                    continue
                if not (_text(value) or _number(value) or isinstance(value, bool)):
                    errors.append(f"{where} 需要非空文本、数值或布尔值")
                    continue
                # start checks inherited state. end records an intentional change.
                table = state if field in ("start", "end") else facts
                old = table.get(key, value)
                if field != "end" and (old != value or isinstance(old, bool) != isinstance(value, bool)):
                    errors.append(f"{where} 与前值冲突 {old!r} → {value!r}")
                else:
                    table[key] = value
    return errors, []


def screen_cues(contract, boxes, frames):
    """Return [first, stop) cues from declared values for a locked, flat screen."""
    if not isinstance(boxes, dict):
        raise ValueError("screen_boxes 需要字段到 [x,y,w,h] 的映射")
    cues = []
    for key, box in boxes.items():
        if (not isinstance(box, list) or len(box) != 4 or not all(_number(v) for v in box)
                or not 0 <= box[0] < box[0]+box[2] <= 1 or not 0 <= box[1] < box[1]+box[3] <= 1):
            raise ValueError(f"screen_boxes.{key}: 坐标或尺寸越界")
        values = [contract[f][key] for f in ("overlay", "increasing", "decreasing")
                  if key in (contract.get(f) or {})]
        if len(values) != 1 or contract.get("render") != "post":
            raise ValueError(f"screen_boxes.{key}: 必须引用唯一的后期屏显字段")
        samples = values[0] if isinstance(values[0], list) else values
        n = len(samples)
        if not 1 <= n <= min(32, frames):
            raise ValueError(f"screen_boxes.{key}: 最多 32 次离散显示，且每次至少一帧")
        for j, value in enumerate(samples):
            cues.append((j*frames//n, (j+1)*frames//n, str(value), box))
    return cues
